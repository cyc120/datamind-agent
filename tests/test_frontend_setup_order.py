"""`<script setup>` 顶层「先用后声明」——**白屏级别**的 bug，迟到的静态判据。

第 22 轮我把 `watch(sessionId, …)` 写在了 `const { activeId: sessionId } = useSessions()` **之前**。
`<script setup>` 就是一个 ES 模块：顶层 `watch(sessionId, …)` 会**立即读取**这个标识符，于是
setup 阶段直接 `ReferenceError: Cannot access 'sessionId' before initialization`——**整页白屏**。

那一类错误在仓库里原本没有任何便宜的判据：`tsc --noEmit` **不检查 `.vue`**、`vite build` 只转译，
只有真跑浏览器才发现（当时的冒烟判据需要 Chrome + 服务在跑，缺一就跳过）。本判据把它变成离线可查：

**规则**：顶层（列 0）`watch(NAME, …)` 的 `NAME` 必须在此之前**已声明或已导入**；若在**同一
script 里但更靠后**声明 → 就是那类 TDZ bug；若整段脚本里既没声明也没导入 → 属于另一类问题
（未定义引用），同样报出来。

两条刻意的边界（写在这里以免判据被当成万能）：

* **只看 `watch`**：它是本项目里唯一会在顶层立刻读取标识符的写法（`computed(() => x)` 里是箭头函数、
  `ref(x)` 只包初始值，都不构成同样的即时读取）。别的 `useX(NAME)` 形状真要出现，也应当在这里补。
* **只看列 0**：项目里顶层语句一律不缩进，缩进的都在函数/回调里（求值被推迟，先写后声明没问题）。
  缩进风格若将来改变，这条判据会漏报而不是误报——**宁可漏报也不冤枉**，理由是本判据的价值在于
  让人敢信它：误报会训练人忽略它。
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'frontend' / 'src'


def strip_comments(text: str) -> str:
    """去掉注释（**必须**：注释里常提到标识符，不当心就会把注释当成用法）。"""
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    return re.sub(r'//[^\n]*', '', text)


def script_setup(source: str) -> str:
    matched = re.search(r'<script setup[^>]*>(.*?)</script>', source, re.S)
    return matched.group(1) if matched else ''


def _destructured_names(block: str) -> set[str]:
    """从 `{ a, b: c, d = 1 }` 里取出**绑定名**：`a`、`c`、`d`。"""
    names: set[str] = set()
    depth = 0
    current = ''
    for char in block:
        if char == '{':
            depth += 1
        elif char == '}':
            depth -= 1
        elif char in ',,' and depth == 0:
            names |= _binding_from(current)
            current = ''
            continue
        current += char
    names |= _binding_from(current)
    return {n for n in names if n}


def _binding_from(part: str) -> set[str]:
    """单个绑定项 → 绑定名（处理 `key: name`、`name = 默认值`、`...rest`）。"""
    piece = part.strip()
    if not piece or piece.startswith('//'):
        return set()
    piece = piece.split('=')[0].strip() if '=' in piece else piece
    if ':' in piece:
        piece = piece.split(':')[-1].strip()
    piece = piece.lstrip('.')  # 剩余参数 ...rest
    return {piece} if re.fullmatch(r'[A-Za-z_$][\w$]*', piece) else set()


def declared_names_with_offset(script: str) -> tuple[dict[str, int], set[str]]:
    """所有绑定名 → **第一次**声明的偏移；另返回「只被声明过、没被导入」的名字集合。"""
    offsets: dict[str, int] = {}
    imported: set[str] = set()

    for matched in re.finditer(r'\bimport\b[^\n;]*?\bfrom\b', script):
        for name in re.findall(r'[A-Za-z_$][\w$]*', matched.group(0).split('import', 1)[1]):
            imported.add(name)
        for alias in re.findall(r'\bas\s+([A-Za-z_$][\w$]*)', matched.group(0)):
            imported.add(alias)

    # const/let/var NAME 与 const { … } = / const [ … ] = （多行也算）
    for matched in re.finditer(r'\b(?:const|let|var)\s+', script):
        start = matched.end()
        offset = matched.start()
        rest = script[start:]
        brace = re.match(r'([{\[])(.*?)([}\]])', rest, re.S)
        if brace:
            for name in _destructured_names(brace.group(2)):
                offsets.setdefault(name, offset)
            continue
        plain = re.match(r'([A-Za-z_$][\w$]*)', rest)
        if plain:
            offsets.setdefault(plain.group(1), offset)
    return offsets, imported


def top_level_watch_reads(script: str) -> list[tuple[int, str]]:
    """顶层（列 0）`watch(NAME, …)` / `watch([A, B], …)` 的 (偏移, 标识符)。

    ⚠️ 必须容忍**换行**：本项目的写法是 `watch(\n  sessionId,`（参数各占一行）。
    第一版正则要求标识符紧跟左括号，于是**一条都没匹配到**——判据「全绿」其实什么都没查
    （这正是我在产品里一直抓的那类假保证；靠 test_the_guard_actually_scans… 兜住）。
    """
    reads: list[tuple[int, str]] = []
    for matched in re.finditer(r'^watch\(\s*\[([^\]]*)\]', script, re.M):
        # 只取数组里**裸标识符**那一项：`[currentIndex, () => words.value.length]` 里
        # 只有 `currentIndex` 是「顶层立刻读取」的 ref；箭头函数里的 value/length 是属性访问，
        # 把它们也算进来就是误报（第一版就是这么冤枉 TrueFocus.vue 的）。
        for item in re.split(r',(?![^()\[\]{}]*[)\]}])', matched.group(1)):
            if re.fullmatch(r'\s*[A-Za-z_$][\w$]*\s*', item):
                reads.append((matched.start(), item.strip()))
    for matched in re.finditer(r'^watch\(\s*([A-Za-z_$][\w$]*)', script, re.M):
        reads.append((matched.start(), matched.group(1)))
    return reads


def setup_order_problems(source: str) -> list[str]:
    """返回问题描述（空列表 = 没问题）。"""
    script = strip_comments(script_setup(source))
    if not script:
        return []
    offsets, imported = declared_names_with_offset(script)
    problems: list[str] = []
    for offset, name in top_level_watch_reads(script):
        if name in imported:
            continue
        if name in offsets:
            if offsets[name] > offset:
                problems.append(
                    f"顶层 watch({name}, …) 出现在 `{name}` 声明之前：setup 阶段会 "
                    f"ReferenceError（整页白屏）。把 watch 移到声明之后。"
                )
            continue
        problems.append(f"顶层 watch({name}, …) 里的 `{name}` 既没有声明也没有导入。")
    return problems


class ScriptSetupOrderTests(unittest.TestCase):
    def test_no_top_level_watch_reads_an_undeclared_identifier(self):
        files = sorted(SRC.rglob('*.vue'))
        self.assertGreater(len(files), 20, '没扫到 .vue 文件？路径变了要同步改判据')
        failures: list[str] = []
        for path in files:
            for problem in setup_order_problems(path.read_text(encoding='utf-8')):
                failures.append(f'{path.relative_to(SRC)}: {problem}')
        self.assertEqual(failures, [], '\n'.join(failures))

    def test_the_guard_actually_scans_something(self):
        """仓库里**确实**存在顶层 watch：否则「全绿」可能只是没匹配到（第一版就是这个坑）。"""
        total = 0
        for path in sorted(SRC.rglob('*.vue')):
            script = strip_comments(script_setup(path.read_text(encoding='utf-8')))
            total += len(top_level_watch_reads(script))
        self.assertGreater(total, 5,
                           f'顶层 watch 只扫到 {total} 处，判据很可能又没匹配上（换行/写法变了）')

    def test_the_check_catches_the_reported_blank_page_shape(self):
        # 第 22 轮那次的形状（动手改动的就是这一处）：watch 在解构之前 → 整页白屏
        broken = """<script setup lang="ts">
