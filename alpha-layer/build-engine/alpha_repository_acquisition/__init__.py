"""Núcleo inicial de adquisición segura de repositorios para ALPHA OS.

La descarga permanece bloqueada hasta disponer de un transporte HTTPS nativo
que cumpla el contrato de IP fijada y verificación TLS.
"""
from .git_binary import GitBinaryError, VerifiedGitBinary, verify_git_binary
from .network_policy import (
    ApprovedDestination,
    NetworkPolicyError,
    resolve_approved_destination,
    validate_redirect_chain,
)
from .source import SourceDescriptor, SourceValidationError, validate_source
from .transport import (
    DownloadPolicy,
    DownloadReceipt,
    DownloadRejected,
    PinnedHttpsTransport,
    RepositoryDownloader,
    TransportResponse,
    TransportUnavailable,
)

__all__ = [
    "ApprovedDestination",
    "DownloadPolicy",
    "DownloadReceipt",
    "DownloadRejected",
    "GitBinaryError",
    "NetworkPolicyError",
    "PinnedHttpsTransport",
    "RepositoryDownloader",
    "SourceDescriptor",
    "SourceValidationError",
    "TransportResponse",
    "TransportUnavailable",
    "VerifiedGitBinary",
    "resolve_approved_destination",
    "validate_redirect_chain",
    "validate_source",
    "verify_git_binary",
]
