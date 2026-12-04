"""The recognition backfill: dry-run by default, two fields only, never a guess.

The tool exists because rows staged before the feature carry neither `media_type_detected`
nor `recognition_state`. This test drives it against the real isolated metadata clone, using
a row created through the real upload endpoint and then stripped back to its pre-feature
shape — so the tool is exercised on the same data a deployment would hand it.
"""
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import psycopg2
from psycopg2.extras import RealDictCursor

from datamind import file_uploads
from datamind.agent import _write_dsn
from datamind.api import app
from ingestion import upload_pipeline
import auth_fixtures

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/backfill_upload_recognition.py'
DXF = 'data/cad_demo/development/dev-mm.dxf'
MEASUREMENT = 'data/dimension_demo/development/demo-diameter.json'


def load_backfill():
    spec = importlib.util.spec_from_file_location('backfill_upload_recognition', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class UploadRecognitionBackfillTests(unittest.TestCase):
    def setUp(self):
        self.dsn = _write_dsn()
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.patches = [patch.object(file_uploads, 'ROOT', self.root),
                        patch.object(upload_pipeline, 'ROOT', self.root)]
        for item in self.patches:
            item.start()
        self.addCleanup(self._stop)
        self.admin = TestClient(app, client=('backfill-admin-' + self.root.name, 50000))
        auth_fixtures.login(self.admin, roles=('admin',))
        self.docs = []
        self.addCleanup(self._cleanup)
        self.backfill = load_backfill().backfill

    def _stop(self):
        auth_fixtures.cleanup(self.admin)
        self.admin.close()
        for item in self.patches:
            item.stop()
        self.temp.cleanup()

    def _cleanup(self):
        with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
            for table in ('ingest_jobs', 'document_contract_blocks', 'document_block_relations',
                          'document_block_locators', 'chunks', 'document_blocks'):
                cur.execute(f'DELETE FROM {table} WHERE document_id=ANY(%s)', (self.docs,))
            cur.execute('DELETE FROM document_assets WHERE document_id=ANY(%s)', (self.docs,))

    def staged_upload(self, data, filename):
        response = self.admin.post(
            '/v1/uploads', params={'filename': filename, 'provenance': 'synthetic_demo'},
            content=data, headers={'Content-Type': 'application/octet-stream'})
        self.assertEqual(response.status_code, 201, response.text)
        document_id = upload_pipeline.identities(
            hashlib.sha256(data).hexdigest())['document_id']
        self.docs.append(document_id)
        return document_id

    def strip_recognition(self, document_id):
        """Return the row to its pre-feature shape: no recognition keys at all."""
        with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute('''UPDATE document_assets
                SET quality_detail = quality_detail #- '{upload,recognition_state}'
                                                #- '{upload,media_type_detected}'
                WHERE document_id=%s''', (document_id,))

    def recognition_row(self, document_id):
        with psycopg2.connect(self.dsn) as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute('''SELECT quality_detail->'upload' ? 'recognition_state' AS has_state,
                                  quality_detail->'upload'->>'recognition_state' AS state,
                                  quality_detail->'upload'->>'media_type_detected' AS detected
                FROM document_assets WHERE document_id=%s''', (document_id,))
            return cur.fetchone()

    # ------------------------------------------------------------------ dry run / apply
    def test_a_dry_run_reports_the_work_and_writes_nothing(self):
        document_id = self.staged_upload((ROOT / DXF).read_bytes(), 'dev-mm.dxf')
        self.strip_recognition(document_id)
        before = self.recognition_row(document_id)
        self.assertFalse(before['has_state'])

        report = self.backfill(self.dsn, apply=False)
        self.assertGreaterEqual(report['pending'], 1)
        self.assertEqual(report['updated'], 0, 'a dry run must not write')
        self.assertFalse(self.recognition_row(document_id)['has_state'],
                         'a dry run must leave the row exactly as it was')

    def test_apply_fills_both_fields_and_a_second_run_changes_nothing(self):
        document_id = self.staged_upload((ROOT / DXF).read_bytes(), 'dev-mm.dxf')
        self.strip_recognition(document_id)

        first = self.backfill(self.dsn, apply=True)
        self.assertGreaterEqual(first['updated'], 1)
        row = self.recognition_row(document_id)
        self.assertTrue(row['has_state'])
        self.assertEqual(row['state'], 'matched')
        self.assertEqual(row['detected'], 'image/vnd.dxf')

        second = self.backfill(self.dsn, apply=True)
        self.assertEqual(second['updated'], 0, 'the backfill must be idempotent')
        after = self.recognition_row(document_id)
        self.assertEqual((after['state'], after['detected']),
                         (row['state'], row['detected']))

    def test_only_the_two_recognition_fields_are_touched(self):
        document_id = self.staged_upload((ROOT / MEASUREMENT).read_bytes(), 'demo-diameter.json')
        self.strip_recognition(document_id)
        with psycopg2.connect(self.dsn) as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute('SELECT quality_detail FROM document_assets WHERE document_id=%s',
                        (document_id,))
            before = cur.fetchone()['quality_detail']
        self.backfill(self.dsn, apply=True)
        with psycopg2.connect(self.dsn) as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute('SELECT quality_detail FROM document_assets WHERE document_id=%s',
                        (document_id,))
            after = cur.fetchone()['quality_detail']
        self.assertEqual(set(after), set(before), 'no new top-level key may appear')
        self.assertEqual(set(after['upload']) - {'media_type_detected', 'recognition_state'},
                         set(before['upload']) - {'media_type_detected', 'recognition_state'})
        self.assertEqual(after['upload']['recognition_state'], 'no_signature')

    # ------------------------------------------------------------------ never a guess
    def test_a_missing_source_is_reported_and_left_unknown(self):
        document_id = self.staged_upload((ROOT / DXF).read_bytes(), 'dev-mm.dxf')
        self.strip_recognition(document_id)
        with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute("UPDATE document_assets SET object_uri=%s WHERE document_id=%s",
                        (str(self.root / 'not-staged-anymore.dxf'), document_id))

        report = self.backfill(self.dsn, apply=True)
        self.assertGreaterEqual(report['missing_source'], 1)
        self.assertFalse(self.recognition_row(document_id)['has_state'],
                         'a row without its bytes must stay unknown, not be given a default')


if __name__ == '__main__':
    unittest.main()
