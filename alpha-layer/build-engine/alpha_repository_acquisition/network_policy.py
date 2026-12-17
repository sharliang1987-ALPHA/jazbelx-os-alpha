"""Política DNS/URL para futuras conexiones de adquisición.

Este módulo valida destinos y produce IPs aprobadas. No abre sockets ni realiza
HTTP/Git. El transporte futuro debe conectar a una de las IPs devueltas,
conservar hostname para TLS/SNI/Host y no volver a resolver durante la conexión.
"""
from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import socket
from urllib.parse import urlsplit

from .source import SourceDescriptor, SourceValidationError, validate_source


class NetworkPolicyError(ValueError):
    """El destino de red no cumple la política de ALPHA."""


@dataclass(frozen=True)
class ApprovedDestination:
    hostname: str
    port: int
    addresses: tuple[str, ...]


def _is_public_unicast(value: str) -> bool:
    address = ipaddress.ip_address(value)
    return (
        address.is_global
        and not address.is_private
        and not address.is_loopback
        and not address.is_link_local
        and not address.is_multicast
        and not address.is_reserved
        and not address.is_unspecified
    )


def resolve_approved_destination(
    hostname: str,
    allowed_hosts: set[str] | frozenset[str],
    *,
    resolver=socket.getaddrinfo,
) -> ApprovedDestination:
    """Resuelve un host autorizado y rechaza la respuesta completa si hay IP no pública.

    Rechazar respuestas mixtas evita elegir accidentalmente una dirección
    pública cuando el mismo nombre también apunta a una red interna.
    """
    if not isinstance(hostname, str):
        raise NetworkPolicyError("El host debe ser texto.")
    host = hostname.lower().rstrip(".")
    allowed = {item.lower().rstrip(".") for item in allowed_hosts}
    if not host or host not in allowed:
        raise NetworkPolicyError("Host fuera de la lista permitida.")
    try:
        records = resolver(host, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise NetworkPolicyError("No se pudo resolver el host autorizado.") from exc

    addresses: set[str] = set()
    for record in records:
        try:
            address = record[4][0]
            parsed = ipaddress.ip_address(address)
        except (IndexError, TypeError, ValueError) as exc:
            raise NetworkPolicyError("Respuesta DNS inválida.") from exc
        if not _is_public_unicast(str(parsed)):
            raise NetworkPolicyError("DNS devolvió una dirección no pública; conexión bloqueada.")
        addresses.add(str(parsed))
    if not addresses:
        raise NetworkPolicyError("DNS no devolvió direcciones utilizables.")
    return ApprovedDestination(hostname=host, port=443, addresses=tuple(sorted(addresses)))


def validate_redirect_target(
    current: SourceDescriptor,
    candidate_url: str,
    allowed_hosts: set[str] | frozenset[str],
) -> SourceDescriptor:
    """Valida cada redirección como una fuente nueva; no permite degradar HTTPS."""
    try:
        candidate = validate_source(candidate_url, allowed_hosts)
    except SourceValidationError as exc:
        raise NetworkPolicyError("Redirección rechazada por política de fuente.") from exc
    if candidate.host not in {item.lower().rstrip(".") for item in allowed_hosts}:
        raise NetworkPolicyError("Redirección fuera de allowlist.")
    return candidate


def validate_redirect_chain(
    initial: SourceDescriptor,
    redirect_urls: tuple[str, ...],
    allowed_hosts: set[str] | frozenset[str],
    *,
    max_redirects: int = 3,
) -> SourceDescriptor:
    """Valida una cadena previamente observada; no sigue redirecciones."""
    if not isinstance(max_redirects, int) or isinstance(max_redirects, bool) or not 0 <= max_redirects <= 3:
        raise NetworkPolicyError("El máximo de redirecciones debe estar entre 0 y 3.")
    if len(redirect_urls) > max_redirects:
        raise NetworkPolicyError("Se excedió el máximo de redirecciones.")
    current = initial
    for url in redirect_urls:
        current = validate_redirect_target(current, url, allowed_hosts)
    return current
