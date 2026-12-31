"""Server-owned capability catalog exposed to clients and ALPHA OS adapters."""

CAPABILITIES = (
    {
        "id": "workspace_list",
        "name": "List workspace files",
        "category": "files",
        "status": "available",
        "requires_approval": True,
        "input": {"path": "relative workspace directory"},
        "effects": ["read workspace metadata"],
        "limits": ["Linux sandbox", "maximum depth 2", "maximum 1000 entries"],
    },
    {
        "id": "workspace_read_file",
        "name": "Read text file",
        "category": "files",
        "status": "available",
        "requires_approval": True,
        "input": {"path": "relative workspace file"},
        "effects": ["read file content"],
        "limits": ["UTF-8 only", "256 KiB maximum", "regular files only", "symlinks rejected"],
    },
    {
        "id": "github_repository_import",
        "name": "Import public GitHub repository snapshot",
        "category": "repositories",
        "status": "available",
        "requires_approval": True,
        "requires_user_confirmation": True,
        "input": {"repository_url": "HTTPS GitHub repository URL", "ref": "branch, tag, or commit"},
        "effects": ["fetch repository metadata and regular file contents from fixed GitHub hosts", "create an isolated immutable snapshot in the workspace"],
        "limits": ["public repositories only", "maximum 250 files", "2 MiB per file", "25 MiB total", "180 seconds", "no symlinks or submodules", "no code execution", "no overwrite"],
    },
    {
        "id": "github_repository_static_analysis",
        "name": "Analyze imported GitHub repository snapshot",
        "category": "repositories",
        "status": "available",
        "requires_approval": True,
        "requires_user_confirmation": True,
        "input": {"repository": "owner/name", "commit_sha": "40-character Git commit SHA"},
        "effects": ["verify imported manifest and every Git blob hash", "extract project metadata, languages, dependencies, entry points, tests, documentation, and CI files", "store bounded findings in continuous memory"],
        "limits": ["static metadata only", "maximum 250 files", "25 MiB total", "no code execution", "no dependency installation", "no source-code interpretation by executing project files"],
    },
    {
        "id": "alpha_memory_search",
        "name": "Search ALPHA MEMORY",
        "category": "memory",
        "status": "optional",
        "requires_approval": False,
        "requires_user_opt_in": True,
        "input": {"query": "current user message"},
        "effects": ["read matching records from the authenticated personal memory project"],
        "limits": ["read-only", "owner-scoped", "maximum 5 records", "disabled when the local memory engine or authorization registry is unavailable"],
    },
    {
        "id": "workspace_analyze_text",
        "name": "Analyze text document structure",
        "category": "documents",
        "status": "available",
        "requires_approval": True,
        "input": {"path": "relative workspace text or Markdown file"},
        "effects": ["read file content", "extract deterministic structure"],
        "limits": ["UTF-8 only", "256 KiB maximum", "no semantic AI analysis", "no PDF or Office parsing"],
    },
)

DISABLED_CAPABILITIES = (
    {"id": "workspace_write_file", "category": "files", "status": "disabled", "reason": "A supervised new-file API exists, but controlled replacement, backup, rollback, and broader write-capability validation are not implemented."},
    {"id": "workspace_delete_file", "category": "files", "status": "disabled", "reason": "Safe unlink and object-bound approval are not implemented."},
    {"id": "shell", "category": "system", "status": "disabled", "reason": "Arbitrary shell execution is prohibited."},
    {"id": "browser_control", "category": "automation", "status": "planned", "reason": "No browser automation adapter is integrated."},
    {"id": "voice_io", "category": "multimodal", "status": "planned", "reason": "Guardian-gated TTS, playback, PipeWire discovery, and snapshot IPC components exist, but the stock desktop has no production Guardian consent/permission publisher, TTS/output factory, or runtime bootstrap; speech input is also not integrated."},
    {"id": "image_understanding", "category": "multimodal", "status": "planned", "reason": "No image perception pipeline is integrated."},
)


def capability_catalog() -> dict:
    """Return a fresh JSON-serializable catalog; callers cannot mutate constants."""
    return {
        "product": "ALPHA AGENT",
        "catalog_version": "1.0",
        "available": [dict(item, input=dict(item["input"]), effects=list(item["effects"]), limits=list(item["limits"])) for item in CAPABILITIES],
        "not_available": [dict(item) for item in DISABLED_CAPABILITIES],
        "execution_policy": {
            "approval_required": True,
            "automatic_execution": False,
            "cloud_fallback": False,
        },
    }
