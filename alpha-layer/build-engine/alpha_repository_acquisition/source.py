"""Validación determinista de URLs de repositorios; sin acceso a red ni ejecución."""
from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import re
from urllib.parse import urlsplit


_OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_REPOSITORY = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_HOST = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(?:\.(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?))*$")
_WEB_SUFFIXES = {
    "tree", "blob", "pull", "pulls", "issues", "commit", "commits",
    "releases", "tags", "branches", "wiki", "actions", "compare",
    "graphs", "network",
}


class SourceValidationError(ValueError):
    """La fuente no cumple la política de adquisición."""


@dataclass(frozen=True)
class SourceDescriptor:
    url: str
    host: str
    owner: str
    repository: str
    slug: str


def validate_source(raw: str, allowed_hosts: set[str] | frozenset[str]) -> SourceDescriptor:
    """Valida una URL HTTPS y la normaliza a una URL Git canónica.

    La allowlist debe proceder de la configuración administrada por ALPHA.
    Esta función no resuelve DNS: el transporte deberá validar y fijar IPs
    públicas en cada conexión/redirección para impedir SSRF y DNS rebinding.
    """
    if not isinstance(raw, str):
        raise SourceValidationError("La fuente debe ser texto.")
    # Validate the original input before any normalization. strip() first
    # would silently erase trailing/leading control characters such as LF.
    if any(ord(char) < 33 or ord(char) > 126 for char in raw):
        raise SourceValidationError("La fuente contiene caracteres no permitidos.")
    value = raw.strip()
    if not value or len(value) > 300:
        raise SourceValidationError("Fuente vacía o demasiado larga.")
    if value.startswith(("-", ".")) or "://" not in value:
        value = "https://" + value
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise SourceValidationError("URL mal formada.") from exc

    if parsed.scheme.lower() != "https":
        raise SourceValidationError("Solo se permiten fuentes HTTPS.")
    if parsed.username is not None or parsed.password is not None:
        raise SourceValidationError("No se permiten credenciales dentro de la URL.")
    if parsed.query or parsed.fragment:
        raise SourceValidationError("No se permiten query ni fragmentos.")
    if port not in (None, 443):
        raise SourceValidationError("Puerto no permitido.")
    host = (parsed.hostname or "").lower()
    if not host or not _HOST.fullmatch(host):
        raise SourceValidationError("Nombre de host inválido.")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise SourceValidationError("No se permiten direcciones IP literales.")
    normalized_allowlist = {item.lower().rstrip(".") for item in allowed_hosts}
    if host not in normalized_allowlist:
        raise SourceValidationError("Host fuera de la lista permitida.")

    segments = [part for part in parsed.path.split("/") if part]
    if len(segments) > 2:
        if segments[2].lower() not in _WEB_SUFFIXES:
            raise SourceValidationError("La ruta no identifica un repositorio.")
        segments = segments[:2]
    if len(segments) != 2:
        raise SourceValidationError("Se requiere /propietario/repositorio.")
    owner, repository = segments
    if repository.endswith(".git"):
        repository = repository[:-4]
    if (
        not _OWNER.fullmatch(owner)
        or not _REPOSITORY.fullmatch(repository)
        or repository in {".", ".."}
        or repository.endswith(".git")
    ):
        raise SourceValidationError("Propietario o repositorio inválido.")

    slug = re.sub(r"[^a-z0-9._-]", "-", f"{owner}-{repository}".lower())
    return SourceDescriptor(
        url=f"https://{host}/{owner}/{repository}.git",
        host=host,
        owner=owner,
        repository=repository,
        slug=slug,
    )
