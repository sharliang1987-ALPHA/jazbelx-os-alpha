# ALPHA Native Component ABI v1.0

## Scope
This is the initial in-process Rust library ABI contract. It defines versioned C-layout structures and lifecycle callbacks. It is not a dynamic loader, plugin manager, IPC protocol, sandbox, permission grant, or stable promise across all future ALPHA releases.

## Identity and compatibility
- Fixed magic `ALPHAC01`.
- ABI major/minor version; major mismatch rejects loading; a component minor newer than host rejects.
- `struct_size` supports append-only structure evolution.
- Component ID and semantic version are byte slices validated by the host with strict bounds and UTF-8 rules.
- API descriptors and manifests must agree before a component is considered compatible.

## Lifecycle
1. Host verifies artifact digest, provenance, manifest, ABI metadata and approval state.
2. Host validates descriptor header and bounded metadata.
3. Host supplies a versioned `HostApiV1` containing only explicitly granted callbacks.
4. Host calls `create`; component returns an opaque instance.
5. Host sends bounded typed messages through `handle`.
6. Host calls `destroy` exactly once after stopping new calls and waiting for in-flight calls.

## Memory ownership
- `ByteSlice` is borrowed and valid only for the duration of the call.
- `ByteBuffer` returned by a component must have a documented allocator/owner and matching release function; host must never free it with an unrelated allocator.
- Host-owned output buffers are released only through the host's `release_buffer` callback.
- Components must not retain host pointers after a callback returns.
- Null pointers are valid only with zero length where the specific operation permits empty data.
- Every length is checked against policy limits before dereferencing or allocating.

## Errors and failure containment
- Status codes are explicit; no exception or Rust panic may unwind across `extern C`.
- Each exported callback must catch panics where unwind is enabled and return `Failed`; panic=abort terminates the component process and is not recoverable in-process.
- Host must validate all pointers, lengths, structure sizes and callback presence before invocation. A malicious in-process library can still corrupt its host; therefore untrusted components must run out-of-process under ALPHA Runtime rather than being loaded into Agent.
- Timeouts and cancellation cannot safely preempt arbitrary in-process code. Components requiring bounded execution or external effects must be separate Runtime-supervised processes.

## Permissions
`HostApiV1` exposes only host callbacks selected by Permission Broker. A manifest's requested permissions are not grants. No ambient filesystem, network, process, shell, or system access is part of this ABI.

## Current limits
- Initial implementation targets Rust `rlib` consumers and documents the C-layout boundary for future shared-library support.
- No dynamic loader or stable cross-compiler binary ABI is implemented.
- No OS-level isolation is provided by this crate.
- `descriptor_header_is_compatible` checks only fixed fields; the host must separately validate pointed-to memory and metadata.
- The ABI crate and its tests have not yet been compiled or executed in this environment.