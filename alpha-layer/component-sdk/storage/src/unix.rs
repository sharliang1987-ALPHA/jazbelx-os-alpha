//! Linux Unix-domain socket transport for the Storage IPC broker.
//!
//! Peer identity is obtained from SO_PEERCRED and mapped to a component ID
//! through a Runtime-owned resolver. This module is Linux-specific; it does
//! not make the broker safe for arbitrary network exposure.

#![cfg(target_os = "linux")]

use crate::{IpcFrame, IpcProtocolError, StorageBackend, StorageIpcBroker, IPC_HEADER_BYTES, IPC_MAX_PAYLOAD_BYTES};
use std::fs;
use std::io::{self, Read, Write};
use std::os::fd::AsRawFd;
use std::os::unix::fs::PermissionsExt;
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;

const SOL_SOCKET: i32 = 1;
const SO_PEERCRED: i32 = 17;

#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct LinuxUCred {
    pid: i32,
    uid: u32,
    gid: u32,
}

unsafe extern "C" {
    fn getsockopt(
        socket: i32,
        level: i32,
        option_name: i32,
        option_value: *mut core::ffi::c_void,
        option_len: *mut u32,
    ) -> i32;
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct PeerCredentials {
    pub pid: i32,
    pub uid: u32,
    pub gid: u32,
}

#[derive(Debug)]
pub enum UnixIpcError {
    Io(io::Error),
    Protocol(IpcProtocolError),
    PeerCredentialsUnavailable,
    PeerNotAuthorized,
    InvalidSocketPermissions,
}

impl From<io::Error> for UnixIpcError {
    fn from(value: io::Error) -> Self { Self::Io(value) }
}

impl From<IpcProtocolError> for UnixIpcError {
    fn from(value: IpcProtocolError) -> Self { Self::Protocol(value) }
}

fn peer_credentials(stream: &UnixStream) -> Result<PeerCredentials, UnixIpcError> {
    let mut credentials = LinuxUCred { pid: 0, uid: 0, gid: 0 };
    let mut length = core::mem::size_of::<LinuxUCred>() as u32;
    // SAFETY: the kernel writes exactly the SO_PEERCRED structure into a
    // correctly sized, writable stack allocation.
    let result = unsafe {
        getsockopt(
            stream.as_raw_fd(),
            SOL_SOCKET,
            SO_PEERCRED,
            (&mut credentials as *mut LinuxUCred).cast(),
            &mut length,
        )
    };
    if result != 0 || length as usize != core::mem::size_of::<LinuxUCred>() {
        return Err(UnixIpcError::PeerCredentialsUnavailable);
    }
    Ok(PeerCredentials {
        pid: credentials.pid,
        uid: credentials.uid,
        gid: credentials.gid,
    })
}

pub struct UnixStorageIpcServer<B, F>
where
    B: StorageBackend + Send + 'static,
    F: Fn(PeerCredentials) -> Option<String> + Send + Sync + 'static,
{
    listener: UnixListener,
    socket_path: PathBuf,
    broker: Arc<StorageIpcBroker<B>>,
    resolve_component: Arc<F>,
    read_timeout: Duration,
    write_timeout: Duration,
}

impl<B, F> UnixStorageIpcServer<B, F>
where
    B: StorageBackend + Send + 'static,
    F: Fn(PeerCredentials) -> Option<String> + Send + Sync + 'static,
{
    /// Bind a local socket and restrict its filesystem permissions to owner-only.
    /// The parent directory must already exist and be controlled by the Runtime.
    pub fn bind(
        path: impl AsRef<Path>,
        broker: Arc<StorageIpcBroker<B>>,
        resolve_component: F,
    ) -> Result<Self, UnixIpcError> {
        let socket_path = path.as_ref().to_path_buf();
        let listener = UnixListener::bind(&socket_path)?;
        fs::set_permissions(&socket_path, fs::Permissions::from_mode(0o600))?;
        let metadata = fs::symlink_metadata(&socket_path)?;
        if !metadata.file_type().is_socket() || metadata.permissions().mode() & 0o077 != 0 {
            let _ = fs::remove_file(&socket_path);
            return Err(UnixIpcError::InvalidSocketPermissions);
        }
        Ok(Self {
            listener,
            socket_path,
            broker,
            resolve_component: Arc::new(resolve_component),
            read_timeout: Duration::from_secs(30),
            write_timeout: Duration::from_secs(30),
        })
    }

    pub fn set_timeouts(&mut self, read: Duration, write: Duration) {
        self.read_timeout = read;
        self.write_timeout = write;
    }

    /// Accept and serve one authenticated client until EOF or an I/O/protocol error.
    /// The caller may invoke this repeatedly from its Runtime event loop.
    pub fn serve_one(&self) -> Result<(), UnixIpcError> {
        let (stream, _) = self.listener.accept()?;
        stream.set_read_timeout(Some(self.read_timeout))?;
        stream.set_write_timeout(Some(self.write_timeout))?;
        let credentials = peer_credentials(&stream)?;
        let component_id = (self.resolve_component)(credentials)
            .ok_or(UnixIpcError::PeerNotAuthorized)?;
        let mut session = self.broker.open_authenticated_session(component_id);
        serve_session(stream, &mut session)
    }

    pub fn socket_path(&self) -> &Path { &self.socket_path }
}

impl<B, F> Drop for UnixStorageIpcServer<B, F>
where
    B: StorageBackend + Send + 'static,
    F: Fn(PeerCredentials) -> Option<String> + Send + Sync + 'static,
{
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.socket_path);
    }
}

