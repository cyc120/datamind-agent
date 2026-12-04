"""File-signature recognition: accuracy hardening and the declared/detected split.

The recognition contract has two jobs and they are tested separately here:

* `detect_media_type` must read real bytes correctly — including the shapes that used to be
  misread (a PDF header inside the spec window, a BOM-prefixed DXF) — and must never guess.
  A format whose bytes cannot be established with certainty stays `application/octet-stream`.
* `classify_recognition` must keep "what the name claims" apart from "what the bytes are".
  `application/octet-stream` means *no signature was found*, which is the expected answer for
  JSON and plain text, not a mismatch.
"""
import io
import tempfile
import unittest
import zipfile
from pathlib import Path

from fastapi import HTTPException

from datamind import parse_contract as contract

ROOT = Path(__file__).resolve().parents[1]


def zip_bytes(entries, *, mimetype=None):
    """Build a ZIP in memory; `mimetype` is written first, as ODF/EPUB require."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        if mimetype is not None:
            archive.writestr('mimetype', mimetype)
        for name, text in entries.items():
            archive.writestr(name, text)
    return buffer.getvalue()


class DetectionAccuracyTests(unittest.TestCase):
    def detect(self, data, name='sample.bin'):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / name
            path.write_bytes(data)
            return contract.detect_media_type(path)

    def test_a_pdf_header_inside_the_first_kibibyte_is_a_pdf(self):
        # PDF 32000-1 §7.5.2 only requires the header somewhere in the first 1024 bytes;
        # BOMs, blank lines and transport padding before it are legal.
        for head in (b'%PDF-1.7\n', b'\xef\xbb\xbf%PDF-1.7\n', b'\n\n   %PDF-1.7\n',
                     b'%PDF-1.4\n' + b'%' * 900):
            self.assertEqual(self.detect(head + b'x' * 64), 'application/pdf', head[:16])

    def test_a_pdf_header_beyond_the_window_is_not_guessed(self):
        self.assertEqual(self.detect(b'x' * 1032 + b'%PDF-1.7\n'), contract.OCTET_STREAM)

    def test_a_container_is_not_relabelled_pdf_by_a_decoy_header_inside_it(self):
        # The tolerant PDF window would accept `%PDF-` anywhere in the opening 1024 bytes, so
        # exact leading-byte signatures must win: a ZIP whose entry name contains the string
        # stays a ZIP instead of being reported as a PDF.
        import io
        import zipfile

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as archive:
            archive.writestr('%PDF-1.7 decoy.txt', 'not a pdf')
        self.assertEqual(self.detect(buffer.getvalue()), 'application/zip')

    def test_an_ascii_dxf_tolerates_a_bom_and_crlf(self):
        body = b'0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n'
        for data in (body, b'\xef\xbb\xbf' + body, body.replace(b'\n', b'\r\n')):
            self.assertEqual(self.detect(data), contract.DXF_MEDIA_TYPE, data[:8])

    def test_a_log_line_that_merely_starts_with_zero_is_not_a_drawing(self):
        # The old check asked only whether the first byte was `0`, so text like this was
        # reported as a drawing and handed to the CAD reader.
        text = b'0abc this is a log line\nSECTION: config dump\n' + b'x' * 400
        self.assertEqual(self.detect(text), contract.OCTET_STREAM)

    def test_binary_dxf_and_every_dwg_version_tag_keep_their_signatures(self):
        self.assertEqual(self.detect(b'AutoCAD Binary DXF\r\n\x1a\x00' + bytes(32)),
                         contract.DXF_MEDIA_TYPE)
        for tag in (b'AC1027', b'AC1009', b'AC1.2'):
            self.assertEqual(self.detect(tag + bytes(64)), contract.DWG_MEDIA_TYPE, tag)

    def test_scan_images_and_document_containers_are_recognised(self):
        cases = {
            b'GIF89a' + bytes(32): 'image/gif',
            b'GIF87a' + bytes(32): 'image/gif',
            b'II*\x00' + bytes(32): 'image/tiff',
            b'MM\x00*' + bytes(32): 'image/tiff',
            b'BM' + bytes(4) + bytes(4) + bytes(32): 'image/bmp',
            b'RIFF' + bytes(4) + b'WEBP' + bytes(32): 'image/webp',
            b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + bytes(32): 'application/x-ole-storage',
            b'{\\rtf1\\ansi hi}': 'application/rtf',
        }
        for data, expected in cases.items():
            self.assertEqual(self.detect(data), expected, data[:6])

    def test_a_bare_two_byte_bmp_tag_is_not_enough(self):
        # `BM` followed by text is not a bitmap: the spec's reserved field must be zero, and
        # a two-byte tag on its own would be a guess.
        self.assertEqual(self.detect(b'BM' + b'hello world'), contract.OCTET_STREAM)

    def test_a_zip_container_that_declares_its_type_is_recognised(self):
        # ODF and EPUB state their type in an uncompressed `mimetype` member; OOXML cannot
        # (its three subtypes share one package shape), so both families are checked.
        for declared in ('application/epub+zip',
                         'application/vnd.oasis.opendocument.text',
                         'application/vnd.oasis.opendocument.spreadsheet'):
            data = zip_bytes({'content.xml': '<x/>'}, mimetype=declared)
            self.assertEqual(self.detect(data), declared)

    def test_a_plain_zip_and_an_unknown_mimetype_stay_a_zip(self):
        self.assertEqual(self.detect(zip_bytes({'notes.txt': 'hi'})), 'application/zip')
        self.assertEqual(self.detect(zip_bytes({'a.txt': 'x'}, mimetype='application/x-made-up')),
                         'application/zip')

    def test_an_oversized_mimetype_member_is_not_read(self):
        # The declaration is bounded so a hostile package cannot make the header check
        # unbounded; an unbounded one is not adopted, it stays a plain ZIP.
        data = zip_bytes({'a.txt': 'x'},
                         mimetype='application/epub+zip' + 'x' * (contract._MIMETYPE_MAX_BYTES + 1))
        self.assertEqual(self.detect(data), 'application/zip')

    def test_an_ooxml_package_is_still_told_apart_by_its_main_part(self):
        # A DOCX has no `mimetype`; it must not regress to `application/zip`.
        data = zip_bytes({'word/document.xml': '<w:document/>',
                          '[Content_Types].xml': '<Types/>'})
        self.assertEqual(self.detect(data),
                         'application/vnd.openxmlformats-officedocument.wordprocessingml.document')

    def test_unknown_content_and_an_unreadable_path_are_reported_not_guessed(self):
        self.assertEqual(self.detect(b'# just a comment\n'), contract.OCTET_STREAM)
        self.assertEqual(contract.detect_media_type(ROOT / 'requirements.txt'),
                         contract.OCTET_STREAM)
        with self.assertRaises(HTTPException) as caught:
            contract.detect_media_type(ROOT / 'data' / 'does-not-exist.pdf')
        self.assertEqual(caught.exception.detail['error_code'], 'PARSE_MEDIA_UNREADABLE')


class RecognitionSplitTests(unittest.TestCase):
    def test_a_matching_signature_is_matched(self):
        result = contract.classify_recognition('application/pdf', 'application/pdf')
        self.assertEqual(result['state'], contract.RECOGNITION_MATCHED)
        self.assertEqual(result['detected'], 'application/pdf')
        self.assertEqual(result['declared'], 'application/pdf')

    def test_no_signature_is_not_a_mismatch(self):
        # JSON and plain text have no signature to read. Reporting that as "mismatch" would
        # accuse a correctly labelled file of lying.
        result = contract.classify_recognition('application/json', contract.OCTET_STREAM)
        self.assertEqual(result['state'], contract.RECOGNITION_NO_SIGNATURE)

    def test_a_signature_that_contradicts_the_name_is_a_mismatch(self):
        result = contract.classify_recognition('application/pdf', 'image/png')
        self.assertEqual(result['state'], contract.RECOGNITION_MISMATCH)

    def test_unreadable_and_unknown_are_distinct_states(self):
        self.assertEqual(contract.classify_recognition('application/pdf', None)['state'],
                         contract.RECOGNITION_UNREADABLE)
        self.assertEqual(contract.classify_recognition(None, 'application/pdf')['state'],
                         contract.RECOGNITION_UNKNOWN)

    def test_comparison_is_case_insensitive_and_never_raises(self):
        self.assertEqual(contract.classify_recognition('Application/PDF', 'application/pdf')['state'],
                         contract.RECOGNITION_MATCHED)
        # A declared value that is not a media type must not turn a report into an error.
        self.assertEqual(contract.classify_recognition('not-a-media-type', 'application/pdf')['state'],
                         contract.RECOGNITION_MISMATCH)
        self.assertEqual(contract.classify_recognition('', 'application/pdf')['state'],
                         contract.RECOGNITION_UNKNOWN)

    def test_every_reachable_state_is_a_declared_constant(self):
        states = {
            contract.classify_recognition('application/pdf', 'application/pdf')['state'],
            contract.classify_recognition('application/pdf', 'image/png')['state'],
            contract.classify_recognition('application/json', contract.OCTET_STREAM)['state'],
            contract.classify_recognition('application/pdf', None)['state'],
            contract.classify_recognition(None, 'application/pdf')['state'],
        }
        self.assertTrue(states <= set(contract.RECOGNITION_STATES), states)
        self.assertEqual(len(set(contract.RECOGNITION_STATES)), len(contract.RECOGNITION_STATES),
                         'duplicate recognition state constant')


if __name__ == '__main__':
    unittest.main()
