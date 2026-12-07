"""Lightweight plugin context: shared services, reversible effects, and scoped loading.

Standard library only (no application or third-party imports). Each loaded plugin runs
in a child :class:`Context` sharing the root service table while owning its own
disposer stack, so a failed load rolls back only its own registrations and unloading a
plugin cleanly frees the services/effects it registered.
"""
from __future__ import annotations

import inspect
import threading
from typing import Any, Callable, Mapping

__all__ = [
    'ConfigError',
    'Context',
    'PluginError',
    'ServiceConflictError',
    'ServiceNotFoundError',
    'validate_config',
]

_MISSING = object()


class PluginError(Exception):
    """Base class for plugin kernel failures."""


class ServiceConflictError(PluginError):
    """A service name is already taken; the existing service must be disposed first."""


class ServiceNotFoundError(PluginError):
    """A service was requested that no context has registered."""


class ConfigError(PluginError):
    """A plugin config violates its declarative schema; ``path`` names the field."""

    def __init__(self, path: str, reason: str) -> None:
        self.path = path
        self.reason = reason
        super().__init__(f'{path}: {reason}')


class Context:
    """A plugin scope: shared services, reversible effects, and child plugins."""

    def __init__(self, parent: 'Context | None' = None) -> None:
        self._parent = parent
        self._lock = threading.RLock()
        self._disposers: list[Callable[[], Any]] = []
        self._plugins: list['Context'] = []
        self._disposed = False
        if parent is None:
            self._root: Context = self
            self._state_lock = threading.RLock()
            self._services: dict[str, Any] = {}
            self._ready = True
        else:
            self._root = parent._root
            self._state_lock = parent._state_lock
            self._services = parent._services
            self._ready = False
            with parent._lock:
                parent._plugins.append(self)

    # -- introspection ---------------------------------------------------------

    @property
    def parent(self) -> 'Context | None':
        return self._parent

    @property
    def ready(self) -> bool:
        with self._lock:
            return self._ready

    @property
    def disposed(self) -> bool:
        return self._disposed

    @property
    def service_names(self) -> tuple[str, ...]:
        with self._state_lock:
            return tuple(self._services)

    def plugins(self) -> tuple['Context', ...]:
        with self._lock:
            return tuple(self._plugins)

    # -- services --------------------------------------------------------------

    def set(self, name: str, value: Any) -> Callable[[], None]:
        """Register ``value`` as service ``name``; returns the disposer that removes it."""
        _require_service_name(name)
        with self._state_lock:
            existing = self._services.get(name, _MISSING)
            if existing is not _MISSING:
                raise ServiceConflictError(
                    f'service {name!r} is already registered as {existing!r}; '
                    'dispose the existing registration before replacing it'
                )
            self._services[name] = value

        def dispose() -> None:
            with self._state_lock:
                if self._services.get(name, _MISSING) is value:
                    del self._services[name]

        self.effect(dispose)
        return dispose

    def get(self, name: str) -> Any:
        """Return the service registered as ``name`` or raise :class:`ServiceNotFoundError`."""
        with self._state_lock:
            try:
                return self._services[name]
            except KeyError:
                known = ', '.join(sorted(self._services)) or 'none'
                raise ServiceNotFoundError(
                    f'service {name!r} is not registered; registered services: {known}'
                ) from None

    def has(self, name: str) -> bool:
        with self._state_lock:
            return name in self._services

    # -- effects & disposal ----------------------------------------------------

    def effect(self, disposer: Callable[[], Any]) -> Callable[[], Any]:
        """Record ``disposer`` to run in reverse order on :meth:`dispose`."""
        if not callable(disposer):
            raise TypeError(f'effect() expects a callable disposer, got {type(disposer).__name__}')
        with self._lock:
            disposed = self._disposed
            if not disposed:
                self._disposers.append(disposer)
        if disposed:
            disposer()
        return disposer

    def dispose(self) -> None:
        """Unwind loaded child plugins first, then this context's effects in reverse order."""
        with self._lock:
            if self._disposed:
                return
            self._disposed = True
            children = list(self._plugins)
            self._plugins.clear()
            disposers = list(self._disposers)
            self._disposers.clear()

        parent = self._parent
        if parent is not None:
            with parent._lock:
                if self in parent._plugins:
                    parent._plugins.remove(self)

        errors: list[BaseException] = []
        for child in reversed(children):
            try:
                child.dispose()
            except BaseException as exc:
                errors.append(exc)
        for disposer in reversed(disposers):
            try:
                disposer()
            except BaseException as exc:
                errors.append(exc)
        if errors:
            raise errors[0]

    # -- scoped plugin loading -------------------------------------------------

    def plugin(
        self,
        plugin: Any,
        config: Any = None,
        *,
        schema: Mapping[str, Any] | None = None,
    ) -> 'Context':
        """Apply ``plugin`` on a fresh child context, rolling back its effects on failure."""
        if self._disposed:
            raise PluginError('this context is disposed; a plugin can no longer be loaded into it')
        applier, declared_schema = _resolve_plugin(plugin)
        validated = validate_config(schema if schema is not None else declared_schema, config)

        child = Context(parent=self)
        try:
            applier(child, validated)
        except BaseException:
            _dispose_quietly(child)
            raise

        with self._lock:
            parent_disposed = self._disposed
        if not parent_disposed:
            with child._lock:
                child._ready = True
        if parent_disposed:
            _dispose_quietly(child)
            raise PluginError('the parent context was disposed while the plugin was loading')
        return child

    # -- attribute access ------------------------------------------------------

    def __getattr__(self, name: str) -> Any:
        if name.startswith('_'):
            raise AttributeError(name)
        try:
            return self.get(name)
        except ServiceNotFoundError as exc:
            raise AttributeError(str(exc)) from None


