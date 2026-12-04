"""交付卫生回归：.gitignore 的输出与知识库文件覆盖。

知识库 PDF 原先只被根目录的 ``/*.pdf`` 挡住，``data/knowledge_base/`` 下被别的
工具写入的 PDF 不会被忽略，曾导致 ``field-test-*.pdf`` 被误摄取。现在改为
「整体忽略 + 按 ``manifest.json`` 逐条放行」的白名单式规则。
"""
from pathlib import Path
import json
import re
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
GITIGNORE = ROOT / '.gitignore'
MANIFEST = ROOT / 'data' / 'knowledge_base' / 'manifest.json'

KB_PDF_IGNORE_RULE = '/data/knowledge_base/*.pdf'


def git_binary():
    return shutil.which('git')


def git_check_ignore(relpath):
    """规则是否忽略 relpath。

    使用 ``--no-index`` 让 git 只评估 .gitignore 规则本身：默认模式会因文件已被
    跟踪而直接回答「未忽略」，那样即使白名单条目全部丢失也测不出来。
    """
    completed = subprocess.run(
        [git_binary(), 'check-ignore', '--no-index', '--quiet', '--', relpath],
        cwd=str(ROOT), capture_output=True, text=True, timeout=60)
    if completed.returncode not in (0, 1):
        raise AssertionError(completed.stderr or completed.stdout or 'git check-ignore 失败')
    return completed.returncode == 0


def manifest_pdf_names():
    data = json.loads(MANIFEST.read_text(encoding='utf-8'))
    return [document['file'] for document in data['documents']]


class DeliverableHygieneTests(unittest.TestCase):
    def setUp(self):
        self.gitignore = GITIGNORE.read_text(encoding='utf-8')

    # ---------- .gitignore 覆盖 ----------

    def test_gitignore_declares_the_runtime_outputs(self):
        # 提交 9bfb7cd 起 `/reports/` 整体忽略运行产物，取代了旧的
        # `/reports/project_audit_*`；旧规则更窄，钉着它只会让文档与规则互相打架。
        # 所以这里钉当前规则，并**实测**它真的覆盖了运行产物（行为判据，不是字面量）。
        for rule in ('/output/', '*.log', '/reports/'):
            self.assertIn(rule, self.gitignore, rule)
        self.assertTrue(git_check_ignore('reports/latest_regression.json'),
                        '/reports/ 必须真的忽略隔离回归记录')

    def test_knowledge_base_pdfs_use_a_manifest_driven_whitelist(self):
        self.assertIn(KB_PDF_IGNORE_RULE, self.gitignore)
        names = manifest_pdf_names()
        self.assertEqual(len(names), 12, 'manifest.json 声明的演示 PDF 应为 12 份')
        # 忽略规则必须真的覆盖知识库目录，否则放行条目毫无意义。
        self.assertTrue(git_check_ignore('data/knowledge_base/__probe__.pdf'),
                        '知识库目录未被忽略规则覆盖，白名单放行形同虚设')
        for name in names:
            self.assertFalse(git_check_ignore('data/knowledge_base/%s' % name),
                             'manifest 声明的 %s 被误忽略' % name)

    def test_an_unlisted_knowledge_base_pdf_is_ignored(self):
        self.assertTrue(git_check_ignore('data/knowledge_base/zzz-drop.pdf'),
                        '未被 manifest 声明的 PDF 必须被忽略，否则会再次被误摄取')

    @unittest.skipUnless(git_binary(), 'git 未安装')
    def test_gitignore_does_not_hide_tracked_deliverables(self):
        completed = subprocess.run([git_binary(), 'ls-files', 'data/knowledge_base/'],
                                   cwd=str(ROOT), capture_output=True, text=True, timeout=60)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        tracked = completed.stdout.splitlines()
        self.assertIn('data/knowledge_base/manifest.json', tracked)
        self.assertTrue((ROOT / 'data/industrial_demo/industrial_forms_development_v2.pdf').is_file(),
                        '工业表单测试夹具 PDF 应位于受版本控制的 data/industrial_demo/ 下')


