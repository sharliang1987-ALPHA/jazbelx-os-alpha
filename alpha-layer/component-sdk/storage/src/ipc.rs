//! Transport-neutral framed IPC protocol and trusted storage broker.
//!
//! A transport adapter must authenticate the peer and bind that identity to
//! the session before calling StorageIpcBroker::handle_frame. Identity is
//! deliberately absent from request frames. This module does not open sockets,
//! create processes, or claim OS-level isolation.

use crate::host_api::dispatch_authenticated;
use crate::{StorageBackend, StorageGrantRegistry};
use alpha_component_abi::{ComponentStatusV1, MAX_MESSAGE_BYTES};
use std::sync::Mutex;

pub const IPC_MAGIC: [u8; 4] = *b"ALPH";
pub const IPC_PROTOCOL_VERSION: u16 = 1;
pub const IPC_REQUEST_KIND: u16 = 1;
pub const IPC_RESPONSE_KIND: u16 = 2;
pub const IPC_HEADER_BYTES: usize = 28;
pub const IPC_MAX_PAYLOAD_BYTES: usize = MAX_MESSAGE_BYTES;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum IpcProtocolError {
    TruncatedHeader,
    BadMagic,
    UnsupportedVersion,
    UnsupportedMessageKind,
    InvalidRequestStatus,
    PayloadTooLarge,
    LengthMismatch,
    BrokerUnavailable,
    SessionClosed,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct IpcFrame {
    pub kind: u16,
    pub opcode: u32,
    pub request_id: u64,
    pub status: i32,
    pub payload: Vec<u8>,
}

impl IpcFrame {
    pub fn decode(bytes: &[u8]) -> Result<Self, IpcProtocolError> {
        if bytes.len() < IPC_HEADER_BYTES {
            return Err(IpcProtocolError::TruncatedHeader);
        }
        if bytes[0..4] != IPC_MAGIC {
            return Err(IpcProtocolError::BadMagic);
        }
        let version = u16::from_be_bytes([bytes[4], bytes[5]]);
        if version != IPC_PROTOCOL_VERSION {
            return Err(IpcProtocolError::UnsupportedVersion);
        }
        let kind = u16::from_be_bytes([bytes[6], bytes[7]]);
        if kind != IPC_REQUEST_KIND && kind != IPC_RESPONSE_KIND {
            return Err(IpcProtocolError::UnsupportedMessageKind);
        }
        let opcode = u32::from_be_bytes(bytes[8..12].try_into().unwrap());
        let request_id = u64::from_be_bytes(bytes[12..20].try_into().unwrap());
        let status = i32::from_be_bytes(bytes[20..24].try_into().unwrap());
        let payload_len = u32::from_be_bytes(bytes[24..28].try_into().unwrap()) as usize;
        if payload_len > IPC_MAX_PAYLOAD_BYTES {
            return Err(IpcProtocolError::PayloadTooLarge);
        }
        if bytes.len() != IPC_HEADER_BYTES.saturating_add(payload_len) {
            return Err(IpcProtocolError::LengthMismatch);
        }
        let payload = bytes[IPC_HEADER_BYTES..].to_vec();
        Ok(Self { kind, opcode, request_id, status, payload })
    }

    pub fn encode(&self) -> Result<Vec<u8>, IpcProtocolError> {
        if self.payload.len() > IPC_MAX_PAYLOAD_BYTES || self.payload.len() > u32::MAX as usize {
            return Err(IpcProtocolError::PayloadTooLarge);
        }
        let mut out = Vec::with_capacity(IPC_HEADER_BYTES + self.payload.len());
        out.extend_from_slice(&IPC_MAGIC);
        out.extend_from_slice(&IPC_PROTOCOL_VERSION.to_be_bytes());
        out.extend_from_slice(&self.kind.to_be_bytes());
        out.extend_from_slice(&self.opcode.to_be_bytes());
        out.extend_from_slice(&self.request_id.to_be_bytes());
        out.extend_from_slice(&self.status.to_be_bytes());
        out.extend_from_slice(&(self.payload.len() as u32).to_be_bytes());
        out.extend_from_slice(&self.payload);
        Ok(out)
    }
}

/// Single-process broker. The authenticated identity is supplied by the
/// transport/session layer, never by untrusted frame contents.
pub struct StorageIpcBroker<B: StorageBackend + Send> {
    grants: StorageGrantRegistry,
    backend: Mutex<B>,
}

impl<B: StorageBackend + Send> StorageIpcBroker<B> {
    pub fn new(grants: StorageGrantRegistry, backend: B) -> Self {
        Self { grants, backend: Mutex::new(backend) }
    }

    /// Bind a connection to the identity authenticated by the trusted
    /// transport adapter. Never pass a component-controlled identity here.
    pub fn open_authenticated_session(
        &self,
        authenticated_component_id: impl Into<String>,
    ) -> StorageIpcSession<'_, B> {
        StorageIpcSession {
            broker: self,
            component_id: authenticated_component_id.into(),
            closed: false,
        }
    }

    /// Decode one complete request frame and return one complete response.
    /// Protocol errors are returned to the trusted transport adapter; storage
    /// and permission errors are encoded as ABI status values in the response.
    pub fn handle_frame(
        &self,
        authenticated_component_id: &str,
        request_bytes: &[u8],
    ) -> Result<Vec<u8>, IpcProtocolError> {
        let request = IpcFrame::decode(request_bytes)?;
        if request.kind != IPC_REQUEST_KIND {
            return Err(IpcProtocolError::UnsupportedMessageKind);
        }
        if request.status != 0 {
            return Err(IpcProtocolError::InvalidRequestStatus);
        }
        let mut backend = self.backend.lock().map_err(|_| IpcProtocolError::BrokerUnavailable)?;
        let (status, payload) = match dispatch_authenticated(
            authenticated_component_id,
            &self.grants,
            &mut *backend,
            request.opcode,
            &request.payload,
        ) {
            Ok(payload) => (ComponentStatusV1::Ok as i32, payload),
            Err(status) => (status as i32, Vec::new()),
        };
        IpcFrame {
            kind: IPC_RESPONSE_KIND,
            opcode: request.opcode,
            request_id: request.request_id,
            status,
            payload,
        }.encode()
    }
}

