"""Bounded static analyzer for imported GitHub snapshots; repository code is never executed."""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tomllib
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree

from .github_repository import validate_repository_file_path

ANALYZER_VERSION = "1.0"
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_ANALYZED_FILES = 250
MAX_ANALYZED_BYTES = 25 * 1024 * 1024
SENSITIVE_NAMES = {".env", ".env.local", ".env.production", ".npmrc", ".pypirc", "id_rsa", "id_ed25519", "credentials", "secrets.json"}
EXTENSIONS = {
    ".py": "Python", ".pyi": "Python", ".js": "JavaScript", ".jsx": "JavaScript",
    ".mjs": "JavaScript", ".cjs": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript",
    ".go": "Go", ".rs": "Rust", ".java": "Java", ".kt": "Kotlin", ".kts": "Kotlin",
    ".cs": "C#", ".cpp": "C++", ".cc": "C++", ".c": "C", ".h": "C/C++",
    ".hpp": "C++", ".rb": "Ruby", ".php": "PHP", ".swift": "Swift", ".dart": "Dart",
    ".sh": "Shell", ".bash": "Shell", ".html": "HTML", ".css": "CSS",
    ".scss": "SCSS", ".vue": "Vue", ".svelte": "Svelte", ".sql": "SQL",
    ".md": "Markdown", ".yml": "YAML", ".yaml": "YAML", ".toml": "TOML",
    ".json": "JSON", ".xml": "XML",
}
MANIFEST_NAMES = {"package.json", "pyproject.toml", "requirements.txt", "Pipfile", "Cargo.toml", "go.mod", "composer.json", "pom.xml", "build.gradle", "build.gradle.kts", "Gemfile", "mix.exs"}
ENTRY_NAMES = {"main.py", "app.py", "server.py", "manage.py", "main.rs", "main.go", "index.js", "index.ts", "index.jsx", "index.tsx", "app.js", "app.ts", "server.js", "server.ts", "main.dart", "Main.java", "Program.cs"}
TEST_PARTS = {"test", "tests", "__tests__", "spec", "specs"}
DOC_PARTS = {"docs", "documentation"}
CI_PREFIXES = (".github/workflows/", ".gitlab-ci", ".circleci/", ".buildkite/")


class RepositoryAnalysisError(ValueError):
    """The snapshot cannot be safely or consistently analyzed."""


def _git_blob_sha(content: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(content)).encode("ascii") + b"\x00" + content).hexdigest()


def _safe_snapshot(workspace: Path, repository: str, commit_sha: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,39}/[A-Za-z0-9_.-]{1,100}", repository or ""):
        raise RepositoryAnalysisError("Repository identity is invalid.")
    if not re.fullmatch(r"[0-9a-f]{40}", commit_sha or ""):
        raise RepositoryAnalysisError("Commit SHA is invalid.")
    root = workspace.expanduser().resolve()
    candidate = root / "repositories" / repository.split("/", 1)[0] / repository.split("/", 1)[1] / commit_sha
    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(root)
    except (OSError, ValueError) as exc:
        raise RepositoryAnalysisError("Imported snapshot is missing or outside the workspace.") from exc
    current = root
    for part in ("repositories", *repository.split("/"), commit_sha):
        current = current / part
        if current.is_symlink() or not current.is_dir():
            raise RepositoryAnalysisError("Snapshot path contains a symlink or non-directory.")
    return resolved


def _load_manifest(snapshot: Path, repository: str, commit_sha: str) -> list[dict]:
    path = snapshot / ".alpha-repository-manifest.json"
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise RepositoryAnalysisError("Snapshot manifest is not a regular file.")
            raw = stream.read(MAX_MANIFEST_BYTES + 1)
    except OSError as exc:
        raise RepositoryAnalysisError("Snapshot manifest cannot be read safely.") from exc
    if len(raw) > MAX_MANIFEST_BYTES:
        raise RepositoryAnalysisError("Snapshot manifest exceeds its safety limit.")
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeError) as exc:
        raise RepositoryAnalysisError("Snapshot manifest is invalid.") from exc
    if not isinstance(manifest, dict) or manifest.get("repository") != repository or manifest.get("commit_sha") != commit_sha:
        raise RepositoryAnalysisError("Snapshot manifest does not match the requested repository commit.")
    files = manifest.get("files")
    if not isinstance(files, list) or not files or len(files) > MAX_ANALYZED_FILES:
        raise RepositoryAnalysisError("Snapshot manifest has an invalid file inventory.")
    seen = set()
    for item in files:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            raise RepositoryAnalysisError("Snapshot manifest contains an invalid file entry.")
        try:
            normalized = str(validate_repository_file_path(item["path"]))
        except (ValueError, TypeError) as exc:
            raise RepositoryAnalysisError("Snapshot manifest contains an unsafe path.") from exc
        if normalized in seen:
            raise RepositoryAnalysisError("Snapshot manifest contains duplicate paths.")
        seen.add(normalized)
    return files


