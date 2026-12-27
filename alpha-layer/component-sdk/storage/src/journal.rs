//! Trusted Runtime append-only journal backend.
//!
//! This backend keeps MVCC snapshots in memory and persists atomic commit
//! frames to one append-only journal. The Runtime owns the root directory.
//! Components must never receive this filesystem path or this type directly.

use crate::{
    CommitReceipt, Mutation, StorageBackend, StorageError, StorageNamespace,
    StoredValue, MAX_KEY_BYTES, MAX_MUTATIONS_PER_TRANSACTION, MAX_VALUE_BYTES,
};
use std::collections::BTreeMap;
use std::fs::{self, File, OpenOptions};
use std::io::{Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};

const MAGIC: &[u8; 4] = b"ALPH";
const MAX_FRAME_BYTES: usize = 64 * 1024 * 1024;
const LOCK_NAME: &str = ".alpha-storage.lock";
const JOURNAL_NAME: &str = "storage.journal";

type Rows = BTreeMap<Vec<u8>, Vec<u8>>;
type NamespaceHistory = BTreeMap<u64, Rows>;

/// A Runtime-owned, single-writer journal backend.
/// A pre-existing lock is treated as busy and is never removed automatically.
pub struct JournalStorageBackend {
    root: PathBuf,
    journal: File,
    _lock: File,
    lock_path: PathBuf,
    history: BTreeMap<String, NamespaceHistory>,
    poisoned: bool,
}

impl JournalStorageBackend {
    /// Opens and replays a Runtime-controlled storage directory.
    /// The caller must ensure the parent path is trusted and not attacker-writable.
    pub fn open(root: impl AsRef<Path>) -> Result<Self, StorageError> {
        let root = root.as_ref();
        match fs::symlink_metadata(root) {
            Ok(metadata) if metadata.file_type().is_symlink() => return Err(StorageError::PermissionDenied),
            Ok(_) => {}
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
            Err(_) => return Err(StorageError::BackendUnavailable),
        }
        fs::create_dir_all(root).map_err(|_| StorageError::BackendUnavailable)?;
        let root = fs::canonicalize(root).map_err(|_| StorageError::BackendUnavailable)?;
        let lock_path = root.join(LOCK_NAME);
        let mut lock = OpenOptions::new().write(true).create_new(true).open(&lock_path)
            .map_err(|e| if e.kind() == std::io::ErrorKind::AlreadyExists { StorageError::BackendUnavailable } else { StorageError::BackendUnavailable })?;
        if lock.write_all(format!("pid={}\n", std::process::id()).as_bytes()).is_err() || lock.sync_all().is_err() {
            let _ = fs::remove_file(&lock_path);
            return Err(StorageError::BackendUnavailable);
        }

        let journal_path = root.join(JOURNAL_NAME);
        match fs::symlink_metadata(&journal_path) {
            Ok(metadata) if metadata.file_type().is_symlink() => {
                let _ = fs::remove_file(&lock_path);
                return Err(StorageError::PermissionDenied);
            }
            Ok(metadata) if !metadata.file_type().is_file() => {
                let _ = fs::remove_file(&lock_path);
                return Err(StorageError::PermissionDenied);
            }
            Ok(_) => {}
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
            Err(_) => {
                let _ = fs::remove_file(&lock_path);
                return Err(StorageError::BackendUnavailable);
            }
        }
        let mut journal = match OpenOptions::new().read(true).write(true).create(true).open(&journal_path) {
            Ok(file) => file,
            Err(_) => { let _ = fs::remove_file(&lock_path); return Err(StorageError::BackendUnavailable); }
        };
        let history = match replay(&mut journal) {
            Ok(value) => value,
            Err(error) => { let _ = fs::remove_file(&lock_path); return Err(error); }
        };
        if journal.seek(SeekFrom::End(0)).is_err() {
            let _ = fs::remove_file(&lock_path);
            return Err(StorageError::BackendUnavailable);
        }
        Ok(Self { root, journal, _lock: lock, lock_path, history, poisoned: false })
    }