/// A connection-scoped session with identity pinned at authentication time.
/// It cannot switch component identity between requests.
pub struct StorageIpcSession<'a, B: StorageBackend + Send> {
    broker: &'a StorageIpcBroker<B>,
    component_id: String,
    closed: bool,
}

impl<B: StorageBackend + Send> StorageIpcSession<'_, B> {
    pub fn handle_frame(&mut self, request_bytes: &[u8]) -> Result<Vec<u8>, IpcProtocolError> {
        if self.closed {
            return Err(IpcProtocolError::SessionClosed);
        }
        self.broker.handle_frame(&self.component_id, request_bytes)
    }

    /// Close this logical session. The transport must also close its socket
    /// and stop dispatching bytes for this session.
    pub fn close(&mut self) {
        self.closed = true;
    }

    pub fn is_closed(&self) -> bool {
        self.closed
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample(kind: u16) -> IpcFrame {
        IpcFrame {
            kind,
            opcode: 0x1001,
            request_id: 0x0102_0304_0506_0708,
            status: 0,
            payload: b"namespace/key".to_vec(),
        }
    }

    #[derive(Default)]
    struct MemoryBackend {
        generation: u64,
        rows: std::collections::BTreeMap<(String, Vec<u8>), Vec<u8>>,
    }

    impl StorageBackend for MemoryBackend {
        fn current_generation(&self, _: &crate::StorageNamespace) -> Result<u64, crate::StorageError> {
            Ok(self.generation)
        }
        fn read_at(&self, ns: &crate::StorageNamespace, _: u64, key: &[u8]) -> Result<Option<crate::StoredValue>, crate::StorageError> {
            Ok(self.rows.get(&(ns.as_str().to_owned(), key.to_vec())).map(|bytes| crate::StoredValue {
                bytes: bytes.clone(), generation: self.generation,
            }))
        }
        fn scan_at(&self, ns: &crate::StorageNamespace, _: u64, prefix: &[u8], limit: usize) -> Result<Vec<(Vec<u8>, crate::StoredValue)>, crate::StorageError> {
            Ok(self.rows.iter().filter_map(|((name, key), value)| {
                (name == ns.as_str() && key.starts_with(prefix)).then(|| (
                    key.clone(), crate::StoredValue { bytes: value.clone(), generation: self.generation }
                ))
            }).take(limit).collect())
        }
        fn commit(&mut self, ns: &crate::StorageNamespace, expected: u64, mutations: &[crate::Mutation]) -> Result<crate::CommitReceipt, crate::StorageError> {
            if expected != self.generation {
                return Err(crate::StorageError::Conflict { expected_generation: expected, actual_generation: self.generation });
            }
            let next = self.generation.checked_add(1).ok_or(crate::StorageError::GenerationExhausted)?;
            for mutation in mutations {
                match mutation {
                    crate::Mutation::Put { key, value } => { self.rows.insert((ns.as_str().to_owned(), key.clone()), value.clone()); }
                    crate::Mutation::Delete { key } => { self.rows.remove(&(ns.as_str().to_owned(), key.clone())); }
                }
            }
            let previous = self.generation;
            self.generation = next;
            Ok(crate::CommitReceipt { previous_generation: previous, committed_generation: next, mutation_count: mutations.len() })
        }
    }

    fn namespace_payload(namespace: &str, operation: &[u8]) -> Vec<u8> {
        let mut payload = Vec::new();
        payload.extend_from_slice(&(namespace.len() as u16).to_be_bytes());
        payload.extend_from_slice(namespace.as_bytes());
        payload.extend_from_slice(operation);
        payload
    }

    fn broker_with_full_grant() -> StorageIpcBroker<MemoryBackend> {
        let mut grants = StorageGrantRegistry::new();
        grants.register(crate::StorageGrant::new(
            "org.alpha.notes",
            crate::StorageNamespace::new("org.alpha.notes").unwrap(),
            true, true, true, true,
        ).unwrap()).unwrap();
        StorageIpcBroker::new(grants, MemoryBackend::default())
    }

    #[test]
    fn frame_round_trip_preserves_header_and_payload() {
        let frame = sample(IPC_REQUEST_KIND);
        assert_eq!(IpcFrame::decode(&frame.encode().unwrap()).unwrap(), frame);
    }

    #[test]
    fn rejects_truncated_header() {
        assert_eq!(IpcFrame::decode(b"ALPH"), Err(IpcProtocolError::TruncatedHeader));
    }

    #[test]
    fn rejects_bad_magic() {
        let mut bytes = sample(IPC_REQUEST_KIND).encode().unwrap();
        bytes[0] = b'X';
        assert_eq!(IpcFrame::decode(&bytes), Err(IpcProtocolError::BadMagic));
    }

    #[test]
    fn rejects_unsupported_version() {
        let mut bytes = sample(IPC_REQUEST_KIND).encode().unwrap();
        bytes[5] = 2;
        assert_eq!(IpcFrame::decode(&bytes), Err(IpcProtocolError::UnsupportedVersion));
    }

    #[test]
    fn rejects_length_mismatch_and_trailing_bytes() {
        let mut bytes = sample(IPC_REQUEST_KIND).encode().unwrap();
        bytes.push(0);
        assert_eq!(IpcFrame::decode(&bytes), Err(IpcProtocolError::LengthMismatch));
    }

    #[test]
    fn authenticated_session_pins_identity_and_rejects_after_close() {
        let broker = broker_with_full_grant();
        let request = IpcFrame {
            kind: IPC_REQUEST_KIND,
            opcode: crate::STORAGE_OPCODE_READ,
            request_id: 90,
            status: 0,
            payload: namespace_payload("org.alpha.notes", b"key"),
        }.encode().unwrap();
        let mut session = broker.open_authenticated_session("org.alpha.other");
        let response = IpcFrame::decode(&session.handle_frame(&request).unwrap()).unwrap();
        assert_eq!(response.status, ComponentStatusV1::PermissionDenied as i32);
        session.close();
        assert!(session.is_closed());
        assert_eq!(session.handle_frame(&request), Err(IpcProtocolError::SessionClosed));
    }

    #[test]
    fn broker_returns_permission_denied_for_ungranted_authenticated_component() {
        let broker = broker_with_full_grant();
        let request = IpcFrame {
            kind: IPC_REQUEST_KIND,
            opcode: crate::STORAGE_OPCODE_READ,
            request_id: 42,
            status: 0,
            payload: namespace_payload("org.alpha.notes", b"missing"),
        }.encode().unwrap();
        let response = IpcFrame::decode(&broker.handle_frame("org.alpha.other", &request).unwrap()).unwrap();
        assert_eq!(response.kind, IPC_RESPONSE_KIND);
        assert_eq!(response.request_id, 42);
        assert_eq!(response.status, ComponentStatusV1::PermissionDenied as i32);
    }

    #[test]
    fn broker_executes_put_and_read_using_session_identity() {
        let broker = broker_with_full_grant();
        let key = b"memo/1";
        let value = b"persisted";
        let mut put = Vec::new();
        put.extend_from_slice(&(key.len() as u16).to_be_bytes());
        put.extend_from_slice(&(value.len() as u32).to_be_bytes());
        put.extend_from_slice(key);
        put.extend_from_slice(value);
        let put_request = IpcFrame {
            kind: IPC_REQUEST_KIND,
            opcode: crate::STORAGE_OPCODE_PUT,
            request_id: 7,
            status: 0,
            payload: namespace_payload("org.alpha.notes", &put),
        }.encode().unwrap();
        let put_response = IpcFrame::decode(&broker.handle_frame("org.alpha.notes", &put_request).unwrap()).unwrap();
        assert_eq!(put_response.status, ComponentStatusV1::Ok as i32);

        let read_request = IpcFrame {
            kind: IPC_REQUEST_KIND,
            opcode: crate::STORAGE_OPCODE_READ,
            request_id: 8,
            status: 0,
            payload: namespace_payload("org.alpha.notes", key),
        }.encode().unwrap();
        let read_response = IpcFrame::decode(&broker.handle_frame("org.alpha.notes", &read_request).unwrap()).unwrap();
        assert_eq!(read_response.status, ComponentStatusV1::Ok as i32);
        assert_eq!(&read_response.payload[0..1], &[1]);
        let len = u32::from_be_bytes(read_response.payload[1..5].try_into().unwrap()) as usize;
        assert_eq!(&read_response.payload[5..5 + len], value);
    }

    #[test]
    fn decoder_preserves_response_kind_for_transport_layer() {
        let frame = sample(IPC_RESPONSE_KIND).encode().unwrap();
        let decoded = IpcFrame::decode(&frame).unwrap();
        assert_eq!(decoded.kind, IPC_RESPONSE_KIND);
    }
}
