"""纯规则模块必须**被接上**：`components/{chat,runs}/*.ts` 里不许有没人 import 的孤儿。

为什么值得一条判据：这套代码里「能力写好了、入口忘了接」出现过**四次**——
第 19 轮的多轮上文、第 29 轮的刷新后取回思考过程、第 40 轮的澄清槽位契约、第 41 轮的
执行事实（语义校验/上文用量）——都是「后端/纯函数已经把事做完，界面从来没读」。
本轮（第 50 轮）做的是同一件事在**模块**粒度上的巡检：一个规则模块写好了却没人 import，
就是那类缺陷的前身。

三条纪律：

* **按 import 语句判定，不按「文件里出现过这个名字」**：本轮我先用 `grep <basename>` 扫，
  立刻得到 4 个「孤儿」——全是**假警报**（`import ... from '../components/chat/x'` 这种路径没被
  我的模式覆盖）。判据只看真正的 import 语句，并且把那条教训写在文件里。
* **反空转**：断言扫到的模块数 > 10（第 34 轮的教训：判据「全绿」可能只是**没匹配到**）。
* **自带变异证明**：合成一个「确实没人 import」的模块，判据必须把它抓出来。
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND_SRC = ROOT / 'frontend' / 'src'
RULE_DIRS = (FRONTEND_SRC / 'components' / 'chat', FRONTEND_SRC / 'components' / 'runs')

#: `import x from '…'` / `import { a } from '…'` / `import '…'` / `import('…')`
_IMPORT_RE = re.compile(r"""\bimport\s+(?:[^'"]*?\bfrom\s+)?['"]([^'"]+)['"]""")
_DYNAMIC_IMPORT_RE = re.compile(r"""\bimport\(\s*['"]([^'"]+)['"]\s*\)""")


def rule_modules() -> list[Path]:
    modules: list[Path] = []
    for directory in RULE_DIRS:
        modules.extend(sorted(directory.glob('*.ts')))
    return modules


def import_specifiers(source: str) -> set[str]:
    found = set(_IMPORT_RE.findall(source))
    found |= set(_DYNAMIC_IMPORT_RE.findall(source))
    return found


def source_files() -> list[Path]:
    return [p for p in FRONTEND_SRC.rglob('*') if p.suffix in ('.ts', '.vue') and p.is_file()]


def imported_basenames() -> set[str]:
    """所有被 import 的说明符的 basename（`'./draft'`、`'../components/chat/draft'` → `draft`）。"""
    names: set[str] = set()
    for path in source_files():
        for specifier in import_specifiers(path.read_text(encoding='utf-8', errors='replace')):
            stem = specifier.rstrip('/').rsplit('/', 1)[-1]
            if stem.endswith('.ts'):
                stem = stem[:-3]
            if stem:
                names.add(stem)
    return names


def orphan_modules(modules: list[Path], imported: set[str]) -> list[str]:
    """既没人 import、又不是别的模块（同 basename 也算接上）时，才算孤儿。"""
    orphans: list[str] = []
    for module in modules:
        own = module.stem
        others = [m for m in modules if m != module]
        # 同名模块也算「接上」（导入说明符只看得到 basename，无法区分目录）
        if own in imported:
            continue
        if any(other.stem == own for other in others):
            continue
        orphans.append(f'{module.parent.name}/{module.name}')
    return orphans


_EXPORT_RE = re.compile(r'^export\s+(?:async\s+)?(?:function|const)\s+(\w+)', re.M)


def exported_names(source: str) -> list[str]:
    """模块导出的「值」（函数与常量）。类型/接口不参与，因为它们不用就不会编译报错。"""
    return _EXPORT_RE.findall(source)


def dead_exports(modules: list[Path], all_sources: list[Path]) -> list[str]:
    """**在任何文件里都没被引用过**（包括自己文件内部）的导出。

    ⚠️ 判定必须**把模块自己也算进去**，否则「只在本模块内部使用」的导出会被误报成死代码——
    本轮我先按「排除自己文件」扫，一次报出 **57 个**「未使用导出」，其中绝大多数是同文件内部在用
    （`VERIFIED_TITLE`、`UI_MODES`…），全是假警报。只有「全仓库都没有引用」才值得报。
    """
    dead: list[str] = []
    for module in modules:
        source = module.read_text(encoding='utf-8', errors='replace')
        for name in exported_names(source):
            references = 0
            pattern = re.compile(r'\b' + re.escape(name) + r'\b')
            for path in all_sources:
                body = path.read_text(encoding='utf-8', errors='replace')
                # 去掉声明本身（把 `export function x` 换成 `function x`），再数引用
                # ⚠️ 必须把**名字也去掉**：写成 `function name` 的话声明行自己又贡献一次引用，
                # 于是任何导出都「至少被引用一次」，判据永远抓不到死代码（变异测试抓的就是这个）。
                body = re.sub(r'^export\s+(?:async\s+)?function\s+' + re.escape(name) + r'\b',
                              'function', body, flags=re.M)
                body = re.sub(r'^export\s+const\s+' + re.escape(name) + r'\b',
                              'const', body, flags=re.M)
                references += len(pattern.findall(body))
            if references == 0:
                dead.append(f'{module.parent.name}/{module.name}::{name}')
    return dead


class RuleModuleWiringTests(unittest.TestCase):
    def test_no_rule_module_is_an_orphan(self):
        modules = rule_modules()
        # 反空转：先证明真的扫到了模块（否则「全绿」可能只是没匹配到）
        self.assertGreater(len(modules), 10, f'只扫到 {len(modules)} 个规则模块，判据可能失效')
        orphans = orphan_modules(modules, imported_basenames())
        self.assertEqual(orphans, [],
                         '这些规则模块没人 import（能力写好了没接入）：' + ', '.join(orphans))

    def test_the_orphan_check_actually_catches_an_orphan(self):
        # 变异证明：合成一个确实没人 import 的模块，必须被抓出来
        fake = rule_modules()[0].parent / 'definitely_not_imported_anywhere.ts'
        orphans = orphan_modules([fake], imported_basenames())
        self.assertEqual(len(orphans), 1, '判据抓不住孤儿，等于没用')
        self.assertIn('definitely_not_imported_anywhere', orphans[0])

    def test_no_export_is_left_dead(self):
        """导出了却**全仓库没人引用**（含本文件内部）＝写好了没接上，或接完忘了删。"""
        modules = rule_modules()
        names = sum(len(exported_names(m.read_text(encoding='utf-8'))) for m in modules)
        self.assertGreater(names, 40, f'只扫到 {names} 个导出，判据可能失效')
        dead = dead_exports(modules, source_files())
        self.assertEqual(dead, [], '这些导出从没被用过：' + ', '.join(dead))

    def test_the_dead_export_check_is_not_a_false_alarm(self):
        """只用在自己文件内部的导出**不算**死代码（否则会淹没在假警报里）。"""
        module = FRONTEND_SRC / 'components' / 'chat' / '_synthetic_self_use.ts'
        # 两个导出都只在**本文件内部**被读：一个都不该被报成死代码。
        # （前两版 fixture 都是我写错：`useIt` 谁都没调用、`ALSO_SELF_USED` 只被赋值没人读——
        #   判据把它们报出来是**对的**，错的是 fixture。这也说明「被赋值」不算「被使用」。）
        module.write_text(
            "export const INTERNAL_ONLY = 'x'\n"
            "export function useIt() { return INTERNAL_ONLY }\n"
            "useIt()\n",
            encoding='utf-8')
        try:
            self.assertEqual(dead_exports([module], [module]), [],
                             '同文件内部在用的导出被误报成死代码')
            module.write_text("export const TRULY_DEAD = 'y'\n", encoding='utf-8')
            self.assertEqual(len(dead_exports([module], [module])), 1,
                             '真正没人用的导出必须被报出来')
        finally:
            module.unlink()

    def test_the_import_scan_covers_both_import_forms(self):
        self.assertEqual(import_specifiers("import { a } from './x'\n"), {'./x'})
        self.assertEqual(import_specifiers("import './side-effect'\n"), {'./side-effect'})
        self.assertEqual(import_specifiers("const m = await import('../chat/y')\n"), {'../chat/y'})
        self.assertEqual(import_specifiers("import type { T } from './t'\n"), {'./t'})


if __name__ == '__main__':
    unittest.main()