    pub fn root(&self) -> &Path { &self.root }

    fn rows_at(&self, namespace: &StorageNamespace, generation: u64) -> Result<&Rows, StorageError> {
        self.history.get(namespace.as_str())
            .and_then(|versions| versions.get(&generation))
            .ok_or(StorageError::CorruptData)
    }
}

impl Drop for JournalStorageBackend {
    fn drop(&mut self) {
        // Removing our exclusive lock is safe while this process still owns it.
        let _ = fs::remove_file(&self.lock_path);
    }
}

impl StorageBackend for JournalStorageBackend {
    fn current_generation(&self, namespace: &StorageNamespace) -> Result<u64, StorageError> {
        if self.poisoned { return Err(StorageError::BackendUnavailable); }
        Ok(self.history.get(namespace.as_str()).and_then(|v| v.keys().next_back().copied()).unwrap_or(0))
    }

    fn read_at(&self, namespace: &StorageNamespace, snapshot_generation: u64, key: &[u8]) -> Result<Option<StoredValue>, StorageError> {
        if self.poisoned { return Err(StorageError::BackendUnavailable); }
        if key.is_empty() || key.len() > MAX_KEY_BYTES || key.contains(&0) { return Err(StorageError::InvalidKey); }
        if snapshot_generation == 0 && !self.history.contains_key(namespace.as_str()) { return Ok(None); }
        let rows = self.rows_at(namespace, snapshot_generation)?;
        Ok(rows.get(key).map(|bytes| StoredValue { bytes: bytes.clone(), generation: snapshot_generation }))
    }

    fn scan_at(&self, namespace: &StorageNamespace, snapshot_generation: u64, prefix: &[u8], limit: usize) -> Result<Vec<(Vec<u8>, StoredValue)>, StorageError> {
        if self.poisoned { return Err(StorageError::BackendUnavailable); }
        if limit == 0 || limit > crate::MAX_SCAN_ROWS { return Err(StorageError::TransactionTooLarge); }
        if snapshot_generation == 0 && !self.history.contains_key(namespace.as_str()) { return Ok(Vec::new()); }
        let rows = self.rows_at(namespace, snapshot_generation)?;
        Ok(rows.iter().filter(|(key, _)| key.starts_with(prefix)).take(limit)
            .map(|(key, value)| (key.clone(), StoredValue { bytes: value.clone(), generation: snapshot_generation })).collect())
    }

    fn commit(&mut self, namespace: &StorageNamespace, expected_generation: u64, mutations: &[Mutation]) -> Result<CommitReceipt, StorageError> {
        if self.poisoned { return Err(StorageError::BackendUnavailable); }
        if mutations.is_empty() || mutations.len() > MAX_MUTATIONS_PER_TRANSACTION { return Err(StorageError::TransactionTooLarge); }
        let actual = self.current_generation(namespace)?;
        if actual != expected_generation {
            return Err(StorageError::Conflict { expected_generation, actual_generation: actual });
        }
        let next = actual.checked_add(1).ok_or(StorageError::GenerationExhausted)?;
        for mutation in mutations {
            let key = match mutation { Mutation::Put { key, .. } | Mutation::Delete { key } => key };
            if key.is_empty() || key.len() > MAX_KEY_BYTES || key.contains(&0) { return Err(StorageError::InvalidKey); }
            if let Mutation::Put { value, .. } = mutation {
                if value.len() > MAX_VALUE_BYTES { return Err(StorageError::ValueTooLarge); }
            }
        }
        let frame = encode_frame(next, namespace, mutations)?;
        if self.journal.seek(SeekFrom::End(0)).is_err()
            || self.journal.write_all(&frame).is_err()
            || self.journal.sync_all().is_err()
        {
            // The tail may now be ambiguous. Refuse further writes until restart/replay.
            self.poisoned = true;
            return Err(StorageError::BackendUnavailable);
        }
        let mut rows = match self.history.get(namespace.as_str()).and_then(|versions| versions.get(&actual)) {
            Some(snapshot) => snapshot.clone(),
            None if actual == 0 => BTreeMap::new(),
            None => return Err(StorageError::CorruptData),
        };
        apply_mutations(&mut rows, mutations);
        let versions = self.history.entry(namespace.as_str().to_owned()).or_default();
        versions.entry(0).or_default();
        versions.insert(next, rows);
        Ok(CommitReceipt { previous_generation: actual, committed_generation: next, mutation_count: mutations.len() })
    }
}

