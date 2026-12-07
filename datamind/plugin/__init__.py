"""Lightweight plugin scope kernel for DataMind (standard library only).

Provides the minimal primitives parser plugins need:
- :class:`Context`: named services (``set``/``get``/``has``), reversible effects
  (``effect``/``dispose``), and scoped plugin loading with rollback on failure (``plugin``);
- :func:`validate_config`: flat declarative config validation with field-path errors;
- Explicit error types (:class:`PluginError`, :class:`ConfigError`,
  :class:`ServiceConflictError`, :class:`ServiceNotFoundError`).
"""
from .context import (
    ConfigError,
    Context,
    PluginError,
    ServiceConflictError,
    ServiceNotFoundError,
    validate_config,
)

__all__ = [
    'ConfigError',
    'Context',
    'PluginError',
    'ServiceConflictError',
    'ServiceNotFoundError',
    'validate_config',
]
