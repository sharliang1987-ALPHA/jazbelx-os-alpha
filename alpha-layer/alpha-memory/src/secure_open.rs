//! Race-resistant file opening constrained beneath an approved directory.
//! Linux uses openat2 for both root acquisition and candidate opening. Kernels
//! without openat2 fail closed; there is no path-based fallback.
use std::fs::File;
use std::io;
use std::path::Path;

#[cfg(target_os = "linux")]
fn openat2(dirfd: libc::c_int, path: &std::ffi::CStr, flags: u64) -> io::Result<File> {
    use std::mem::size_of;
    use std::os::fd::FromRawFd;

    #[repr(C)]
    struct OpenHow {
        flags: u64,
        mode: u64,
        resolve: u64,
    }

    const RESOLVE_NO_MAGICLINKS: u64 = 0x02;
    const RESOLVE_NO_SYMLINKS: u64 = 0x04;
    const RESOLVE_BENEATH: u64 = 0x08;
    let how = OpenHow {
        flags,
        mode: 0,
        resolve: RESOLVE_BENEATH | RESOLVE_NO_SYMLINKS | RESOLVE_NO_MAGICLINKS,
    };
    let fd = unsafe {
        libc::syscall(
            libc::SYS_openat2,
            dirfd,
            path.as_ptr(),
            &how as *const OpenHow,
            size_of::<OpenHow>(),
        ) as libc::c_int
    };
    if fd < 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(unsafe { File::from_raw_fd(fd) })
}

#[cfg(target_os = "linux")]
pub fn open_beneath(root: &Path, candidate: &Path) -> io::Result<File> {
    use std::ffi::CString;
    use std::os::fd::{AsRawFd, FromRawFd};
    use std::os::unix::ffi::OsStrExt;

    let root_relative = root.strip_prefix("/").map_err(|_| {
        io::Error::new(
            io::ErrorKind::InvalidInput,
            "approved root must be absolute",
        )
    })?;
    let candidate_relative = candidate.strip_prefix(root).map_err(|_| {
        io::Error::new(
            io::ErrorKind::PermissionDenied,
            "path escapes approved root",
        )
    })?;
    if root_relative.as_os_str().is_empty() || candidate_relative.as_os_str().is_empty() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "root and candidate must be distinct",
        ));
    }

    let root_c = CString::new(root_relative.as_os_str().as_bytes())
        .map_err(|_| io::Error::new(io::ErrorKind::InvalidInput, "invalid root path"))?;
    let candidate_c = CString::new(candidate_relative.as_os_str().as_bytes())
        .map_err(|_| io::Error::new(io::ErrorKind::InvalidInput, "invalid relative path"))?;

    // Anchor traversal at the filesystem root, refusing symlinks in every
    // component while acquiring the approved directory descriptor.
    let filesystem_root = unsafe {
        libc::open(
            c"/".as_ptr(),
            libc::O_PATH | libc::O_DIRECTORY | libc::O_CLOEXEC | libc::O_NOFOLLOW,
        )
    };
    if filesystem_root < 0 {
        return Err(io::Error::last_os_error());
    }
    let filesystem_root = unsafe { std::fs::File::from_raw_fd(filesystem_root) };
    let root_before = std::fs::metadata(root)?;
    let root_fd = openat2(
        filesystem_root.as_raw_fd(),
        &root_c,
        (libc::O_PATH | libc::O_DIRECTORY | libc::O_CLOEXEC) as u64,
    )?;
    let root_opened = root_fd.metadata()?;
    {
        use std::os::unix::fs::MetadataExt;
        if root_before.dev() != root_opened.dev() || root_before.ino() != root_opened.ino() {
            return Err(io::Error::new(
                io::ErrorKind::PermissionDenied,
                "approved root changed",
            ));
        }
    }

    openat2(
        root_fd.as_raw_fd(),
        &candidate_c,
        (libc::O_RDONLY | libc::O_CLOEXEC) as u64,
    )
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
    fn open_descriptor_keeps_original_file_after_path_replacement() {
        let id = NEXT.fetch_add(1, Ordering::Relaxed);
        let root: PathBuf =
            std::env::temp_dir().join(format!("alpha-openat2-replace-{}-{id}", std::process::id()));
        fs::create_dir_all(&root).unwrap();
        let candidate = root.join("module.rs");
        let displaced = root.join("module.original.rs");
        fs::write(&candidate, "original").unwrap();

        let mut opened = open_beneath(&root, &candidate).unwrap();
        fs::rename(&candidate, &displaced).unwrap();
        fs::write(&candidate, "replacement").unwrap();

        use std::io::Read;
        let mut content = String::new();
        opened.read_to_string(&mut content).unwrap();
        assert_eq!(content, "original");
        assert_eq!(fs::read_to_string(&candidate).unwrap(), "replacement");

        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn opens_regular_file_beneath_root() {
        let id = NEXT.fetch_add(1, Ordering::Relaxed);
        let root: PathBuf =
            std::env::temp_dir().join(format!("alpha-openat2-safe-{}-{id}", std::process::id()));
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