import { watch } from 'vue'
import { useSessions } from '../composables/useSessions'

watch(
  sessionId,
  (id) => {
    void id
  },
)

const { activeId: sessionId } = useSessions()
</script>
"""
        problems = setup_order_problems(broken)
        self.assertTrue(problems, '第 22 轮那种写法必须被抓住')
        self.assertIn('之前', problems[0])
        self.assertIn('白屏', problems[0])

    def test_a_correct_order_passes(self):
        fixed = """<script setup lang="ts">
import { watch } from 'vue'
import { useSessions } from '../composables/useSessions'

const { activeId: sessionId } = useSessions()

watch(sessionId, (id) => {
  void id
})
</script>
"""
        self.assertEqual(setup_order_problems(fixed), [])

    def test_comments_and_deferred_bodies_do_not_false_alarm(self):
        # 注释里提到标识符、以及缩进的 watch（在函数/回调里，求值被推迟）都不算问题；
        # 本判据的价值在于「敢信它」——误报会训练人忽略它。
        noisy = """<script setup lang="ts">
import { watch, onMounted } from 'vue'
import { useSessions } from '../composables/useSessions'

// 这里提到 sessionId 只是注释：watch(sessionId, …) 曾经写在前面
const { activeId: sessionId } = useSessions()

function arm() {
  watch(sessionId, () => {})
}

onMounted(() => {
  void sessionId
})
</script>
"""
        self.assertEqual(setup_order_problems(noisy), [])

    def test_an_array_watch_only_counts_bare_identifiers(self):
        # 第 22 轮那种形状之外，最常见的是数组 watch；数组里的箭头函数不能再被当成读取
        fine = """<script setup lang="ts">
import { computed, ref, watch } from 'vue'

const props = defineProps<{ sentence: string }>()
const words = computed(() => props.sentence.split(' '))
const currentIndex = ref(0)

watch(
  [currentIndex, () => words.value.length],
  () => {}
)
</script>
"""
        self.assertEqual(setup_order_problems(fine), [], '数组里的属性访问被误判成顶层读取')

    def test_an_imported_ref_is_fine(self):
        fine = """<script setup lang="ts">
import { watch } from 'vue'
import { activeSession } from '../composables/activeSession'

watch(activeSession, () => {})
</script>
"""
        self.assertEqual(setup_order_problems(fine), [])

    def test_an_identifier_that_is_never_declared_is_reported(self):
        broken = """<script setup lang="ts">
import { watch } from 'vue'

watch(mysteryRef, () => {})
</script>
"""
        problems = setup_order_problems(broken)
        self.assertTrue(problems)
        self.assertIn('既没有声明也没有导入', problems[0])


if __name__ == '__main__':
    unittest.main()
