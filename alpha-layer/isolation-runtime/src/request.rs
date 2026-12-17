//! Strict JSON request/response envelopes for the shared runtime.
//!
//! Parsing is deliberately separate from framing and authorization. The only
//! accepted operation in protocol v1 is read-only "preflight"; no execution,
//! paths, argv, environment, or caller-selected profiles are representable.

use serde::{Deserialize, Serialize};

pub const PROTOCOL_VERSION: u8 = 1;
pub const MAX_REQUEST_ID_BYTES: usize = 64;

#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Operation {
    Preflight,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Request {
    pub protocol_version: u8,
    pub request_id: String,
    pub operation: Operation,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum RequestError {
    Empty,
    TooLarge,
    InvalidJson,
    UnsupportedVersion,
    InvalidRequestId,
}

impl Request {
    pub fn parse(payload: &[u8]) -> Result<Self, RequestError> {
        if payload.is_empty() {
            return Err(RequestError::Empty);
        }
        if payload.len() > crate::frame::MAX_FRAME_BYTES {
            return Err(RequestError::TooLarge);
        }
        // Deserializing directly into a deny_unknown_fields struct makes
        // duplicate known fields and unknown fields hard errors in serde.
        let request: Self =
            serde_json::from_slice(payload).map_err(|_| RequestError::InvalidJson)?;
        if request.protocol_version != PROTOCOL_VERSION {
            return Err(RequestError::UnsupportedVersion);
        }
        if !valid_request_id(&request.request_id) {
            return Err(RequestError::InvalidRequestId);
        }
        Ok(request)
    }
}

pub fn valid_request_id(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= MAX_REQUEST_ID_BYTES
        && value.is_ascii()
        && value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.'))
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct ResponseCheck {
    pub name: String,
    pub state: crate::State,
    pub evidence: String,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Response {
    pub protocol_version: u8,
    pub request_id: String,
    pub operation: Operation,
    pub status: crate::State,
    pub execution_permitted: bool,
    pub checks: Vec<ResponseCheck>,
}

impl Response {
    pub fn from_report(request: &Request, report: &crate::Report) -> Self {
        let status = if report.checks.is_empty() {
            crate::State::Unknown
        } else if report.checks.iter().any(|c| c.state == crate::State::Error) {
            crate::State::Error
        } else if report.checks.iter().any(|c| c.state == crate::State::Unavailable) {
            crate::State::Unavailable
        } else if report.checks.iter().any(|c| c.state == crate::State::Unknown) {
            crate::State::Unknown
        } else {
            crate::State::Available
        };
        Self {
            protocol_version: PROTOCOL_VERSION,
            request_id: request.request_id.clone(),
            operation: request.operation,
            status,
            execution_permitted: report.can_run(),
            checks: report
                .checks
                .iter()
                .map(|c| ResponseCheck {
                    name: c.name.to_owned(),
                    state: c.state,
                    evidence: c.evidence.clone(),
                })
                .collect(),
        }
    }

    pub fn to_json(&self) -> Result<Vec<u8>, serde_json::Error> {
        serde_json::to_vec(self)
    }

    pub fn parse(payload: &[u8]) -> Result<Self, RequestError> {
        if payload.is_empty() {
            return Err(RequestError::Empty);
        }
        if payload.len() > crate::frame::MAX_FRAME_BYTES {
            return Err(RequestError::TooLarge);
        }
        let response: Self =
            serde_json::from_slice(payload).map_err(|_| RequestError::InvalidJson)?;
        if response.protocol_version != PROTOCOL_VERSION {
            return Err(RequestError::UnsupportedVersion);
        }
        if !valid_request_id(&response.request_id) {
            return Err(RequestError::InvalidRequestId);
        }
        Ok(response)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const VALID: &[u8] =
        br#"{"protocol_version":1,"request_id":"alpha-01","operation":"preflight"}"#;

    #[test]
    fn accepts_the_only_v1_read_only_request() {
        let request = Request::parse(VALID).unwrap();
        assert_eq!(request.protocol_version, 1);
        assert_eq!(request.request_id, "alpha-01");
        assert_eq!(request.operation, Operation::Preflight);
    }

    #[test]
    fn rejects_empty_oversized_and_invalid_utf8_payloads() {
        assert_eq!(Request::parse(b""), Err(RequestError::Empty));
        assert_eq!(
            Request::parse(&vec![b'x'; crate::frame::MAX_FRAME_BYTES + 1]),
            Err(RequestError::TooLarge)
        );
        assert_eq!(Request::parse(&[0xff, 0xfe]), Err(RequestError::InvalidJson));
    }

    #[test]
    fn rejects_unknown_duplicate_and_mistyped_fields() {
        assert_eq!(
            Request::parse(br#"{"protocol_version":1,"request_id":"a","operation":"preflight","extra":true}"#),
            Err(RequestError::InvalidJson)
        );
        assert_eq!(
            Request::parse(br#"{"protocol_version":1,"protocol_version":1,"request_id":"a","operation":"preflight"}"#),
            Err(RequestError::InvalidJson)
        );
        assert_eq!(
            Request::parse(br#"{"protocol_version":"1","request_id":"a","operation":"preflight"}"#),
            Err(RequestError::InvalidJson)
        );
        assert_eq!(
            Request::parse(br#"{"protocol_version":1,"request_id":"a","operation":"run"}"#),
            Err(RequestError::InvalidJson)
        );
    }

    #[test]
    fn rejects_unsupported_versions_and_invalid_request_ids() {
        assert_eq!(
            Request::parse(br#"{"protocol_version":2,"request_id":"a","operation":"preflight"}"#),
            Err(RequestError::UnsupportedVersion)
        );
        for id in ["", "../etc/passwd", "has space", "é", "a\nb"] {
            let payload = format!(
                r#"{{"protocol_version":1,"request_id":{},"operation":"preflight"}}"#,
                serde_json::to_string(id).unwrap()
            );
            assert_eq!(
                Request::parse(payload.as_bytes()),
                Err(RequestError::InvalidRequestId)
            );
        }
        assert!(!valid_request_id(&"a".repeat(MAX_REQUEST_ID_BYTES + 1)));
    }

    #[test]
    fn rejects_non_object_and_trailing_json_values() {
        assert_eq!(Request::parse(br#"[]"#), Err(RequestError::InvalidJson));
        assert_eq!(
            Request::parse(br#"{"protocol_version":1,"request_id":"a","operation":"preflight"} {}"#),
            Err(RequestError::InvalidJson)
        );
    }

    #[test]
    fn response_round_trip_preserves_correlation_and_schema() {
        let request = Request::parse(VALID).unwrap();
        let report = crate::Report { checks: vec![crate::Check { name: "test", state: crate::State::Available, evidence: "verified".to_owned() }] };
        let response = Response::from_report(&request, &report);
        let encoded = response.to_json().unwrap();
        let decoded = Response::parse(&encoded).unwrap();
        assert_eq!(decoded, response);
        assert_eq!(decoded.request_id, "alpha-01");
        assert!(decoded.execution_permitted);
    }

    #[test]
    fn empty_report_response_is_unknown_and_never_permits_execution() {
        let request = Request::parse(VALID).unwrap();
        let report = crate::Report { checks: vec![] };
        let response = Response::from_report(&request, &report);
        assert_eq!(response.status, crate::State::Unknown);
        assert!(!response.execution_permitted);
    }

    #[test]
    fn response_parser_rejects_unknown_and_duplicate_fields() {
        assert_eq!(
            Response::parse(br#"{"protocol_version":1,"request_id":"a","operation":"preflight","status":"unknown","execution_permitted":false,"checks":[],"extra":1}"#),
            Err(RequestError::InvalidJson)
        );
        assert_eq!(
            Response::parse(br#"{"protocol_version":1,"request_id":"a","request_id":"b","operation":"preflight","status":"unknown","execution_permitted":false,"checks":[]}"#),
            Err(RequestError::InvalidJson)
        );
    }
}