fn apply_mutations(rows: &mut Rows, mutations: &[Mutation]) {
    for mutation in mutations {
        match mutation {
            Mutation::Put { key, value } => { rows.insert(key.clone(), value.clone()); }
            Mutation::Delete { key } => { rows.remove(key); }
        }
    }
}

fn encode_frame(generation: u64, namespace: &StorageNamespace, mutations: &[Mutation]) -> Result<Vec<u8>, StorageError> {
    let ns = namespace.as_str().as_bytes();
    let ns_len = u16::try_from(ns.len()).map_err(|_| StorageError::InvalidNamespace)?;
    let count = u32::try_from(mutations.len()).map_err(|_| StorageError::TransactionTooLarge)?;
    let mut payload = Vec::new();
    payload.extend_from_slice(&generation.to_le_bytes());
    payload.extend_from_slice(&ns_len.to_le_bytes());
    payload.extend_from_slice(ns);
    payload.extend_from_slice(&count.to_le_bytes());
    for mutation in mutations {
        match mutation {
            Mutation::Put { key, value } => {
                payload.push(1);
                payload.extend_from_slice(&(key.len() as u16).to_le_bytes());
                payload.extend_from_slice(&(value.len() as u32).to_le_bytes());
                payload.extend_from_slice(key);
                payload.extend_from_slice(value);
            }
            Mutation::Delete { key } => {
                payload.push(2);
                payload.extend_from_slice(&(key.len() as u16).to_le_bytes());
                payload.extend_from_slice(&0u32.to_le_bytes());
                payload.extend_from_slice(key);
            }
        }
        if payload.len() > MAX_FRAME_BYTES { return Err(StorageError::TransactionTooLarge); }
    }
    let length = u32::try_from(payload.len()).map_err(|_| StorageError::TransactionTooLarge)?;
    let mut frame = Vec::with_capacity(8 + payload.len() + 4);
    frame.extend_from_slice(MAGIC);
    frame.extend_from_slice(&length.to_le_bytes());
    frame.extend_from_slice(&payload);
    frame.extend_from_slice(&crc32(&payload).to_le_bytes());
    Ok(frame)
}

fn replay(file: &mut File) -> Result<BTreeMap<String, NamespaceHistory>, StorageError> {
    let mut bytes = Vec::new();
    file.seek(SeekFrom::Start(0)).map_err(|_| StorageError::BackendUnavailable)?;
    file.read_to_end(&mut bytes).map_err(|_| StorageError::BackendUnavailable)?;
    let mut offset = 0usize;
    let mut history: BTreeMap<String, NamespaceHistory> = BTreeMap::new();
    while offset < bytes.len() {
        let remaining = bytes.len() - offset;
        if remaining < 8 {
            file.set_len(offset as u64).map_err(|_| StorageError::BackendUnavailable)?;
            file.sync_all().map_err(|_| StorageError::BackendUnavailable)?;
            break;
        }
        if &bytes[offset..offset + 4] != MAGIC { return Err(StorageError::CorruptData); }
        let length = u32::from_le_bytes(bytes[offset + 4..offset + 8].try_into().unwrap()) as usize;
        if length > MAX_FRAME_BYTES { return Err(StorageError::CorruptData); }
        let frame_end = offset.checked_add(8).and_then(|v| v.checked_add(length)).and_then(|v| v.checked_add(4)).ok_or(StorageError::CorruptData)?;
        if frame_end > bytes.len() {
            file.set_len(offset as u64).map_err(|_| StorageError::BackendUnavailable)?;
            file.sync_all().map_err(|_| StorageError::BackendUnavailable)?;
            break;
        }
        let payload = &bytes[offset + 8..offset + 8 + length];
        let stored_crc = u32::from_le_bytes(bytes[offset + 8 + length..frame_end].try_into().unwrap());
        if crc32(payload) != stored_crc { return Err(StorageError::CorruptData); }
        replay_payload(payload, &mut history)?;
        offset = frame_end;
    }
    Ok(history)
}