def _read_verified(snapshot: Path, item: dict) -> bytes:
    if not isinstance(item, dict):
        raise RepositoryAnalysisError("Snapshot manifest contains an invalid file entry.")
    try:
        relative = validate_repository_file_path(item.get("path"))
    except (ValueError, TypeError) as exc:
        raise RepositoryAnalysisError("Snapshot manifest contains an unsafe path.") from exc
    expected_sha, expected_size = item.get("sha"), item.get("size")
    if not isinstance(expected_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", expected_sha):
        raise RepositoryAnalysisError("Snapshot manifest contains an invalid Git object hash.")
    if not isinstance(expected_size, int) or isinstance(expected_size, bool) or not 0 <= expected_size <= 2 * 1024 * 1024:
        raise RepositoryAnalysisError("Snapshot manifest contains an invalid file size.")
    path = snapshot
    for part in relative.parts:
        path = path / part
        if path.is_symlink():
            raise RepositoryAnalysisError("Snapshot contains a symlink.")
    try:
        resolved = path.resolve(strict=True)
        resolved.relative_to(snapshot)
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise RepositoryAnalysisError("Snapshot contains a non-regular file.")
            if info.st_size != expected_size:
                raise RepositoryAnalysisError("Imported file size no longer matches its manifest.")
            content = stream.read(2 * 1024 * 1024 + 1)
    except OSError as exc:
        raise RepositoryAnalysisError("Imported file cannot be read safely.") from exc
    if len(content) != expected_size or _git_blob_sha(content) != expected_sha:
        raise RepositoryAnalysisError("Imported file failed manifest integrity verification.")
    return content


def _dependencies(path: str, content: bytes) -> list[str]:
    name = PurePosixPath(path).name
    if name in SENSITIVE_NAMES or name.startswith(".env."):
        return []
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return []
    found = []
    if name == "package.json":
        data = json.loads(text)
        if isinstance(data, dict):
            for group in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
                values = data.get(group, {})
                if isinstance(values, dict):
                    found.extend(f"{key}@{value}" for key, value in values.items() if isinstance(key, str) and isinstance(value, str))
    elif name == "pyproject.toml":
        data = tomllib.loads(text)
        project = data.get("project", {})
        if isinstance(project, dict) and isinstance(project.get("dependencies"), list):
            found.extend(str(value) for value in project["dependencies"] if isinstance(value, str))
        poetry = data.get("tool", {}).get("poetry", {})
        if isinstance(poetry, dict):
            for group in ("dependencies", "dev-dependencies"):
                values = poetry.get(group, {})
                if isinstance(values, dict):
                    found.extend(str(key) for key in values if key != "python")
    elif name in {"requirements.txt", "Pipfile"}:
        for line in text.splitlines():
            value = line.strip()
            if value and not value.startswith(("#", "-", "[")) and not re.search(r"\s", value):
                found.append(value[:180])
    elif name == "Cargo.toml":
        data = tomllib.loads(text)
        for group in ("dependencies", "dev-dependencies", "build-dependencies"):
            values = data.get(group, {})
            if isinstance(values, dict):
                found.extend(str(key) for key in values)
    elif name == "go.mod":
        for line in text.splitlines():
            match = re.match(r"\s*(?:require\s+)?([^\s]+)\s+v[^\s]+", line)
            if match and match.group(1) != "module":
                found.append(match.group(1))
    elif name == "composer.json":
        data = json.loads(text)
        if isinstance(data, dict):
            for group in ("require", "require-dev"):
                values = data.get(group, {})
                if isinstance(values, dict):
                    found.extend(str(key) for key in values)
    elif name == "pom.xml":
        root = ElementTree.fromstring(text)
        for node in root.findall(".//{*}dependency"):
            group = node.findtext("{*}groupId", default="")
            artifact = node.findtext("{*}artifactId", default="")
            if group and artifact:
                found.append(f"{group}:{artifact}")
    return found


def _framework_hints(manifests: set[str], dependencies: list[str], paths: list[str]) -> list[str]:
    names = set()
    for item in dependencies:
        value = item.strip()
        if value.startswith("@") and "/" in value and "@" in value[1:]:
            value = value.rsplit("@", 1)[0]
        else:
            value = re.split(r"[@<>=!~;]", value, maxsplit=1)[0]
            value = value.split("[", 1)[0]
        names.add(value.lower())
    hints = []
    checks = (
        ({"next"}, "Next.js"), ({"react"}, "React"), ({"vue"}, "Vue"),
        ({"svelte"}, "Svelte"), ({"@angular/core"}, "Angular"),
        ({"fastapi"}, "FastAPI"), ({"django"}, "Django"),
        ({"flask"}, "Flask"), ({"pydantic"}, "Pydantic"),
        ({"tokio", "axum", "actix-web"}, "Rust async/web stack"),
        ({"express", "fastify", "koa"}, "Node.js web stack"),
        ({"laravel/framework"}, "Laravel"), ({"symfony/framework-bundle"}, "Symfony"),
    )
    for packages, label in checks:
        if names.intersection(packages):
            hints.append(label)
    if "Cargo.toml" in manifests:
        hints.append("Rust project")
    if "go.mod" in manifests:
        hints.append("Go module")
    if "pyproject.toml" in manifests or "requirements.txt" in manifests:
        hints.append("Python project")
    if "package.json" in manifests:
        hints.append("Node.js project")
    if any(path.startswith("android/") or path.endswith(".gradle") for path in paths):
        hints.append("Android/Gradle project")
    return sorted(set(hints))


class RepositoryAnalyzer:
    """Verify a bounded snapshot and extract metadata without importing/executing project code."""

    def __init__(self, workspace: str | Path):
        self.workspace = Path(workspace)

    def analyze(self, repository: str, commit_sha: str) -> dict:
        snapshot = _safe_snapshot(self.workspace, repository, commit_sha)
        manifest_files = _load_manifest(snapshot, repository, commit_sha)
        total_bytes = 0
        paths = []
        languages: dict[str, int] = {}
        manifests = set()
        dependencies = set()
        components = set()
        entry_points = []
        tests = []
        documentation = []
        ci_files = []
        source_files = 0
        binary_files = 0
        for item in manifest_files:
            content = _read_verified(snapshot, item)
            path = item["path"]
            total_bytes += len(content)
            if total_bytes > MAX_ANALYZED_BYTES:
                raise RepositoryAnalysisError("Snapshot exceeds the analyzer byte limit.")
            paths.append(path)
            parts = PurePosixPath(path).parts
            if len(parts) > 1 and not parts[0].startswith("."):
                components.add(parts[0])
            filename = PurePosixPath(path).name
            suffix = PurePosixPath(path).suffix.lower()
            if filename in MANIFEST_NAMES:
                manifests.add(filename)
                if len(content) <= 512 * 1024:
                    dependencies.update(_dependencies(path, content))
            if filename in ENTRY_NAMES:
                entry_points.append(path)
            if TEST_PARTS.intersection(part.lower() for part in parts[:-1]) or filename.lower().startswith(("test_", "test.", "spec.")):
                tests.append(path)
            if DOC_PARTS.intersection(part.lower() for part in parts[:-1]) or filename.lower().startswith(("readme", "contributing", "architecture")):
                documentation.append(path)
            if path.startswith(CI_PREFIXES) or filename in {".gitlab-ci.yml", "Jenkinsfile", "azure-pipelines.yml"}:
                ci_files.append(path)
            if suffix in EXTENSIONS:
                languages[EXTENSIONS[suffix]] = languages.get(EXTENSIONS[suffix], 0) + 1
            if b"\x00" in content:
                binary_files += 1
            else:
                source_files += 1
        ordered_dependencies = sorted(dependencies)[:80]
        framework_hints = _framework_hints(manifests, ordered_dependencies, paths)
        components_list = sorted(components)[:40]
        entry_points = sorted(entry_points)[:30]
        tests = sorted(tests)[:40]
        documentation = sorted(documentation)[:40]
        ci_files = sorted(ci_files)[:30]
        return {
            "repository": repository, "commit_sha": commit_sha,
            "analyzer_version": ANALYZER_VERSION, "analysis_type": "static_metadata_only",
            "code_executed": False, "integrity_verified": True,
            "file_count": len(paths), "total_bytes": total_bytes,
            "source_files": source_files, "binary_files": binary_files,
            "languages": dict(sorted(languages.items())),
            "project_manifests": sorted(manifests), "framework_hints": framework_hints,
            "dependencies": ordered_dependencies, "components": components_list,
            "entry_points": entry_points, "test_files": tests,
            "documentation_files": documentation, "ci_files": ci_files,
            "summary": (
                f"{repository} contiene {len(paths)} archivos verificados; "
                f"{source_files} archivos de texto y {binary_files} binarios. "
                f"Lenguajes: {', '.join(sorted(languages)) or 'no identificados'}. "
                f"Componentes principales: {', '.join(components_list[:12]) or 'raíz del proyecto'}."
            ),
        }
