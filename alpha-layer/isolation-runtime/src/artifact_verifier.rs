//! Bounded native artifact hashing through Linux AF_ALG (kernel SHA-256).
//!
//! No userspace cryptographic implementation or external crate is introduced.
//! If the kernel hash interface is unavailable, verification fails closed.
use std::fmt;
use std::fs::{self, OpenOptions};
use std::io::Read;
use std::path::Path;

const MAX_ARTIFACT_BYTES: u64 = 512 * 1024 * 1024;
const READ_CHUNK_BYTES: usize = 64 * 1024;

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ArtifactVerificationError {
    InvalidExpectedDigest,
    PathResolutionFailed,
    OpenFailed,
    SymlinkOrUnsupportedFile,
    NotRegularFile,
    ArtifactTooLarge,
    FileChangedDuringRead,
    ReadFailed,
    KernelHashUnavailable,
    KernelHashOperationFailed,
    DigestMismatch,
}

impl fmt::Display for ArtifactVerificationError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{:?}", self)
    }
}
impl std::error::Error for ArtifactVerificationError {}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ArtifactVerification {
    canonical_path: String,
    size_bytes: u64,
    sha256: String,
}

impl ArtifactVerification {
    pub fn canonical_path(&self) -> &str { &self.canonical_path }
    pub fn size_bytes(&self) -> u64 { self.size_bytes }
    pub fn sha256(&self) -> &str { &self.sha256 }
}

/// Hashes an already-installed candidate file and compares it with a manifest digest.
/// The returned evidence means byte integrity only; it does not authenticate a publisher.
pub fn verify_artifact_sha256(
    path: &Path,
    expected_sha256: &str,
) -> Result<ArtifactVerification, ArtifactVerificationError> {
    let expected = parse_digest(expected_sha256)?;
    #[cfg(target_os = "linux")]
    {
        verify_linux(path, expected)
    }
    #[cfg(not(target_os = "linux"))]
    {
        let _ = (path, expected);
        Err(ArtifactVerificationError::KernelHashUnavailable)
    }
}

fn parse_digest(value: &str) -> Result<[u8; 32], ArtifactVerificationError> {
    if value.len() != 64 || !value.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err(ArtifactVerificationError::InvalidExpectedDigest);
    }
    let mut digest = [0u8; 32];
    for (index, slot) in digest.iter_mut().enumerate() {
        let start = index * 2;
        *slot = u8::from_str_radix(&value[start..start + 2], 16)
            .map_err(|_| ArtifactVerificationError::InvalidExpectedDigest)?;
    }
    Ok(digest)
}

#[cfg(target_os = "linux")]
fn verify_linux(
    path: &Path,
    expected: [u8; 32],
) -> Result<ArtifactVerification, ArtifactVerificationError> {
    use std::os::unix::fs::OpenOptionsExt;

    // Reject a symlink supplied as the artifact itself before canonical resolution.
    let supplied_metadata = fs::symlink_metadata(path)
        .map_err(|_| ArtifactVerificationError::PathResolutionFailed)?;
    if supplied_metadata.file_type().is_symlink() {
        return Err(ArtifactVerificationError::SymlinkOrUnsupportedFile);
    }
    // Resolve parent components, then refuse a symlink at the final opened component.
    let canonical = fs::canonicalize(path)
        .map_err(|_| ArtifactVerificationError::PathResolutionFailed)?;
    let mut options = OpenOptions::new();
    options.read(true).custom_flags(O_NOFOLLOW | O_CLOEXEC);
    let mut file = options.open(&canonical)
        .map_err(|error| if error.raw_os_error() == Some(ELOOP) {
            ArtifactVerificationError::SymlinkOrUnsupportedFile
        } else {
            ArtifactVerificationError::OpenFailed
        })?;
    let before = file.metadata().map_err(|_| ArtifactVerificationError::ReadFailed)?;
    if !before.file_type().is_file() {
        return Err(ArtifactVerificationError::NotRegularFile);
    }
    if before.len() > MAX_ARTIFACT_BYTES {
        return Err(ArtifactVerificationError::ArtifactTooLarge);
    }

    let (socket, operation) = KernelSha256::new()?;
    let mut remaining = before.len();
    let mut buffer = [0u8; READ_CHUNK_BYTES];
    if remaining == 0 {
        operation.send(&[], false)?;
    }
    while remaining > 0 {
        let amount = remaining.min(READ_CHUNK_BYTES as u64) as usize;
        file.read_exact(&mut buffer[..amount])
            .map_err(|_| ArtifactVerificationError::ReadFailed)?;
        remaining -= amount as u64;
        operation.send(&buffer[..amount], remaining > 0)?;
    }

    let mut extra = [0u8; 1];
    if file.read(&mut extra).map_err(|_| ArtifactVerificationError::ReadFailed)? != 0 {
        return Err(ArtifactVerificationError::FileChangedDuringRead);
    }
    let after = file.metadata().map_err(|_| ArtifactVerificationError::ReadFailed)?;
    if !same_file_snapshot(&before, &after) {
        return Err(ArtifactVerificationError::FileChangedDuringRead);
    }

    let actual = operation.finish()?;
    if !constant_time_equal(&actual, &expected) {
        return Err(ArtifactVerificationError::DigestMismatch);
    }

    // Keep both descriptors alive through the complete digest operation.
    drop(operation);
    drop(socket);
    Ok(ArtifactVerification {
        canonical_path: canonical.to_string_lossy().into_owned(),
        size_bytes: before.len(),
        sha256: encode_digest(&actual),
    })
}

