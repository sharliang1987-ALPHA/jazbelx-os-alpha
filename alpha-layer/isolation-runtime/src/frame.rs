//! Bounded length-prefixed framing for the shared ALPHA runtime protocol.
//! Payload bytes are opaque here: no request parsing, authorization, sockets,
//! or process execution is implemented by this module.

use std::io::{self, Read, Write};

pub const HEADER_BYTES: usize = 4;
pub const MAX_FRAME_BYTES: usize = 64 * 1024;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum FrameError { Empty, TooLarge, Truncated, TrailingData }

pub fn encode_frame(payload: &[u8]) -> Result<Vec<u8>, FrameError> {
    if payload.is_empty() { return Err(FrameError::Empty); }
    if payload.len() > MAX_FRAME_BYTES { return Err(FrameError::TooLarge); }
    let length = u32::try_from(payload.len()).map_err(|_| FrameError::TooLarge)?;
    let mut frame = Vec::with_capacity(HEADER_BYTES + payload.len());
    frame.extend_from_slice(&length.to_be_bytes());
    frame.extend_from_slice(payload);
    Ok(frame)
}

/// Decode exactly one complete frame, rejecting truncation and trailing bytes.
pub fn decode_frame(frame: &[u8]) -> Result<&[u8], FrameError> {
    if frame.len() < HEADER_BYTES { return Err(FrameError::Truncated); }
    let length = u32::from_be_bytes(frame[..HEADER_BYTES].try_into().expect("fixed header"));
    if length == 0 { return Err(FrameError::Empty); }
    let length = usize::try_from(length).map_err(|_| FrameError::TooLarge)?;
    if length > MAX_FRAME_BYTES { return Err(FrameError::TooLarge); }
    let expected = HEADER_BYTES.checked_add(length).ok_or(FrameError::TooLarge)?;
    if frame.len() < expected { return Err(FrameError::Truncated); }
    if frame.len() > expected { return Err(FrameError::TrailingData); }
    Ok(&frame[HEADER_BYTES..expected])
}

/// Caller must enforce an overall monotonic deadline around stream I/O.
pub fn read_frame<R: Read>(reader: &mut R) -> io::Result<Vec<u8>> {
    let mut header = [0u8; HEADER_BYTES];
    reader.read_exact(&mut header)?;
    let length = u32::from_be_bytes(header) as usize;
    if length == 0 || length > MAX_FRAME_BYTES {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "invalid ALPHA frame length"));
    }
    let mut payload = vec![0u8; length];
    reader.read_exact(&mut payload)?;
    Ok(payload)
}

pub fn write_frame<W: Write>(writer: &mut W, payload: &[u8]) -> io::Result<()> {
    let frame = encode_frame(payload)
        .map_err(|_| io::Error::new(io::ErrorKind::InvalidInput, "invalid ALPHA frame payload"))?;
    writer.write_all(&frame)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    #[test]
    fn encodes_and_decodes_exact_frame() {
        let encoded = encode_frame(b"{\"v\":1}").unwrap();
        assert_eq!(&encoded[..4], &[0, 0, 0, 7]);
        assert_eq!(decode_frame(&encoded), Ok(&b"{\"v\":1}"[..]));
    }

    #[test]
    fn rejects_empty_and_oversized_payloads() {
        assert_eq!(encode_frame(b""), Err(FrameError::Empty));
        assert_eq!(encode_frame(&vec![b'x'; MAX_FRAME_BYTES + 1]), Err(FrameError::TooLarge));
    }

    #[test]
    fn rejects_short_header_and_short_payload() {
        assert_eq!(decode_frame(&[0, 0, 0]), Err(FrameError::Truncated));
        assert_eq!(decode_frame(&[0, 0, 0, 3, b'a']), Err(FrameError::Truncated));
    }

    #[test]
    fn rejects_zero_oversized_and_trailing_frames() {
        assert_eq!(decode_frame(&[0, 0, 0, 0]), Err(FrameError::Empty));
        assert_eq!(decode_frame(&[0, 1, 0, 1]), Err(FrameError::TooLarge));
        assert_eq!(decode_frame(&[0, 0, 0, 1, b'a', b'b']), Err(FrameError::TrailingData));
    }

    #[test]
    fn stream_reader_and_writer_round_trip() {
        let mut encoded = Vec::new();
        write_frame(&mut encoded, b"payload").unwrap();
        assert_eq!(read_frame(&mut Cursor::new(encoded)).unwrap(), b"payload");
    }

    #[test]
    fn stream_reader_rejects_truncated_payload() {
        let mut cursor = Cursor::new([0, 0, 0, 4, b'a']);
        assert_eq!(read_frame(&mut cursor).unwrap_err().kind(), io::ErrorKind::UnexpectedEof);
    }

    #[test]
    fn stream_reader_rejects_invalid_lengths_before_allocating() {
        let mut zero = Cursor::new([0, 0, 0, 0]);
        assert_eq!(read_frame(&mut zero).unwrap_err().kind(), io::ErrorKind::InvalidData);
        let mut huge = Cursor::new([0, 1, 0, 1]);
        assert_eq!(read_frame(&mut huge).unwrap_err().kind(), io::ErrorKind::InvalidData);
    }
}
