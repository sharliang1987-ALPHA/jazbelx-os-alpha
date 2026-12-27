//! ABI HostApi adapter for component-scoped native storage.
//!
//! The Runtime creates one host object per authenticated component instance.
//! Its component identity and namespace are fixed before HostApiV1 is exposed;
//! neither is accepted from component-controlled request bytes.
use crate::{
    StorageBackend, StorageGrantRegistry, StorageNamespace, StorageTransaction, MAX_NAMESPACE_BYTES,
    MAX_KEY_BYTES, MAX_SCAN_ROWS, MAX_VALUE_BYTES,
};
use alpha_component_abi::{
    AbiVersion, ByteBuffer, ByteSlice, ComponentStatusV1, HostApiV1,
    ABI_MAJOR, ABI_MINOR, MAX_MESSAGE_BYTES,
};
use std::collections::HashMap;
use std::marker::PhantomData;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::ptr;
use std::sync::{Condvar, Mutex};

pub const STORAGE_OPCODE_READ: u32 = 0x1001;
pub const STORAGE_OPCODE_SCAN: u32 = 0x1002;
pub const STORAGE_OPCODE_PUT: u32 = 0x1003;
pub const STORAGE_OPCODE_DELETE: u32 = 0x1004;
const MAX_RESPONSE_BYTES: usize = 4 * 1024 * 1024;
const MAX_LIFETIME_BUFFER_BYTES: usize = 64 * 1024 * 1024;

struct HostBufferAllocation {
    capacity: usize,
    _allocation: Box<[u8]>,
    released: bool,
}

#[derive(Default)]
struct HostBufferRegistry {
    allocations: HashMap<usize, HostBufferAllocation>,
    total_bytes: usize,
}

/// Lifecycle failures are fail-closed; a poisoned gate never admits new callbacks.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum HostLifecycleError {
    Closing,
    Poisoned,
}

#[derive(Default)]
struct HostCallState {
    closing: bool,
    in_flight: usize,
}

#[derive(Default)]
struct HostCallGate {
    state: Mutex<HostCallState>,
    drained: Condvar,
}

impl HostCallGate {
    fn enter(&self) -> Result<HostCallGuard<'_>, HostLifecycleError> {
        let mut state = self.state.lock().map_err(|_| HostLifecycleError::Poisoned)?;
        if state.closing {
            return Err(HostLifecycleError::Closing);
        }
        state.in_flight = state.in_flight.checked_add(1).ok_or(HostLifecycleError::Poisoned)?;
        Ok(HostCallGuard { gate: self })
    }

    fn close_and_drain(&self) -> Result<(), HostLifecycleError> {
        let mut state = self.state.lock().map_err(|_| HostLifecycleError::Poisoned)?;
        state.closing = true;
        while state.in_flight != 0 {
            state = self.drained.wait(state).map_err(|_| HostLifecycleError::Poisoned)?;
        }
        Ok(())
    }

    fn is_closing(&self) -> Result<bool, HostLifecycleError> {
        self.state.lock().map(|state| state.closing).map_err(|_| HostLifecycleError::Poisoned)
    }
}

struct HostCallGuard<'a> {
    gate: &'a HostCallGate,
}

impl Drop for HostCallGuard<'_> {
    fn drop(&mut self) {
        if let Ok(mut state) = self.gate.state.lock() {
            state.in_flight = state.in_flight.saturating_sub(1);
            if state.in_flight == 0 {
                self.gate.drained.notify_all();
            }
        }
    }
}

/// Own this object for the complete component lifetime. Do not move it after
/// obtaining HostApiV1 (the internal context is boxed and remains stable).
pub struct StorageHost<B: StorageBackend + Send + 'static> {
    context: Box<StorageHostContext<B>>,
    _not_sync: PhantomData<*mut ()>,
}

struct StorageHostContext<B: StorageBackend + Send + 'static> {
    component_id: String,
    grants: StorageGrantRegistry,
    backend: Mutex<B>,
    outstanding_buffers: Mutex<HostBufferRegistry>,
    lifecycle: HostCallGate,
}