def _dispose_quietly(ctx: Context) -> None:
    try:
        ctx.dispose()
    except BaseException:  # noqa: BLE001
        pass


def _plugin_name(plugin: Any) -> str:
    return getattr(plugin, '__name__', None) or type(plugin).__name__


def _resolve_plugin(plugin: Any) -> tuple[Callable[..., Any], Mapping[str, Any] | None]:
    if inspect.isclass(plugin):
        try:
            plugin = plugin()
        except TypeError as exc:
            raise PluginError(
                f'plugin class {plugin.__name__} must be instantiable without arguments: {exc}'
            ) from exc
    applier = getattr(plugin, 'apply', None)
    if not callable(applier):
        if callable(plugin):
            applier = plugin
        else:
            raise PluginError(
                f'plugin {plugin!r} must be a callable apply(ctx, config), an object with '
                'apply(ctx, config), or a class exposing apply'
            )
    schema = getattr(plugin, 'config_schema', None)
    if schema is not None and not isinstance(schema, Mapping):
        raise PluginError(
            f'plugin {_plugin_name(plugin)!r} declares config_schema as '
            f'{type(schema).__name__}; it must be a mapping'
        )
    return applier, schema


def _require_service_name(name: Any) -> None:
    if not isinstance(name, str) or not name:
        raise TypeError(f'service name must be a non-empty string, got {name!r}')


# -- config validation ---------------------------------------------------------

def validate_config(
    schema: Mapping[str, Any] | None,
    config: Any = None,
    *,
    path: str = 'config',
) -> dict[str, Any]:
    """Validate ``config`` against a flat declarative ``schema`` and return the resolved dict."""
    if schema is None:
        if config is None:
            return {}
        if not isinstance(config, Mapping):
            raise ConfigError(path, f'expects an object, got {type(config).__name__}')
        return dict(config)
    if not isinstance(schema, Mapping):
        raise ConfigError(path, f'schema must be a mapping, got {type(schema).__name__}')
    if config is None:
        config = {}
    if not isinstance(config, Mapping):
        raise ConfigError(path, f'expects an object, got {type(config).__name__}')

    resolved: dict[str, Any] = {}
    for field, spec in schema.items():
        field_path = f'{path}.{field}'
        if spec is None:
            spec = {}
        if not isinstance(spec, Mapping):
            raise ConfigError(field_path, f'field schema must be a mapping, got {type(spec).__name__}')
        if field in config:
            value = config[field]
        elif 'default' in spec:
            value = spec['default']
        elif spec.get('required'):
            raise ConfigError(field_path, 'is required')
        else:
            continue
        expected = spec.get('type')
        if expected is not None and not _matches_type(value, expected):
            raise ConfigError(
                field_path, f'expected {_type_label(expected)}, got {type(value).__name__}'
            )
        choices = spec.get('choices')
        if choices is not None and value not in choices:
            raise ConfigError(field_path, f'expected one of {list(choices)!r}, got {value!r}')
        resolved[field] = value

    for field in config:
        if field not in schema:
            raise ConfigError(f'{path}.{field}', 'is not a known field')
    return resolved


def _matches_type(value: Any, expected: Any) -> bool:
    if isinstance(expected, tuple):
        return any(_matches_type(value, candidate) for candidate in expected)
    if not isinstance(expected, type):
        return False
    if expected is bool:
        return isinstance(value, bool)
    if expected is int:
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, expected)


def _type_label(expected: Any) -> str:
    if isinstance(expected, tuple):
        return ' or '.join(_type_label(candidate) for candidate in expected)
    return getattr(expected, '__name__', repr(expected))
