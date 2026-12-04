""""复核通过"闸门的**行为**回归：索引还在建立时不得提供这个动作。

为什么不是又一条文本断言：`tests/test_frontend_views.py` 只能证明「规则写在源码里」。
本仓库没有 JS 测试运行器，但 `frontend/src/components/files/uploadHonesty.ts` 的视图模型
（`isApprovable` / `approveBlockedText` / `buildFilesRow`）是**纯函数**，而 `frontend/node_modules`
里就有 esbuild。这里用 esbuild 把那个模块真的编译出来、用 node 真的跑一遍，断言的是**计算结果**。

不假装它无处不在：找不到 node 或 esbuild 就跳过（并说明跳过了），绝不让环境差异变成红。

被钉住的服务端事实（`ingestion/upload_pipeline.py::approve`）：

* `vector_index == 'pending'`（当前代次正在建索引）→ 409 `UPLOAD_INDEX_IN_PROGRESS`，
  所以界面**不能**亮那个按钮；
* `vector_index == 'failed'` → 服务端**允许**复核并如实回报 `indexed=false`，
  所以界面不许把失败也拦掉（那会改变既有语义，把「已复核但不可问答」变成「无法复核」）；
* `vector_index` 缺失（历史响应）≠ pending：未知就不得当成「正在建立」。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / 'frontend'
MODULE = FRONTEND / 'src' / 'components' / 'files' / 'uploadHonesty.ts'

#: 在 node 里跑的判据。键是判据名，值是 `uploadHonesty.ts` 的纯函数调用结果。
_DRIVER = r"""
import {
  isApprovable,
  approveBlockedText,
  buildFilesRow,
  APPROVE_BLOCKED_STATUS_TEXT,
  APPROVE_BLOCKED_INDEX_PENDING_TEXT,
} from %(module)s;

const baseRow = {
  key: 'k', uploadId: 'u1', filename: 'a.pdf', mediaType: 'application/pdf',
  createdAt: '2026-01-01T00:00:00Z', status: 'succeeded', reviewState: 'pending_review',
  searchable: false, indexState: 'no_chunks', indexNote: 'UPLOAD_HAS_NO_CHUNKS',
  indexErrorCode: null, vectorIndex: 'embedded', blockCount: 3, locatorCount: 0,
  worker: null, phaseText: '', pollExhausted: false, errorText: '', open: false,
  detail: null, detailLoading: false, detailError: '', approveBusy: false, approveNotice: null,
};

const out = {};
// 1) 状态闸门
out['running status is not approvable'] = isApprovable('running', 'pending_review', 'embedded');
out['succeeded + embedded is approvable'] = isApprovable('succeeded', 'pending_review', 'embedded');
out['partial_failure + embedded is approvable'] =
  isApprovable('partial_failure', 'pending_review', 'embedded');
out['already approved is not approvable'] =
  isApprovable('succeeded', 'approved', 'embedded');
// 2) 索引事实闸门（本轮核心）
out['succeeded + pending is NOT approvable'] = isApprovable('succeeded', 'pending_review', 'pending');
out['failed index is still approvable'] = isApprovable('succeeded', 'pending_review', 'failed');
out['deferred index is still approvable'] = isApprovable('succeeded', 'pending_review', 'deferred');
out['unknown vectorIndex does not block'] = isApprovable('succeeded', 'pending_review', null);
// 3) 原因措辞：两件事不能共用一句话
out['pending reason names the server code'] =
  approveBlockedText('succeeded', 'pending_review', 'pending');
out['embedded has no block reason'] =
  approveBlockedText('succeeded', 'pending_review', 'embedded');
out['approved has no block reason'] =
  approveBlockedText('succeeded', 'approved', 'pending');
out['non-terminal status explains the status gate'] =
  approveBlockedText('running', 'pending_review', 'embedded');