fn replay_payload(payload: &[u8], history: &mut BTreeMap<String, NamespaceHistory>) -> Result<(), StorageError> {
    let mut cursor = 0usize;
    let generation = take_u64(payload, &mut cursor)?;
    let ns_len = take_u16(payload, &mut cursor)? as usize;
    let ns_bytes = take(payload, &mut cursor, ns_len)?;
    let ns = std::str::from_utf8(ns_bytes).map_err(|_| StorageError::CorruptData)?;
    let namespace = StorageNamespace::new(ns.to_owned()).map_err(|_| StorageError::CorruptData)?;
    let count = take_u32(payload, &mut cursor)? as usize;
    if count == 0 || count > MAX_MUTATIONS_PER_TRANSACTION { return Err(StorageError::CorruptData); }
    let versions = history.entry(namespace.as_str().to_owned()).or_default();
    versions.entry(0).or_default();
    let previous = versions.keys().next_back().copied().unwrap_or(0);
    if generation != previous.checked_add(1).ok_or(StorageError::GenerationExhausted)? { return Err(StorageError::CorruptData); }
    let mut rows = versions.get(&previous).cloned().unwrap_or_default();
    let mut mutations = Vec::with_capacity(count);
    for _ in 0..count {
        let tag = *take(payload, &mut cursor, 1)?.first().ok_or(StorageError::CorruptData)?;
        let key_len = take_u16(payload, &mut cursor)? as usize;
        let value_len = take_u32(payload, &mut cursor)? as usize;
        if key_len == 0 || key_len > MAX_KEY_BYTES || value_len > MAX_VALUE_BYTES { return Err(StorageError::CorruptData); }
        let key = take(payload, &mut cursor, key_len)?.to_vec();
        if key.contains(&0) { return Err(StorageError::CorruptData); }
        let mutation = match tag {
            1 => Mutation::Put { key, value: take(payload, &mut cursor, value_len)?.to_vec() },
            2 if value_len == 0 => Mutation::Delete { key },
            _ => return Err(StorageError::CorruptData),
        };
        mutations.push(mutation);
    }
    if cursor != payload.len() { return Err(StorageError::CorruptData); }
    apply_mutations(&mut rows, &mutations);
    versions.insert(generation, rows);
    Ok(())
}

fn take<'a>(data: &'a [u8], cursor: &mut usize, length: usize) -> Result<&'a [u8], StorageError> {
    let end = cursor.checked_add(length).ok_or(StorageError::CorruptData)?;
    let slice = data.get(*cursor..end).ok_or(StorageError::CorruptData)?;
    *cursor = end;
    Ok(slice)
}
fn take_u16(data: &[u8], cursor: &mut usize) -> Result<u16, StorageError> {
    Ok(u16::from_le_bytes(take(data, cursor, 2)?.try_into().unwrap()))
}
fn take_u32(data: &[u8], cursor: &mut usize) -> Result<u32, StorageError> {
    Ok(u32::from_le_bytes(take(data, cursor, 4)?.try_into().unwrap()))
}
fn take_u64(data: &[u8], cursor: &mut usize) -> Result<u64, StorageError> {
    Ok(u64::from_le_bytes(take(data, cursor, 8)?.try_into().unwrap()))
}