fn serve_session<B: StorageBackend + Send>(
    mut stream: UnixStream,
    session: &mut crate::StorageIpcSession<'_, B>,
) -> Result<(), UnixIpcError> {
    loop {
        let mut header = [0u8; IPC_HEADER_BYTES];
        match stream.read(&mut header[..1]) {
            Ok(0) => {
                session.close();
                return Ok(());
            }
            Ok(1) => {}
            Ok(_) => unreachable!("one-byte read cannot return more than one byte"),
            Err(error) => {
                session.close();
                return Err(UnixIpcError::Io(error));
            }
        }
        if let Err(error) = stream.read_exact(&mut header[1..]) {
            session.close();
            return Err(UnixIpcError::Io(error));
        }
        let payload_len = u32::from_be_bytes(header[24..28].try_into().unwrap()) as usize;
        if payload_len > IPC_MAX_PAYLOAD_BYTES {
            session.close();
            return Err(UnixIpcError::Protocol(IpcProtocolError::PayloadTooLarge));
        }
        let mut frame = Vec::with_capacity(IPC_HEADER_BYTES + payload_len);
        frame.extend_from_slice(&header);
        frame.resize(IPC_HEADER_BYTES + payload_len, 0);
        if let Err(error) = stream.read_exact(&mut frame[IPC_HEADER_BYTES..]) {
            session.close();
            return Err(UnixIpcError::Io(error));
        }
        // Decode before broker dispatch to reject invalid frame headers.
        if let Err(error) = IpcFrame::decode(&frame) {
            session.close();
            return Err(UnixIpcError::Protocol(error));
        }
        let response = match session.handle_frame(&frame) {
            Ok(response) => response,
            Err(error) => {
                session.close();
                return Err(UnixIpcError::Protocol(error));
            }
        };
        if let Err(error) = stream.write_all(&response) {
            session.close();
            return Err(UnixIpcError::Io(error));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn linux_peer_credential_layout_matches_kernel_ucred() {
        assert_eq!(core::mem::size_of::<LinuxUCred>(), 12);
    }

    #[test]
    fn reads_kernel_peer_credentials_from_local_socket() {
        let (server, _client) = UnixStream::pair().unwrap();
        let credentials = peer_credentials(&server).unwrap();
        assert!(credentials.pid > 0);
        assert!(credentials.uid <= u32::MAX);
    }

    #[test]
    fn socket_mode_mask_rejects_group_and_other_access() {
        assert_eq!(0o600 & 0o077, 0);
        assert_ne!(0o660 & 0o077, 0);
    }
}
