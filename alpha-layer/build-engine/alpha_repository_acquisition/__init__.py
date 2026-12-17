"""Núcleo inicial de adquisición segura de repositorios para ALPHA OS.

No descarga ni ejecuta código. Las operaciones de red y procesos requieren
adaptadores explícitos sujetos a las políticas y al runtime de ALPHA.
"""
from .git_binary import GitBinaryError, VerifiedGitBinary, verify_git_binary
from .source import SourceDescriptor, SourceValidationError, validate_source

__all__ = [
    "GitBinaryError",
    "SourceDescriptor",
    "SourceValidationError",
    "VerifiedGitBinary",
    "validate_source",
    "verify_git_binary",
]
