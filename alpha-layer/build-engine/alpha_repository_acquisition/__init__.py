"""Núcleo independiente de validación para adquisición de repositorios en ALPHA OS.

Este paquete no descarga ni ejecuta código. La adquisición real se añadirá detrás
de una política de red y un adaptador de procesos verificados.
"""
from .source import SourceDescriptor, SourceValidationError, validate_source

__all__ = ["SourceDescriptor", "SourceValidationError", "validate_source"]
