//! Strict parsers for the private user-namespace probe protocol.
//! This module performs no syscalls and cannot authorize workload execution.

pub const PROTOCOL_VERSION: u8 = 1;
pub const MAX_FRAME_BYTES: usize = 32;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ProbeFrame {
    Ready,
    MappingComplete,
}

impl ProbeFrame {
    pub fn as_bytes(self) -> &'static [u8] {
        match self {
            ProbeFrame::Ready => b"ALPHA-USERNS/1 READY\n",
            ProbeFrame::MappingComplete => b"ALPHA-USERNS/1 MAPPED\n",
        }
    }

    pub fn parse(input: &[u8]) -> Result<Self, FrameError> {
        if input.len() > MAX_FRAME_BYTES {
            return Err(FrameError::TooLong);
        }
        if input == b"ALPHA-USERNS/1 READY\\n" {
            Ok(ProbeFrame::Ready)
        } else if input == b"ALPHA-USERNS/1 MAPPED\\n" {
            Ok(ProbeFrame::MappingComplete)
        } else {
            Err(FrameError::Invalid)
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum FrameError {
    TooLong,
    Invalid,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct IdMap {
    pub inside_id: u32,
    pub outside_id: u32,
    pub length: u32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum MapError {
    Empty,
    MultipleRanges,
    InvalidNumber,
    InvalidRange,
    UnexpectedMapping,
}

/// Accept exactly one range mapping namespace ID 0 to the caller's host ID.
pub fn parse_single_id_map(input: &str, expected_outside_id: u32) -> Result<IdMap, MapError> {
    let mut lines = input.lines().filter(|line| !line.trim().is_empty());
    let line = lines.next().ok_or(MapError::Empty)?;
    if lines.next().is_some() {
        return Err(MapError::MultipleRanges);
    }

    let fields: Vec<&str> = line.split_whitespace().collect();
    if fields.len() != 3 {
        return Err(MapError::InvalidRange);
    }

    let inside_id = fields[0].parse::<u32>().map_err(|_| MapError::InvalidNumber)?;
    let outside_id = fields[1].parse::<u32>().map_err(|_| MapError::InvalidNumber)?;
    let length = fields[2].parse::<u32>().map_err(|_| MapError::InvalidNumber)?;

    if length == 0 {
        return Err(MapError::InvalidRange);
    }
    if inside_id != 0 || outside_id != expected_outside_id || length != 1 {
        return Err(MapError::UnexpectedMapping);
    }

    Ok(IdMap { inside_id, outside_id, length })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn accepts_only_exact_ready_and_mapping_frames() {
        assert_eq!(ProbeFrame::parse(b"ALPHA-USERNS/1 READY\n"), Ok(ProbeFrame::Ready));
        assert_eq!(ProbeFrame::parse(b"ALPHA-USERNS/1 MAPPED\n"), Ok(ProbeFrame::MappingComplete));
        assert_eq!(ProbeFrame::parse(b"ALPHA-USERNS/1 READY\nextra"), Err(FrameError::Invalid));
        assert_eq!(ProbeFrame::parse(b"ALPHA-USERNS/2 READY\n"), Err(FrameError::Invalid));
    }

    #[test]
    fn rejects_oversized_frame() {
        assert_eq!(ProbeFrame::parse(&[b'X'; MAX_FRAME_BYTES + 1]), Err(FrameError::TooLong));
    }

    #[test]
    fn accepts_exact_single_uid_or_gid_range() {
        let expected = IdMap { inside_id: 0, outside_id: 1000, length: 1 };
        assert_eq!(parse_single_id_map("0 1000 1\n", 1000), Ok(expected));
        assert_eq!(parse_single_id_map("  0\t1000\t1  \n", 1000), Ok(expected));
    }

    #[test]
    fn rejects_multiple_or_empty_ranges() {
        assert_eq!(parse_single_id_map("", 1000), Err(MapError::Empty));
        assert_eq!(parse_single_id_map("0 1000 1\n1 1001 1\n", 1000), Err(MapError::MultipleRanges));
    }

    #[test]
    fn rejects_mapping_to_wrong_host_id_or_namespace_range() {
        assert_eq!(parse_single_id_map("0 1001 1\n", 1000), Err(MapError::UnexpectedMapping));
        assert_eq!(parse_single_id_map("1 1000 1\n", 1000), Err(MapError::UnexpectedMapping));
        assert_eq!(parse_single_id_map("0 1000 2\n", 1000), Err(MapError::UnexpectedMapping));
    }

    #[test]
    fn rejects_malformed_and_zero_length_ranges() {
        assert_eq!(parse_single_id_map("0 x 1\n", 1000), Err(MapError::InvalidNumber));
        assert_eq!(parse_single_id_map("0 1000 0\n", 1000), Err(MapError::InvalidRange));
        assert_eq!(parse_single_id_map("0 1000\n", 1000), Err(MapError::InvalidRange));
    }
}
