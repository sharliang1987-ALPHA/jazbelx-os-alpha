"""Deterministic verification of ALPHA AGENT read-only workflow results."""
from __future__ import annotations

from typing import Any


class ResultVerificationError(ValueError):
    """A worker result does not satisfy the approved capability contract."""


def verify_workflow_result(task_type: str, approved_path: str, result: Any) -> dict[str, Any]:
    """Validate the complete result contract before a workflow step can succeed."""
    if not isinstance(result, dict):
        raise ResultVerificationError("Worker result must be an object.")
    if result.get("operation") != task_type or result.get("path") != approved_path:
        raise ResultVerificationError("Worker result does not match the approved operation and path.")

    if task_type == "workspace_list":
        if set(result) != {"operation", "path", "files", "truncated"}:
            raise ResultVerificationError("Workspace listing result has an invalid structure.")
        files = result["files"]
        if (not isinstance(files, list) or len(files) > 1000
                or any(not isinstance(item, str) or not item or len(item) > 2048 for item in files)
                or type(result["truncated"]) is not bool):
            raise ResultVerificationError("Workspace listing result contains invalid entries.")
        if len(set(files)) != len(files):
            raise ResultVerificationError("Workspace listing result contains duplicate paths.")
        for item in files:
            if (item.startswith("/") or "\\" in item
                    or any(ord(char) < 32 or ord(char) == 127 for char in item)
                    or any(part in {"", ".", ".."} for part in item.split("/"))):
                raise ResultVerificationError("Workspace listing returned an unsafe path.")
        prefix = "" if approved_path in {"", "."} else approved_path.rstrip("/") + "/"
        if any(prefix and not item.startswith(prefix) for item in files):
            raise ResultVerificationError("Workspace listing returned an entry outside the approved directory.")
    elif task_type == "workspace_read_file":
        if set(result) != {"operation", "path", "content", "bytes_read"}:
            raise ResultVerificationError("File reading result has an invalid structure.")
        content = result["content"]
        if not isinstance(content, str) or type(result["bytes_read"]) is not int:
            raise ResultVerificationError("File reading result has invalid content metadata.")
        if len(content.encode("utf-8")) != result["bytes_read"] or not 0 <= result["bytes_read"] <= 256 * 1024:
            raise ResultVerificationError("File reading byte count is inconsistent or exceeds its limit.")
    elif task_type == "workspace_analyze_text":
        expected = {
            "operation", "path", "format", "encoding", "bytes_read", "characters",
            "lines", "words", "paragraphs", "headings", "preview", "preview_truncated",
        }
        if set(result) != expected:
            raise ResultVerificationError("Text analysis result has an invalid structure.")
        if result["format"] not in {"markdown", "plain_text"} or result["encoding"] != "utf-8":
            raise ResultVerificationError("Text analysis format or encoding is invalid.")
        for field in ("bytes_read", "characters", "lines", "words", "paragraphs"):
            if type(result[field]) is not int or result[field] < 0:
                raise ResultVerificationError("Text analysis contains invalid counts.")
        if result["bytes_read"] > 256 * 1024:
            raise ResultVerificationError("Text analysis exceeds the file size limit.")
        headings, preview = result["headings"], result["preview"]
        if (not isinstance(headings, list) or len(headings) > 50
                or any(not isinstance(item, str) or len(item) > 4096 for item in headings)
                or not isinstance(preview, str) or len(preview) > 1200
                or type(result["preview_truncated"]) is not bool):
            raise ResultVerificationError("Text analysis contains invalid extracted content.")
        if result["characters"] < len(preview):
            raise ResultVerificationError("Text analysis character count is inconsistent.")
    else:
        raise ResultVerificationError("Capability is not registered for result verification.")

    return result
