//! One-request framed transport adapter for the shared runtime.
//!
//! This adapter accepts caller-provided byte streams. It does not open sockets,
//! spawn processes, authenticate peers, or execute workloads. The caller must
//! impose an overall monotonic I/O deadline and cancellation policy.

use std::io::{self, Read, Write};

use crate::frame;
use crate::request::{Request, RequestError, Response};

#[derive(Debug)]
pub enum TransportError {
    FrameRead(io::Error),
    InvalidRequest(RequestError),
    ResponseEncoding(serde_json::Error),
    FrameWrite(io::Error),
}

/// Read one framed request, process the read-only allowlisted operation, and
/// write one framed response. Invalid requests fail closed without a response.
pub fn serve_one<R: Read, W: Write>(
    reader: &mut R,
    writer: &mut W,
) -> Result<(), TransportError> {
    let payload = frame::read_frame(reader).map_err(TransportError::FrameRead)?;
    let request = Request::parse(&payload).map_err(TransportError::InvalidRequest)?;
    // Operation is an enum whose only v1 variant is Preflight. No execution
    // operation, command arguments, paths, environment, or profile is exposed.
    let report = crate::collect_preflight();
    let response = Response::from_report(&request, &report)
        .to_json()
        .map_err(TransportError::ResponseEncoding)?;
    frame::write_frame(writer, &response).map_err(TransportError::FrameWrite)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    #[test]
    fn serves_one_preflight_request_and_correlates_response() {
        let request = br#"{"protocol_version":1,"request_id":"transport-01","operation":"preflight"}"#;
        let encoded = frame::encode_frame(request).unwrap();
        let mut reader = Cursor::new(encoded);
        let mut writer = Vec::new();

        serve_one(&mut reader, &mut writer).unwrap();

        let response_payload = frame::decode_frame(&writer).unwrap();
        let response = Response::parse(response_payload).unwrap();
        assert_eq!(response.request_id, "transport-01");
        assert_eq!(response.protocol_version, 1);
        assert_eq!(response.operation, crate::request::Operation::Preflight);
        // Preflight is diagnostic only; it cannot authorize a workload here.
        assert!(!response.checks.is_empty());
    }

    #[test]
    fn invalid_json_fails_closed_without_writing_a_response() {
        let encoded = frame::encode_frame(br#"{"protocol_version":1,"operation":"run"}"#).unwrap();
        let mut reader = Cursor::new(encoded);
        let mut writer = Vec::new();

        let result = serve_one(&mut reader, &mut writer);
        assert!(matches!(
            result,
            Err(TransportError::InvalidRequest(RequestError::InvalidJson))
        ));
        assert!(writer.is_empty());
    }

    #[test]
    fn truncated_frame_fails_before_request_dispatch() {
        let mut reader = Cursor::new([0, 0, 0, 5, b'{']);
        let mut writer = Vec::new();

        let result = serve_one(&mut reader, &mut writer);
        assert!(matches!(result, Err(TransportError::FrameRead(_))));
        assert!(writer.is_empty());
    }

    #[test]
    fn does_not_consume_a_second_request() {
        let first = frame::encode_frame(
            br#"{"protocol_version":1,"request_id":"first","operation":"preflight"}"#,
        )
        .unwrap();
        let second = frame::encode_frame(
            br#"{"protocol_version":1,"request_id":"second","operation":"preflight"}"#,
        )
        .unwrap();
        let mut input = first;
        input.extend_from_slice(&second);
        let mut reader = Cursor::new(input);
        let mut writer = Vec::new();

        serve_one(&mut reader, &mut writer).unwrap();

        let response = Response::parse(frame::decode_frame(&writer).unwrap()).unwrap();
        assert_eq!(response.request_id, "first");
        assert!(reader.position() < reader.get_ref().len() as u64);
    }
}
