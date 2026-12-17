"""Orquestación fail-closed de descargas para adquisición de repositorios.

Este módulo no implementa sockets/TLS. Solo acepta un transporte explícito que
cumpla el contrato de pinning descrito aquí y en NATIVE-TRANSPORT-CONTRACT.md.
No existe todavía un backend de producción: sin él, la descarga se bloquea.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
from typing import BinaryIO, Protocol
import os
import stat
import tempfile

from .network_policy import (
    ApprovedDestination,
    NetworkPolicyError,
    resolve_approved_destination,
    validate_redirect_target,
)
from .source import SourceDescriptor, SourceValidationError, validate_source


class TransportUnavailable(RuntimeError):
    """No existe un transporte HTTPS nativo verificado."""


class DownloadRejected(ValueError):
    """La respuesta o el destino de descarga incumple la política."""


@dataclass(frozen=True)
class DownloadPolicy:
    max_bytes: int = 512 * 1024 * 1024
    connect_timeout: float = 10.0
    read_timeout: float = 30.0
    max_redirects: int = 3

    def __post_init__(self) -> None:
        if isinstance(self.max_bytes, bool) or not isinstance(self.max_bytes, int) or self.max_bytes <= 0:
            raise ValueError("max_bytes debe ser un entero positivo.")
        if not 0 < self.connect_timeout <= 60 or not 0 < self.read_timeout <= 300:
            raise ValueError("Timeout fuera de los límites permitidos.")
        if isinstance(self.max_redirects, bool) or not isinstance(self.max_redirects, int) or not 0 <= self.max_redirects <= 3:
            raise ValueError("max_redirects debe estar entre 0 y 3.")


@dataclass(frozen=True)
class TransportResponse:
    status: int
    body: BinaryIO
    content_length: int | None = None
    redirect_url: str | None = None


class PinnedHttpsTransport(Protocol):
    """Contrato exigido al futuro backend, no una implementación.

    request() debe conectar directamente a una IP de destination.addresses,
    sin nueva resolución DNS; validar certificado TLS contra destination.hostname
    (SNI y hostname verification); enviar Host correcto; no usar proxies del
    entorno; aplicar ambos timeouts; y devolver el cuerpo como stream acotable.
    Debe cerrar socket/respuesta al cerrar body. No debe seguir redirects.
    """

    def request(
        self,
        url: str,
        destination: ApprovedDestination,
        *,
        connect_timeout: float,
        read_timeout: float,
    ) -> TransportResponse: ...


@dataclass(frozen=True)
class DownloadReceipt:
    path: Path
    size: int
    sha256: str
    final_url: str


def _safe_staging_root(root: Path) -> Path:
    if not root.is_absolute():
        raise DownloadRejected("La zona de preparación debe usar una ruta absoluta.")
    current = Path(root.anchor)
    for part in root.parts[1:]:
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            raise DownloadRejected("La zona de preparación debe existir previamente.")
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise DownloadRejected("La zona de preparación contiene un componente no confiable.")
    info = root.stat()
    if info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise DownloadRejected("La zona de preparación no puede ser modificable por grupo/otros.")
    if info.st_uid not in (0, os.geteuid()):
        raise DownloadRejected("La zona de preparación tiene un propietario no confiable.")
    return root


class RepositoryDownloader:
    """Descarga coordinada con política de red y staging; sin backend no opera."""

    def __init__(
        self,
        *,
        allowed_hosts: set[str] | frozenset[str],
        staging_root: str | Path,
        transport: PinnedHttpsTransport | None = None,
        policy: DownloadPolicy = DownloadPolicy(),
        resolver=None,
    ) -> None:
        self._allowed_hosts = frozenset(item.lower().rstrip(".") for item in allowed_hosts)
        self._staging_root = Path(staging_root)
        self._transport = transport
        self._policy = policy
        self._resolver = resolver

    def download(self, source: SourceDescriptor) -> DownloadReceipt:
        if self._transport is None:
            raise TransportUnavailable("Descarga bloqueada: falta el backend HTTPS con IP fijada y TLS verificado.")
        try:
            canonical = validate_source(source.url, self._allowed_hosts)
        except (SourceValidationError, AttributeError, TypeError) as exc:
            raise DownloadRejected("El descriptor de fuente no es válido para la allowlist activa.") from exc
        if canonical != source:
            raise DownloadRejected("El descriptor no coincide con la URL canónica validada.")
        root = _safe_staging_root(self._staging_root)
        current = canonical
        total_redirects = 0
        digest = hashlib.sha256()
        size = 0
        fd = -1
        temp_path: Path | None = None

        try:
            fd, raw_path = tempfile.mkstemp(prefix=".alpha-acquire-", suffix=".part", dir=root)
            temp_path = Path(raw_path)
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as output:
                fd = -1
                while True:
                    kwargs = {}
                    if self._resolver is not None:
                        kwargs["resolver"] = self._resolver
                    destination = resolve_approved_destination(
                        current.host, self._allowed_hosts, **kwargs
                    )
                    response = self._transport.request(
                        current.url,
                        destination,
                        connect_timeout=self._policy.connect_timeout,
                        read_timeout=self._policy.read_timeout,
                    )
                    if response.redirect_url is not None:
                        response.body.close()
                        total_redirects += 1
                        if total_redirects > self._policy.max_redirects:
                            raise DownloadRejected("Se excedió el máximo de redirecciones.")
                        current = validate_redirect_target(
                            current, response.redirect_url, self._allowed_hosts
                        )
                        continue
                    if response.status != 200:
                        response.body.close()
                        raise DownloadRejected(f"Respuesta HTTP no aceptada: {response.status}.")
                    if response.content_length is not None:
                        if response.content_length < 0 or response.content_length > self._policy.max_bytes:
                            response.body.close()
                            raise DownloadRejected("Content-Length excede el límite permitido.")
                    response_size = 0
                    with response.body:
                        while True:
                            chunk = response.body.read(1024 * 1024)
                            if not chunk:
                                break
                            response_size += len(chunk)
                            size += len(chunk)
                            if size > self._policy.max_bytes:
                                raise DownloadRejected("La descarga excedió el límite de tamaño.")
                            digest.update(chunk)
                            output.write(chunk)
                    if response.content_length is not None and response_size != response.content_length:
                        raise DownloadRejected("El tamaño recibido no coincide con Content-Length.")
                    break
                output.flush()
                os.fsync(output.fileno())
            final_path = root / f"{digest.hexdigest()}.download"
            try:
                os.link(temp_path, final_path, follow_symlinks=False)
            except FileExistsError as exc:
                raise DownloadRejected("Ya existe un artefacto con el mismo nombre; no se sobrescribe.") from exc
            temp_path.unlink()
            temp_path = None
            return DownloadReceipt(final_path, size, digest.hexdigest(), current.url)
        except (OSError, NetworkPolicyError) as exc:
            raise DownloadRejected("La descarga falló y fue descartada.") from exc
        finally:
            if fd >= 0:
                os.close(fd)
            if temp_path is not None:
                try:
                    temp_path.unlink()
                except FileNotFoundError:
                    pass
