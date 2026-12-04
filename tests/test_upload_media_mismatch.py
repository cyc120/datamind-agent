"""End-to-end recognition through the real upload API: declared vs detected, three states.

Rounds 1–2 tested the pieces (signature sniffing, the classifier, the projection). This file
drives the **real** `POST /v1/uploads` → worker → `GET /v1/uploads/{id}` path for the three
states a file can be in, because the promise the feature makes is a property of that path:

* a clean DXF is `matched` (the bytes really are what the suffix declared);
* a measurement JSON is `no_signature` (there is no signature to read — and that is **not**
  a mismatch);
* a PNG named `.pdf` is `mismatch`, fails with the named reason `UPLOAD_MEDIA_MISMATCH`, and
  still reports **both** types on the detail row that failed.

The last case is also the regression that matters most: the recognition record is written at
enqueue, before the parse, and a failed parse must not wipe it.
"""
import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import psycopg2

from datamind import file_uploads
from datamind.agent import _write_dsn
from datamind.api import app
from ingestion import upload_pipeline
import auth_fixtures

ROOT = Path(__file__).resolve().parents[1]
DXF = 'data/cad_demo/development/dev-mm.dxf'
MEASUREMENT = 'data/dimension_demo/development/demo-diameter.json'
PNG = b'\x89PNG\r\n\x1a\n' + bytes(128)


class UploadMediaMismatchTests(unittest.TestCase):
    def setUp(self):
        self.dsn = _write_dsn()
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.patches = [patch.object(file_uploads, 'ROOT', self.root),
                        patch.object(upload_pipeline, 'ROOT', self.root)]
        for item in self.patches:
            item.start()
        self.addCleanup(self._stop)
        self.admin = TestClient(app, client=('recognition-admin-' + self.root.name, 50000))
        auth_fixtures.login(self.admin, roles=('admin',))
        self.uploads = []
        self.docs = []
        self.addCleanup(self._cleanup)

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

    def upload(self, data, filename):
        response = self.admin.post(
            '/v1/uploads', params={'filename': filename, 'provenance': 'synthetic_demo'},
            content=data, headers={'Content-Type': 'application/octet-stream'})
        self.assertEqual(response.status_code, 201, response.text)
        body = response.json()
        self.uploads.append(body['upload_id'])
        self.docs.append(upload_pipeline.identities(
            hashlib.sha256(data).hexdigest())['document_id'])
        return body['upload_id'], body

    def drain(self, upload_id):
        return upload_pipeline.drain(self.dsn, upload_id, in_process=True)

    def detail(self, upload_id):
        response = self.admin.get('/v1/uploads/' + upload_id)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    # ------------------------------------------------------------------ the three states
    def test_a_clean_dxf_is_recorded_as_matched(self):
        upload_id, created = self.upload((ROOT / DXF).read_bytes(), 'dev-mm.dxf')
        # The upload response already carries the signature answer, before any parse wave.
        self.assertEqual(created['media_type_detected'], 'image/vnd.dxf')
        self.assertEqual(created['recognition_state'], 'matched')
        self.drain(upload_id)
        detail = self.detail(upload_id)
        self.assertNotEqual(detail['status'], 'failed', detail['error_code'])
        self.assertEqual(detail['media_type'], 'image/vnd.dxf')
        self.assertEqual(detail['media_type_detected'], 'image/vnd.dxf')
        self.assertEqual(detail['recognition_state'], 'matched')
        self.assertIsNone(detail['error_code'])

    def test_a_measurement_json_is_no_signature_not_a_mismatch(self):
        upload_id, created = self.upload((ROOT / MEASUREMENT).read_bytes(), 'demo-diameter.json')
        self.assertEqual(created['media_type_detected'], 'application/octet-stream')
        self.assertEqual(created['recognition_state'], 'no_signature')
        self.drain(upload_id)
        detail = self.detail(upload_id)
        self.assertNotEqual(detail['status'], 'failed', detail['error_code'])
        self.assertEqual(detail['media_type'], 'application/json')
        self.assertEqual(detail['media_type_detected'], 'application/octet-stream')
        self.assertEqual(detail['recognition_state'], 'no_signature',
                         'a format with no signature to read is not a contradiction')

    def test_a_mislabeled_file_is_flagged_at_upload_time_and_fails_with_the_named_reason(self):
        upload_id, created = self.upload(PNG, 'report.pdf')
        # The contradiction is visible in the *upload response*, not only after a failed wave.
        self.assertEqual(created['media_type'], 'application/pdf')
        self.assertEqual(created['media_type_detected'], 'image/png')
        self.assertEqual(created['recognition_state'], 'mismatch')

        # The recognition answer also exists on the queued detail, written at enqueue.
        queued = self.detail(upload_id)
        self.assertEqual(queued['status'], 'queued')
        self.assertEqual(queued['media_type'], 'application/pdf')
        self.assertEqual(queued['media_type_detected'], 'image/png')
        self.assertEqual(queued['recognition_state'], 'mismatch')

        self.drain(upload_id)
        detail = self.detail(upload_id)
        self.assertEqual(detail['status'], 'failed')
        self.assertEqual(detail['error_code'], upload_pipeline.MEDIA_MISMATCH_ERROR_CODE)
        # A failed parse must not wipe the record that explains the failure.
        self.assertEqual(detail['media_type'], 'application/pdf')
        self.assertEqual(detail['media_type_detected'], 'image/png')
        self.assertEqual(detail['recognition_state'], 'mismatch')
        # The failed document is not published and cannot be approved.
        self.assertFalse(detail['searchable'])
        self.assertNotIn(detail['document_id'], {
            row['document_id'] for row in self.admin.get('/v1/documents').json()['documents']})

    def test_the_diagnosis_does_not_replace_a_plugin_specific_refusal(self):
        # A DWG named `.dxf` has its own documented refusal; the generic name must not win.
        upload_id, _created = self.upload(b'AC1027' + bytes(256), 'drawing.dxf')
        self.drain(upload_id)
        detail = self.detail(upload_id)
        self.assertEqual(detail['status'], 'failed')
        self.assertEqual(detail['error_code'], upload_pipeline.DWG_ERROR_CODE)
        self.assertEqual(detail['media_type_detected'], 'image/vnd.dwg')
        self.assertEqual(detail['recognition_state'], 'mismatch')


if __name__ == '__main__':
    unittest.main()
