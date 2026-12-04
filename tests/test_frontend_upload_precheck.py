"""上传前的**本地预检**：行为 + 与服务端准入规则的**跨语言镜像**。

`frontend/src/components/files/uploadHonesty.ts::precheckFile` 是用户点「上传并入库」后
第一个说话的地方：它决定「这个文件能不能开始传」。在此之前它**没有任何测试**，而它少镜像了
服务端的一条准入规则——`datamind/file_uploads.py::staged_name_valid` /
`ingestion/upload_pipeline.py::target` 在**读任何字节之前**就会用
`FILE_TYPE_OR_NAME_INVALID`(422) 拒掉非法文件名（空、超 200 字符、带路径分隔符、带控制字符）。
少这一条意味着：一个名字过长的文件会先被完整上传，再以一个语焉不详的 422 收场。

这里用 esbuild + node **真执行**该模块，并把同一组探针同时喂给**服务端的真实判据**，
断言两侧逐条一致（不是「文本里写着 200」这种字面量断言）。找不到 node/esbuild 时跳过并说明。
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

#: 同一个探针同时交给两边：客户端只看文件名，服务端也只判文件名。
#: 覆盖服务端 `staged_name_valid` 的每一条：空 / 超长 / 路径分隔符 / 反斜杠 / 控制字符 / 正常。
PROBE_NAMES = [
    'ok.pdf',
    'a' * 196 + '.pdf',          # 恰好 200 个码点：两侧都必须放行
    'a' * 197 + '.pdf',          # 201：两侧都必须拒绝
    '',                          # 空名
    'dir/ok.pdf',                # 正斜杠
    'dir\\ok.pdf',               # 反斜杠
    'bad\u0001name.pdf',         # 控制字符
    '😀' * 196 + '.pdf',         # 200 个码点但 396 个 UTF-16 单元：按码点数才与服务端一致
    '😀' * 197 + '.pdf',         # 201 个码点
]

_DRIVER = r"""
import { precheckFile, filenameProblem, MAX_FILENAME_CHARS, ALLOWED_SUFFIXES, SIZE_LIMITS, MIB } from %(module)s;