/// CRC-32/ISO-HDLC detects accidental corruption; it is not authentication.
fn crc32(bytes: &[u8]) -> u32 {
    let mut crc = !0u32;
    for byte in bytes {
        crc ^= *byte as u32;
        for _ in 0..8 {
            crc = if crc & 1 == 1 { (crc >> 1) ^ 0xedb88320 } else { crc >> 1 };
        }
    }
    !crc
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::StorageBackend;

    #[test]
    fn frame_round_trip_replays_snapshot_generations() {
        let ns = StorageNamespace::new("org.jazbelx.test").unwrap();
        let mutations = vec![Mutation::Put { key: b"item/1".to_vec(), value: b"one".to_vec() }];
        let frame = encode_frame(1, &ns, &mutations).unwrap();
        let mut path = std::env::temp_dir();
        path.push(format!("alpha-storage-replay-{}-{}.journal", std::process::id(), std::thread::current().name().unwrap_or("test")));
        let mut file = OpenOptions::new().write(true).create(true).truncate(true).open(&path).unwrap();
        file.write_all(&frame).unwrap();
        file.sync_all().unwrap();
        drop(file);
        let mut file = OpenOptions::new().read(true).write(true).open(&path).unwrap();
        let history = replay(&mut file).unwrap();
        assert_eq!(history["org.jazbelx.test"][&1][b"item/1".as_slice()], b"one");
        drop(file);
        let _ = fs::remove_file(path);
    }

    fn temporary_root(label: &str) -> PathBuf {
        let nonce = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos();
        std::env::temp_dir().join(format!("alpha-journal-{}-{}-{}", label, std::process::id(), nonce))
    }

    #[test]
    fn durable_backend_reopens_and_preserves_old_snapshots() {
        let root = temporary_root("reopen");
        let ns = StorageNamespace::new("org.jazbelx.test").unwrap();
        {
            let mut backend = JournalStorageBackend::open(&root).unwrap();
            assert_eq!(backend.read_at(&ns, 0, b"missing").unwrap(), None);
            let receipt = backend.commit(&ns, 0, &[Mutation::Put { key: b"k".to_vec(), value: b"v1".to_vec() }]).unwrap();
            assert_eq!(receipt.committed_generation, 1);
            backend.commit(&ns, 1, &[Mutation::Put { key: b"k".to_vec(), value: b"v2".to_vec() }]).unwrap();
            assert_eq!(backend.read_at(&ns, 1, b"k").unwrap().unwrap().bytes, b"v1");
            assert_eq!(backend.read_at(&ns, 2, b"k").unwrap().unwrap().bytes, b"v2");
        }
        {
            let backend = JournalStorageBackend::open(&root).unwrap();
            assert_eq!(backend.current_generation(&ns).unwrap(), 2);
            assert_eq!(backend.read_at(&ns, 1, b"k").unwrap().unwrap().bytes, b"v1");
            assert_eq!(backend.read_at(&ns, 2, b"k").unwrap().unwrap().bytes, b"v2");
        }
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn exclusive_lock_prevents_two_runtime_writers() {
        let root = temporary_root("lock");
        let first = JournalStorageBackend::open(&root).unwrap();
        assert!(JournalStorageBackend::open(&root).is_err());
        drop(first);
        assert!(JournalStorageBackend::open(&root).is_ok());
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn recovery_discards_only_an_incomplete_final_frame() {
        let root = temporary_root("tail");
        let ns = StorageNamespace::new("org.jazbelx.test").unwrap();
        {
            let mut backend = JournalStorageBackend::open(&root).unwrap();
            backend.commit(&ns, 0, &[Mutation::Put { key: b"k".to_vec(), value: b"v".to_vec() }]).unwrap();
        }
        let journal_path = root.join(JOURNAL_NAME);
        let mut file = OpenOptions::new().append(true).open(&journal_path).unwrap();
        file.write_all(b"ALP").unwrap();
        file.sync_all().unwrap();
        drop(file);
        {
            let backend = JournalStorageBackend::open(&root).unwrap();
            assert_eq!(backend.current_generation(&ns).unwrap(), 1);
            assert_eq!(backend.read_at(&ns, 1, b"k").unwrap().unwrap().bytes, b"v");
        }
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn crc32_known_vector() {
        assert_eq!(crc32(b"123456789"), 0xcbf43926);
    }
}