#[cfg(target_os = "linux")]
fn same_file_snapshot(
    before: &std::fs::Metadata,
    after: &std::fs::Metadata,
) -> bool {
    use std::os::unix::fs::MetadataExt;
    before.dev() == after.dev()
        && before.ino() == after.ino()
        && before.len() == after.len()
        && before.mtime() == after.mtime()
        && before.mtime_nsec() == after.mtime_nsec()
        && before.ctime() == after.ctime()
        && before.ctime_nsec() == after.ctime_nsec()
}

fn constant_time_equal(left: &[u8; 32], right: &[u8; 32]) -> bool {
    left.iter().zip(right.iter()).fold(0u8, |difference, (a, b)| difference | (a ^ b)) == 0
}

/// Hashes bounded in-memory trust metadata with the same kernel SHA-256 backend
/// used for component artifacts. No userspace/software fallback is provided.
pub(crate) fn kernel_sha256_bytes(bytes: &[u8]) -> Result<String, ArtifactVerificationError> {
    #[cfg(target_os = "linux")]
    {
        let (socket, operation) = KernelSha256::new()?;
        if bytes.is_empty() {
            operation.send(&[], false)?;
        } else {
            let chunks = bytes.chunks(READ_CHUNK_BYTES);
            let total = chunks.len();
            for (index, chunk) in chunks.enumerate() {
                operation.send(chunk, index + 1 < total)?;
            }
        }
        let digest = operation.finish()?;
        drop(operation);
        drop(socket);
        Ok(encode_digest(&digest))
    }
    #[cfg(not(target_os = "linux"))]
    {
        let _ = bytes;
        Err(ArtifactVerificationError::KernelHashUnavailable)
    }
}

fn encode_digest(digest: &[u8; 32]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut output = String::with_capacity(64);
    for byte in digest {
        output.push(HEX[(byte >> 4) as usize] as char);
        output.push(HEX[(byte & 0x0f) as usize] as char);
    }
    output
}

#[cfg(target_os = "linux")]
const AF_ALG: i32 = 38;
#[cfg(target_os = "linux")]
const SOCK_SEQPACKET: i32 = 5;
#[cfg(target_os = "linux")]
const MSG_MORE: i32 = 0x8000;
#[cfg(target_os = "linux")]
const O_CLOEXEC: i32 = 0o2000000;
#[cfg(target_os = "linux")]
const O_NOFOLLOW: i32 = 0o400000;
#[cfg(target_os = "linux")]
const ELOOP: i32 = 40;

#[cfg(target_os = "linux")]
#[repr(C)]
struct SockAddrAlg {
    family: u16,
    kind: [u8; 14],
    feature: u32,
    mask: u32,
    name: [u8; 64],
}

#[cfg(target_os = "linux")]
extern "C" {
    fn socket(domain: i32, socket_type: i32, protocol: i32) -> i32;
    fn bind(fd: i32, address: *const SockAddrAlg, address_len: u32) -> i32;
    fn accept(fd: i32, address: *mut std::ffi::c_void, address_len: *mut u32) -> i32;
    fn send(fd: i32, buffer: *const std::ffi::c_void, length: usize, flags: i32) -> isize;
    fn read(fd: i32, buffer: *mut std::ffi::c_void, length: usize) -> isize;
    fn close(fd: i32) -> i32;
}

#[cfg(target_os = "linux")]
struct OwnedFd(i32);
#[cfg(target_os = "linux")]
impl Drop for OwnedFd {
    fn drop(&mut self) {
        if self.0 >= 0 {
            unsafe { let _ = close(self.0); }
        }
    }
}