const names = %(names)s;
const out = { names: {}, cases: {}, consts: {
  max_filename_chars: MAX_FILENAME_CHARS,
  allowed: ALLOWED_SUFFIXES,
  sizes: SIZE_LIMITS,
  mib: MIB,
} };
for (const name of names) {
  out.names[name] = { problem: filenameProblem(name), ok: precheckFile(name, 1024).ok };
}
const cases = [
  ['valid', 'ok.pdf', 1024],
  ['uppercase suffix', 'OK.PDF', 1024],
  ['over size', 'ok.pdf', 33 * MIB],
  ['at size limit', 'ok.pdf', 32 * MIB],
  ['empty content', 'ok.pdf', 0],
  ['unsupported suffix', 'ok.md', 1024],
  ['dwg', 'ok.dwg', 1024],
  ['long name beats suffix', 'a'.repeat(300) + '.md', 1024],
];
for (const [label, name, size] of cases) {
  const verdict = precheckFile(name, size);
  out.cases[label] = { ok: verdict.ok, reason: verdict.ok ? '' : verdict.reason };
}
process.stdout.write(JSON.stringify(out));
"""


class UploadPrecheckBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from datamind.file_uploads import staged_name_valid
        cls.server_accepts = staticmethod(staged_name_valid)
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-upload-precheck-')
        root = Path(cls._workspace.name)
        bundle = root / 'uploadHonesty.mjs'
        build = subprocess.run(
            [str(cls.esbuild), str(MODULE), '--format=esm', '--platform=neutral',
             '--log-level=error', f'--outfile={bundle}'],
            cwd=str(FRONTEND), capture_output=True, text=True)
        if build.returncode != 0:
            cls._error = build.stderr.strip() or 'esbuild failed'
            return
        driver = root / 'driver.mjs'
        driver.write_text(_DRIVER % {'module': json.dumps(str(bundle)),
                                     'names': json.dumps(PROBE_NAMES, ensure_ascii=False)},
                          encoding='utf-8')
        run = subprocess.run([cls.node, str(driver)], capture_output=True, text=True)
        if run.returncode != 0:
            cls._error = run.stderr.strip() or 'node failed'
            return
        cls._results = json.loads(run.stdout)

    @classmethod
    def tearDownClass(cls):
        workspace = getattr(cls, '_workspace', None)
        if workspace is not None:
            workspace.cleanup()

    def results(self) -> dict:
        if self._results is None:
            self.skipTest('行为判据本次跳过：' + self._error)
        return self._results

    def case(self, label: str) -> dict:
        return self.results()['cases'][label]

    # ── 与服务端逐条对齐（本轮的核心）───────────────────────────────────

    def test_the_local_name_rule_is_exactly_the_server_admission_rule(self):
        names = self.results()['names']
        mismatches = []
        for name, verdict in names.items():
            client_accepts = verdict['problem'] == ''
            server_accepts = bool(self.server_accepts(name))
            if client_accepts != server_accepts:
                mismatches.append((name, client_accepts, server_accepts, verdict['problem']))
        self.assertEqual(mismatches, [],
                         '本地预检与服务端准入对同一批文件名给出了不同结论：'
                         '客户端要么白等一次上传，要么拦下了服务端本来接受的文件')

    def test_the_length_limit_is_counted_in_code_points_like_python(self):
        names = self.results()['names']
        boundary = 'a' * 196 + '.pdf'
        over = 'a' * 197 + '.pdf'
        self.assertEqual(names[boundary]['problem'], '', '恰好 200 个码点必须放行')
        self.assertNotEqual(names[over]['problem'], '', '201 个码点必须拦下')
        # 这一对是「按码点还是按 UTF-16 单元」的判据：JS 的 .length 会把 196 个 emoji
        # 算成 392，从而把服务端接受的合法名字拦下。
        astral_ok = '😀' * 196 + '.pdf'
        astral_over = '😀' * 197 + '.pdf'
        self.assertEqual(names[astral_ok]['problem'], '',
                         '196 个 emoji + .pdf = 200 个码点，服务端接受，本地也必须接受')
        self.assertNotEqual(names[astral_over]['problem'], '', '201 个码点必须拦下')

    def test_every_server_rule_has_a_local_counterpart(self):
        # 服务端的四条（空/超长/路径分隔符/控制字符）都必须能在本地被拒，且原因可读。
        # 超长那条用与 PROBE_NAMES 完全相同的字符串（197 + '.pdf' = 201 个码点）。
        for name in ('', 'a' * 197 + '.pdf', 'dir/ok.pdf', 'dir\\ok.pdf', 'bad\u0001name.pdf'):
            with self.subTest(name=name):
                problem = self.results()['names'][name]['problem']
                self.assertNotEqual(problem, '', f'{name!r} 在本地被放行了')
                self.assertIn('422', problem, '原因里必须带上服务端会返回的码，便于对照日志')

    # ── 其余预检分支（此前完全没有测试）──────────────────────────────────

    def test_a_supported_file_within_its_limit_passes(self):
        for label in ('valid', 'uppercase suffix', 'at size limit'):
            with self.subTest(case=label):
                self.assertTrue(self.case(label)['ok'], f'{label} 被本地误拦')

    def test_oversize_and_empty_are_refused_with_the_server_code(self):
        over = self.case('over size')
        self.assertFalse(over['ok'])
        self.assertIn('32 MiB', over['reason'])
        empty = self.case('empty content')
        self.assertFalse(empty['ok'])
        self.assertIn('UPLOAD_EMPTY', empty['reason'])

    def test_unsupported_and_dwg_are_refused_locally(self):
        self.assertFalse(self.case('unsupported suffix')['ok'])
        self.assertIn('不支持的文件类型', self.case('unsupported suffix')['reason'])
        self.assertFalse(self.case('dwg')['ok'])
        self.assertIn('DWG', self.case('dwg')['reason'])

    def test_the_filename_rule_is_checked_before_the_suffix_rule(self):
        # 与服务端同序：名字不合法时先说名字，而不是先抱怨后缀——
        # 否则用户照着「不支持的文件类型」改后缀，仍然会被同一个 422 拦住。
        reason = self.case('long name beats suffix')['reason']
        self.assertIn('200', reason)
        self.assertNotIn('不支持的文件类型', reason)

    def test_the_module_exposes_the_server_side_suffix_set(self):
        consts = self.results()['consts']
        self.assertEqual(consts['max_filename_chars'], 200)
        # 图片后缀随图片解析插件一起加入（服务端 UPLOAD_LIMITS 同步扩充）；
        # 这里钉住的是「本地放行的集合」必须与服务端准入的集合逐项相同。
        self.assertEqual(sorted(consts['allowed']),
                         ['.bmp', '.docx', '.dxf', '.gif', '.jpeg', '.jpg', '.json', '.pdf',
                          '.png', '.pptx', '.tif', '.tiff', '.webp', '.xlsx'])


if __name__ == '__main__':
    unittest.main()