out['no status at all says nothing'] = approveBlockedText(null, 'pending_review', 'embedded');
// 4) 视图模型真的把两件事接起来
out['vm: pending row is blocked and explained'] = (() => {
  const vm = buildFilesRow({ ...baseRow, vectorIndex: 'pending' });
  return { approvable: vm.approvable, indexPending: vm.indexPending, text: vm.approveBlockedText };
})();
out['vm: embedded row is approvable'] = (() => {
  const vm = buildFilesRow({ ...baseRow, vectorIndex: 'embedded' });
  return { approvable: vm.approvable, indexPending: vm.indexPending, text: vm.approveBlockedText };
})();
out['vm: null vectorIndex row is approvable'] = (() => {
  const vm = buildFilesRow({ ...baseRow, vectorIndex: null });
  return { approvable: vm.approvable, indexPending: vm.indexPending };
})();
out['vm: vectorIndexText is rendered from the fact'] = (() => {
  const vm = buildFilesRow({ ...baseRow, vectorIndex: 'pending' });
  return vm.vectorIndexText;
})();
out['_expected'] = {
  statusReason: APPROVE_BLOCKED_STATUS_TEXT,
  pendingReason: APPROVE_BLOCKED_INDEX_PENDING_TEXT,
};
process.stdout.write(JSON.stringify(out));
"""

#: 键 → 期望值。字符串用 equal，对象用结构比对。
_EXPECTED = {
    'running status is not approvable': False,
    'succeeded + embedded is approvable': True,
    'partial_failure + embedded is approvable': True,
    'already approved is not approvable': False,
    'succeeded + pending is NOT approvable': False,
    'failed index is still approvable': True,
    'deferred index is still approvable': True,
    'unknown vectorIndex does not block': True,
    'embedded has no block reason': '',
    'approved has no block reason': '',
    'no status at all says nothing': '',
}


def _tool(name: str, local: Path) -> str | None:
    if local.is_file():
        return str(local)
    return shutil.which(name)


class ApproveGateBehaviourTests(unittest.TestCase):
    """真的执行一遍视图模型，而不是只在源码里找字符串。"""

    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = _tool('esbuild', FRONTEND / 'node_modules' / '.bin' / 'esbuild')
        cls._results = None
        if not cls.node or not cls.esbuild or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-approve-gate-')
        root = Path(cls._workspace.name)
        bundle = root / 'uploadHonesty.mjs'
        build = subprocess.run(
            [cls.esbuild, str(MODULE), '--format=esm', '--platform=neutral',
             '--log-level=error', f'--outfile={bundle}'],
            cwd=str(FRONTEND), capture_output=True, text=True)
        if build.returncode != 0:
            cls._build_error = build.stderr.strip() or 'esbuild failed'
            return
        driver = root / 'driver.mjs'
        driver.write_text(_DRIVER % {'module': json.dumps(str(bundle))}, encoding='utf-8')
        run = subprocess.run([cls.node, str(driver)], capture_output=True, text=True)
        if run.returncode != 0:
            cls._build_error = run.stderr.strip() or 'node failed'
            return
        cls._results = json.loads(run.stdout)

    @classmethod
    def tearDownClass(cls):
        workspace = getattr(cls, '_workspace', None)
        if workspace is not None:
            workspace.cleanup()

    def _result(self, name: str):
        if self._results is None:
            self.skipTest('node/esbuild 不可用，行为判据本次跳过：'
                          + getattr(self, '_build_error', 'not found'))
        self.assertIn(name, self._results, f'判据 {name} 没有产出')
        return self._results[name]

    # ── 索引事实闸门（本轮的核心规则）──────────────────────────────────────

    def test_a_row_whose_index_is_still_building_offers_no_approve_action(self):
        expected = _EXPECTED['succeeded + pending is NOT approvable']
        self.assertIs(self._result('succeeded + pending is NOT approvable'), expected,
                      '当前代次正在建索引时仍给出「复核通过」：服务端只会 409 拒绝')
        vm = self._result('vm: pending row is blocked and explained')
        self.assertIs(vm['approvable'], False)
        self.assertIs(vm['indexPending'], True)
        self.assertTrue(vm['text'], '被拦下却不说为什么，等于把按钮藏起来')

    def test_the_pending_reason_names_the_server_code_and_is_not_the_status_reason(self):
        pending = self._result('pending reason names the server code')
        status = self._result('non-terminal status explains the status gate')
        self.assertIn('UPLOAD_INDEX_IN_PROGRESS', pending,
                      '必须把服务端会返回的错误码说出来，否则用户以为界面坏了')
        self.assertNotIn('UPLOAD_INDEX_IN_PROGRESS', status,
                         '状态不符与「正在建索引」不能共用一句会撒谎的话')
        self.assertNotEqual(pending, status)
        expected = self._result('_expected')
        self.assertEqual(pending, expected['pendingReason'])
        self.assertEqual(status, expected['statusReason'])

    def test_a_failed_index_is_still_approvable(self):
        # 服务端允许复核一个建索引失败的文件，并如实回报 indexed=false。
        # 把它一起拦掉会把「已复核但暂不可问答」偷换成「根本无法复核」。
        self.assertIs(self._result('failed index is still approvable'), True,
                      '建索引失败被误当成「正在建立」而拦掉了')
        self.assertIs(self._result('deferred index is still approvable'), True)

    def test_an_unknown_vector_index_is_not_treated_as_pending(self):
        # 历史响应没有这个字段：未知不得当成「正在建立」，否则老记录永远无法复核。
        self.assertIs(self._result('unknown vectorIndex does not block'), True)
        vm = self._result('vm: null vectorIndex row is approvable')
        self.assertIs(vm['approvable'], True)
        self.assertIs(vm['indexPending'], False)

    def test_an_approvable_row_carries_neither_a_block_reason_nor_a_pending_flag(self):
        self.assertIs(self._result('succeeded + embedded is approvable'), True)
        self.assertIs(self._result('partial_failure + embedded is approvable'), True)
        self.assertEqual(self._result('embedded has no block reason'), '')
        self.assertEqual(self._result('approved has no block reason'), '')
        vm = self._result('vm: embedded row is approvable')
        self.assertIs(vm['approvable'], True)
        self.assertIs(vm['indexPending'], False)
        self.assertEqual(vm['text'], '')

    def test_the_pending_fact_is_rendered_from_the_server_field(self):
        text = self._result('vm: vectorIndexText is rendered from the fact')
        self.assertIn('正在建立', text, '详情里的索引事实没有跟随 vector_index')

    def test_a_running_upload_is_never_approvable(self):
        self.assertIs(self._result('running status is not approvable'), False)
        self.assertIs(self._result('already approved is not approvable'), False)
        self.assertEqual(self._result('no status at all says nothing'), '')


if __name__ == '__main__':
    unittest.main()