impl<B: StorageBackend + Send + 'static> StorageHost<B> {
    /// Construct only after Runtime authentication and grant-policy approval.
    pub fn new(
        authenticated_component_id: impl Into<String>,
        grants: StorageGrantRegistry,
        backend: B,
    ) -> Self {
        Self {
            context: Box::new(StorageHostContext {
                component_id: authenticated_component_id.into(),
                grants,
                backend: Mutex::new(backend),
                outstanding_buffers: Mutex::new(HostBufferRegistry::default()),
                lifecycle: HostCallGate::default(),
            }),
            _not_sync: PhantomData,
        }
    }

    /// Keep this object alive until the component is destroyed and all
    /// in-flight HostApi callbacks have completed.
    pub fn host_api(&mut self) -> HostApiV1 {
        HostApiV1 {
            struct_size: core::mem::size_of::<HostApiV1>() as u32,
            abi: AbiVersion { major: ABI_MAJOR, minor: ABI_MINOR },
            host_context: (&mut *self.context as *mut StorageHostContext<B>).cast(),
            log: None,
            request: Some(storage_request::<B>),
            release_buffer: Some(release_host_buffer::<B>),
        }
    }

    /// Revoke this component's grants, reject new callbacks, and wait for all
    /// callbacks already admitted by the host gate to finish.
    ///
    /// The Runtime must first stop/destroy the component so it cannot issue
    /// callbacks after this method returns. The context must remain alive until
    /// that external quiescence guarantee is established.
    pub fn shutdown(&mut self) -> Result<(), HostLifecycleError> {
        // Close admission and drain existing work before removing the grants.
        // This ordering makes repeated shutdown (including Drop after an
        // explicit shutdown) idempotent without leaving a callback race.
        self.context.lifecycle.close_and_drain()?;
        match self.context.grants.revoke(&self.context.component_id) {
            Ok(()) | Err(crate::CapabilityError::UnknownComponent) => Ok(()),
            Err(_) => Err(HostLifecycleError::Poisoned),
        }
    }

    pub fn is_closing(&self) -> Result<bool, HostLifecycleError> {
        self.context.lifecycle.is_closing()
    }
}

impl<B: StorageBackend + Send + 'static> Drop for StorageHost<B> {
    fn drop(&mut self) {
        // Best effort only. Runtime still owns the obligation to stop the
        // component before dropping its host context.
        let _ = self.shutdown();
    }
}

unsafe extern "C" fn storage_request<B: StorageBackend + Send + 'static>(
    host_context: *mut core::ffi::c_void,
    opcode: u32,
    request: ByteSlice,
    output: *mut ByteBuffer,
) -> i32 {
    let result = catch_unwind(AssertUnwindSafe(|| {
        if host_context.is_null() || output.is_null() {
            return ComponentStatusV1::InvalidArgument;
        }
        let context = unsafe { &*(host_context as *const StorageHostContext<B>) };
        let _call = match context.lifecycle.enter() {
            Ok(guard) => guard,
            Err(_) => return ComponentStatusV1::Failed,
        };
        unsafe { output.write(ByteBuffer { ptr: ptr::null_mut(), len: 0, capacity: 0 }); }
        if request.len > MAX_MESSAGE_BYTES || (request.len > 0 && request.ptr.is_null()) {
            return ComponentStatusV1::InvalidArgument;
        }
        // SAFETY: ABI callers must provide a readable slice for this call.
        // The host boundary must validate/fault-contain foreign pointers.
        let payload = if request.len == 0 {
            &[][..]
        } else {
            unsafe { core::slice::from_raw_parts(request.ptr, request.len) }
        };
        match dispatch(context, opcode, payload) {
            Ok(bytes) => {
                let mut owned = bytes.into_boxed_slice();
                let mut buffer = ByteBuffer { ptr: ptr::null_mut(), len: 0, capacity: 0 };
                if !owned.is_empty() {
                    let context = unsafe { &*(host_context as *const StorageHostContext<B>) };
                    let mut registry = match context.outstanding_buffers.lock() {
                        Ok(value) => value,
                        Err(_) => return ComponentStatusV1::Failed,
                    };
                    let next_total = match registry.total_bytes.checked_add(owned.len()) {
                        Some(value) if value <= MAX_LIFETIME_BUFFER_BYTES => value,
                        _ => return ComponentStatusV1::ResourceExhausted,
                    };
                    let pointer = owned.as_mut_ptr();
                    let capacity = owned.len();
                    registry.allocations.insert(pointer as usize, HostBufferAllocation {
                        capacity,
                        _allocation: owned,
                        released: false,
                    });
                    registry.total_bytes = next_total;
                    buffer = ByteBuffer { ptr: pointer, len: capacity, capacity };
                }
                unsafe { output.write(buffer); }
                ComponentStatusV1::Ok
            }
            Err(status) => status,
        }
    }));
    match result {
        Ok(status) => status as i32,
        Err(_) => ComponentStatusV1::Failed as i32,
    }
}