#[cfg(target_os = "linux")]
struct KernelSha256 {
    operation: OwnedFd,
}

#[cfg(target_os = "linux")]
impl KernelSha256 {
    fn new() -> Result<(OwnedFd, Self), ArtifactVerificationError> {
        let socket_fd = unsafe { socket(AF_ALG, SOCK_SEQPACKET | O_CLOEXEC, 0) };
        if socket_fd < 0 {
            return Err(ArtifactVerificationError::KernelHashUnavailable);
        }
        let socket = OwnedFd(socket_fd);
        let mut address = SockAddrAlg {
            family: AF_ALG as u16,
            kind: [0; 14],
            feature: 0,
            mask: 0,
            name: [0; 64],
        };
        address.kind[..4].copy_from_slice(b"hash");
        address.name[..6].copy_from_slice(b"sha256");
        let bound = unsafe {
            bind(
                socket.0,
                &address,
                std::mem::size_of::<SockAddrAlg>() as u32,
            )
        };
        if bound < 0 {
            return Err(ArtifactVerificationError::KernelHashUnavailable);
        }
        let operation_fd = unsafe { accept(socket.0, std::ptr::null_mut(), std::ptr::null_mut()) };
        if operation_fd < 0 {
            return Err(ArtifactVerificationError::KernelHashUnavailable);
        }
        let operation = OwnedFd(operation_fd);
        Ok((socket, Self { operation }))
    }

    fn send(&self, bytes: &[u8], more: bool) -> Result<(), ArtifactVerificationError> {
        let flags = if more { MSG_MORE } else { 0 };
        let sent = unsafe {
            send(
                self.operation.0,
                bytes.as_ptr() as *const std::ffi::c_void,
                bytes.len(),
                flags,
            )
        };
        if sent < 0 || sent as usize != bytes.len() {
            return Err(ArtifactVerificationError::KernelHashOperationFailed);
        }
        Ok(())
    }

    fn finish(&self) -> Result<[u8; 32], ArtifactVerificationError> {
        let mut digest = [0u8; 32];
        let mut offset = 0usize;
        while offset < digest.len() {
            let received = unsafe {
                read(
                    self.operation.0,
                    digest[offset..].as_mut_ptr() as *mut std::ffi::c_void,
                    digest.len() - offset,
                )
            };
            if received <= 0 {
                return Err(ArtifactVerificationError::KernelHashOperationFailed);
            }
            offset += received as usize;
        }
        Ok(digest)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_sha256_digest_case_insensitively() {
        assert_eq!(parse_digest(&"A".repeat(64)).unwrap(), [0xaa; 32]);
        assert_eq!(parse_digest("xyz").unwrap_err(), ArtifactVerificationError::InvalidExpectedDigest);
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn rejects_digest_mismatch_without_permitting_artifact() {
        let path = std::env::temp_dir().join(format!("alpha-artifact-{}-mismatch", std::process::id()));
        fs::write(&path, b"abc").unwrap();
        let result = verify_artifact_sha256(&path, &"0".repeat(64));
        let _ = fs::remove_file(&path);
        assert_eq!(result.unwrap_err(), ArtifactVerificationError::DigestMismatch);
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn verifies_sha256_known_vector_for_abc() {
        let path = std::env::temp_dir().join(format!("alpha-artifact-{}-abc", std::process::id()));
        fs::write(&path, b"abc").unwrap();
        let result = verify_artifact_sha256(
            &path,
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
        );
        let _ = fs::remove_file(&path);
        let verified = result.expect("Linux kernel AF_ALG sha256 must be available");
        assert_eq!(verified.size_bytes(), 3);
        assert_eq!(verified.sha256(), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn rejects_symlink_artifact_path() {
        use std::os::unix::fs::symlink;
        let base = std::env::temp_dir();
        let target = base.join(format!("alpha-artifact-{}-target", std::process::id()));
        let link = base.join(format!("alpha-artifact-{}-link", std::process::id()));
        fs::write(&target, b"abc").unwrap();
        symlink(&target, &link).unwrap();
        let result = verify_artifact_sha256(&link, &"0".repeat(64));
        let _ = fs::remove_file(&link);
        let _ = fs::remove_file(&target);
        assert!(matches!(result, Err(ArtifactVerificationError::SymlinkOrUnsupportedFile)
            | Err(ArtifactVerificationError::PathResolutionFailed)));
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn rejects_directory_instead_of_regular_file() {
        let path = std::env::temp_dir();
        let result = verify_artifact_sha256(&path, &"0".repeat(64));
        assert_eq!(result.unwrap_err(), ArtifactVerificationError::NotRegularFile);
    }
}
