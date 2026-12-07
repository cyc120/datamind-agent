"""Plugin kernel tests: services, reversible effects, scoped loading, config validation, and thread safety."""
from __future__ import annotations

import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from datamind.plugin import (
    ConfigError,
    Context,
    PluginError,
    ServiceConflictError,
    ServiceNotFoundError,
    validate_config,
)

SCHEMA = {
    'name': {'type': str, 'required': True},
    'retries': {'type': int, 'default': 2},
    'mode': {'type': str, 'choices': ('strict', 'loose'), 'default': 'strict'},
}


class ServiceTest(unittest.TestCase):
    def test_set_get_has_roundtrip(self):
        ctx = Context()
        value = object()

        dispose = ctx.set('store', value)

        self.assertTrue(ctx.has('store'))
        self.assertIs(ctx.get('store'), value)
        self.assertEqual(ctx.service_names, ('store',))
        dispose()
        self.assertFalse(ctx.has('store'))

    def test_duplicate_service_is_rejected_with_its_name(self):
        ctx = Context()
        ctx.set('store', object())

        with self.assertRaises(ServiceConflictError) as caught:
            ctx.set('store', object())
        self.assertIn('store', str(caught.exception))

    def test_missing_service_error_lists_known_names(self):
        ctx = Context()
        ctx.set('registry', object())

        with self.assertRaises(ServiceNotFoundError) as caught:
            ctx.get('parser')
        message = str(caught.exception)
        self.assertIn('parser', message)
        self.assertIn('registry', message)

    def test_service_can_be_registered_again_after_its_disposer_ran(self):
        ctx = Context()
        ctx.set('store', 'first')()
        ctx.set('store', 'second')
        self.assertEqual(ctx.get('store'), 'second')

    def test_attribute_access_reads_services(self):
        ctx = Context()
        parser = object()
        ctx.set('parser', parser)

        self.assertIs(ctx.parser, parser)
        with self.assertRaises(AttributeError):
            ctx.no_such_service  # noqa: B018

    def test_service_names_require_a_non_empty_string(self):
        ctx = Context()
        with self.assertRaises(TypeError):
            ctx.set('', 1)
        with self.assertRaises(TypeError):
            ctx.set(None, 1)


class EffectTest(unittest.TestCase):
    def test_disposers_run_in_reverse_order(self):
        ctx = Context()
        order = []
        ctx.effect(lambda: order.append(1))
        ctx.effect(lambda: order.append(2))
        ctx.effect(lambda: order.append(3))

        ctx.dispose()

        self.assertEqual(order, [3, 2, 1])
        self.assertTrue(ctx.disposed)

    def test_dispose_is_idempotent(self):
        ctx = Context()
        calls = []
        ctx.effect(lambda: calls.append('ran'))

        ctx.dispose()
        ctx.dispose()

        self.assertEqual(calls, ['ran'])

    def test_effect_on_a_disposed_context_runs_immediately(self):
        ctx = Context()
        ctx.dispose()
        calls = []
        ctx.effect(lambda: calls.append('immediate'))
        self.assertEqual(calls, ['immediate'])

    def test_effect_requires_a_callable(self):
        ctx = Context()
        with self.assertRaises(TypeError):
            ctx.effect('not callable')

    def test_dispose_keeps_unwinding_after_a_failing_disposer(self):
        ctx = Context()
        order = []
        ctx.effect(lambda: order.append('first'))

        def failing():
            order.append('failing')
            raise RuntimeError('cleanup broke')

        ctx.effect(failing)
        ctx.effect(lambda: order.append('last'))

        with self.assertRaises(RuntimeError):
            ctx.dispose()
        self.assertEqual(order, ['last', 'failing', 'first'])


