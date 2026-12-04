"""The upload pipeline's recognition wiring: two answers, kept apart, never guessed.

`datamind.parse_contract` answers *what the bytes are*; this module proves the upload
pipeline records that answer next to the declared (extension-derived) type and keeps both
readable from the list/detail projection. These are pure-function checks — no database and
no worker — so a wiring mistake is caught here instead of only in the isolated suite.
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import HTTPException

from datamind import parse_contract as contract
from ingestion import upload_pipeline as pipeline

PNG = b'\x89PNG\r\n\x1a\n' + bytes(32)
JSON_BYTES = b'{"part_id": "P-1", "diameter_mm": 20.0}'


def staged(directory, name, data):
    path = Path(directory) / name
    path.write_bytes(data)
    return {'type': 'upload', 'name': name, 'suffix': Path(name).suffix,
            'source_path': name, 'absolute_path': str(path),
            'source_sha256': '0' * 64, 'provenance': 'synthetic_demo', 'bytes': len(data)}


def asset_with(upload):
    return {'document_id': 'doc-recognition', 'sha256': 'a' * 64, 'title': 'report.pdf',
            'file_type': 'pdf', 'needs_review': True, 'status': 'parsing',
            'object_uri': '/tmp/report.pdf', 'quality_detail': {'upload': upload}}


COUNTS = {'block_count': 0, 'locator_count': 0, 'chunks': 0, 'contract_blocks': 0,
          'page_shaped': 0}
JOB = {'job_id': 'job-recognition', 'status': 'succeeded', 'created_at': None}


class RecognitionRecordingTests(unittest.TestCase):
    def test_a_signature_that_contradicts_the_suffix_is_recorded_as_a_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            result = pipeline._recognition(staged(directory, 'report.pdf', PNG),
                                           'application/pdf')
        self.assertEqual(result['detected'], 'image/png')
        self.assertEqual(result['declared'], 'application/pdf')
        self.assertEqual(result['state'], contract.RECOGNITION_MISMATCH)

    def test_a_format_without_a_signature_is_not_reported_as_a_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            result = pipeline._recognition(staged(directory, 'record.json', JSON_BYTES),
                                           'application/json')
        self.assertEqual(result['detected'], contract.OCTET_STREAM)
        self.assertEqual(result['state'], contract.RECOGNITION_NO_SIGNATURE)

    def test_an_unreadable_file_is_unreadable_not_silently_absent(self):
        # A file whose type was never verified must not look identical to a verified one.
        result = pipeline._recognition(
            {'name': 'report.pdf', 'suffix': '.pdf', 'source_path': 'missing.pdf',
             'absolute_path': '/nonexistent/definitely-not-here.pdf'},
            'application/pdf')
        self.assertIsNone(result['detected'])
        self.assertEqual(result['state'], contract.RECOGNITION_UNREADABLE)


class ItemProjectionTests(unittest.TestCase):
    def test_both_answers_reach_the_item(self):
        item = pipeline._item(JOB, asset_with({'upload_id': 'upl-1', 'job_id': 'job-1',
                                               'filename': 'report.pdf',
                                               'media_type': 'application/pdf',
                                               'provenance': 'synthetic_demo',
                                               'media_type_detected': 'application/pdf',
                                               'recognition_state': 'matched'}), COUNTS)
        self.assertEqual(item['media_type'], 'application/pdf')
        self.assertEqual(item['media_type_detected'], 'application/pdf')
        self.assertEqual(item['recognition_state'], 'matched')

    def test_a_legacy_row_reports_unknown_instead_of_a_guess(self):
        item = pipeline._item(JOB, asset_with({'upload_id': 'upl-2', 'job_id': 'job-1'}),
                              COUNTS)
        self.assertIsNone(item['media_type_detected'])
        self.assertIsNone(item['recognition_state'])

    def test_the_claim_whitelist_carries_the_recognition_fields(self):
        # `_claim` rebuilds `upload` from an explicit key list; a key missing there would be
        # dropped before the parse transaction writes `quality_detail` back, so the list and
        # detail would silently lose the recognition result after the first parse.
        source = Path(pipeline.__file__).read_text(encoding='utf-8')
        start = source.index('def _claim(')
        end = source.index('\ndef ', start + 1)
        body = source[start:end]
        self.assertIn("'media_type_detected'", body)
        self.assertIn("'recognition_state'", body)


def claim_with(state, declared='application/pdf', detected='application/pdf'):
    return {'suffix': '.docx', 'source_path': 'unused.docx', 'source_sha256': '0' * 64,
            'document_id': 'doc-recognition', 'claim_token': 'token', 'attempt': 1,
            'upload': {'media_type': declared, 'media_type_detected': detected,
                       'recognition_state': state}}


class MismatchDiagnosisTests(unittest.TestCase):
    """A parse that failed because the bytes contradict the suffix must say so.

    `run_parse` is driven here with a patched parser and a patched staged-path resolver, so
    the decision is exercised without a database or a real staged file; everything before the
    parse transaction is the code under test.
    """

    def run_with(self, parser, claim):
        with mock.patch.object(pipeline, '_staged_path', return_value=Path('unused.docx')), \
                mock.patch.dict(pipeline.PARSERS, {'.docx': parser}):
            return pipeline.run_parse(claim, 'postgresql://unused')

    def test_a_generic_failure_on_a_mismatched_file_names_the_mismatch(self):
        def boom(path, claim):
            raise ValueError('the library refused the bytes')

        claim = claim_with('mismatch', 'application/pdf', 'image/png')
        with self.assertRaises(HTTPException) as caught:
            self.run_with(boom, claim)
        self.assertEqual(caught.exception.detail['error_code'],
                         pipeline.MEDIA_MISMATCH_ERROR_CODE)
        self.assertEqual(caught.exception.detail['details']['declared'], 'application/pdf')
        self.assertEqual(caught.exception.detail['details']['detected'], 'image/png')
        self.assertEqual(caught.exception.detail['details']['suffix'], '.docx')

    def test_a_plugin_that_names_its_own_refusal_keeps_that_reason(self):
        def refuses(path, claim):
            raise HTTPException(415, detail={'error_code': pipeline.DWG_ERROR_CODE})

        with self.assertRaises(HTTPException) as caught:
            self.run_with(refuses, claim_with('mismatch', 'image/vnd.dxf', 'image/vnd.dwg'))
        self.assertEqual(caught.exception.detail['error_code'], pipeline.DWG_ERROR_CODE,
                         'a specific refusal must never be replaced by the generic one')

    def test_the_real_plugin_attribution_is_relabelled(self):
        # `invoke_plugin` reports a handler that raised as
        # `PARSE_ADAPTER_UNSUPPORTED / handler_failed`, which is exactly what a mislabeled
        # upload produces (the PDF reader crashes on PNG bytes). Relabelling only the
        # non-HTTPException path would leave this case — the real one — generic.
        def crashed(path, claim):
            raise HTTPException(422, detail={
                'error_code': pipeline.PARSE_ADAPTER_UNSUPPORTED,
                'details': {'subject': 'plugin', 'reason': 'handler_failed',
                            'plugin': 'pdf-native', 'adapter': 'pdf-native'}})

        with self.assertRaises(HTTPException) as caught:
            self.run_with(crashed, claim_with('mismatch', 'application/pdf', 'image/png'))
        self.assertEqual(caught.exception.detail['error_code'],
                         pipeline.MEDIA_MISMATCH_ERROR_CODE)
        self.assertEqual(caught.exception.detail['details']['detected'], 'image/png')

    def test_a_missing_optional_library_is_not_relabelled(self):
        # `library_missing` is an environment fact about the host, not a statement about
        # these bytes; renaming the file would not fix it.
        def missing(path, claim):
            raise HTTPException(422, detail={
                'error_code': pipeline.PARSE_ADAPTER_UNSUPPORTED,
                'details': {'subject': 'plugin', 'reason': 'library_missing',
                            'plugin': 'office-native', 'adapter': 'office-native'}})

        with self.assertRaises(HTTPException) as caught:
            self.run_with(missing, claim_with('mismatch', 'application/pdf', 'image/png'))
        self.assertEqual(caught.exception.detail['error_code'],
                         pipeline.PARSE_ADAPTER_UNSUPPORTED)

    def test_a_plugin_unknown_media_type_refusal_is_not_relabelled(self):
        # `dispatch` raising `PARSE_ADAPTER_UNKNOWN` is the plugin's own stable code.
        def unknown(path, claim):
            raise HTTPException(422, detail={'error_code': 'PARSE_ADAPTER_UNKNOWN'})

        with self.assertRaises(HTTPException) as caught:
            self.run_with(unknown, claim_with('mismatch', 'application/pdf', 'image/png'))
        self.assertEqual(caught.exception.detail['error_code'], 'PARSE_ADAPTER_UNKNOWN')

    def test_a_generic_failure_without_a_mismatch_stays_generic(self):
        def boom(path, claim):
            raise ValueError('the library refused the bytes')

        for state in ('matched', contract.RECOGNITION_NO_SIGNATURE,
                      contract.RECOGNITION_UNREADABLE, contract.RECOGNITION_UNKNOWN, None):
            with self.assertRaises(ValueError, msg=str(state)):
                self.run_with(boom, claim_with(state))

    def test_only_a_recorded_mismatch_produces_the_diagnosis(self):
        self.assertEqual(pipeline.media_mismatch(
            claim_with('mismatch', 'application/pdf', 'image/png')),
            {'declared': 'application/pdf', 'detected': 'image/png'})
        for state in ('matched', contract.RECOGNITION_NO_SIGNATURE,
                      contract.RECOGNITION_UNREADABLE, contract.RECOGNITION_UNKNOWN, None):
            self.assertIsNone(pipeline.media_mismatch(claim_with(state)), state)
        # A legacy claim with no stored record, or no claim at all, reports nothing.
        self.assertIsNone(pipeline.media_mismatch({}))
        self.assertIsNone(pipeline.media_mismatch({'upload': None}))
        self.assertIsNone(pipeline.media_mismatch(None))


if __name__ == '__main__':
    unittest.main()
