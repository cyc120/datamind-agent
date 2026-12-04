"""Full, filtered, and empty filtered runs have independent publication semantics."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.regression_records import record_run
from scripts.status_sync import ARCHIVE, ROOT, status_line


class StatusDocumentsSyncTest(unittest.TestCase):
    def test_published_rows_match_published_archive(self):
        from datamind.api import app
        saved = json.loads(ARCHIVE.read_text())
        for path in (ROOT/'README.md', ROOT/'PROGRESS.md'):
            text = path.read_text()
            for title, value in [('代码 API', f'**{app.version}**'),
                                 ('最近全量回归', status_line(saved['latest_full'])),
                                 ('最近通过的全量基线', status_line(saved['last_passing_full']))]:
                self.assertEqual(text.splitlines().count(f'| {title} | {value} |'), 1)

    def test_full_then_filtered_and_empty_runs(self):
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            full = dict(scope='full', tests=2, successful=True, skipped=0, ran_at='1')
            red = dict(full, successful=False, ran_at='2')
            record_run(directory, full)
            record_run(directory, dict(full, skipped=1, ran_at='1.5'))
            record_run(directory, red)
            for n in (1, 0):
                filtered = dict(scope='filtered', tests=n, successful=bool(n), ran_at=str(4-n))
                record_run(directory, filtered)
            self.assertEqual(json.loads((directory/'latest_full.json').read_text()), red)
            self.assertEqual(json.loads((directory/'last_passing_full.json').read_text()), full)
            self.assertEqual(json.loads((directory/'latest_filtered.json').read_text()), filtered)