unsafe extern "C" fn release_host_buffer<B: StorageBackend + Send + 'static>(
    host_context: *mut core::ffi::c_void,
    buffer: ByteBuffer,
) {
    if host_context.is_null() || buffer.ptr.is_null() || buffer.capacity == 0 || buffer.len > buffer.capacity {
        return;
    }
    let context = unsafe { &*(host_context as *const StorageHostContext<B>) };
    let _call = match context.lifecycle.enter() {
        Ok(guard) => guard,
        Err(_) => return,
    };
    let mut registry = match context.outstanding_buffers.lock() {
        Ok(value) => value,
        Err(_) => return,
    };
    let allocation = match registry.allocations.get_mut(&(buffer.ptr as usize)) {
        Some(value) => value,
        None => return,
    };
    if allocation.capacity != buffer.capacity || allocation.released {
        return;
    }
    // Keep the allocation until component teardown to prevent allocator
    // address reuse (ABA) from making stale/double releases unsafe.
    allocation.released = true;
}

/// Dispatch one request received through a trusted, already-authenticated
/// IPC session. The component identity is supplied by the Runtime session,
/// never parsed from the wire payload.
pub(crate) fn dispatch_authenticated<B: StorageBackend + Send>(
    authenticated_component_id: &str,
    grants: &StorageGrantRegistry,
    backend: &mut B,
    opcode: u32,
    payload: &[u8],
) -> Result<Vec<u8>, ComponentStatusV1> {
    let context = StorageHostContext {
        component_id: authenticated_component_id.to_owned(),
        grants: grants.clone(),
        backend: Mutex::new(BorrowedBackend(backend)),
        outstanding_buffers: Mutex::new(HostBufferRegistry::default()),
        lifecycle: HostCallGate::default(),
    };
    dispatch(&context, opcode, payload)
}

struct BorrowedBackend<'a, B: StorageBackend>(&'a mut B);

impl<B: StorageBackend> StorageBackend for BorrowedBackend<'_, B> {
    fn current_generation(&self, namespace: &StorageNamespace) -> Result<u64, crate::StorageError> {
        self.0.current_generation(namespace)
    }
    fn read_at(&self, namespace: &StorageNamespace, generation: u64, key: &[u8]) -> Result<Option<crate::StoredValue>, crate::StorageError> {
        self.0.read_at(namespace, generation, key)
    }
    fn scan_at(&self, namespace: &StorageNamespace, generation: u64, prefix: &[u8], limit: usize) -> Result<Vec<(Vec<u8>, crate::StoredValue)>, crate::StorageError> {
        self.0.scan_at(namespace, generation, prefix, limit)
    }
    fn commit(&mut self, namespace: &StorageNamespace, expected: u64, mutations: &[crate::Mutation]) -> Result<crate::CommitReceipt, crate::StorageError> {
        self.0.commit(namespace, expected, mutations)
    }
}

