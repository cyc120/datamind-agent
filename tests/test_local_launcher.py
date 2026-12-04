"""Startup order, identity selection, and reuse of a running API."""
from argparse import Namespace
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from scripts import start_api_background as launcher


class LocalLauncherTest(unittest.TestCase):
    def check(self, health, *, host='127.0.0.1', token='', upload=True, running=False):
        args = Namespace(host=host, no_upload_worker=not upload, no_wiki_worker=False)
        events = []
        calls = {}
        def spawn(directory, name, argv, owned):
            events.append(name)
            calls[name] = argv
            owned[name] = Mock()
            owned[name].poll.return_value = None
            return owned[name]

        def ready(bind_host):
            self.assertEqual(bind_host, host)
            value = next(health)
            events.append(('ready', value))
            return value

        with patch.object(launcher, 'ready', ready), patch.object(launcher, 'spawn', spawn), \
             patch.object(launcher, 'live_worker', return_value=running), \
             patch.object(launcher.time, 'sleep'), patch.dict(os.environ, DATAMIND_WIKI_WORKER_SESSION=token):
            launcher.ensure_services(Path('.'), args, {})
        return events, calls

    def test_no_worker_starts_until_api_ready(self):
        events, calls = self.check(iter([False, False, True]))
        self.assertEqual(events, [('ready', False), 'server', ('ready', False), ('ready', True),
                                  'upload_worker', 'wiki_build_worker'])
        self.assertIn('--demo-identity', calls['wiki_build_worker'])

    def test_online_api_heals_missing_workers_and_respects_mode_and_identity(self):
        for host, token in [('127.0.0.1', 'explicit-session'), ('0.0.0.0', '')]:
            events, calls = self.check(iter([True]), host=host, token=token, upload=False)
            self.assertEqual(events, [('ready', True), 'wiki_build_worker'])
            self.assertIn('--no-demo-identity', calls['wiki_build_worker'])
            self.assertNotIn('explicit-session', calls['wiki_build_worker'])

    def test_existing_workers_are_reused(self):
        self.assertEqual(self.check(iter([True]), running=True)[1], {})