if __name__ == '__main__':
    unittest.main()


# ══════════════════════════════════════════════════════════════════════════
# Vue 单文件组件：用了 vue 的 API 却没导入（tsc 与 vite build 都看不出来）
# ══════════════════════════════════════════════════════════════════════════

FRONTEND_SRC = ROOT / 'frontend' / 'src'

#: 只检查这些「调用了就会立刻炸」的组合式 API（漏导入 = 运行时 undefined）。
VUE_APIS = ('computed', 'ref', 'reactive', 'watch', 'watchEffect', 'onMounted',
            'onBeforeUnmount', 'onUnmounted', 'nextTick', 'provide', 'inject',
            'toRef', 'toRefs', 'shallowRef', 'markRaw')


def missing_vue_imports(source: str) -> list[str]:
    """`<script setup>` 里用了却没从 'vue' 导入的 API。

    WHY 需要这条判据：仓库没有 `vue-tsc`，而 `tsc --noEmit` **不检查 .vue**、
    `vite build` 也只转译不检查类型——于是「忘了 import computed」这种错误一路通过
    build，直到页面在浏览器里白屏。本轮就真实写出来过一处（RunsPage 的 `computed`
    与 `canRetryList`），所以把它钉成判据。
    """
    match = re.search(r'<script setup[^>]*>([\s\S]*?)</script>', source)
    if not match:
        return []
    script = match.group(1)
    imported: set[str] = set()
    for block in re.finditer(r"import\s*\{([^}]*)\}\s*from\s*'vue'", script):
        for name in block.group(1).split(','):
            alias = name.strip().split(' as ')[-1].strip()
            if alias:
                imported.add(alias)
    missing = []
    for api in VUE_APIS:
        # 前面不是标识符字符或点（排除 `obj.computed(` 与 `myref(`），后面必须紧跟左括号
        if re.search(rf'(?<![\w.]){api}\s*\(', script) and api not in imported:
            missing.append(api)
    return missing


class VueImportHygieneTests(unittest.TestCase):
    def test_every_vue_component_imports_the_apis_it_uses(self):
        offenders = []
        for path in sorted(FRONTEND_SRC.rglob('*.vue')):
            missing = missing_vue_imports(path.read_text(encoding='utf-8', errors='replace'))
            if missing:
                offenders.append(f'{path.relative_to(FRONTEND_SRC)}: {", ".join(missing)}')
        self.assertEqual(
            offenders, [],
            '以下组件用了 vue 的 API 却没有导入（tsc 与 build 都不会报，运行时才炸）：\n  '
            + '\n  '.join(offenders))

    def test_the_check_is_not_vacuous(self):
        # 把一个已知会炸的形状喂给同一个函数：必须报出来，否则这条判据只是摆设。
        broken = ("<script setup lang=\"ts\">\n"
                  "import { ref } from 'vue'\n"
                  "const a = ref(1)\n"
                  "const b = computed(() => a.value)\n"
                  "const c = nextTick(() => {})\n"
                  "</script>\n<template><div>{{ b }}</div></template>\n")
        self.assertEqual(missing_vue_imports(broken), ['computed', 'nextTick'])
        healthy = ("<script setup lang=\"ts\">\n"
                   "import { computed, nextTick, ref } from 'vue'\n"
                   "const a = ref(1)\n"
                   "const b = computed(() => a.value)\n"
                   "nextTick(() => {})\n"
                   "</script>\n")
        self.assertEqual(missing_vue_imports(healthy), [])
        # 成员访问不算（`obj.computed(` 不是 vue 的 computed）
        self.assertEqual(missing_vue_imports(
            "<script setup lang=\"ts\">\nimport { ref } from 'vue'\n"
            "const s = { computed: () => 1 }\nconst x = s.computed(() => 1)\n</script>\n"), [])
