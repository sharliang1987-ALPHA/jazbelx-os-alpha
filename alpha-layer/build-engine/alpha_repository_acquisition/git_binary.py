"""Resolución y verificación del ejecutable Git sin búsquedas implícitas en PATH.

Este módulo no ejecuta Git. La invocación se añadirá únicamente mediante un
adaptador de procesos aprobado y supervisado por el runtime nativo de ALPHA.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import stat


class GitBinaryError(ValueError):
    """El binario Git no satisface los requisitos de confianza."""


@dataclass(frozen=True)
class VerifiedGitBinary:
    path: Path
    sha256: str
    size: int


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_git_binary(configured_path: str, expected_sha256: str) -> VerifiedGitBinary:
    """Verifica ruta absoluta, archivo regular, permisos y hash esperado.

    No acepta nombres simples ni resuelve ejecutables mediante PATH. Se
    rechazan enlaces simbólicos para evitar sustituciones triviales de ruta.
    """
    if not isinstance(configured_path, str) or not configured_path:
        raise GitBinaryError("Debe configurarse una ruta explícita para Git.")
    candidate = Path(configured_path)
    if not candidate.is_absolute():
        raise GitBinaryError("La ruta de Git debe ser absoluta.")
    if (
        not isinstance(expected_sha256, str)
        or len(expected_sha256) != 64
        or any(char not in "0123456789abcdef" for char in expected_sha256)
    ):
        raise GitBinaryError("El SHA-256 esperado debe contener 64 caracteres hexadecimales minúsculos.")

    try:
        metadata = candidate.lstat()
    except OSError as exc:
        raise GitBinaryError("No se pudo inspeccionar el ejecutable Git configurado.") from exc
    if stat.S_ISLNK(metadata.st_mode):
        raise GitBinaryError("No se permiten enlaces simbólicos para el ejecutable Git.")
    if not stat.S_ISREG(metadata.st_mode):
        raise GitBinaryError("La ruta configurada no es un archivo regular.")
    if not metadata.st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH):
        raise GitBinaryError("El archivo Git no tiene permiso de ejecución.")
    if metadata.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise GitBinaryError("El ejecutable Git no puede ser modificable por grupo u otros.")
    if metadata.st_uid not in (0, os.geteuid()):
        raise GitBinaryError("El propietario del ejecutable Git no es confiable.")

    try:
        actual_sha256 = _sha256_file(candidate)
    except OSError as exc:
        raise GitBinaryError("No se pudo calcular el hash del ejecutable Git.") from exc
    if actual_sha256 != expected_sha256:
        raise GitBinaryError("El SHA-256 del ejecutable Git no coincide con el registro.")

    return VerifiedGitBinary(candidate, actual_sha256, metadata.st_size)
