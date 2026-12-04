"""Backfill the signature recognition for uploads staged before it was recorded at enqueue.

The upload pipeline now reads a file's signature when it is staged and stores
``media_type_detected`` / ``recognition_state`` next to the declared (extension-derived)
``media_type``. Rows written before that carry neither field, so their detail honestly says
"unknown" — accurate, but it hides a fact the staged bytes can still answer. This tool
computes the missing fields from the **staged source file** and writes them back.

Four rules, matching the pipeline's own:

1. **dry-run by default** — nothing is written without ``--apply``, and the report says
   exactly what would change;
2. **only those two fields** are touched (``quality_detail.upload.media_type_detected`` and
   ``quality_detail.upload.recognition_state``) — no other key, row or table;
3. **never guesses** — a row whose staged file is gone or unreadable is reported as
   ``missing_source`` / ``unreadable`` and left alone, not filled with a default;
4. **idempotent** — a row that already has ``recognition_state`` is skipped.

Usage::

    .venv/bin/python scripts/backfill_upload_recognition.py           # dry run
    .venv/bin/python scripts/backfill_upload_recognition.py --apply   # write
"""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psycopg2
from psycopg2.extras import Json, RealDictCursor

from datamind import parse_contract
from datamind.agent import _write_dsn
from ingestion import upload_pipeline

CANDIDATES_SQL = '''
    SELECT document_id, file_type, object_uri
    FROM document_assets
    WHERE quality_detail->'upload'->>'upload_id' IS NOT NULL
      AND quality_detail->'upload'->>'recognition_state' IS NULL
    ORDER BY document_id'''

COUNTS_SQL = '''
    SELECT count(*) FILTER (WHERE quality_detail->'upload'->>'upload_id' IS NOT NULL) AS uploads,
           count(*) FILTER (WHERE quality_detail->'upload'->>'upload_id' IS NOT NULL
                              AND quality_detail->'upload'->>'recognition_state'
                                  IS NOT NULL) AS recorded
    FROM document_assets'''

WRITE_SQL = '''
    UPDATE document_assets
    SET quality_detail = jsonb_set(
            jsonb_set(quality_detail, '{upload,media_type_detected}', %s::jsonb),
            '{upload,recognition_state}', %s::jsonb)
    WHERE document_id=%s
      AND quality_detail->'upload'->>'recognition_state' IS NULL'''


def declared_media_type(file_type):
    """The media type the serving plugin declares for a stored ``file_type`` column."""
    return upload_pipeline._media_type_for('.' + str(file_type or '').lower())


def backfill(dsn, *, apply=False):
    """Fill the missing recognition fields; returns a report and writes only when `apply`.

    The registry is bootstrapped here so the declared type matches what an upload of the
    same suffix would record today; a suffix whose plugin is no longer registered is left
    unreadable rather than compared against a type nobody declares.
    """
    upload_pipeline.ensure_loaded()
    upload_pipeline._sync_parsers()
    report = {'uploads': 0, 'already_recorded': 0, 'candidates': 0, 'pending': 0,
              'updated': 0, 'missing_source': 0, 'unreadable': 0, 'unregistered': 0}
    with psycopg2.connect(dsn) as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(COUNTS_SQL)
        counts = cur.fetchone()
        report['uploads'] = int(counts['uploads'])
        report['already_recorded'] = int(counts['recorded'])
        cur.execute(CANDIDATES_SQL)
        candidates = cur.fetchall()
        report['candidates'] = len(candidates)
        for row in candidates:
            declared = declared_media_type(row['file_type'])
            if declared is None:
                report['unregistered'] += 1
                continue
            path = Path(str(row['object_uri'] or ''))
            if not path.is_file():
                report['missing_source'] += 1
                continue
            try:
                detected = parse_contract.detect_media_type(path)
            except Exception:
                report['unreadable'] += 1
                continue
            state = parse_contract.classify_recognition(declared, detected)['state']
            report['pending'] += 1
            if not apply:
                continue
            cur.execute(WRITE_SQL, (Json(detected), Json(state), row['document_id']))
            report['updated'] += cur.rowcount
    return report


def main():
    parser = argparse.ArgumentParser(
        description='回填历史上传的签名识别字段（默认 dry-run，不写库）')
    parser.add_argument('--apply', action='store_true', help='真正写入；默认只报告将要做的改动')
    args = parser.parse_args()
    report = backfill(_write_dsn(), apply=args.apply)
    print('上传行 {uploads}；已记录 {already_recorded}；待处理 {candidates}；'
          '可回填 {pending}；已写入 {updated}；缺少源文件 {missing_source}；'
          '不可读 {unreadable}；后缀无插件 {unregistered}'.format(**report))
    if not args.apply and report['pending']:
        print('这是 dry-run：确认后加 --apply 才会写入。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
