//! Race-resistant file opening constrained beneath an approved directory.
//! Linux uses openat2; unsupported kernels fail closed rather than silently
//! falling back to a path-based open.
use std::fs::File;
use std::io;
use std::path::Path;

#[cfg(target_os = "linux")]
pub fn open_beneath(root: &Path, candidate: &Path) -> io::Result<File> {
    use std::ffi::CString;
    use std::mem::size_of;
    use std::os::fd::{AsRawFd, FromRawFd};
    use std::os::unix::ffi::OsStrExt;

    #[repr(C)]
    struct OpenHow {
        flags: u64,
        mode: u64,
        resolve: u64,
    }

    let relative = candidate.strip_prefix(root)
        .map_err(|_| io::Error::new(io::ErrorKind::PermissionDenied, "path escapes approved root"))?;
    if relative.as_os_str().is_empty() {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "candidate is not a file"));
    }
    let root_c = CString::new(root.as_os_str().as_bytes())
        .map_err(|_| io::Error::new(io::ErrorKind::InvalidInput, "invalid root path"))?;
    let relative_c = CString::new(relative.as_os_str().as_bytes())
        .map_err(|_| io::Error::new(io::ErrorKind::InvalidInput, "invalid relative path"))?;

    let root_before = std::fs::metadata(root)?;
    let root_fd = unsafe {
        libc::open(root_c.as_ptr(), libc::O_PATH | libc::O_DIRECTORY | libc::O_CLOEXEC | libc::O_NOFOLLOW)
    };
    if root_fd < 0 {
        return Err(io::Error::last_os_error());
    }
    let root_file = unsafe { File::from_raw_fd(root_fd) };
    let root_opened = root_file.metadata()?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        if root_before.dev() != root_opened.dev() || root_before.ino() != root_opened.ino() {
            return Err(io::Error::new(io::ErrorKind::PermissionDenied, "approved root changed"));
        }
    }

    const RESOLVE_NO_MAGICLINKS: u64 = 0x02;
    const RESOLVE_NO_SYMLINKS: u64 = 0x04;
    const RESOLVE_BENEATH: u64 = 0x08;
    let how = OpenHow {
        flags: (libc::O_RDONLY | libc::O_CLOEXEC) as u64,
        mode: 0,
        resolve: RESOLVE_BENEATH | RESOLVE_NO_SYMLINKS | RESOLVE_NO_MAGICLINKS,
    };
    let fd = unsafe {
        libc::syscall(
            libc::SYS_openat2,
            root_file.as_raw_fd(),
            relative_c.as_ptr(),
            &how as *const OpenHow,
            size_of::<OpenHow>(),
        ) as libc::c_int
    };
    if fd < 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(unsafe { File::from_raw_fd(fd) })
}

#[cfg(not(target_os = "linux"))]
pub fn open_beneath(_root: &Path, _candidate: &Path) -> io::Result<File> {
    Err(io::Error::new(
        io::ErrorKind::Unsupported,
        "race-resistant beneath-root opening is currently supported only on Linux",
    ))
}


#[cfg(all(test, target_os = "linux"))]
mod tests {
    use super::open_beneath;
    use std::fs;
    use std::os::unix::fs::symlink;
    use std::path::PathBuf;
    use std::sync::atomic::{AtomicUsize, Ordering};

    static NEXT: AtomicUsize = AtomicUsize::new(0);

    #[test]
    fn refuses_symlinked_parent_components() {
        let id = NEXT.fetch_add(1, Ordering::Relaxed);
        let base = std::env::temp_dir().join(format!("alpha-openat2-{}-{id}", std::process::id()));
        let root = base.join("approved");
        let outside = base.join("outside");
        fs::create_dir_all(&root).unwrap();
        fs::create_dir_all(&outside).unwrap();
        fs::write(outside.join("secret.rs"), "private").unwrap();
        symlink(&outside, root.join("redirect")).unwrap();

        let result = open_beneath(&root, &root.join("redirect/secret.rs"));
        assert!(result.is_err(), "openat2 must reject a symlinked parent");

        fs::remove_dir_all(base).unwrap();
    }

    #[test]
    fn opens_regular_file_beneath_root() {
        let id = NEXT.fetch_add(1, Ordering::Relaxed);
        let root: PathBuf = std::env::temp_dir()
            .join(format!("alpha-openat2-safe-{}-{id}", std::process::id()));
        fs::create_dir_all(&root).unwrap();
        let candidate = root.join("safe.rs");
        fs::write(&candidate, "safe").unwrap();

        let mut file = open_beneath(&root, &candidate).unwrap();
        use std::io::Read;
        let mut content = String::new();
        file.read_to_string(&mut content).unwrap();
        assert_eq!(content, "safe");

        fs::remove_dir_all(root).unwrap();
    }
}
