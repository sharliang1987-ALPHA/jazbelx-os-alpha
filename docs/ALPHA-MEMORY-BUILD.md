# ALPHA MEMORY — reproducible AMD64 build and ISO staging

Status: build procedure prepared; not executed. The current working environment did not expose `cargo` or `rustc`, and the repository branch had no `Cargo.lock` at the time this procedure was added.

## Dependency lock: one-time preparation

On an authorized Linux x86_64 machine with Rust/Cargo installed and network access explicitly available:

1. Enter `alpha-layer/alpha-memory`.
2. Run `cargo generate-lockfile`.
3. Review the generated `Cargo.lock`, dependency versions, licenses and source registries.
4. Run `cargo test --locked`.
5. Commit `Cargo.lock` to the same branch as `Cargo.toml`.

Do not generate or fabricate a lockfile by hand. Once committed, normal packaging is offline and locked.

## Offline build and staging

From the repository root:

```bash
bash scripts/build-alpha-memory-offline.sh /tmp/alpha-memory-stage
```

The script:
- requires Linux x86_64, `cargo`, `rustc`, and a committed non-empty lockfile;
- runs the Rust unit tests with `--locked --offline`;
- builds the release binary with `--locked --offline`;
- checks the output is ELF64 x86_64 when `readelf` is available;
- stages the executable at `/tmp/alpha-memory-stage/usr/bin/alpha-memory` with mode 0755.

All crate sources must already exist in Cargo's local cache. The script deliberately fails rather than accessing the network or silently updating dependencies.

## ISO overlay integration

The ISO preparation step must copy the staged file into the live-build chroot overlay at:

`build/config/includes.chroot/usr/bin/alpha-memory`

The existing Python client expects exactly `/usr/bin/alpha-memory`. The package list currently does not install Rust/Cargo, so the intended design is host-side compilation followed by binary staging—not installing a toolchain in the final OS image.

To copy a validated staged binary into an extracted live-build tree, run:\n\n\`\`\`bash\nbash scripts/install-alpha-memory-overlay.sh /tmp/alpha-memory-stage /path/to/jazbelx-os-alpha\n\`\`\`\n\nThe installer verifies ELF64 x86-64 architecture, installs mode 0755 at `build/config/includes.chroot/usr/bin/alpha-memory`, compares the copied bytes, and prints its SHA-256. This is a local preparation step only; it does not invoke live-build or CI. Before enabling it in any ISO workflow, add a rootfs assertion that the file exists, is executable, and has the expected architecture. Do not trigger remote Actions as part of this preparation.

## Validation still required

- Generate and review the real `Cargo.lock` on an authorized Rust-enabled host.
- Execute the offline test/build script with a populated Cargo cache.
- Verify the staged ELF and permissions.
- Build the ISO locally or in an explicitly authorized environment.
- Boot the image and exercise `init_project`, `save`, `search`, and `delete` against a temporary HOME.
