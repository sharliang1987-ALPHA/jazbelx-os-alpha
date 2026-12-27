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
use std::sync::Mutex;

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
        let context = unsafe { &*(host_context as *const StorageHostContext<B>) };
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