class PluginLoadTest(unittest.TestCase):
    def test_function_object_and_class_plugins(self):
        ctx = Context()
        seen = []

        def fn_plugin(inner, config):
            seen.append(config)
            inner.set('fn', config['v'])

        class ObjPlugin:
            def apply(self, inner, config):
                inner.set('obj', config['v'])

        class ClsPlugin:
            def apply(self, inner, config):
                inner.set('cls', 1)

        h1 = ctx.plugin(fn_plugin, {'v': 10})
        h2 = ctx.plugin(ObjPlugin(), {'v': 20})
        h3 = ctx.plugin(ClsPlugin)

        self.assertEqual(seen, [{'v': 10}])
        self.assertTrue(h1.ready and h2.ready and h3.ready)
        self.assertEqual((ctx.get('fn'), ctx.get('obj'), ctx.get('cls')), (10, 20, 1))
        self.assertEqual(ctx.plugins(), (h1, h2, h3))

    def test_invalid_plugin_shape_and_disposed_parent_are_rejected(self):
        ctx = Context()
        with self.assertRaises(PluginError):
            ctx.plugin(123)
        ctx.dispose()
        with self.assertRaises(PluginError):
            ctx.plugin(lambda inner, cfg: None)

    def test_failed_load_rolls_back_only_its_own_effects(self):
        ctx = Context()
        events = []

        def good(inner, config):
            inner.set('good', 1)

        def bad(inner, config):
            inner.set('bad', 1)
            inner.effect(lambda: events.append('bad-effect'))
            raise RuntimeError('boom')

        ctx.plugin(good)
        with self.assertRaises(RuntimeError):
            ctx.plugin(bad)

        self.assertTrue(ctx.has('good'))
        self.assertFalse(ctx.has('bad'))
        self.assertEqual(events, ['bad-effect'])

    def test_unloading_plugin_and_parent_disposal_clean_up_services(self):
        ctx = Context()
        handle = ctx.plugin(lambda inner, cfg: inner.set('svc', 1))
        self.assertTrue(ctx.has('svc'))

        handle.dispose()
        self.assertFalse(ctx.has('svc'))

        ctx.plugin(lambda inner, cfg: inner.set('child_svc', 2))
        ctx.dispose()
        self.assertFalse(ctx.has('child_svc'))


class ConfigValidationTest(unittest.TestCase):
    def test_defaults_required_types_choices_and_unknowns(self):
        self.assertEqual(
            validate_config(SCHEMA, {'name': 'pdf'}),
            {'name': 'pdf', 'retries': 2, 'mode': 'strict'},
        )
        with self.assertRaises(ConfigError) as missing:
            validate_config(SCHEMA, {})
        self.assertEqual(missing.exception.path, 'config.name')

        with self.assertRaises(ConfigError) as bad_type:
            validate_config(SCHEMA, {'name': 'pdf', 'retries': True})
        self.assertEqual(bad_type.exception.path, 'config.retries')

        with self.assertRaises(ConfigError) as bad_choice:
            validate_config(SCHEMA, {'name': 'pdf', 'mode': 'wild'})
        self.assertEqual(bad_choice.exception.path, 'config.mode')

        with self.assertRaises(ConfigError) as unknown:
            validate_config(SCHEMA, {'name': 'pdf', 'extra': 1}, path='plugin.pdf')
        self.assertEqual(unknown.exception.path, 'plugin.pdf.extra')

    def test_without_schema_config_passes_through_as_copy(self):
        source = {'a': 1}
        result = validate_config(None, source)
        self.assertEqual(result, {'a': 1})
        self.assertIsNot(result, source)
        self.assertEqual(validate_config(None, None), {})

    def test_plugin_config_schema_and_override(self):
        ctx = Context()

        class StrictPlugin:
            config_schema = SCHEMA

            def apply(self, inner, config):
                inner.set('cfg', config)

        with self.assertRaises(ConfigError):
            ctx.plugin(StrictPlugin, {})

        ctx.plugin(StrictPlugin, {'name': 'ok'})
        self.assertEqual(ctx.get('cfg'), {'name': 'ok', 'retries': 2, 'mode': 'strict'})


class SharedStateThreadSafetyTest(unittest.TestCase):
    def test_sibling_contexts_cannot_both_register_the_same_service(self):
        workers = 8
        rounds = 50
        failures = []
        previous_interval = sys.getswitchinterval()
        sys.setswitchinterval(1e-6)
        try:
            for round_index in range(rounds):
                root = Context()
                siblings = tuple(Context(parent=root) for _ in range(workers))
                barrier = threading.Barrier(workers, timeout=10)
                winners = []
                conflicts = []

                def register(inner, name=f'svc-{round_index}'):
                    barrier.wait()
                    try:
                        inner.set(name, inner)
                    except ServiceConflictError:
                        conflicts.append(inner)
                    else:
                        winners.append(inner)

                threads = [threading.Thread(target=register, args=(inner,)) for inner in siblings]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(timeout=10)
                if len(winners) != 1 or len(conflicts) != workers - 1:
                    failures.append((round_index, len(winners), len(conflicts)))
        finally:
            sys.setswitchinterval(previous_interval)
        self.assertEqual(failures, [])

    def test_a_service_registered_on_one_sibling_is_visible_to_the_others(self):
        root = Context()
        first = Context(parent=root)
        second = Context(parent=root)

        first.set('shared', 'value')

        self.assertEqual(second.get('shared'), 'value')
        self.assertEqual(second.service_names, ('shared',))
        with self.assertRaises(ServiceConflictError):
            second.set('shared', 'other')
        self.assertEqual(root.get('shared'), 'value')


if __name__ == '__main__':
    unittest.main()