fn dispatch<B: StorageBackend + Send + 'static>(
    context: &StorageHostContext<B>,
    opcode: u32,
    payload: &[u8],
) -> Result<Vec<u8>, ComponentStatusV1> {
    let mut backend = context.backend.lock().map_err(|_| ComponentStatusV1::Failed)?;
    if payload.len() < 2 {
        return Err(ComponentStatusV1::InvalidArgument);
    }
    let namespace_len = u16::from_be_bytes([payload[0], payload[1]]) as usize;
    if namespace_len == 0 || namespace_len > MAX_NAMESPACE_BYTES || payload.len() < 2 + namespace_len {
        return Err(ComponentStatusV1::InvalidArgument);
    }
    let namespace_text = core::str::from_utf8(&payload[2..2 + namespace_len])
        .map_err(|_| ComponentStatusV1::InvalidArgument)?;
    let namespace = StorageNamespace::new(namespace_text.to_owned())
        .map_err(map_storage_status)?;
    let operation_payload = &payload[2 + namespace_len..];
    let mut scoped = context.grants
        .authorize(&context.component_id, &namespace, &mut *backend)
        .map_err(|_| ComponentStatusV1::PermissionDenied)?;
    let mut tx = StorageTransaction::begin(&mut scoped, namespace)
        .map_err(map_storage_status)?;

    match opcode {
        STORAGE_OPCODE_READ => {
            validate_key(operation_payload)?;
            let value = tx.get(operation_payload).map_err(map_storage_status)?;
            encode_optional_value(value)
        }
        STORAGE_OPCODE_SCAN => {
            if operation_payload.len() > MAX_KEY_BYTES {
                return Err(ComponentStatusV1::InvalidArgument);
            }
            let rows = tx.scan(operation_payload, MAX_SCAN_ROWS).map_err(map_storage_status)?;
            encode_rows(rows)
        }
        STORAGE_OPCODE_PUT => {
            if operation_payload.len() < 6 {
                return Err(ComponentStatusV1::InvalidArgument);
            }
            let key_len = u16::from_be_bytes([operation_payload[0], operation_payload[1]]) as usize;
            let value_len = u32::from_be_bytes([operation_payload[2], operation_payload[3], operation_payload[4], operation_payload[5]]) as usize;
            if key_len == 0 || key_len > MAX_KEY_BYTES || value_len > MAX_VALUE_BYTES
                || operation_payload.len() != 6usize.saturating_add(key_len).saturating_add(value_len)
            {
                return Err(ComponentStatusV1::InvalidArgument);
            }
            let key = &operation_payload[6..6 + key_len];
            let value = &operation_payload[6 + key_len..];
            tx.put(key.to_vec(), value.to_vec()).map_err(map_storage_status)?;
            tx.commit().map_err(map_storage_status)?;
            Ok(Vec::new())
        }
        STORAGE_OPCODE_DELETE => {
            validate_key(operation_payload)?;
            tx.delete(operation_payload.to_vec()).map_err(map_storage_status)?;
            tx.commit().map_err(map_storage_status)?;
            Ok(Vec::new())
        }
        _ => Err(ComponentStatusV1::Unsupported),
    }
}

fn validate_key(key: &[u8]) -> Result<(), ComponentStatusV1> {
    if key.is_empty() || key.len() > MAX_KEY_BYTES {
        Err(ComponentStatusV1::InvalidArgument)
    } else {
        Ok(())
    }
}

fn encode_optional_value(value: Option<Vec<u8>>) -> Result<Vec<u8>, ComponentStatusV1> {
    match value {
        None => Ok(vec![0]),
        Some(value) => {
            let total = 5usize.checked_add(value.len()).ok_or(ComponentStatusV1::ResourceExhausted)?;
            if total > MAX_RESPONSE_BYTES { return Err(ComponentStatusV1::ResourceExhausted); }
            let mut out = Vec::with_capacity(total);
            out.push(1);
            out.extend_from_slice(&(value.len() as u32).to_be_bytes());
            out.extend_from_slice(&value);
            Ok(out)
        }
    }
}

fn encode_rows(rows: Vec<(Vec<u8>, Vec<u8>)>) -> Result<Vec<u8>, ComponentStatusV1> {
    let mut out = Vec::new();
    out.extend_from_slice(&(rows.len() as u32).to_be_bytes());
    for (key, value) in rows {
        let row_size = 6usize.checked_add(key.len()).and_then(|n| n.checked_add(value.len()))
            .ok_or(ComponentStatusV1::ResourceExhausted)?;
        if key.len() > u16::MAX as usize || value.len() > u32::MAX as usize
            || out.len().checked_add(row_size).filter(|n| *n <= MAX_RESPONSE_BYTES).is_none()
        {
            return Err(ComponentStatusV1::ResourceExhausted);
        }
        out.extend_from_slice(&(key.len() as u16).to_be_bytes());
        out.extend_from_slice(&(value.len() as u32).to_be_bytes());
        out.extend_from_slice(&key);
        out.extend_from_slice(&value);
    }
    Ok(out)
}

