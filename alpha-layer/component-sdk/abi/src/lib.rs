//! ALPHA Native Component ABI v1.
//!
//! This crate defines data layouts and lifecycle contracts only. It does not
//! grant capabilities, load code, start processes, or provide host services.
//!
//! # Safety
//! Raw pointers crossing this ABI are valid only for the duration documented
//! by the host call. Components must never retain borrowed host pointers.
//! No Rust panic may unwind across an ABI boundary.

#![deny(unsafe_op_in_unsafe_fn)]

use core::ffi::c_void;

pub const ABI_MAJOR: u16 = 1;
pub const ABI_MINOR: u16 = 0;
pub const DESCRIPTOR_MAGIC: [u8; 8] = *b"ALPHAC01";

#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct AbiVersion {
    pub major: u16,
    pub minor: u16,
}

#[repr(C)]
#[derive(Clone, Copy)]
pub struct ByteSlice {
    pub ptr: *const u8,
    pub len: usize,
}

#[repr(C)]
#[derive(Clone, Copy)]
pub struct ByteBuffer {
    pub ptr: *mut u8,
    pub len: usize,
    pub capacity: usize,
}

#[repr(C)]
#[derive(Clone, Copy)]
pub struct ComponentDescriptorV1 {
    pub magic: [u8; 8],
    pub struct_size: u32,
    pub abi: AbiVersion,
    pub component_id: ByteSlice,
    pub component_version: ByteSlice,
    pub display_name: ByteSlice,
}

#[repr(C)]
#[derive(Clone, Copy)]
pub struct HostApiV1 {
    pub struct_size: u32,
    pub abi: AbiVersion,
    pub host_context: *mut c_void,
    pub log: Option<unsafe extern "C" fn(*mut c_void, u32, ByteSlice) -> i32>,
    pub request: Option<unsafe extern "C" fn(*mut c_void, u32, ByteSlice, *mut ByteBuffer) -> i32>,
    pub release_buffer: Option<unsafe extern "C" fn(*mut c_void, ByteBuffer)>,
}

#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ComponentStatusV1 {
    Ok = 0,
    InvalidArgument = 1,
    Unsupported = 2,
    Failed = 3,
    PermissionDenied = 4,
    ResourceExhausted = 5,
}

/// Component entry points. All callbacks must be panic-contained and bounded.
/// `create` returns an opaque instance through `out_instance`.
/// `handle` receives one bounded, versioned message and writes an owned output.
/// `destroy` releases only component-owned state; host buffers use release_buffer.
#[repr(C)]
#[derive(Clone, Copy)]
pub struct ComponentApiV1 {
    pub struct_size: u32,
    pub abi: AbiVersion,
    pub create: Option<unsafe extern "C" fn(*const HostApiV1, *mut *mut c_void) -> ComponentStatusV1>,
    pub handle: Option<unsafe extern "C" fn(*mut c_void, u32, ByteSlice, *mut ByteBuffer) -> ComponentStatusV1>,
    pub destroy: Option<unsafe extern "C" fn(*mut c_void)>,
}

pub const MAX_MESSAGE_BYTES: usize = 1024 * 1024;
pub const MAX_COMPONENT_ID_BYTES: usize = 255;
pub const MAX_VERSION_BYTES: usize = 128;

/// Validate only the fixed descriptor header; pointed-to strings must be
/// validated by the host with bounded, fault-contained memory access.
pub fn descriptor_header_is_compatible(d: &ComponentDescriptorV1) -> bool {
    d.magic == DESCRIPTOR_MAGIC
        && d.struct_size as usize >= core::mem::size_of::<ComponentDescriptorV1>()
        && d.abi.major == ABI_MAJOR
        && d.abi.minor <= ABI_MINOR
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn descriptor_rejects_wrong_magic() {
        let d = ComponentDescriptorV1 {
            magic: *b"NOTALPHA",
            struct_size: core::mem::size_of::<ComponentDescriptorV1>() as u32,
            abi: AbiVersion { major: ABI_MAJOR, minor: ABI_MINOR },
            component_id: ByteSlice { ptr: core::ptr::null(), len: 0 },
            component_version: ByteSlice { ptr: core::ptr::null(), len: 0 },
            display_name: ByteSlice { ptr: core::ptr::null(), len: 0 },
        };
        assert!(!descriptor_header_is_compatible(&d));
    }

    #[test]
    fn descriptor_accepts_matching_fixed_header() {
        let d = ComponentDescriptorV1 {
            magic: DESCRIPTOR_MAGIC,
            struct_size: core::mem::size_of::<ComponentDescriptorV1>() as u32,
            abi: AbiVersion { major: ABI_MAJOR, minor: ABI_MINOR },
            component_id: ByteSlice { ptr: core::ptr::null(), len: 0 },
            component_version: ByteSlice { ptr: core::ptr::null(), len: 0 },
            display_name: ByteSlice { ptr: core::ptr::null(), len: 0 },
        };
        assert!(descriptor_header_is_compatible(&d));
    }
}
