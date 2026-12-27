//! Bounded, read-only GGUF v3 structural inspection.
//!
//! This crate does not load tensor payloads, decode tokenizers, or execute models.
//! The parser accepts little-endian GGUF v3 and only F32/F16 tensor payload types.

use std::collections::HashSet;
use std::io::{Read, Seek, SeekFrom};

const MAGIC: &[u8; 4] = b"GGUF";
const VERSION: u32 = 3;
const TYPE_UINT32: u32 = 4;
const TYPE_STRING: u32 = 8;
const TYPE_ARRAY: u32 = 9;
const DEFAULT_ALIGNMENT: u32 = 32;
const TENSOR_F32: u32 = 0;
const TENSOR_F16: u32 = 1;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ParseError {
    Io,
    BadMagic,
    UnsupportedVersion(u32),
    InvalidHeader,
    LimitExceeded(&'static str),
    InvalidValue(&'static str),
    DuplicateKey,
    DuplicateTensor,
    UnsupportedMetadataType(u32),
    UnsupportedTensorType(u32),
    ArithmeticOverflow,
    Truncated,
    Misaligned,
    TensorOutOfBounds,
    TensorOverlap,
}

#[derive(Debug, Clone)]
pub struct Limits {
    pub max_file_bytes: u64,
    pub max_metadata_entries: u64,
    pub max_tensor_entries: u64,
    pub max_string_bytes: u64,
    pub max_array_elements: u64,
    pub max_total_metadata_bytes: u64,
    pub max_tensor_rank: u32,
    pub max_tensor_name_bytes: u64,
    pub max_alignment: u32,
}
impl Default for Limits {
    fn default() -> Self {
        Self {
            max_file_bytes: 16 * 1024 * 1024 * 1024,
            max_metadata_entries: 65_536,
            max_tensor_entries: 65_536,
            max_string_bytes: 1024 * 1024,
            max_array_elements: 1_000_000,
            max_total_metadata_bytes: 64 * 1024 * 1024,
            max_tensor_rank: 4,
            max_tensor_name_bytes: 64,
            max_alignment: 4096,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TensorInfo {
    pub name: Vec<u8>,
    pub dimensions: Vec<u64>,
    pub ggml_type: u32,
    pub relative_offset: u64,
    pub absolute_offset: u64,
    pub byte_len: u64,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct GgufInventory {
    pub version: u32,
    pub metadata_entries: u64,
    pub tensor_count: u64,
    pub alignment: u32,
    pub tensor_data_start: u64,
    /// Raw GGUF bytes for general.architecture, if present.
    pub architecture: Option<Vec<u8>>,
    /// Raw GGUF bytes for general.name, if present.
    pub model_name: Option<Vec<u8>>,
    /// First architecture-specific *.context_length scalar, if present.
    pub context_length: Option<u64>,
    pub tensors: Vec<TensorInfo>,
}

struct Reader<'a, R> {
    inner: &'a mut R,
    pos: u64,
    end: u64,
    metadata_bytes: u64,
    limits: &'a Limits,
}
impl<'a, R: Read + Seek> Reader<'a, R> {
    fn new(inner: &'a mut R, file_len: u64, limits: &'a Limits) -> Self {
        Self {
            inner,
            pos: 0,
            end: file_len,
            metadata_bytes: 0,
            limits,
        }
    }
    fn read_exact(&mut self, out: &mut [u8]) -> Result<(), ParseError> {
        let n = u64::try_from(out.len()).map_err(|_| ParseError::ArithmeticOverflow)?;
        let next = self
            .pos
            .checked_add(n)
            .ok_or(ParseError::ArithmeticOverflow)?;
        if next > self.end {
            return Err(ParseError::Truncated);
        }
        self.inner.read_exact(out).map_err(|_| ParseError::Io)?;
        self.pos = next;
        Ok(())
    }
    fn u32(&mut self) -> Result<u32, ParseError> {
        let mut b = [0; 4];
        self.read_exact(&mut b)?;
        Ok(u32::from_le_bytes(b))
    }
    fn u64(&mut self) -> Result<u64, ParseError> {
        let mut b = [0; 8];
        self.read_exact(&mut b)?;
        Ok(u64::from_le_bytes(b))
    }
    fn i64(&mut self) -> Result<i64, ParseError> {
        let mut b = [0; 8];
        self.read_exact(&mut b)?;
        Ok(i64::from_le_bytes(b))
    }
    fn account_metadata(&mut self, amount: u64) -> Result<(), ParseError> {
        self.metadata_bytes = self
            .metadata_bytes
            .checked_add(amount)
            .ok_or(ParseError::ArithmeticOverflow)?;
        if self.metadata_bytes > self.limits.max_total_metadata_bytes {
            return Err(ParseError::LimitExceeded("total metadata bytes"));
        }
        Ok(())
    }
    fn bytes(&mut self, len: u64, limit: u64, what: &'static str) -> Result<Vec<u8>, ParseError> {
        if len > limit {
            return Err(ParseError::LimitExceeded(what));
        }
        let size = usize::try_from(len).map_err(|_| ParseError::ArithmeticOverflow)?;
        self.account_metadata(len)?;
        let mut out = vec![0; size];
        self.read_exact(&mut out)?;
        Ok(out)
    }
    fn string(&mut self, limit: u64, what: &'static str) -> Result<Vec<u8>, ParseError> {
        let len = self.u64()?;
        self.account_metadata(8)?;
        self.bytes(len, limit, what)
    }
    fn string_unaccounted(
        &mut self,
        limit: u64,
        what: &'static str,
    ) -> Result<Vec<u8>, ParseError> {
        let len = self.u64()?;
        if len > limit {
            return Err(ParseError::LimitExceeded(what));
        }
        let size = usize::try_from(len).map_err(|_| ParseError::ArithmeticOverflow)?;
        let mut out = vec![0; size];
        self.read_exact(&mut out)?;
        Ok(out)
    }
    fn skip(&mut self, len: u64) -> Result<(), ParseError> {
        let next = self
            .pos
            .checked_add(len)
            .ok_or(ParseError::ArithmeticOverflow)?;
        if next > self.end {
            return Err(ParseError::Truncated);
        }
        self.inner
            .seek(SeekFrom::Start(next))
            .map_err(|_| ParseError::Io)?;
        self.pos = next;
        Ok(())
    }
}

fn scalar_width(t: u32) -> Option<u64> {
    match t {
        0 | 1 | 7 => Some(1),
        2 | 3 => Some(2),
        4 | 5 | 6 => Some(4),
        10 | 11 | 12 => Some(8),
        _ => None,
    }
}
fn skip_scalar<R: Read + Seek>(r: &mut Reader<'_, R>, t: u32) -> Result<Option<u32>, ParseError> {
    match t {
        TYPE_STRING => {
            let _ = r.string(r.limits.max_string_bytes, "metadata string")?;
            Ok(None)
        }
        7 => {
            let mut byte = [0u8; 1];
            r.read_exact(&mut byte)?;
            r.account_metadata(1)?;
            if byte[0] > 1 {
                return Err(ParseError::InvalidValue("boolean"));
            }
            Ok(None)
        }
        _ => {
            let width = scalar_width(t).ok_or(ParseError::UnsupportedMetadataType(t))?;
            if t == TYPE_UINT32 {
                let value = r.u32()?;
                r.account_metadata(4)?;
                Ok(Some(value))
            } else {
                r.skip(width)?;
                r.account_metadata(width)?;
                Ok(None)
            }
        }
    }
}
fn skip_array<R: Read + Seek>(r: &mut Reader<'_, R>) -> Result<(), ParseError> {
    let element_type = r.u32()?;
    let count = r.u64()?;
    r.account_metadata(12)?;
    if count > r.limits.max_array_elements {
        return Err(ParseError::LimitExceeded("metadata array elements"));
    }
    if element_type == TYPE_ARRAY {
        return Err(ParseError::UnsupportedMetadataType(TYPE_ARRAY));
    }
    if element_type == TYPE_STRING {
        for _ in 0..count {
            let _ = r.string(r.limits.max_string_bytes, "array string")?;
        }
        return Ok(());
    }
    let width =
        scalar_width(element_type).ok_or(ParseError::UnsupportedMetadataType(element_type))?;
    let bytes = width
        .checked_mul(count)
        .ok_or(ParseError::ArithmeticOverflow)?;
    r.account_metadata(bytes)?;
    if element_type == 7 {
        let mut remaining = count;
        let mut chunk = [0u8; 4096];
        while remaining > 0 {
            let take = remaining.min(chunk.len() as u64) as usize;
            r.read_exact(&mut chunk[..take])?;
            if chunk[..take].iter().any(|value| *value > 1) {
                return Err(ParseError::InvalidValue("boolean array"));
            }
            remaining -= take as u64;
        }
        Ok(())
    } else {
        r.skip(bytes)
    }
}
fn align_up(value: u64, alignment: u32) -> Result<u64, ParseError> {
    let a = u64::from(alignment);
    let add = a
        .checked_sub(1)
        .ok_or(ParseError::InvalidValue("alignment"))?;
    value
        .checked_add(add)
        .map(|v| (v / a) * a)
        .ok_or(ParseError::ArithmeticOverflow)
}

/// Parse a GGUF file using its known length. Reads only headers and metadata;
/// tensor payload bytes are never read or allocated.
pub fn parse_gguf<R: Read + Seek>(
    input: &mut R,
    file_len: u64,
    limits: &Limits,
) -> Result<GgufInventory, ParseError> {
    if file_len > limits.max_file_bytes {
        return Err(ParseError::LimitExceeded("file bytes"));
    }
    if file_len < 24 {
        return Err(ParseError::Truncated);
    }
    let actual_len = input.seek(SeekFrom::End(0)).map_err(|_| ParseError::Io)?;
    if actual_len != file_len {
        return Err(ParseError::InvalidHeader);
    }
    input.seek(SeekFrom::Start(0)).map_err(|_| ParseError::Io)?;
    let mut r = Reader::new(input, file_len, limits);
    let mut magic = [0; 4];
    r.read_exact(&mut magic)?;
    if &magic != MAGIC {
        return Err(ParseError::BadMagic);
    }
    let version = r.u32()?;
    if version != VERSION {
        return Err(ParseError::UnsupportedVersion(version));
    }
    let tensor_count_i = r.i64()?;
    let metadata_count_i = r.i64()?;
    if tensor_count_i < 0 || metadata_count_i < 0 {
        return Err(ParseError::InvalidHeader);
    }
    let tensor_count = tensor_count_i as u64;
    let metadata_count = metadata_count_i as u64;
    if tensor_count > limits.max_tensor_entries {
        return Err(ParseError::LimitExceeded("tensor entries"));
    }
    if metadata_count > limits.max_metadata_entries {
        return Err(ParseError::LimitExceeded("metadata entries"));
    }

    // A metadata entry needs at least an 8-byte key length and a 4-byte
    // value-type tag. A tensor descriptor needs at least 32 bytes:
    // name length, rank, one dimension, tensor type and relative offset.
    // These conservative lower bounds prevent hostile header counts from
    // triggering large allocations before the corresponding records exist.
    let remaining = file_len
        .checked_sub(r.pos)
        .ok_or(ParseError::ArithmeticOverflow)?;
    if metadata_count > remaining / 12 {
        return Err(ParseError::Truncated);
    }
    if tensor_count > remaining / 32 {
        return Err(ParseError::Truncated);
    }

    let mut keys: HashSet<Vec<u8>> = HashSet::new();
    let mut alignment = DEFAULT_ALIGNMENT;
    let mut architecture: Option<Vec<u8>> = None;
    let mut model_name: Option<Vec<u8>> = None;
    let mut context_length: Option<u64> = None;
    let mut context_key_architecture: Option<Vec<u8>> = None;
    for _ in 0..metadata_count {
        let key = r.string(limits.max_string_bytes.min(65_535), "metadata key")?;
        if key.is_empty() || key.len() > 65_535 || !key.is_ascii() || key.contains(&0) {
            return Err(ParseError::InvalidValue("metadata key"));
        }
        if !keys.insert(key.clone()) {
            return Err(ParseError::DuplicateKey);
        }
        let value_type = r.u32()?;
        r.account_metadata(4)?;
        let is_architecture = key.as_slice() == b"general.architecture";
        let is_model_name = key.as_slice() == b"general.name";
        let is_context_length = key.ends_with(b".context_length");
        if is_context_length {
            let prefix_len = key.len() - b".context_length".len();
            if prefix_len == 0 {
                return Err(ParseError::InvalidValue(
                    "context_length architecture prefix",
                ));
            }
            let prefix = key[..prefix_len].to_vec();
            if context_key_architecture.replace(prefix).is_some() {
                return Err(ParseError::InvalidValue("multiple context_length fields"));
            }
        }
        let value = if value_type == TYPE_ARRAY {
            skip_array(&mut r)?;
            None
        } else if (is_architecture || is_model_name) && value_type == TYPE_STRING {
            let selected = r.string(r.limits.max_string_bytes, "selected model metadata")?;
            if is_architecture {
                if selected.is_empty() {
                    return Err(ParseError::InvalidValue("general.architecture"));
                }
                architecture = Some(selected);
            } else {
                model_name = Some(selected);
            }
            None
        } else if is_context_length && value_type == TYPE_UINT32 {
            let parsed = r.u32()?;
            r.account_metadata(4)?;
            if parsed == 0 {
                return Err(ParseError::InvalidValue("context_length"));
            }
            if context_length.replace(u64::from(parsed)).is_some() {
                return Err(ParseError::InvalidValue("multiple context_length fields"));
            }
            None
        } else if is_context_length && value_type == 10 {
            let parsed = r.u64()?;
            r.account_metadata(8)?;
            if parsed == 0 {
                return Err(ParseError::InvalidValue("context_length"));
            }
            if context_length.replace(parsed).is_some() {
                return Err(ParseError::InvalidValue("multiple context_length fields"));
            }
            None
        } else {
            skip_scalar(&mut r, value_type)?
        };
        if (is_architecture || is_model_name) && value_type != TYPE_STRING {
            return Err(ParseError::InvalidValue(
                "selected model metadata must be STRING",
            ));
        }
        if is_context_length && value_type != TYPE_UINT32 && value_type != 10 {
            return Err(ParseError::InvalidValue(
                "context_length must be UINT32 or UINT64",
            ));
        }
        if key.as_slice() == b"general.alignment" {
            let a = value.ok_or(ParseError::InvalidValue("general.alignment must be UINT32"))?;
            if a == 0 || !a.is_power_of_two() || a > limits.max_alignment {
                return Err(ParseError::InvalidValue("general.alignment"));
            }
            alignment = a;
        }
    }

    match (&context_key_architecture, &architecture) {
        (Some(context_arch), Some(model_arch)) if context_arch == model_arch => {}
        (Some(_), Some(_)) => {
            return Err(ParseError::InvalidValue(
                "context_length architecture mismatch",
            ))
        }
        (Some(_), None) => {
            return Err(ParseError::InvalidValue(
                "context_length requires general.architecture",
            ))
        }
        (None, _) => {}
    }

    // Metadata may have consumed most of the file after the header preflight.
    // Re-check at the allocation site so the tensor vector is bounded by the
    // bytes that remain for actual tensor descriptors.
    let descriptor_bytes_remaining = file_len
        .checked_sub(r.pos)
        .ok_or(ParseError::ArithmeticOverflow)?;
    if tensor_count > descriptor_bytes_remaining / 32 {
        return Err(ParseError::Truncated);
    }

    let mut tensors = Vec::with_capacity(
        usize::try_from(tensor_count).map_err(|_| ParseError::ArithmeticOverflow)?,
    );
    let mut names: HashSet<Vec<u8>> = HashSet::new();
    for _ in 0..tensor_count {
        let name = r.string_unaccounted(limits.max_tensor_name_bytes, "tensor name")?;
        if name.is_empty() || name.contains(&0) {
            return Err(ParseError::InvalidValue("tensor name"));
        }
        if !names.insert(name.clone()) {
            return Err(ParseError::DuplicateTensor);
        }
        let rank = r.u32()?;
        if rank == 0 || rank > limits.max_tensor_rank {
            return Err(ParseError::LimitExceeded("tensor rank"));
        }
        let mut dimensions = Vec::with_capacity(rank as usize);
        let mut elements = 1u64;
        for _ in 0..rank {
            let d = r.i64()?;
            if d <= 0 {
                return Err(ParseError::InvalidValue("tensor dimension"));
            }
            let d = d as u64;
            elements = elements
                .checked_mul(d)
                .ok_or(ParseError::ArithmeticOverflow)?;
            dimensions.push(d);
        }
        let ggml_type = r.u32()?;
        let relative_offset = r.u64()?;
        let element_bytes = match ggml_type {
            TENSOR_F32 => 4u64,
            TENSOR_F16 => 2u64,
            other => return Err(ParseError::UnsupportedTensorType(other)),
        };
        let byte_len = elements
            .checked_mul(element_bytes)
            .ok_or(ParseError::ArithmeticOverflow)?;
        tensors.push(TensorInfo {
            name,
            dimensions,
            ggml_type,
            relative_offset,
            absolute_offset: 0,
            byte_len,
        });
    }

    let tensor_data_start = if tensor_count == 0 {
        r.pos
    } else {
        align_up(r.pos, alignment)?
    };
    if tensor_data_start > file_len {
        return Err(ParseError::Truncated);
    }
    let mut ranges: Vec<(u64, u64)> = Vec::with_capacity(tensors.len());
    for tensor in &mut tensors {
        if tensor.relative_offset % u64::from(alignment) != 0 {
            return Err(ParseError::Misaligned);
        }
        let start = tensor_data_start
            .checked_add(tensor.relative_offset)
            .ok_or(ParseError::ArithmeticOverflow)?;
        let end = start
            .checked_add(tensor.byte_len)
            .ok_or(ParseError::ArithmeticOverflow)?;
        if end > file_len {
            return Err(ParseError::TensorOutOfBounds);
        }
        tensor.absolute_offset = start;
        ranges.push((start, end));
    }
    ranges.sort_unstable_by_key(|x| x.0);
    for pair in ranges.windows(2) {
        if pair[1].0 < pair[0].1 {
            return Err(ParseError::TensorOverlap);
        }
    }
    Ok(GgufInventory {
        version,
        metadata_entries: metadata_count,
        tensor_count,
        alignment,
        tensor_data_start,
        architecture,
        model_name,
        context_length,
        tensors,
    })
}

/// Diagnostic wrapper that preserves the legacy parser error while exposing
/// the byte position reached when parsing failed. The offset is the cursor
/// position at failure (or the supplied file length if the stream position
/// itself cannot be queried); field is deliberately broad in M1.4.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ParseFailure {
    pub offset: u64,
    pub field: &'static str,
    pub cause: ParseError,
}

/// Additive diagnostic API; existing parse_gguf callers remain compatible.
pub fn parse_gguf_diagnostic<R: Read + Seek>(
    input: &mut R,
    file_len: u64,
    limits: &Limits,
) -> Result<GgufInventory, ParseFailure> {
    match parse_gguf(input, file_len, limits) {
        Ok(inventory) => Ok(inventory),
        Err(cause) => {
            let offset = input.seek(SeekFrom::Current(0)).unwrap_or(file_len);
            Err(ParseFailure {
                offset,
                field: "GGUF structure",
                cause,
            })
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture() -> Vec<u8> {
        let mut b = Vec::new();
        b.extend_from_slice(b"GGUF");
        b.extend_from_slice(&3u32.to_le_bytes());
        b.extend_from_slice(&1i64.to_le_bytes()); // tensor count
        b.extend_from_slice(&0i64.to_le_bytes()); // metadata count
        b.extend_from_slice(&1u64.to_le_bytes()); // name length
        b.extend_from_slice(b"x");
        b.extend_from_slice(&1u32.to_le_bytes()); // rank
        b.extend_from_slice(&2i64.to_le_bytes()); // dimension
        b.extend_from_slice(&0u32.to_le_bytes()); // F32
        b.extend_from_slice(&0u64.to_le_bytes()); // relative offset
        while b.len() % 32 != 0 {
            b.push(0);
        }
        b.extend_from_slice(&[0u8; 8]); // two F32 elements
        b
    }

    #[test]
    fn parses_minimal_f32_tensor_without_loading_payload() {
        let data = fixture();
        let mut cursor = std::io::Cursor::new(data.clone());
        let parsed = parse_gguf(&mut cursor, data.len() as u64, &Limits::default()).unwrap();
        assert_eq!(parsed.tensor_count, 1);
        assert_eq!(parsed.alignment, 32);
        assert_eq!(parsed.tensors[0].byte_len, 8);
        assert_eq!(parsed.tensors[0].absolute_offset, 64);
    }

    #[test]
    fn rejects_bad_magic() {
        let mut data = fixture();
        data[0] = b'X';
        let mut cursor = std::io::Cursor::new(data.clone());
        assert_eq!(
            parse_gguf(&mut cursor, data.len() as u64, &Limits::default()),
            Err(ParseError::BadMagic)
        );
    }

    #[test]
    fn rejects_truncated_payload() {
        let mut data = fixture();
        data.truncate(67);
        let mut cursor = std::io::Cursor::new(data.clone());
        assert_eq!(
            parse_gguf(&mut cursor, data.len() as u64, &Limits::default()),
            Err(ParseError::TensorOutOfBounds)
        );
    }

    #[test]
    fn rejects_unsupported_quantized_type() {
        let mut data = fixture();
        let type_offset = 4 + 4 + 8 + 8 + 8 + 1 + 4 + 8;
        data[type_offset..type_offset + 4].copy_from_slice(&2u32.to_le_bytes());
        let mut cursor = std::io::Cursor::new(data.clone());
        assert_eq!(
            parse_gguf(&mut cursor, data.len() as u64, &Limits::default()),
            Err(ParseError::UnsupportedTensorType(2))
        );
    }

    fn header(tensors: i64, metadata: i64) -> Vec<u8> {
        let mut b = Vec::new();
        b.extend_from_slice(b"GGUF");
        b.extend_from_slice(&3u32.to_le_bytes());
        b.extend_from_slice(&tensors.to_le_bytes());
        b.extend_from_slice(&metadata.to_le_bytes());
        b
    }

    fn push_string(b: &mut Vec<u8>, value: &[u8]) {
        b.extend_from_slice(&(value.len() as u64).to_le_bytes());
        b.extend_from_slice(value);
    }

    fn one_tensor(name: &[u8], dimension: i64, offset: u64) -> Vec<u8> {
        let mut b = header(1, 0);
        push_string(&mut b, name);
        b.extend_from_slice(&1u32.to_le_bytes());
        b.extend_from_slice(&dimension.to_le_bytes());
        b.extend_from_slice(&TENSOR_F32.to_le_bytes());
        b.extend_from_slice(&offset.to_le_bytes());
        while b.len() % 32 != 0 {
            b.push(0);
        }
        b.extend_from_slice(&vec![0u8; (dimension.max(0) as usize).saturating_mul(4)]);
        b
    }

    fn parse_bytes(data: &[u8]) -> Result<GgufInventory, ParseError> {
        let mut cursor = std::io::Cursor::new(data.to_vec());
        parse_gguf(&mut cursor, data.len() as u64, &Limits::default())
    }

    #[test]
    fn rejects_duplicate_metadata_keys() {
        let mut b = header(0, 2);
        for _ in 0..2 {
            push_string(&mut b, b"general.name");
            b.extend_from_slice(&TYPE_STRING.to_le_bytes());
            push_string(&mut b, b"alpha");
        }
        assert_eq!(parse_bytes(&b), Err(ParseError::DuplicateKey));
    }

    #[test]
    fn rejects_invalid_boolean_scalar() {
        let mut b = header(0, 1);
        push_string(&mut b, b"general.test");
        b.extend_from_slice(&7u32.to_le_bytes());
        b.push(2);
        assert_eq!(parse_bytes(&b), Err(ParseError::InvalidValue("boolean")));
    }

    #[test]
    fn rejects_invalid_alignment_metadata() {
        let mut b = header(0, 1);
        push_string(&mut b, b"general.alignment");
        b.extend_from_slice(&TYPE_UINT32.to_le_bytes());
        b.extend_from_slice(&3u32.to_le_bytes());
        assert_eq!(
            parse_bytes(&b),
            Err(ParseError::InvalidValue("general.alignment"))
        );
    }

    #[test]
    fn rejects_tensor_name_with_nul() {
        let mut b = one_tensor(b"x", 2, 0);
        b[32] = 0;
        assert_eq!(
            parse_bytes(&b),
            Err(ParseError::InvalidValue("tensor name"))
        );
    }

    #[test]
    fn rejects_zero_tensor_dimension() {
        let mut b = one_tensor(b"x", 2, 0);
        let dimension_offset = 4 + 4 + 8 + 8 + 8 + 1 + 4;
        b[dimension_offset..dimension_offset + 8].copy_from_slice(&0i64.to_le_bytes());
        assert_eq!(
            parse_bytes(&b),
            Err(ParseError::InvalidValue("tensor dimension"))
        );
    }

    #[test]
    fn rejects_overlapping_tensor_payloads() {
        let mut b = header(2, 0);
        for name in [b"x".as_slice(), b"y".as_slice()] {
            push_string(&mut b, name);
            b.extend_from_slice(&1u32.to_le_bytes());
            b.extend_from_slice(&2i64.to_le_bytes());
            b.extend_from_slice(&TENSOR_F32.to_le_bytes());
            b.extend_from_slice(&0u64.to_le_bytes());
        }
        while b.len() % 32 != 0 {
            b.push(0);
        }
        b.extend_from_slice(&[0u8; 8]);
        assert_eq!(parse_bytes(&b), Err(ParseError::TensorOverlap));
    }

    #[test]
    fn rejects_misaligned_tensor_offset() {
        let b = one_tensor(b"x", 2, 1);
        assert_eq!(parse_bytes(&b), Err(ParseError::Misaligned));
    }

    #[test]
    fn rejects_caller_supplied_file_length_mismatch() {
        let b = fixture();
        let mut cursor = std::io::Cursor::new(b.clone());
        assert_eq!(
            parse_gguf(&mut cursor, (b.len() as u64) + 1, &Limits::default()),
            Err(ParseError::InvalidHeader)
        );
    }

    #[test]
    fn rejects_tensor_dimension_product_overflow() {
        let mut b = header(1, 0);
        push_string(&mut b, b"x");
        b.extend_from_slice(&2u32.to_le_bytes());
        b.extend_from_slice(&i64::MAX.to_le_bytes());
        b.extend_from_slice(&2i64.to_le_bytes());
        b.extend_from_slice(&TENSOR_F32.to_le_bytes());
        b.extend_from_slice(&0u64.to_le_bytes());
        assert_eq!(parse_bytes(&b), Err(ParseError::ArithmeticOverflow));
    }

    #[test]
    fn rejects_metadata_count_impossible_for_file_before_loop() {
        let b = header(0, 2);
        assert_eq!(parse_bytes(&b), Err(ParseError::Truncated));
    }

    #[test]
    fn rechecks_tensor_count_after_metadata_consumes_file() {
        let mut b = header(1, 1);
        push_string(&mut b, b"general.name");
        b.extend_from_slice(&TYPE_STRING.to_le_bytes());
        push_string(&mut b, b"metadata payload that leaves no tensor descriptor");
        let mut limits = Limits::default();
        limits.max_tensor_entries = 1;
        let mut cursor = std::io::Cursor::new(b.clone());
        assert_eq!(
            parse_gguf(&mut cursor, b.len() as u64, &limits),
            Err(ParseError::Truncated)
        );
    }

    #[test]
    fn rejects_tensor_count_impossible_for_file_before_allocation() {
        let b = header(65_536, 0);
        let mut limits = Limits::default();
        limits.max_tensor_entries = 65_536;
        let mut cursor = std::io::Cursor::new(b.clone());
        assert_eq!(
            parse_gguf(&mut cursor, b.len() as u64, &limits),
            Err(ParseError::Truncated)
        );
    }

    #[test]
    fn rejects_excessive_file_size_before_reading() {
        let mut cursor = std::io::Cursor::new(Vec::<u8>::new());
        let mut limits = Limits::default();
        limits.max_file_bytes = 10;
        assert_eq!(
            parse_gguf(&mut cursor, 11, &limits),
            Err(ParseError::LimitExceeded("file bytes"))
        );
    }

    #[test]
    fn parses_minimal_f16_tensor() {
        let mut b = one_tensor(b"half", 4, 0);
        let type_offset = 4 + 4 + 8 + 8 + 8 + 4 + 4 + 8;
        b[type_offset..type_offset + 4].copy_from_slice(&TENSOR_F16.to_le_bytes());
        let parsed = parse_bytes(&b).unwrap();
        assert_eq!(parsed.tensors[0].ggml_type, TENSOR_F16);
        assert_eq!(parsed.tensors[0].byte_len, 8);
    }

    #[test]
    fn rejects_duplicate_tensor_names() {
        let mut b = header(2, 0);
        for _ in 0..2 {
            push_string(&mut b, b"same");
            b.extend_from_slice(&1u32.to_le_bytes());
            b.extend_from_slice(&2i64.to_le_bytes());
            b.extend_from_slice(&TENSOR_F32.to_le_bytes());
            b.extend_from_slice(&0u64.to_le_bytes());
        }
        assert_eq!(parse_bytes(&b), Err(ParseError::DuplicateTensor));
    }

    #[test]
    fn rejects_invalid_boolean_array_element() {
        let mut b = header(0, 1);
        push_string(&mut b, b"general.flags");
        b.extend_from_slice(&TYPE_ARRAY.to_le_bytes());
        b.extend_from_slice(&7u32.to_le_bytes());
        b.extend_from_slice(&2u64.to_le_bytes());
        b.extend_from_slice(&[0, 2]);
        assert_eq!(
            parse_bytes(&b),
            Err(ParseError::InvalidValue("boolean array"))
        );
    }

    #[test]
    fn parses_valid_boolean_array() {
        let mut b = header(0, 1);
        push_string(&mut b, b"general.flags");
        b.extend_from_slice(&TYPE_ARRAY.to_le_bytes());
        b.extend_from_slice(&7u32.to_le_bytes());
        b.extend_from_slice(&3u64.to_le_bytes());
        b.extend_from_slice(&[0, 1, 0]);
        let parsed = parse_bytes(&b).unwrap();
        assert_eq!(parsed.metadata_entries, 1);
    }

    #[test]
    fn accepts_non_utf8_metadata_string_value() {
        let mut b = header(0, 1);
        push_string(&mut b, b"general.name");
        b.extend_from_slice(&TYPE_STRING.to_le_bytes());
        push_string(&mut b, &[0xFF, 0xFE]);
        let parsed = parse_bytes(&b).unwrap();
        assert_eq!(parsed.metadata_entries, 1);
    }

    #[test]
    fn rejects_negative_header_counts() {
        let b = header(-1, 0);
        assert_eq!(parse_bytes(&b), Err(ParseError::InvalidHeader));
    }

    #[test]
    fn rejects_header_counts_above_policy_limit() {
        let mut b = header(0, 65_537);
        assert_eq!(
            parse_bytes(&b),
            Err(ParseError::LimitExceeded("metadata entries"))
        );
        b = header(65_537, 0);
        assert_eq!(
            parse_bytes(&b),
            Err(ParseError::LimitExceeded("tensor entries"))
        );
    }

    #[test]
    fn rejects_metadata_array_above_element_limit() {
        let mut b = header(0, 1);
        push_string(&mut b, b"general.items");
        b.extend_from_slice(&TYPE_ARRAY.to_le_bytes());
        b.extend_from_slice(&4u32.to_le_bytes());
        b.extend_from_slice(&1_000_001u64.to_le_bytes());
        assert_eq!(
            parse_bytes(&b),
            Err(ParseError::LimitExceeded("metadata array elements"))
        );
    }

    #[test]
    fn rejects_nested_metadata_array() {
        let mut b = header(0, 1);
        push_string(&mut b, b"general.items");
        b.extend_from_slice(&TYPE_ARRAY.to_le_bytes());
        b.extend_from_slice(&TYPE_ARRAY.to_le_bytes());
        b.extend_from_slice(&0u64.to_le_bytes());
        assert_eq!(
            parse_bytes(&b),
            Err(ParseError::UnsupportedMetadataType(TYPE_ARRAY))
        );
    }

    #[test]
    fn rejects_truncated_metadata_array_payload() {
        let mut b = header(0, 1);
        push_string(&mut b, b"general.items");
        b.extend_from_slice(&TYPE_ARRAY.to_le_bytes());
        b.extend_from_slice(&4u32.to_le_bytes());
        b.extend_from_slice(&2u64.to_le_bytes());
        b.extend_from_slice(&[1, 2, 3]);
        assert_eq!(parse_bytes(&b), Err(ParseError::Truncated));
    }

    #[test]
    fn rejects_non_ascii_metadata_key() {
        let mut b = header(0, 1);
        push_string(&mut b, &[0xFF]);
        b.extend_from_slice(&TYPE_STRING.to_le_bytes());
        push_string(&mut b, b"value");
        assert_eq!(
            parse_bytes(&b),
            Err(ParseError::InvalidValue("metadata key"))
        );
    }

    #[test]
    fn rejects_metadata_key_over_format_limit_before_allocating_value() {
        let mut b = header(0, 1);
        push_string(&mut b, &vec![b'a'; 65_536]);
        b.extend_from_slice(&TYPE_STRING.to_le_bytes());
        push_string(&mut b, b"value");
        assert_eq!(
            parse_bytes(&b),
            Err(ParseError::LimitExceeded("metadata key"))
        );
    }

    #[test]
    fn extracts_bounded_model_identity_and_context_metadata() {
        let mut b = header(0, 3);
        push_string(&mut b, b"general.architecture");
        b.extend_from_slice(&TYPE_STRING.to_le_bytes());
        push_string(&mut b, b"llama");
        push_string(&mut b, b"general.name");
        b.extend_from_slice(&TYPE_STRING.to_le_bytes());
        push_string(&mut b, b"ALPHA test model");
        push_string(&mut b, b"llama.context_length");
        b.extend_from_slice(&TYPE_UINT32.to_le_bytes());
        b.extend_from_slice(&4096u32.to_le_bytes());
        let parsed = parse_bytes(&b).unwrap();
        assert_eq!(parsed.architecture.as_deref(), Some(b"llama".as_slice()));
        assert_eq!(
            parsed.model_name.as_deref(),
            Some(b"ALPHA test model".as_slice())
        );
        assert_eq!(parsed.context_length, Some(4096));
    }

    #[test]
    fn rejects_wrong_type_for_selected_architecture_metadata() {
        let mut b = header(0, 1);
        push_string(&mut b, b"general.architecture");
        b.extend_from_slice(&TYPE_UINT32.to_le_bytes());
        b.extend_from_slice(&7u32.to_le_bytes());
        assert_eq!(
            parse_bytes(&b),
            Err(ParseError::InvalidValue(
                "selected model metadata must be STRING"
            ))
        );
    }

    #[test]
    fn rejects_zero_context_length() {
        let mut b = header(0, 1);
        push_string(&mut b, b"llama.context_length");
        b.extend_from_slice(&TYPE_UINT32.to_le_bytes());
        b.extend_from_slice(&0u32.to_le_bytes());
        assert_eq!(
            parse_bytes(&b),
            Err(ParseError::InvalidValue("context_length"))
        );
    }

    #[test]
    fn extracts_uint64_context_length() {
        let mut b = header(0, 2);
        push_string(&mut b, b"general.architecture");
        b.extend_from_slice(&TYPE_STRING.to_le_bytes());
        push_string(&mut b, b"llama");
        push_string(&mut b, b"llama.context_length");
        b.extend_from_slice(&10u32.to_le_bytes()); // UINT64
        b.extend_from_slice(&131_072u64.to_le_bytes());
        let parsed = parse_bytes(&b).unwrap();
        assert_eq!(parsed.context_length, Some(131_072));
    }

    #[test]
    fn rejects_zero_uint64_context_length() {
        let mut b = header(0, 2);
        push_string(&mut b, b"general.architecture");
        b.extend_from_slice(&TYPE_STRING.to_le_bytes());
        push_string(&mut b, b"llama");
        push_string(&mut b, b"llama.context_length");
        b.extend_from_slice(&10u32.to_le_bytes()); // UINT64
        b.extend_from_slice(&0u64.to_le_bytes());
        assert_eq!(
            parse_bytes(&b),
            Err(ParseError::InvalidValue("context_length"))
        );
    }

    #[test]
    fn rejects_uint64_context_length_with_wrong_architecture() {
        let mut b = header(0, 2);
        push_string(&mut b, b"general.architecture");
        b.extend_from_slice(&TYPE_STRING.to_le_bytes());
        push_string(&mut b, b"llama");
        push_string(&mut b, b"mistral.context_length");
        b.extend_from_slice(&10u32.to_le_bytes()); // UINT64
        b.extend_from_slice(&131_072u64.to_le_bytes());
        assert_eq!(
            parse_bytes(&b),
            Err(ParseError::InvalidValue(
                "context_length architecture mismatch"
            ))
        );
    }

    #[test]
    fn diagnostic_api_reports_failure_offset_and_cause() {
        let mut data = fixture();
        data[0] = b'X';
        let mut cursor = std::io::Cursor::new(data.clone());
        let failure =
            parse_gguf_diagnostic(&mut cursor, data.len() as u64, &Limits::default()).unwrap_err();
        assert_eq!(failure.cause, ParseError::BadMagic);
        assert_eq!(failure.offset, 4);
        assert_eq!(failure.field, "GGUF structure");
    }

    #[test]
    fn rejects_relative_tensor_offset_addition_overflow() {
        let mut b = one_tensor(b"x", 2, u64::MAX);
        let offset = 4 + 4 + 8 + 8 + 8 + 1 + 4 + 8 + 4;
        let aligned_near_max = u64::MAX - 31;
        b[offset..offset + 8].copy_from_slice(&aligned_near_max.to_le_bytes());
        assert_eq!(parse_bytes(&b), Err(ParseError::ArithmeticOverflow));
    }

    #[test]
    fn accepts_empty_gguf_v3_inventory() {
        let b = header(0, 0);
        let parsed = parse_bytes(&b).unwrap();
        assert_eq!(parsed.tensor_count, 0);
        assert!(parsed.tensors.is_empty());
        assert_eq!(parsed.alignment, DEFAULT_ALIGNMENT);
    }

    #[test]
    fn accepts_context_metadata_before_matching_architecture() {
        let mut b = header(0, 2);
        push_string(&mut b, b"llama.context_length");
        b.extend_from_slice(&TYPE_UINT32.to_le_bytes());
        b.extend_from_slice(&4096u32.to_le_bytes());
        push_string(&mut b, b"general.architecture");
        b.extend_from_slice(&TYPE_STRING.to_le_bytes());
        push_string(&mut b, b"llama");
        let parsed = parse_bytes(&b).unwrap();
        assert_eq!(parsed.architecture.as_deref(), Some(b"llama".as_slice()));
        assert_eq!(parsed.context_length, Some(4096));
    }

    #[test]
    fn rejects_context_metadata_with_mismatched_architecture() {
        let mut b = header(0, 2);
        push_string(&mut b, b"mistral.context_length");
        b.extend_from_slice(&TYPE_UINT32.to_le_bytes());
        b.extend_from_slice(&4096u32.to_le_bytes());
        push_string(&mut b, b"general.architecture");
        b.extend_from_slice(&TYPE_STRING.to_le_bytes());
        push_string(&mut b, b"llama");
        assert_eq!(
            parse_bytes(&b),
            Err(ParseError::InvalidValue(
                "context_length architecture mismatch"
            ))
        );
    }

    #[test]
    fn rejects_context_metadata_without_general_architecture() {
        let mut b = header(0, 1);
        push_string(&mut b, b"llama.context_length");
        b.extend_from_slice(&TYPE_UINT32.to_le_bytes());
        b.extend_from_slice(&4096u32.to_le_bytes());
        assert_eq!(
            parse_bytes(&b),
            Err(ParseError::InvalidValue(
                "context_length requires general.architecture"
            ))
        );
    }

    #[test]
    fn malformed_prefixes_never_panic() {
        use std::panic::{catch_unwind, AssertUnwindSafe};
        let valid = fixture();
        for end in 0..=valid.len() {
            let candidate = valid[..end].to_vec();
            let outcome = catch_unwind(AssertUnwindSafe(|| parse_bytes(&candidate)));
            assert!(outcome.is_ok(), "parser panicked on prefix length {end}");
        }
        for index in 0..valid.len().min(96) {
            let mut candidate = valid.clone();
            candidate[index] ^= 0xA5;
            let outcome = catch_unwind(AssertUnwindSafe(|| parse_bytes(&candidate)));
            assert!(
                outcome.is_ok(),
                "parser panicked after mutation at byte {index}"
            );
        }
    }

    #[test]
    fn accepts_tensor_payload_ending_exactly_at_file_boundary() {
        let data = one_tensor(b"edge", 2, 0);
        let parsed = parse_bytes(&data).unwrap();
        let tensor = &parsed.tensors[0];
        assert_eq!(tensor.absolute_offset + tensor.byte_len, data.len() as u64);
    }

    #[test]
    fn rejects_tensor_payload_past_file_boundary() {
        let data = one_tensor(b"edge", 2, 32);
        assert_eq!(parse_bytes(&data), Err(ParseError::TensorOutOfBounds));
    }

    #[test]
    fn honors_non_default_tensor_data_alignment() {
        let mut b = header(1, 1);
        push_string(&mut b, b"general.alignment");
        b.extend_from_slice(&TYPE_UINT32.to_le_bytes());
        b.extend_from_slice(&64u32.to_le_bytes());
        push_string(&mut b, b"weight");
        b.extend_from_slice(&1u32.to_le_bytes());
        b.extend_from_slice(&2i64.to_le_bytes());
        b.extend_from_slice(&TENSOR_F32.to_le_bytes());
        b.extend_from_slice(&0u64.to_le_bytes());
        while b.len() % 64 != 0 {
            b.push(0);
        }
        b.extend_from_slice(&[0u8; 8]);
        let parsed = parse_bytes(&b).unwrap();
        assert_eq!(parsed.alignment, 64);
        assert_eq!(parsed.tensor_data_start, 128);
        assert_eq!(parsed.tensors[0].absolute_offset, 128);
    }

    #[test]
    fn accepts_adjacent_tensor_payload_ranges() {
        let mut b = header(2, 0);
        for (name, offset) in [(b"first".as_slice(), 0u64), (b"second".as_slice(), 32u64)] {
            push_string(&mut b, name);
            b.extend_from_slice(&1u32.to_le_bytes());
            b.extend_from_slice(&8i64.to_le_bytes());
            b.extend_from_slice(&TENSOR_F32.to_le_bytes());
            b.extend_from_slice(&offset.to_le_bytes());
        }
        while b.len() % 32 != 0 {
            b.push(0);
        }
        b.extend_from_slice(&[0u8; 64]);
        let parsed = parse_bytes(&b).unwrap();
        assert_eq!(parsed.tensors[0].byte_len, 32);
        assert_eq!(
            parsed.tensors[1].absolute_offset,
            parsed.tensors[0].absolute_offset + parsed.tensors[0].byte_len
        );
    }

    #[test]
    fn accepts_aligned_gaps_between_tensor_payloads() {
        let mut b = header(2, 0);
        for (name, offset) in [(b"first".as_slice(), 0u64), (b"second".as_slice(), 64u64)] {
            push_string(&mut b, name);
            b.extend_from_slice(&1u32.to_le_bytes());
            b.extend_from_slice(&2i64.to_le_bytes());
            b.extend_from_slice(&TENSOR_F32.to_le_bytes());
            b.extend_from_slice(&offset.to_le_bytes());
        }
        while b.len() % 32 != 0 {
            b.push(0);
        }
        b.extend_from_slice(&[0u8; 72]);
        let parsed = parse_bytes(&b).unwrap();
        assert_eq!(parsed.tensors[1].relative_offset, 64);
        assert!(
            parsed.tensors[1].absolute_offset
                > parsed.tensors[0].absolute_offset + parsed.tensors[0].byte_len
        );
    }

    #[test]
    fn validates_tensor_ranges_independent_of_descriptor_order() {
        let mut b = header(2, 0);
        for (name, offset) in [(b"later".as_slice(), 32u64), (b"earlier".as_slice(), 0u64)] {
            push_string(&mut b, name);
            b.extend_from_slice(&1u32.to_le_bytes());
            b.extend_from_slice(&2i64.to_le_bytes());
            b.extend_from_slice(&TENSOR_F32.to_le_bytes());
            b.extend_from_slice(&offset.to_le_bytes());
        }
        while b.len() % 32 != 0 {
            b.push(0);
        }
        b.extend_from_slice(&[0u8; 40]);
        let parsed = parse_bytes(&b).unwrap();
        assert_eq!(parsed.tensors[0].relative_offset, 32);
        assert_eq!(parsed.tensors[1].relative_offset, 0);
    }

    #[test]
    fn enforces_aggregate_metadata_byte_budget() {
        let mut b = header(0, 1);
        push_string(&mut b, b"general.name");
        b.extend_from_slice(&TYPE_STRING.to_le_bytes());
        push_string(&mut b, b"metadata");
        let mut limits = Limits::default();
        limits.max_total_metadata_bytes = 4;
        let mut cursor = std::io::Cursor::new(b.clone());
        assert_eq!(
            parse_gguf(&mut cursor, b.len() as u64, &limits),
            Err(ParseError::LimitExceeded("total metadata bytes"))
        );
    }

    #[test]
    fn tensor_descriptors_do_not_consume_metadata_byte_budget() {
        let data = one_tensor(b"weight", 2, 0);
        let mut limits = Limits::default();
        limits.max_total_metadata_bytes = 0;
        let mut cursor = std::io::Cursor::new(data.clone());
        let parsed = parse_gguf(&mut cursor, data.len() as u64, &limits).unwrap();
        assert_eq!(parsed.tensor_count, 1);
        assert_eq!(parsed.metadata_entries, 0);
    }
}
