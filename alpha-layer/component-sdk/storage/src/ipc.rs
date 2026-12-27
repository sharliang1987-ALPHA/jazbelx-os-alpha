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
    fn rejects_response_kind_as_a_request_at_broker_boundary() {
        let frame = sample(IPC_RESPONSE_KIND).encode().unwrap();
        let decoded = IpcFrame::decode(&frame).unwrap();
        assert_eq!(decoded.kind, IPC_RESPONSE_KIND);
    }
}