fn map_storage_status(error: crate::StorageError) -> ComponentStatusV1 {
    match error {
        crate::StorageError::PermissionDenied => ComponentStatusV1::PermissionDenied,
        crate::StorageError::InvalidKey
        | crate::StorageError::InvalidNamespace
        | crate::StorageError::ValueTooLarge
        | crate::StorageError::TransactionTooLarge => ComponentStatusV1::InvalidArgument,
        crate::StorageError::BackendUnavailable => ComponentStatusV1::ResourceExhausted,
        _ => ComponentStatusV1::Failed,
    }
}


#[cfg(test)]
mod tests {
    use super::*;
    use crate::{CommitReceipt, Mutation, StorageError, StoredValue};
    use std::collections::BTreeMap;

    #[derive(Default)]
    struct MemoryBackend {
        generation: u64,
        rows: BTreeMap<(String, Vec<u8>), Vec<u8>>,
    }

    impl StorageBackend for MemoryBackend {
        fn current_generation(&self, _: &StorageNamespace) -> Result<u64, StorageError> {
            Ok(self.generation)
        }

        fn read_at(
            &self,
            namespace: &StorageNamespace,
            _: u64,
            key: &[u8],
        ) -> Result<Option<StoredValue>, StorageError> {
            Ok(self.rows.get(&(namespace.as_str().to_owned(), key.to_vec())).map(|bytes| {
                StoredValue { bytes: bytes.clone(), generation: self.generation }
            }))
        }

        fn scan_at(
            &self,
            namespace: &StorageNamespace,
            _: u64,
            prefix: &[u8],
            limit: usize,
        ) -> Result<Vec<(Vec<u8>, StoredValue)>, StorageError> {
            Ok(self.rows.iter().filter_map(|((name, key), value)| {
                (name == namespace.as_str() && key.starts_with(prefix)).then(|| (
                    key.clone(),
                    StoredValue { bytes: value.clone(), generation: self.generation },
                ))
            }).take(limit).collect())
        }

        fn commit(
            &mut self,
            namespace: &StorageNamespace,
            expected_generation: u64,
            mutations: &[Mutation],
        ) -> Result<CommitReceipt, StorageError> {
            if expected_generation != self.generation {
                return Err(StorageError::Conflict {
                    expected_generation,
                    actual_generation: self.generation,
                });
            }
            let next = self.generation.checked_add(1).ok_or(StorageError::GenerationExhausted)?;
            for mutation in mutations {
                match mutation {
                    Mutation::Put { key, value } => {
                        self.rows.insert((namespace.as_str().to_owned(), key.clone()), value.clone());
                    }
                    Mutation::Delete { key } => {
                        self.rows.remove(&(namespace.as_str().to_owned(), key.clone()));
                    }
                }
            }
            let previous = self.generation;
            self.generation = next;
            Ok(CommitReceipt {
                previous_generation: previous,
                committed_generation: next,
                mutation_count: mutations.len(),
            })
        }
    }

    fn context() -> StorageHostContext<MemoryBackend> {
        let mut grants = StorageGrantRegistry::new();
        grants.register(crate::StorageGrant::new(
            "org.jazbelx.notes",
            StorageNamespace::new("org.jazbelx.notes").unwrap(),
            true, true, true, true,
        ).unwrap()).unwrap();
        grants.register(crate::StorageGrant::new(
            "org.jazbelx.notes",
            StorageNamespace::new("org.jazbelx.notes.cache").unwrap(),
            true, true, true, false,
        ).unwrap()).unwrap();
        StorageHostContext {
            component_id: "org.jazbelx.notes".to_owned(),
            grants,
            backend: Mutex::new(MemoryBackend::default()),
            outstanding_buffers: Mutex::new(HostBufferRegistry::default()),
            lifecycle: HostCallGate::default(),
        }
    }

    fn request(namespace: &str, operation: &[u8]) -> Vec<u8> {
        let name = namespace.as_bytes();
        let mut payload = Vec::with_capacity(2 + name.len() + operation.len());
        payload.extend_from_slice(&(name.len() as u16).to_be_bytes());
        payload.extend_from_slice(name);
        payload.extend_from_slice(operation);
        payload
    }

    fn put_payload(key: &[u8], value: &[u8]) -> Vec<u8> {
        let mut payload = Vec::new();
        payload.extend_from_slice(&(key.len() as u16).to_be_bytes());
        payload.extend_from_slice(&(value.len() as u32).to_be_bytes());
        payload.extend_from_slice(key);
        payload.extend_from_slice(value);
        payload
    }

