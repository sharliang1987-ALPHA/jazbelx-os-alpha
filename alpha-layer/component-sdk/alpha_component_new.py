"""Create a new ALPHA native component project from a trusted local template."""
from __future__ import annotations
import argparse
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TEMPLATE = ROOT / "templates" / "rust-library"
ID_RE = re.compile(r"^[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*$")
NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9 ]{1,79}$")

class ComponentCreationError(ValueError):
    pass

def create_component(destination: str | Path, *, component_id: str, name: str) -> Path:
    if not isinstance(component_id, str) or not ID_RE.fullmatch(component_id):
        raise ComponentCreationError("Component ID must be lowercase reverse-domain style, e.g. org.jazbelx.image-tools.")
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise ComponentCreationError("Component name must be 2-80 simple characters.")
    target = Path(destination).expanduser()
    if not target.is_absolute():
        target = Path.cwd() / target
    if target.exists() or target.is_symlink():
        raise ComponentCreationError("Destination already exists; refusing to overwrite.")
    if not TEMPLATE.is_dir() or TEMPLATE.is_symlink():
        raise ComponentCreationError("Trusted Rust library template is unavailable.")
    crate = "alpha_" + re.sub(r"[^a-z0-9]+", "_", component_id.lower()).strip("_").replace(".", "_").replace("-", "_")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", crate):
        raise ComponentCreationError("Could not derive a valid Rust crate name.")
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.parent / ("." + target.name + ".alpha-new")
    if staging.exists() or staging.is_symlink():
        raise ComponentCreationError("Temporary staging path already exists.")
    try:
        shutil.copytree(TEMPLATE, staging, symlinks=False)
        manifest = staging / "component.toml"
        text = manifest.read_text(encoding="utf-8")
        text = text.replace('org.jazbelx.example', component_id).replace('Example Native Component', name)
        manifest.write_text(text, encoding="utf-8")
        cargo = staging / "Cargo.toml"
        cargo_text = cargo.read_text(encoding="utf-8").replace("alpha_example_component", crate)
        cargo.write_text(cargo_text, encoding="utf-8")
        lib = staging / "src" / "lib.rs"
        lib_text = lib.read_text(encoding="utf-8").replace("alpha-example-component", crate.replace("_", "-"))
        lib.write_text(lib_text, encoding="utf-8")
        staging.rename(target)
    except Exception:
        if staging.exists() and not staging.is_symlink():
            shutil.rmtree(staging)
        raise
    return target

def main() -> int:
    parser = argparse.ArgumentParser(description="Create an ALPHA native component project.")
    parser.add_argument("destination")
    parser.add_argument("--id", required=True, dest="component_id")
    parser.add_argument("--name", required=True)
    args = parser.parse_args()
    try:
        result = create_component(args.destination, component_id=args.component_id, name=args.name)
    except (ComponentCreationError, OSError) as exc:
        parser.error(str(exc))
    print(f"Created component scaffold: {result}")
    print("State: PROPOSED. No compilation, installation, permissions, or activation performed.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
