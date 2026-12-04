"""Index interruption fencing against a disposable PostgreSQL database only.

The database has a random name and contains only the miniature schema and rows created
here. No real upload or content-addressed record is touched.
"""
import concurrent.futures
import json
import threading
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import psycopg2
from psycopg2 import sql
from psycopg2.extras import Json
from fastapi import HTTPException

from ingestion import upload_index, upload_pipeline as pipeline


ADMIN_DSN = 'host=127.0.0.1 port=5432 dbname=postgres user=postgres password=datamind_dev connect_timeout=2'


class IndexInterruptionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.admin = psycopg2.connect(ADMIN_DSN)
            cls.admin.autocommit = True
        except psycopg2.Error:
            raise unittest.SkipTest('local PostgreSQL administrator unavailable')
        cls.name = 'test_index_' + uuid.uuid4().hex
        try:
            with cls.admin.cursor() as cur:
                cur.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(cls.name)))
        except psycopg2.Error:
            cls.admin.close()
            raise unittest.SkipTest('cannot create disposable test database')
        cls.dsn = f'host=127.0.0.1 port=5432 dbname={cls.name} user=postgres password=datamind_dev'
        try:
            with psycopg2.connect(cls.dsn) as conn, conn.cursor() as cur:
                cur.execute('''CREATE TABLE document_assets (
                    document_id text PRIMARY KEY, title text, file_type text, sha256 text,
                    object_uri text, collection text, parser_version text, page_count int,
                    status text, needs_review boolean, quality_detail jsonb);
                    CREATE TABLE ingest_jobs (job_id text PRIMARY KEY, document_id text,
                    status text, error text, created_at timestamptz DEFAULT now(),
                    started_at timestamptz, finished_at timestamptz,
                    -- `listing()` filters on it; the miniature schema mirrors the columns the
                    -- list projection actually reads, not a subset that makes it look fine.
                    job_type text);
                    CREATE TABLE ingest_job_claims (job_id text PRIMARY KEY, claim_token text,
                    attempt int);
                    CREATE TABLE document_contract_blocks (document_id text);
                    CREATE TABLE document_block_locators (document_id text);
                    CREATE TABLE chunks (document_id text);
                    -- `listing()` also reads the worker heartbeat from the lease table.
                    CREATE TABLE task_leases (name text PRIMARY KEY,
                    renewed_at timestamptz DEFAULT now());''')
        except Exception:
            with cls.admin.cursor() as cur:
                cur.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(cls.name)))
            cls.admin.close()
            raise

    @classmethod
    def tearDownClass(cls):
        with cls.admin.cursor() as cur:
            cur.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(cls.name)))
        cls.admin.close()

    def setUp(self):
        self.upload_id = 'upl-' + uuid.uuid4().hex + '0' * 8
        self.job_id = pipeline.job_id_for(self.upload_id)
        self.doc_id = 'doc-' + uuid.uuid4().hex
        self.claim = {'job_id': self.job_id, 'document_id': self.doc_id,
                      'claim_token': 'closed-token', 'attempt': 1}
        self.quality = {'upload': {'upload_id': self.upload_id, 'job_id': self.job_id,
                                   'filename': 'sample.pdf', 'media_type': 'application/pdf'},
                        'analysis': {'parse_status': 'parsed'},
                        'index': {'index_state': 'pending', 'attempt': 1,
                                  'chunk_count': 0, 'error_code': None}}
        with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute('''INSERT INTO document_assets VALUES (%s,'sample.pdf','pdf',%s,'test',
                'demo_kb','test',1,'parsed',true,%s)''', (self.doc_id, 'a' * 64, Json(self.quality)))
            cur.execute('''INSERT INTO ingest_jobs(job_id,document_id,status,job_type)
                VALUES (%s,%s,%s,'upload_parse')''',
                        (self.job_id, self.doc_id, 'succeeded'))
            cur.execute('INSERT INTO ingest_job_claims VALUES (%s,NULL,1)', (self.job_id,))
            # A previous successful upload left a chunk: it is not this attempt's index.
            cur.execute('INSERT INTO chunks VALUES (%s)', (self.doc_id,))
            cur.execute('INSERT INTO document_contract_blocks VALUES (%s)', (self.doc_id,))

    def asset(self):
        with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute('SELECT status,needs_review,quality_detail FROM document_assets WHERE document_id=%s',
                        (self.doc_id,))
            return cur.fetchone()

    def approve(self):
        actor = {'user_id': 'test', 'display_name': 'test', 'roles': ['admin']}
        with patch.object(pipeline, 'lock_identity', return_value=actor):
            return pipeline.approve(self.upload_id, self.dsn, actor)

    def test_timeout_after_commit_reports_failure_and_does_not_publish_old_chunks(self):
        with self.assertRaises(HTTPException) as caught:
            self.approve()
        self.assertEqual(caught.exception.detail['error_code'], 'UPLOAD_INDEX_IN_PROGRESS')
        self.assertEqual(pipeline.detail(self.upload_id, self.dsn)['vector_index'], 'pending')
        # 列表项也必须带着这个事实：只有详情能看出「正在建立」时，刷新过的列表仍会给出
        # 一个必然被 409 拒绝的「复核通过」，并把 pending 误读成「建索引失败」。
        listed = pipeline.listing(self.dsn)
        row = next(item for item in listed['uploads'] if item['upload_id'] == self.upload_id)
        self.assertEqual(row['vector_index'], 'pending')
        self.assertFalse(row['searchable'])
        timeout = {'status': 'timeout', 'deadline_seconds': 1, 'elapsed_ms': 1000}
        with patch.object(pipeline.task_budget, 'run_bounded', return_value=timeout):
            result = pipeline._execute(self.dsn, self.claim, deadline_s=1)
        self.assertEqual(result['outcome'], 'succeeded')
        self.assertEqual(result['error_code'], 'UPLOAD_INDEX_TIMEOUT')
        detail = pipeline.detail(self.upload_id, self.dsn)
        self.assertEqual(detail['status'], 'succeeded')
        self.assertEqual(detail['vector_index'], 'failed')
        self.assertEqual(detail['index_error_code'], 'UPLOAD_INDEX_TIMEOUT')
        self.assertEqual(detail['chunk_count'], 1)  # the old row is counted honestly
        approved = self.approve()
        self.assertFalse(approved['searchable'])
        self.assertFalse(approved['indexed'])
        self.assertEqual(self.asset()[0], 'parsed')

    def test_deferred_new_index_cannot_publish_previous_generation_chunks(self):
        quality = dict(self.quality, index={'index_state': 'deferred', 'attempt': 1,
                                           'chunk_count': 0, 'error_code': None})
        with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute('UPDATE document_assets SET quality_detail=%s WHERE document_id=%s',
                        (Json(quality), self.doc_id))
        detail = pipeline.detail(self.upload_id, self.dsn)
        self.assertEqual(detail['vector_index'], 'deferred')
        self.assertEqual(detail['chunk_count'], 1)
        self.assertFalse(self.approve()['searchable'])
        self.assertEqual(self.asset()[0], 'parsed')

    def test_interruption_cannot_overwrite_new_attempt_or_completed_report(self):
        with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute('UPDATE ingest_job_claims SET attempt=2 WHERE job_id=%s', (self.job_id,))
        self.assertIsNone(pipeline._record_index_interrupted(self.dsn, self.claim, 'UPLOAD_INDEX_TIMEOUT'))
        self.assertEqual(self.asset()[2]['index']['index_state'], 'pending')
        with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute('UPDATE ingest_job_claims SET attempt=1 WHERE job_id=%s', (self.job_id,))
            done = dict(self.quality, index={'index_state': 'embedded', 'attempt': 1, 'chunk_count': 1})
            cur.execute('UPDATE document_assets SET quality_detail=%s WHERE document_id=%s',
                        (Json(done), self.doc_id))
        self.assertIsNone(pipeline._record_index_interrupted(self.dsn, self.claim, 'UPLOAD_INDEX_TIMEOUT'))
        self.assertEqual(self.asset()[2]['index']['index_state'], 'embedded')

    def test_queued_reupload_wins_against_blocked_old_timeout(self):
        locked = psycopg2.connect(self.dsn)
        self.addCleanup(locked.close)
        with locked.cursor() as cur, concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            cur.execute('SELECT job_id FROM ingest_jobs WHERE job_id=%s FOR UPDATE', (self.job_id,))
            started = threading.Event()
            def old_timeout():
                started.set()
                return pipeline._record_index_interrupted(self.dsn, self.claim, 'UPLOAD_INDEX_TIMEOUT')
            future = pool.submit(old_timeout)
            self.assertTrue(started.wait(2))
            cur.execute("UPDATE ingest_jobs SET status='queued' WHERE job_id=%s", (self.job_id,))
            new_quality = {'upload': self.quality['upload'], 'new_upload': True}
            cur.execute('UPDATE document_assets SET quality_detail=%s WHERE document_id=%s',
                        (Json(new_quality), self.doc_id))
            locked.commit()
            self.assertIsNone(future.result(timeout=5))
        self.assertEqual(self.asset()[2], new_quality)

    def test_reupload_asset_then_job_lock_order_does_not_deadlock_timeout_report(self):
        locked = psycopg2.connect(self.dsn)
        self.addCleanup(locked.close)
        new_quality = {'upload': self.quality['upload'], 'new_upload': True}
        encountered_lock = threading.Event()
        real_lock = pipeline._lock_pending_index
        def observe_lock(*args):
            try:
                return real_lock(*args)
            except psycopg2.errors.LockNotAvailable:
                encountered_lock.set()
                raise
        with locked.cursor() as cur, concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool, \
                patch.object(pipeline, '_lock_pending_index', side_effect=observe_lock):
            cur.execute('SELECT document_id FROM document_assets WHERE document_id=%s FOR UPDATE', (self.doc_id,))
            future = pool.submit(pipeline._record_index_interrupted, self.dsn, self.claim, 'UPLOAD_INDEX_TIMEOUT')
            self.assertTrue(encountered_lock.wait(3), 'reporter must encounter the asset lock')
            cur.execute("UPDATE ingest_jobs SET status='queued' WHERE job_id=%s", (self.job_id,))
            cur.execute('UPDATE document_assets SET quality_detail=%s WHERE document_id=%s',
                        (Json(new_quality), self.doc_id))
            locked.commit()
            self.assertIsNone(future.result(timeout=5))
        self.assertEqual(self.asset()[2], new_quality)

    def test_reupload_asset_then_job_lock_order_does_not_deadlock_index_report(self):
        locked = psycopg2.connect(self.dsn)
        self.addCleanup(locked.close)
        new_quality = {'upload': self.quality['upload'], 'new_upload': True}
        report = {'index_state': 'embedded', 'chunk_count': 1, 'error_code': None}
        encountered_lock = threading.Event()
        real_lock = pipeline._lock_pending_index
        def observe_lock(*args):
            try:
                return real_lock(*args)
            except psycopg2.errors.LockNotAvailable:
                encountered_lock.set()
                raise
        with locked.cursor() as cur, concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool, \
                patch.object(pipeline, '_lock_pending_index', side_effect=observe_lock), \
                patch.object(upload_index, 'index_document', return_value=report):
            cur.execute('SELECT document_id FROM document_assets WHERE document_id=%s FOR UPDATE', (self.doc_id,))
            future = pool.submit(pipeline._index_parsed_document, self.dsn, self.doc_id, claim=self.claim)
            self.assertTrue(encountered_lock.wait(3), 'reporter must encounter the asset lock')
            cur.execute("UPDATE ingest_jobs SET status='queued' WHERE job_id=%s", (self.job_id,))
            cur.execute('UPDATE document_assets SET quality_detail=%s WHERE document_id=%s',
                        (Json(new_quality), self.doc_id))
            locked.commit()
            self.assertEqual(future.result(timeout=5), report)
        self.assertEqual(self.asset()[2], new_quality)

    def test_queued_reupload_is_not_overwritten_by_blocked_old_index_report(self):
        new_quality = {'upload': self.quality['upload'], 'new_upload': True}
        report = {'index_state': 'embedded', 'chunk_count': 1, 'error_code': None}
        locked = psycopg2.connect(self.dsn)
        self.addCleanup(locked.close)
        with locked.cursor() as cur, concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool, \
                patch.object(upload_index, 'index_document', return_value=report):
            cur.execute('SELECT job_id FROM ingest_jobs WHERE job_id=%s FOR UPDATE', (self.job_id,))
            started = threading.Event()
            def old_report():
                started.set()
                return pipeline._index_parsed_document(self.dsn, self.doc_id, claim=self.claim)
            future = pool.submit(old_report)
            self.assertTrue(started.wait(2))
            cur.execute("UPDATE ingest_jobs SET status='queued' WHERE job_id=%s", (self.job_id,))
            cur.execute('UPDATE document_assets SET quality_detail=%s WHERE document_id=%s',
                        (Json(new_quality), self.doc_id))
            locked.commit()
            self.assertEqual(future.result(timeout=5), report)
        self.assertEqual(self.asset()[2], new_quality)

    def test_child_failure_after_commit_is_reported_as_index_interruption(self):
        failed = {'status': 'failed', 'error_code': 'TASK_RESULT_INVALID', 'elapsed_ms': 100}
        with patch.object(pipeline.task_budget, 'run_bounded', return_value=failed):
            result = pipeline._execute(self.dsn, self.claim, deadline_s=1)
        self.assertEqual(result['outcome'], 'succeeded')
        self.assertEqual(result['error_code'], 'UPLOAD_INDEX_INTERRUPTED')
        self.assertEqual(pipeline.detail(self.upload_id, self.dsn)['index_error_code'],
                         'UPLOAD_INDEX_INTERRUPTED')

    def test_index_report_write_failure_is_not_swallowed(self):
        report = {'index_state': 'embedded', 'chunk_count': 1, 'error_code': None}
        with patch.object(upload_index, 'index_document', return_value=report), \
                patch.object(pipeline.psycopg2, 'connect', side_effect=psycopg2.OperationalError('offline')):
            with self.assertRaises(psycopg2.OperationalError):
                pipeline._index_parsed_document(self.dsn, self.doc_id, claim=self.claim)

    def test_busy_locks_are_retried_boundedly_and_never_misreported_as_complete(self):
        with patch.object(pipeline, '_lock_pending_index', side_effect=psycopg2.errors.LockNotAvailable), \
                patch.object(pipeline.time, 'sleep') as sleep, \
                patch.object(upload_index, 'index_document', return_value={'index_state': 'embedded'}):
            with self.assertRaises(psycopg2.errors.LockNotAvailable):
                pipeline._record_index_interrupted(self.dsn, self.claim, 'UPLOAD_INDEX_TIMEOUT')
            self.assertEqual(sleep.call_count, 19)
            sleep.reset_mock()
            with self.assertRaises(psycopg2.errors.LockNotAvailable):
                pipeline._index_parsed_document(self.dsn, self.doc_id, claim=self.claim)
            self.assertEqual(sleep.call_count, 19)
        self.assertEqual(self.asset()[2]['index']['index_state'], 'pending')

    def test_superseded_result_with_same_pending_attempt_is_not_left_pending(self):
        report = {'index_state': 'superseded', 'chunk_count': 0, 'error_code': None}
        with patch.object(upload_index, 'index_document', return_value=report):
            pipeline._index_parsed_document(self.dsn, self.doc_id, claim=self.claim)
        self.assertEqual(self.asset()[2]['index']['error_code'], 'UPLOAD_INDEX_INTERRUPTED')

    def test_parse_commits_pending_before_index_then_saves_success(self):
        with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute("UPDATE ingest_jobs SET status='running' WHERE job_id=%s", (self.job_id,))
            cur.execute("UPDATE ingest_job_claims SET claim_token='live-token' WHERE job_id=%s", (self.job_id,))
        claim = dict(self.claim, claim_token='live-token', suffix='.pdf', upload=self.quality['upload'])
        payload = {'parse_status': 'parsed', 'manifest': {'parser_version': 'test'},
                   'blocks': [{'block_type': 'paragraph'}], 'unsupported_features': [],
                   'quality_findings': [], 'contract_version': 'test'}
        def index_during_parse(dsn, document_id, *, claim):
            current = pipeline.detail(self.upload_id, self.dsn)
            self.assertEqual(current['status'], 'succeeded')
            self.assertEqual(current['vector_index'], 'pending')
            with self.assertRaises(HTTPException) as caught:
                self.approve()
            self.assertEqual(caught.exception.detail['error_code'], 'UPLOAD_INDEX_IN_PROGRESS')
            return {'index_state': 'embedded', 'chunk_count': 1, 'error_code': None}
        parser = lambda path, claim: (SimpleNamespace(payload=payload), {'pages': 1})
        stored = {'blocks': 1, 'locators': 1, 'relations': 0}
        with patch.object(pipeline, 'ensure_loaded'), patch.object(pipeline, '_sync_parsers'), \
                patch.object(pipeline, '_served_manifest'), patch.object(pipeline, '_manifest_for', return_value=None), \
                patch.object(pipeline, '_staged_path', return_value='test.pdf'), \
                patch.dict(pipeline.PARSERS, {'.pdf': parser}), \
                patch.object(pipeline.contract_store, 'persist_result', return_value=stored), \
                patch.object(upload_index, 'index_document', side_effect=index_during_parse):
            result = pipeline.run_parse(claim, self.dsn)
        self.assertTrue(result['finalized'])
        self.assertEqual(self.asset()[2]['index']['index_state'], 'embedded')
        self.assertTrue(self.approve()['searchable'])

    def test_historical_no_report_keeps_existing_approval_behaviour(self):
        with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute('UPDATE document_assets SET quality_detail=%s WHERE document_id=%s',
                        (Json({'upload': self.quality['upload']}), self.doc_id))
        self.assertTrue(self.approve()['searchable'])

    def test_pdf_progress_allows_more_than_three_waves_but_stops_after_three_stalls(self):
        with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute("UPDATE ingest_jobs SET status='running' WHERE job_id=%s", (self.job_id,))
            cur.execute("UPDATE ingest_job_claims SET claim_token='live-token' WHERE job_id=%s", (self.job_id,))
        claim = dict(self.claim, claim_token='live-token', suffix='.pdf')
        for completed in range(1, 5):
            progress = {'completed_pages': completed, 'total_pages': 10, 'state': 'in_progress',
                        'identity': 'a' * 64, 'parser_version': 'pdf-test'}
            self.assertTrue(pipeline._record_page_checkpoint(self.dsn, claim, progress))
            timeout = pipeline._record_wave_timeout(self.dsn, claim, include_streak=True)
            self.assertEqual(timeout, {'attempts': completed, 'streak': 0})
        for stalled in range(1, 4):
            timeout = pipeline._record_wave_timeout(self.dsn, claim, include_streak=True)
            self.assertEqual(timeout, {'attempts': 4 + stalled, 'streak': stalled})
        detail = pipeline.detail(self.upload_id, self.dsn)
        self.assertEqual(detail['page_checkpoint'],
                         {'completed_pages': 4, 'total_pages': 10, 'state': 'in_progress'})
        stale = dict(claim, claim_token='stale-token')
        self.assertFalse(pipeline._record_page_checkpoint(self.dsn, stale, progress))

    def test_absolute_wave_limit_has_distinct_error(self):
        with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute("UPDATE ingest_jobs SET status='running' WHERE job_id=%s", (self.job_id,))
            cur.execute("UPDATE ingest_job_claims SET claim_token='live-token' WHERE job_id=%s", (self.job_id,))
        claim = dict(self.claim, claim_token='live-token', suffix='.pdf')
        progress = {'completed_pages': 1, 'total_pages': 10, 'state': 'in_progress',
                    'identity': 'a' * 64, 'parser_version': 'pdf-test'}
        self.assertTrue(pipeline._record_page_checkpoint(self.dsn, claim, progress))
        timed_out = {'status': 'timeout', 'deadline_seconds': 1, 'elapsed_ms': 1000, 'exit_code': -9}
        with patch.object(pipeline.task_budget, 'run_bounded', return_value=timed_out), \
                patch.object(pipeline, 'MAX_CHECKPOINT_WAVES', 1):
            result = pipeline._execute(self.dsn, claim, deadline_s=1)
        self.assertEqual(result['error_code'], 'UPLOAD_CHECKPOINT_WAVES_EXHAUSTED')

    def test_full_scan_corrects_removed_cache_and_resets_stall_baseline(self):
        with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute("UPDATE ingest_jobs SET status='running' WHERE job_id=%s", (self.job_id,))
            cur.execute("UPDATE ingest_job_claims SET claim_token='live-token' WHERE job_id=%s", (self.job_id,))
        claim = dict(self.claim, claim_token='live-token', suffix='.pdf')
        progress = {'completed_pages': 4, 'total_pages': 10, 'state': 'in_progress',
                    'identity': 'a' * 64, 'parser_version': 'pdf-test'}
        self.assertTrue(pipeline._record_page_checkpoint(self.dsn, claim, progress))
        self.assertEqual(pipeline._record_wave_timeout(self.dsn, claim, include_streak=True)['streak'], 0)
        progress.update(completed_pages=1)
        self.assertTrue(pipeline._record_page_checkpoint(self.dsn, claim, progress))
        self.assertEqual(pipeline.detail(self.upload_id, self.dsn)['page_checkpoint']['completed_pages'], 4)
        progress['_final'] = True
        self.assertTrue(pipeline._record_page_checkpoint(self.dsn, claim, progress))
        self.assertEqual(pipeline.detail(self.upload_id, self.dsn)['page_checkpoint']['completed_pages'], 1)
        self.assertEqual(pipeline._record_wave_timeout(self.dsn, claim, include_streak=True)['streak'], 0)

    def test_successful_parse_preserves_reported_page_progress(self):
        from ingestion import pdf_checkpoint
        import tempfile
        with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute("UPDATE ingest_jobs SET status='running' WHERE job_id=%s", (self.job_id,))
            cur.execute("UPDATE ingest_job_claims SET claim_token='live-token' WHERE job_id=%s", (self.job_id,))
            quality = dict(self.quality)
            quality['upload'] = dict(quality['upload'], source_sha256='a' * 64)
            cur.execute('UPDATE document_assets SET quality_detail=%s WHERE document_id=%s',
                        (Json(quality), self.doc_id))
        claim = dict(self.claim, claim_token='live-token', suffix='.pdf', source_sha256='a' * 64,
                     upload=quality['upload'])
        payload = {'parse_status': 'parsed', 'manifest': {'parser_version': 'test'},
                   'blocks': [{'block_type': 'paragraph'}], 'unsupported_features': [],
                   'quality_findings': [], 'contract_version': 'test'}
        with tempfile.TemporaryDirectory() as root:
            cache = pdf_checkpoint.PageCheckpoints('a' * 64, 'test', document_id=self.doc_id,
                                                    root=root, settings={})
            def parser(path, claim):
                pdf_checkpoint.report_progress(cache, 2, 2, state='complete', final=True)
                return SimpleNamespace(payload=payload), {'pages': 2}
            stored = {'blocks': 1, 'locators': 1, 'relations': 0}
            report = {'index_state': 'embedded', 'chunk_count': 1, 'error_code': None}
            with patch.object(pipeline, 'ensure_loaded'), patch.object(pipeline, '_sync_parsers'), \
                    patch.object(pipeline, '_served_manifest'), patch.object(pipeline, '_manifest_for', return_value=None), \
                    patch.object(pipeline, '_staged_path', return_value='test.pdf'), \
                    patch.dict(pipeline.PARSERS, {'.pdf': parser}), \
                    patch.object(pipeline.contract_store, 'persist_result', return_value=stored), \
                    patch.object(upload_index, 'index_document', return_value=report):
                pipeline.run_parse(claim, self.dsn)
        self.assertEqual(pipeline.detail(self.upload_id, self.dsn)['page_checkpoint'],
                         {'completed_pages': 2, 'total_pages': 2, 'state': 'complete'})

    def test_deferred_generation_cannot_publish_previous_chunks(self):
        with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
            quality = dict(self.quality, index={'index_state': 'deferred', 'attempt': 1,
                                                'chunk_count': 0, 'error_code': None})
            cur.execute('UPDATE document_assets SET quality_detail=%s WHERE document_id=%s',
                        (Json(quality), self.doc_id))
        self.assertEqual(pipeline.detail(self.upload_id, self.dsn)['vector_index'], 'deferred')
        result = self.approve()
        self.assertFalse(result['searchable'])
        self.assertFalse(result['indexed'])


if __name__ == '__main__':
    unittest.main()