    #[test]
    fn lifecycle_gate_rejects_calls_after_close_and_drains_admitted_calls() {
        use std::sync::Arc;
        use std::thread;

        let gate = Arc::new(HostCallGate::default());
        let active = gate.enter().unwrap();
        let worker_gate = Arc::clone(&gate);
        let worker = thread::spawn(move || worker_gate.close_and_drain().unwrap());
        while !gate.is_closing().unwrap() { thread::yield_now(); }
        assert_eq!(gate.enter().err(), Some(HostLifecycleError::Closing));
        drop(active);
        worker.join().unwrap();
        assert!(gate.is_closing().unwrap());
    }

    #[test]
    fn lifecycle_gate_never_admits_a_call_after_shutdown() {
        let gate = HostCallGate::default();
        gate.close_and_drain().unwrap();
        assert_eq!(gate.enter().err(), Some(HostLifecycleError::Closing));
    }

    #[test]
    fn storage_host_shutdown_revokes_grants_and_closes_session() {
        let grants = StorageGrantRegistry::new();
        grants.register(crate::StorageGrant::new(
            "org.jazbelx.notes",
            StorageNamespace::new("org.jazbelx.notes").unwrap(),
            true, true, true, true,
        ).unwrap()).unwrap();
        let mut host = StorageHost::new(
            "org.jazbelx.notes",
            grants.clone(),
            MemoryBackend::default(),
        );

        host.shutdown().unwrap();
        assert!(host.is_closing().unwrap());
        assert_eq!(
            grants.authorize(
                "org.jazbelx.notes",
                &StorageNamespace::new("org.jazbelx.notes").unwrap(),
                &mut MemoryBackend::default(),
            ).err(),
            Some(crate::CapabilityError::PermissionDenied),
        );
        host.shutdown().unwrap();
    }

    #[test]
    fn host_dispatch_puts_and_reads_only_from_granted_namespace() {
        let context = context();
        let put = request("org.jazbelx.notes", &put_payload(b"title", b"ALPHA"));
        assert!(dispatch(&context, STORAGE_OPCODE_PUT, &put).unwrap().is_empty());

        let read = request("org.jazbelx.notes", b"title");
        assert_eq!(
            dispatch(&context, STORAGE_OPCODE_READ, &read).unwrap(),
            [vec![1], 5u32.to_be_bytes().to_vec(), b"ALPHA".to_vec()].concat()
        );
    }

    #[test]
    fn host_dispatch_allows_second_explicit_namespace_but_not_an_ungranted_one() {
        let context = context();
        let granted = request("org.jazbelx.notes.cache", &put_payload(b"cache-key", b"x"));
        assert!(dispatch(&context, STORAGE_OPCODE_PUT, &granted).is_ok());

        let denied = request("org.jazbelx.notes.private", b"secret");
        assert_eq!(
            dispatch(&context, STORAGE_OPCODE_READ, &denied),
            Err(ComponentStatusV1::PermissionDenied)
        );
    }

    #[test]
    fn host_dispatch_observes_shared_grant_revocation() {
        let context = context();
        let mut broker = context.grants.clone();
        broker.revoke("org.jazbelx.notes").unwrap();
        let read = request("org.jazbelx.notes", b"title");
        assert_eq!(
            dispatch(&context, STORAGE_OPCODE_READ, &read),
            Err(ComponentStatusV1::PermissionDenied)
        );
    }

    #[test]
    fn host_dispatch_rejects_invalid_namespace_and_malformed_put() {
        let context = context();
        assert_eq!(
            dispatch(&context, STORAGE_OPCODE_READ, &[0, 1, 0xff]),
            Err(ComponentStatusV1::InvalidArgument)
        );
        let malformed = request("org.jazbelx.notes", &[0, 4, 0, 0, 0, 8, b'k']);
        assert_eq!(
            dispatch(&context, STORAGE_OPCODE_PUT, &malformed),
            Err(ComponentStatusV1::InvalidArgument)
        );
    }

    #[test]
    fn host_dispatch_rejects_unknown_opcodes() {
        let context = context();
        let payload = request("org.jazbelx.notes", b"");
        assert_eq!(
            dispatch(&context, 0xffff, &payload),
            Err(ComponentStatusV1::Unsupported)
        );
    }
}
