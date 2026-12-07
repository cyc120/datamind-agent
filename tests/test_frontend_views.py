"""Vue 前端的契约回归：六个 legacy 视图迁移后的「诚实性 / 安全性」护栏。

本仓库没有 JavaScript 测试运行器，也没有真实浏览器。这里沿用 commit 7fc0035 一并删除的
旧契约测试（``test_upload_ui.py`` / ``test_upload_selector_ui.py``，
以及 ``test_frontend_locators.py`` 里针对 ``web/app.js`` 的那一半）的做法：
把前端源码当**文本**读，钉住那些一旦丢失就会导致「过度声称」「白屏」或「画错证据位置」
的规则。这些断言不启动 DOM，也不声称验证了运行时的真实渲染结果——它们只证明规则
**写在源码里**。

诚实性是本仓库的功能，不是文案修饰：一个把值渲染出来却不带保留条件的屏幕是失败，不是成功。
所以最后一段钉的就是那些「必须活下来」的中文文案。

反向验证（证明断言不是空转）：凡是「不得出现 X」的规则，都会先用一次**变异**
（把规则从文本里抹掉/塞进违规内容）再跑同一个判据，并断言判据在变异文本上**必须变红**。
只在当前源码上恰好为真的断言，比没有断言更糟。

被钉住的规则：

* 旋转页永远不得叠画在未旋转的页面图上（``locator.ts``；之前只有散文在守）；
* 六个 legacy 路由真实存在，且兜底路由仍在最后（否则旧深链会白屏）；
* 侧栏不再指向退役的旧版控制台深链（``/#…``）；
* 上传走 raw bytes（``POST /v1/uploads`` + ``application/octet-stream``），
  不得回落到 multipart ``FormData`` 或退役的 ``/v1/files/uploads``；
* ``key_masked`` 只作为 placeholder/hint 出现，绝不绑进输入框的 value，
  ``__clear__`` 绝不当成 ``api_key`` 的哨兵；
* 六条诚实文案必须仍然存在于对应屏幕的源码里。
"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / 'frontend' / 'src'

LOCATOR_TS = FRONTEND / 'components' / 'fields' / 'locator.ts'
ROUTER_TS = FRONTEND / 'router' / 'index.ts'
SIDE_NAV = FRONTEND / 'components' / 'SideNav.vue'
CLIENT_TS = FRONTEND / 'api' / 'client.ts'
MODEL_PAGE = FRONTEND / 'views' / 'ModelPage.vue'
PROFILE_EDITOR = FRONTEND / 'components' / 'model' / 'ProfileEditor.vue'
FILES_PAGE = FRONTEND / 'views' / 'FilesPage.vue'
CHAT_PANEL = FRONTEND / 'components' / 'chat' / 'ChatPanel.vue'
AUTHORITY_PAGE = FRONTEND / 'views' / 'AuthorityPage.vue'
FIELDS_PAGE = FRONTEND / 'views' / 'FieldsPage.vue'
MAIN_PAGE = FRONTEND / 'views' / 'MainPage.vue'
SESSIONS_COMPOSABLE = FRONTEND / 'composables' / 'useSessions.ts'
LANDING_PAGE = FRONTEND / 'views' / 'LandingPage.vue'
RUNS_PAGE = FRONTEND / 'views' / 'RunsPage.vue'


# ══════════════════════════════════════════════════════════════════════════
# 文本工具
# ══════════════════════════════════════════════════════════════════════════

def read(path):
    if path == FRONTEND / 'api' / 'types.ts':
        types_dir = FRONTEND / 'api' / 'types'
        if types_dir.is_dir():
            return '\n'.join(p.read_text(encoding='utf-8') for p in sorted(types_dir.glob('*.ts')))
    return path.read_text(encoding='utf-8')


def strip_comments(source):
    """把 JS/TS 的 ``//``、``/* */`` 与 Vue 模板的 ``<!-- -->`` 注释抹成等长空白。

    WHY 要看「代码」而不是「原文」：退役契约的名字与「不许这样做」的说明会**故意**写进注释，
    例如 ``client.ts`` 的「本文件不提供 /v1/files/uploads」、``ModelPage.vue`` 的
    「__clear__ 只用于敏感头与代理」。若拿字面量直接断言「不得出现」，我们只会逼着后来者
    删掉解释——规则还在，说明没了。所以红线只对**真正的代码**判定。

    实现上保持**等长**并逐字符保留换行，这样按行断言的下标与原文完全一致。
    字符串字面量原样保留（``//`` 出现在 URL 里不会被误判成注释）。
    """
    out = []
    i = 0
    n = len(source)
    state = None
    while i < n:
        ch = source[i]
        if state is None:
            if source.startswith('//', i):
                out.append('  ')
                state = '//'
                i += 2
                continue
            if source.startswith('/*', i):
                out.append('  ')
                state = '/*'
                i += 2
                continue
            if source.startswith('<!--', i):
                out.append('    ')
                state = '<!--'
                i += 4
                continue
            if ch in ('"', "'", '`'):
                state = ch
            out.append(ch)
            i += 1
            continue
        if state == '//':
            out.append('\n' if ch == '\n' else ' ')
            if ch == '\n':
                state = None
            i += 1
            continue
        if state == '/*':
            if source.startswith('*/', i):
                out.append('  ')
                state = None
                i += 2
                continue
            out.append('\n' if ch == '\n' else ' ')
            i += 1
            continue
        if state == '<!--':
            if source.startswith('-->', i):
                out.append('   ')
                state = None
                i += 3
                continue
            out.append('\n' if ch == '\n' else ' ')
            i += 1
            continue
        # 字符串字面量内部：原样保留；处理转义，避免 \' 提前闭合。
        if ch == '\\':
            out.append(source[i:i + 2])
            i += 2
            continue
        out.append(ch)
        if ch == state:
            state = None
        i += 1
    return ''.join(out)


RELATIVE_IMPORT_RE = re.compile(r"""from\s+['"](\.{1,2}/[^'"]+)['"]""")


def module_surface(entry):
    """入口 ``.vue`` 及其（递归）相对导入的本地模块 → ``{路径: 源码}``。

    WHY 不只看单个文件：诚实文案往往沉在底层的纯函数模块里（例如 ``uploadHonesty.ts``），
    页面只负责渲染。要钉的规则是「这块屏幕上必须出现」，所以断言对象必须是
    **这个屏幕真正会加载的源码集合**，否则会把「文案搬进组件」误判成「文案丢了」。
    """
    surface = {}
    pending = [entry]
    while pending:
        path = pending.pop().resolve()
        if path in surface or not path.is_file():
            continue
        if path.suffix not in ('.vue', '.ts'):
            continue
        text = read(path)
        surface[path] = text
        for raw in RELATIVE_IMPORT_RE.findall(text):
            base = path.parent / raw
            for candidate in (base, base.with_suffix('.ts'), base.with_suffix('.vue'),
                              base.parent / (base.name + '.ts'),
                              base.parent / (base.name + '.vue')):
                if candidate.is_file():
                    pending.append(candidate)
                    break
    return surface


def files_view_modules(entry):
    """FilesPage 依赖图里**本屏自己的视图层**模块（``components/files/``）。

    WHY 要收窄：共享的 ``api/client.ts`` 也会在注释里同时出现「审批」「可检索」，
    把扫描面放到整张依赖图上，文案真被删掉时断言照样变绿——那是空转。
    """
    return {path: text for path, text in module_surface(entry).items()
            if path.parent.name == 'files'}


def function_body(source, name):
    """用花括号配平取出 ``function name(...) {...}``（含 async/export 形式）。

    WHY 先跳过参数表：参数默认值里也会出现花括号（``selection = {}``），
    取「签名后的第一个 {」会把它当成函数体，于是判据在一个 ``{}`` 上做断言——
    看起来是「函数里没有这段代码」，实际是取错了位置（本轮就踩到一次）。
    """
    match = re.search(r'(?:export\s+)?(?:async\s+)?function\s+' + re.escape(name) + r'\s*\(', source)
    if not match:
        return ''
    # 参数表括号配平：跳过默认值里的 { }、对象类型字面量等。
    index, depth = match.end() - 1, 0
    while index < len(source):
        character = source[index]
        if character == '(':
            depth += 1
        elif character == ')':
            depth -= 1
            if depth == 0:
                break
        index += 1
    start = source.find('{', index)
    if start < 0:
        return ''
    depth = 0
    for position in range(start, len(source)):
        character = source[position]
        if character == '{':
            depth += 1
        elif character == '}':
            depth -= 1
            if depth == 0:
                return source[start:position + 1]
    return source[start:]


# ══════════════════════════════════════════════════════════════════════════
# 1) 定位框：旋转页不得叠画在未旋转的页面图上
# ══════════════════════════════════════════════════════════════════════════

ROTATION_FIELD = 'rotation_degrees'

# 护栏不是「声明了 rotation_degrees」，而是「把它读进一个拒绝判定」。
# 只在 interface 里列一个字段却从不判定，等于没有护栏——那正是「猜一个位置」。
ROTATION_GUARD_RE = re.compile(
    r'(?:!\s*[\w.\[\]?()]*' + re.escape(ROTATION_FIELD) + r')'  # !ref.rotation_degrees
    + r'|\b(?:if|while|return)\b[^\n;]*' + re.escape(ROTATION_FIELD)  # if (...rotation_degrees...)
    + r'|' + re.escape(ROTATION_FIELD) + r'\s*\)?\s*(?:===|!==|==|!=|>|<)'  # 直接比较
)


def rotation_guard_present(source):
    """源文本里是否存在「非 0 旋转就拒绝绘制」的护栏。"""
    if ROTATION_FIELD not in source:
        return False
    return bool(ROTATION_GUARD_RE.search(source))


class LocatorDrawabilityTests(unittest.TestCase):
    """证据定位框的判定：坐标系必须是 pdf_points，旋转页必须拒绝。"""

    def setUp(self):
        self.source = read(LOCATOR_TS)

    def test_the_helper_declares_the_pdf_point_coordinate_contract(self):
        # 四个名字缺一不可：没有 rotation_degrees 就无法判断页面图能不能叠；
        # 没有 page_size/bbox 就无法用 viewBox 直接铺（只能靠缩放推断 = 猜）；
        # 没有 pdf_points 就无法证明 bbox 与页面图同坐标系。
        # 用 assertTrue + 短消息：assertIn 失败时会把整份源码打进报告，淹没真正的结论。
        for needle in ('rotation_degrees', 'page_size', 'bbox', 'pdf_points'):
            self.assertTrue(needle in self.source, 'locator.ts 缺少 %s' % needle)
        # 判定必须是导出的**纯函数**谓词，视图层只允许「画」或「出标签」两种结果。
        self.assertRegex(self.source, r'export\s+function\s+locatorVerdict\b')
        self.assertIn('drawable', self.source)
        self.assertIn('无法绘制', self.source)

    def test_a_rotated_page_is_never_drawn_over_the_un_rotated_page_image(self):
        # WHY 这是本文件最重要的一条：本客户端取到的页面图是**未旋转**的。
        # 若后端声明 rotation_degrees != 0 而前端照画，bbox 会落在错误的位置上，
        # 用户会把一个猜出来的区域当成证据来源。宁可不画，也不能画错。
        self.assertTrue(
            rotation_guard_present(self.source),
            'locator.ts 缺少旋转护栏：rotation_degrees 未参与拒绝判定，'
            '旋转页会被叠画在未旋转的页面图上（应返回 drawable:false 并给出中文原因）')

    def test_the_rotation_guard_predicate_is_not_vacuous(self):
        # 先证明判据能认出真正的护栏，再证明抽掉令牌后它会变红。
        # 这两步都不依赖当前源码是否有护栏，所以即使上面那条红了，这条仍能证明断言不是空转。
        guarded = (self.source
                   + "\n  if (ref.rotation_degrees !== 0) "
                     "return { drawable: false, reason: '页面被旋转：无法对齐未旋转的页面图' }\n")
        self.assertTrue(rotation_guard_present(guarded), '判据必须能识别真正的旋转护栏')
        self.assertFalse(
            rotation_guard_present(guarded.replace('rotation_degrees', 'rotation_deg')),
            '抽掉 rotation_degrees 令牌后判据必须变红，否则断言是空转')


# ══════════════════════════════════════════════════════════════════════════
# 2) 六条路由真实存在，兜底仍在最后
# ══════════════════════════════════════════════════════════════════════════

SIX_VIEW_PATHS = ('/model', '/fields', '/authority', '/cad', '/dimensions', '/files')
CATCH_ALL_PATH = '/:pathMatch(.*)*'
ROUTE_ENTRY_RE = re.compile(r"\{\s*path:\s*'([^']+)'")


class RouterMigrationTests(unittest.TestCase):
    """六个 legacy 视图必须是真正的站内路由，不能只留一条兜底。"""

    def setUp(self):
        self.source = read(ROUTER_TS)
        self.paths = ROUTE_ENTRY_RE.findall(strip_comments(self.source))

    def test_all_six_legacy_views_have_real_routes(self):
        for path in SIX_VIEW_PATHS:
            self.assertIn(path, self.paths, path)
        # 每个路由都要指向一个真实存在的视图文件，否则点进去仍是白屏。
        views = {p.stem for p in (FRONTEND / 'views').glob('*.vue')}
        for name in ('ModelPage', 'FieldsPage', 'AuthorityPage', 'CadPage', 'DimensionsPage',
                     'FilesPage'):
            self.assertIn(name, views, name)

    def test_the_catch_all_route_stays_last(self):
        # WHY：旧版深链（/#model 等）会被 hash 模式解析成 /model；路由表顺序错了，
        # 兜底页会把它们全部吃掉，用户看到的就是「未迁移」而不是真正的视图。
        self.assertEqual(self.paths[-1], CATCH_ALL_PATH,
                         '兜底路由必须留在最后，当前顺序：%r' % (self.paths,))
        for path in SIX_VIEW_PATHS:
            self.assertLess(self.paths.index(path), len(self.paths) - 1, path)


# ══════════════════════════════════════════════════════════════════════════
# 3) 侧栏：不再有指向退役旧版控制台的深链
# ══════════════════════════════════════════════════════════════════════════

#: 侧栏里**直接指向站内路由**的入口。
#:
#: 这里原先列的是 6 条：数据治理的 4 屏（/fields、/authority、/cad、/dimensions）各占一行。
#: 现在它们合并成 1 条 `/governance`，四个板块改为该页**页内分栏**（见 GovernancePageTests）。
#: 注意：四条旧路由本身仍然保留在路由表里，那属于 RouterMigrationTests 的断言，不在这里删。
NAV_ROUTE_ITEMS = (
    # 「模型接入」原本是这里的第一条。2026-11-24 侧栏底部把「接入状态」整块收成了
    # 一个「模型配置」按钮（`SideNavModelEntryTests` 钉住它唯一、且 to='/model'），
    # 同一目的地不再在导航里重复占一格，所以这里去掉该条。
    ('governance', '/governance', '数据治理'),
    ('files', '/files', '我的文件'),
    # Wiki 知识图谱：`/#/wiki` 是关系图入口，`/#/wiki/:entryId` 是词条深链。
    # 它同样是「直接指向站内路由的入口」，所以并入同一组断言：条目必须带 to:、
    # 不得带 href（带 href 会回落到旧版控制台的深链 = 白屏）、也不得挂「未迁移」标签。
    ('wiki', '/wiki', '知识图谱'),
)

#: 合并之后，这四个 key **不得**再作为独立导航条目出现在侧栏里。
MERGED_GOVERNANCE_KEYS = ('fields', 'authority', 'cad', 'dimensions')

GOVERNANCE_PAGE = FRONTEND / 'views' / 'GovernancePage.vue'

#: `/governance` 页内的四个分栏：(`?tab` 取值, 分栏标题, 被复用的页面组件)
GOVERNANCE_TABS = (
    ('fields', '字段复核', 'FieldsPage'),
    ('authority', '来源权威规则', 'AuthorityPage'),
    ('cad', '图纸与实体', 'CadPage'),
    ('dimensions', '尺寸核验', 'DimensionsPage'),
)


class SideNavMigrationTests(unittest.TestCase):
    """侧栏各入口全部走站内路由，旧 ``/#…`` 深链与「未迁移」标签不得再对它们生效。

    数据治理那 4 条已合并成 1 条（分栏在 GovernancePageTests 里钉）；这里钉的是
    「导航条目本身必须是站内路由」，以及合并之后那 4 个条目真的不再各占一行。
    """

    def setUp(self):
        self.source = read(SIDE_NAV)
        self.code = strip_comments(self.source)

    def test_the_nav_entries_are_router_targets_not_legacy_hrefs(self):
        for key, path, label in NAV_ROUTE_ITEMS:
            items = re.findall(r"\{[^{}]*key:\s*'%s'[^{}]*\}" % re.escape(key), self.code)
            self.assertTrue(items, '侧栏缺少 %s 入口（key=%s）' % (label, key))
            item = items[0]
            self.assertIn("to: '%s'" % path, item, item)
            self.assertIn(label, item, item)
            # 只要还带 href，就会回落到旧版控制台的深链。
            self.assertNotIn('href', item, item)

    def test_the_four_governance_entries_are_merged_into_one_nav_item(self):
        # 合并的反向判据：这 4 条若还在侧栏里各占一行，导航就又堆回 4 行（本次改动的前提）。
        for key in MERGED_GOVERNANCE_KEYS:
            with self.subTest(key=key):
                items = re.findall(r"\{[^{}]*key:\s*'%s'[^{}]*\}" % re.escape(key), self.code)
                self.assertEqual(items, [],
                                 '侧栏仍有独立的 %s 条目：它应与「数据治理」合并成一个入口' % key)
        # 合并的正面判据：那 4 条现在只剩 1 个入口，且指向 /governance。
        governance = re.findall(r"\{[^{}]*key:\s*'governance'[^{}]*\}", self.code)
        self.assertEqual(len(governance), 1, '「数据治理」入口应恰好有 1 条：%r' % (governance,))
        self.assertIn("to: '/governance'", governance[0], governance[0])

    def test_there_is_no_data_governance_group_container_left(self):
        """侧栏里不得再有「数据治理」**分组标题**：条目已经是平级的，标题只会与它同名重复。

        只认 GROUPS 里的 `title:` 字段（NavItem 用的是 `label`，模板用的是 `title=`），
        所以这条不会误伤条目本身或历史区。
        """
        titles = re.findall(r"title:\s*'([^']*)'", self.code)
        # 先证明这个正则真的取到了分组标题（否则「不含数据治理」是空转）。
        self.assertIn('工作台', titles, titles)
        self.assertNotIn('数据治理', titles, titles)

    def test_the_un_migrated_badge_cannot_reach_the_route_entries(self):
        # 全部导航条目均已迁至站内路由，旧版「未迁移」兜底分支已彻底清除。
        self.assertNotIn('未迁移', self.code)
        self.assertNotIn('nav-legacy', self.code)
        for key, _path, _label in NAV_ROUTE_ITEMS:
            items = re.findall(r"\{[^{}]*key:\s*'%s'[^{}]*\}" % re.escape(key), self.code)
            self.assertNotIn('未迁移', items[0], items[0])

    def test_no_legacy_hash_href_remains_in_the_side_nav(self):
        # 规格：侧栏不得再出现以 /# 开头的 legacy href（含页脚用户区）。
        hits = [(number, line.strip())
                for number, line in enumerate(strip_comments(self.source).splitlines(), 1)
                if re.search(r'href\s*[=:]\s*["\']?/#', line)]
        self.assertEqual(hits, [],
                         '仍有指向退役旧版控制台的 /# 深链（行号, 内容）：%r' % (hits,))


class GovernancePageTests(unittest.TestCase):
    """合并后的 ``/governance``：四个板块必须是**页内分栏**，不是从界面上消失。

    只钉「侧栏有 1 个数据治理入口」是不够的 —— 入口在、点进去却少了三个板块时，
    用户丢掉的正是那三屏的能力。所以这里同时钉住「四个分栏各自可在地址栏寻址」与
    「复用的是原来那四个页面组件（没有另写一份）」。
    """

    def setUp(self):
        self.source = read(GOVERNANCE_PAGE)
        self.code = strip_comments(self.source)

    def test_the_page_reuses_the_four_existing_view_components(self):
        for key, label, component in GOVERNANCE_TABS:
            with self.subTest(tab=key):
                # 分栏条目必须**自己**指向原来那个页面组件。只断言「组件名在本文件里出现过」
                # 是不够的：把 cad 换成 FieldsPage 时 import 行仍带着 CadPage.vue，那种
                # 张冠李戴查不出来（实测变异为绿）。
                entry = re.search(r"\{\s*key:\s*'%s'[^}]*\}" % re.escape(key), self.code)
                self.assertIsNotNone(entry, '缺少 %s 分栏（?tab=%s）' % (label, key))
                self.assertIn('component: %s' % component, entry.group(0), entry.group(0))
                self.assertIn(label, entry.group(0), entry.group(0))
                # 组件确实来自 views/ 下那个文件（不是同名的别的东西）。
                self.assertIn('%s.vue' % component, self.code, component)

    def test_the_governance_route_really_exists(self):
        # 侧栏入口指向 /governance；路由表里没有它，点进去就会掉进兜底页（「尚未迁移」）。
        router = strip_comments(read(ROUTER_TS))
        entry = re.search(r"\{\s*path:\s*'/governance'[^}]*\}", router)
        self.assertIsNotNone(entry, '缺少 /governance 路由：侧栏入口会落到兜底页')
        self.assertIn('GovernancePage.vue', entry.group(0), entry.group(0))

    def test_the_active_section_comes_from_the_query_so_a_link_can_share_it(self):
        # 初始分栏必须**取自** query：写死成默认值也能让 'route.query.tab' 出现在 watch 里，
        # 那种写法在刷新页面或打开分享链接时会回到默认板块（地址栏与内容不一致）。
        self.assertRegex(self.code, r"ref\(\s*normalizeTab\(\s*route\.query\.tab\s*\)\s*\)")
        # 地址栏变化（手输、前进/后退）时也要跟着走。
        self.assertRegex(self.code, r"watch\(\s*\(\)\s*=>\s*route\.query\.tab")
        self.assertIn("query: { tab:", self.code)
        # 缺失/非法的 tab 必须有明确定义的回落，并把地址栏改写成实际显示的那个分栏。
        self.assertIn('router.replace', self.code)
        self.assertRegex(self.code, r"path:\s*'/governance'")

    def test_the_old_deep_links_still_reach_their_own_pages(self):
        """四条旧路由保留可访问性：仍直接指向原页面，或显式 redirect 到 /governance。

        WHY 单列一条：合并入口最容易的「顺手清理」就是把旧路由删掉，而它们被
        docs/FRONTEND_VIEWS.md、README 与用户书签引用着（RouterMigrationTests 另有一组）。
        """
        router = strip_comments(read(ROUTER_TS))
        for key, _label, component in GOVERNANCE_TABS:
            with self.subTest(path='/' + key):
                entry = re.search(r"\{\s*path:\s*'/%s'[^}]*\}" % re.escape(key), router)
                self.assertIsNotNone(entry, '旧路由 /%s 被删掉了：深链会白屏' % key)
                self.assertRegex(entry.group(0),
                                 r"(redirect|%s\.vue)" % re.escape(component),
                                 '/%s 既没指向 %s，也没有 redirect' % (key, component))


# ══════════════════════════════════════════════════════════════════════════
# 4) 上传：raw bytes，不是 multipart，也不是退役的 file_jobs
# ══════════════════════════════════════════════════════════════════════════

FORBIDDEN_UPLOAD_TOKENS = ('FormData', '/v1/files/uploads', '/v1/files/jobs')


def upload_code_violations(source):
    """返回在**代码**（注释已抹除）里仍然出现的退役/错误上传令牌。"""
    code = strip_comments(source)
    return [token for token in FORBIDDEN_UPLOAD_TOKENS if token in code]


class RawBytesUploadTests(unittest.TestCase):
    """唯一上传入口是 raw bytes；多部分表单与退役接口都必须是死路。"""

    def setUp(self):
        self.source = read(CLIENT_TS)
        self.body = function_body(self.source, 'uploadFile')

    def test_upload_posts_raw_bytes_with_octet_stream(self):
        self.assertTrue(self.body, 'client.ts 必须导出 uploadFile')
        self.assertIn('application/octet-stream', self.body)
        self.assertIn("method: 'POST'", self.body)
        # File 本体作为 body——不是包装成表单字段。
        self.assertIn('body: file', self.body)
        self.assertRegex(self.body, r'`/v1/uploads\?')
        self.assertIn('URLSearchParams', self.body)
        self.assertIn("'X-CSRF-Token'", self.body)

    def test_no_multipart_form_data_and_no_retired_file_jobs_endpoint(self):
        # 字面量层面：FormData 连注释里都不该出现。
        self.assertNotIn('FormData', self.source)
        # 代码层面：退役契约只允许出现在解释它退役的注释里（见 strip_comments 的 WHY）。
        self.assertEqual(upload_code_violations(self.source), [],
                         '上传路径退回了 multipart / 退役接口')

    def test_the_forbidden_token_scan_is_not_vacuous(self):
        self.assertEqual(upload_code_violations(self.source), [])
        dirty = self.source + ("\nconst fd = new FormData()\n"
                               "fetch('/v1/files/uploads?filename=x', { body: fd })\n"
                               "fetch('/v1/files/jobs', { body: fd })\n")
        self.assertEqual(upload_code_violations(dirty), list(FORBIDDEN_UPLOAD_TOKENS))
        # 注释里的说明不算违规：抹除后必须扫不到。
        self.assertEqual(upload_code_violations('// 本文件不提供 /v1/files/uploads\n'), [])


# ══════════════════════════════════════════════════════════════════════════
# 4b) 复核闸门：索引还在建立时不得提供「复核通过」
# ══════════════════════════════════════════════════════════════════════════

FILES_ROW = FRONTEND / 'components' / 'files' / 'FilesUploadRow.vue'
UPLOAD_HONESTY = FRONTEND / 'components' / 'files' / 'uploadHonesty.ts'
UPLOAD_TYPES = FRONTEND / 'api' / 'types.ts'

#: 服务端在「当前代次正在建索引」时拒绝复核用的错误码
#: （`ingestion/upload_pipeline.py::approve`）。界面必须能说出它，而不是把按钮藏起来。
INDEX_PENDING_ERROR_CODE = 'UPLOAD_INDEX_IN_PROGRESS'

#: 「为什么不能复核」的旧文案。它只允许存在于一个地方（视图模型），
#: 不允许再被复制回模板里——那正是「状态不符」与「正在建索引」混成一句话的起点。
STATUS_BLOCK_SENTENCE = '只有「已入库」与「部分失败」可以通过复核闸门'


def index_fact_reaches_both_row_builders(source):
    """列表行与本批上传行**都**必须把 `vector_index` 传进 buildFilesRow。

    只接一处时，另一处就分不清「正在建索引」（服务端 409，应当等待）与
    「建索引失败」（服务端允许复核并回报 indexed=false），只能给出一个必然失败的按钮。
    """
    return {
        'batch': bool(re.search(r'vectorIndex:\s*detail\s*\?\s*detail\.vector_index\s*:\s*null',
                                source)),
        'list': bool(re.search(r'vectorIndex:\s*u\.vector_index', source)),
    }


class ApproveGateWiringTests(unittest.TestCase):
    """纯逻辑的行为判据在 `test_frontend_approve_gate.py`（真的用 node 跑）；
    这里钉的是**接线**：视图模型算出来的东西必须真的被接到屏幕上。"""

    def setUp(self):
        self.page = read(FILES_PAGE)
        self.row = read(FILES_ROW)
        self.honesty = read(UPLOAD_HONESTY)

    def test_the_row_renders_the_block_reason_from_the_view_model(self):
        code = strip_comments(self.row)
        self.assertIn('row.approveBlockedText', code,
                      '不可复核的原因必须来自视图模型的唯一措辞')
        self.assertNotIn(STATUS_BLOCK_SENTENCE, code,
                         '模板里又抄了一份原因文案：两处迟早会漂移')

    def test_the_single_reason_source_distinguishes_pending_from_status(self):
        # 视图模型里必须同时有「状态不符」与「正在建索引」两条互不相同的措辞，
        # 并且都点名了服务端会返回什么码。
        self.assertIn(STATUS_BLOCK_SENTENCE, self.honesty)
        self.assertIn('APPROVE_BLOCKED_INDEX_PENDING_TEXT', self.honesty)
        self.assertIn(INDEX_PENDING_ERROR_CODE, self.honesty)
        code = strip_comments(self.honesty)
        self.assertRegex(code, r'export function approveBlockedText',
                         '原因措辞必须是一个可被判据调用的函数，而不是散在模板里的三元表达式')

    def test_the_index_fact_reaches_both_row_builders(self):
        wiring = index_fact_reaches_both_row_builders(self.page)
        self.assertTrue(wiring['batch'],
                        '本批上传行没有把 detail.vector_index 交给 buildFilesRow')
        self.assertTrue(wiring['list'],
                        '列表行没有把 u.vector_index 交给 buildFilesRow')

    def test_the_wiring_check_is_not_vacuous(self):
        self.assertEqual(index_fact_reaches_both_row_builders(self.page),
                         {'batch': True, 'list': True})
        for key, pattern in (('batch', r'vectorIndex:\s*detail\s*\?\s*detail\.vector_index\s*:\s*null'),
                             ('list', r'vectorIndex:\s*u\.vector_index')):
            with self.subTest(case=key):
                mutated = re.sub(pattern, 'removedIndexField:', self.page, count=1)
                self.assertNotEqual(mutated, self.page, '变异没有生效，判据失去意义')
                self.assertFalse(index_fact_reaches_both_row_builders(mutated)[key],
                                 '接线被删掉后判据仍为真，说明它没有真正检查这一项')

    def test_a_missing_index_fact_stays_unknown_instead_of_becoming_a_value(self):
        """历史/局部响应没有 `vector_index` 时只能是 null（未知）。
        默认成 `'embedded'` 会让「未知」冒充「已建立」，默认成 `'pending'` 会把
        本来能复核的记录永久锁住。"""
        self.assertNotRegex(self.page, r"vector_index\s*(\?\?|\|\|)\s*'",
                            'vector_index 缺失时必须保持未知，不得回落到某个枚举值')
        self.assertIn('vector_index: string', read(UPLOAD_TYPES),
                      '列表项契约必须带上索引事实，否则刷新列表后列表行无从判断')

    def test_reading_a_detail_backfills_the_list_rows_index_fact(self):
        body = function_body(self.page, 'syncListRow')
        self.assertIn('vector_index', body,
                      '读过详情后列表行的索引事实没有回填：按钮会继续停在旧状态')
        self.assertIn('index_error_code', body)

    def test_approve_rejection_by_a_pending_index_refreshes_the_row(self):
        body = function_body(self.page, 'approveRow')
        self.assertIn('UPLOAD_INDEX_IN_PROGRESS', body,
                      '服务端以「索引未就绪」拒绝后必须识别该码')
        self.assertIn('refreshAfterRejectedApprove', body,
                      '被拒绝后要读回真实详情，而不是留一个按一次红一次的按钮')

    def test_the_files_screen_surface_keeps_the_pending_reason(self):
        code = '\n'.join(strip_comments(text)
                         for text in files_view_modules(FILES_PAGE).values())
        self.assertIn('APPROVE_BLOCKED_INDEX_PENDING_TEXT', code,
                      '本屏必须保留「正在建索引所以不能复核」这句话')


# ══════════════════════════════════════════════════════════════════════════
# 4c) 索引建立中的自动刷新：有界、只在有 pending 时跑、停下要说清原因
# ══════════════════════════════════════════════════════════════════════════

#: 停下来的两种措辞：它们只允许存在于视图模型（uploadHonesty.ts），
#: 不允许再在页面里抄一份——两处文案必然漂移成两种说法。
INDEX_WATCH_STOP_SENTENCES = (
    '本页已停止自动刷新',
    '后台处理器未运行：索引不会自行推进',
)


def index_watch_wiring(source):
    """自动刷新的四条纪律是否真的写在 `FilesPage.vue` 的代码里。

    「次数上限」本身住在纯函数 `nextIndexWatch` 里（见 test_frontend_index_watch.py 的
    执行判据）；页面这边钉的是**它必须听决策的**：决策说不是 watching 就停、只在真有
    pending 时决策、处理器确定不在时把这件事告诉决策函数、卸载后不再循环。
    """
    loop = function_body(source, 'runIndexWatch')
    start = function_body(source, 'syncIndexWatch')
    return {
        'obeys_decision': "indexWatchState.value === 'watching'" in loop,
        'unmount_safe': 'while (!disposed' in loop,
        'only_with_pending': bool(re.search(r'pending:\s*pendingIndexIds\.value\.length', start)),
        'stops_on_dead_worker': bool(re.search(r'workerDown:\s*workerStopsIndex\.value', start)),
        'reports_stale_read': bool(re.search(r'staleRead:\s*stale', start)),
        'keeps_the_budget_on_stale_read': bool(re.search(r'if \(!stale\) indexWatchKey = key', start)),
    }


class IndexWatchWiringTests(unittest.TestCase):
    """纯逻辑判据在 `test_frontend_index_watch.py`（真的用 node 跑）；这里钉接线。"""

    def setUp(self):
        self.page = read(FILES_PAGE)
        self.honesty = read(UPLOAD_HONESTY)

    def test_the_loop_stops_when_the_decision_says_so(self):
        wiring = index_watch_wiring(self.page)
        self.assertTrue(wiring['obeys_decision'],
                        '循环没有重新决策就继续：上限/处理器状态都拦不住它')
        self.assertTrue(wiring['unmount_safe'],
                        '离开页面后仍在轮询：请求与状态写入都会打到已卸载的组件上')

    def test_the_attempt_budget_has_exactly_one_source(self):
        # 上限住在 nextIndexWatch 里并被行为判据执行；页面若自己再写一份，
        # 两份预算就会漂移（这正是本仓库反复强调的「同一事实两套实现」）。
        page = strip_comments(self.page)
        self.assertIn('nextIndexWatch', page, '页面必须调用那个纯函数来决策')
        self.assertNotIn('INDEX_WATCH_MAX_ATTEMPTS', page,
                         '页面自己又实现了一份次数上限：两份预算必然漂移')
        self.assertIn('INDEX_WATCH_MAX_ATTEMPTS', strip_comments(self.honesty))

    def test_the_watch_only_starts_when_there_really_is_a_pending_row(self):
        self.assertTrue(index_watch_wiring(self.page)['only_with_pending'],
                        '没有 pending 行也会开始刷新：空闲时白打请求')

    def test_a_dead_worker_stops_the_watch(self):
        self.assertTrue(index_watch_wiring(self.page)['stops_on_dead_worker'],
                        '处理器没在运行却继续定时刷新：索引不可能自己推进，这是假进度')
        code = strip_comments(self.honesty)
        self.assertIn('worker_down', code, '停止状态必须有一个明确的取值')

    def test_the_page_renders_the_notice_from_the_view_model(self):
        page = strip_comments(self.page)
        self.assertIn('indexWatchText', page, '提示必须来自视图模型计算出来的那一份')
        self.assertIn('indexWatchNotice', page, '提示必须由纯函数产出，便于被判据直接调用')
        for sentence in INDEX_WATCH_STOP_SENTENCES:
            self.assertNotIn(sentence, page,
                             '页面里又抄了一份停止文案：两处迟早会给出不同说法')
            self.assertIn(sentence, self.honesty, '停止文案必须存在于视图模型里')

    def test_the_interval_in_the_notice_follows_the_poll_interval(self):
        # 写死「1.5 秒」会在 POLL_INTERVAL_MS 改动后变成假话；提示文本必须由常量算出来。
        code = strip_comments(self.honesty)
        self.assertIn('POLL_INTERVAL_MS / 1000', code,
                      '提示里的间隔必须由 POLL_INTERVAL_MS 派生，不得写死')

    def test_the_wiring_check_is_not_vacuous(self):
        base = index_watch_wiring(self.page)
        self.assertEqual(base, {'obeys_decision': True, 'unmount_safe': True,
                                'only_with_pending': True, 'stops_on_dead_worker': True,
                                'reports_stale_read': True,
                                'keeps_the_budget_on_stale_read': True})
        cases = (
            ('obeys_decision', r"indexWatchState\.value === 'watching'", 'false'),
            ('unmount_safe', r'while\s*\(!disposed', 'while (true'),
            ('only_with_pending', r'pending:\s*pendingIndexIds\.value\.length', 'pending: 0'),
            ('stops_on_dead_worker', r'workerDown:\s*workerStopsIndex\.value', 'workerDown: false'),
            ('reports_stale_read', r'staleRead:\s*stale', 'staleRead: false'),
            ('keeps_the_budget_on_stale_read', r'if \(!stale\) indexWatchKey = key',
             'indexWatchKey = key'),
        )
        for key, pattern, replacement in cases:
            with self.subTest(case=key):
                mutated = re.sub(pattern, replacement, self.page, count=1)
                self.assertNotEqual(mutated, self.page, '变异没有生效，判据失去意义')
                self.assertFalse(index_watch_wiring(mutated)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')

    def test_a_failed_list_read_does_not_reset_the_watch_budget(self):
        # 读失败 → 列表清空 → pending 变 0。若此处把指纹写成 ''，恢复后 key 又从 '' 变回
        # 原值，于是每次都重置预算：失败/成功交替就等于没有上限。
        body = function_body(self.page, 'syncIndexWatch')
        self.assertRegex(body, r'if \(!stale\) indexWatchKey = key',
                         '读失败时更新了指纹，预算会被反复重置')
        # 陈旧读取这条事实必须来自 load() 的真实结果，而不是本地猜测。
        self.assertIn('lastLoadFailed = true', self.page)
        self.assertIn('lastLoadFailed = false', self.page)


# ══════════════════════════════════════════════════════════════════════════
# 4d) 引用卡片的来源类型：以服务端三态字段为准，不得本地重推布尔值
# ══════════════════════════════════════════════════════════════════════════

CITATION_HONESTY = FRONTEND / 'components' / 'chat' / 'citationHonesty.ts'


def citation_ocr_wiring(panel_source, module_source):
    """三条必须同时成立的接线：判定来自模块、模板不做本地推导、未知不被吞掉。"""
    panel = strip_comments(panel_source)
    module = strip_comments(module_source)
    return {
        'imports_the_module': bool(re.search(
            r"from\s*'\./citationHonesty'", panel)),
        'renders_through_the_module': ('citationOcrText(' in panel
                                       and 'citationOcrState(' in panel),
        'no_local_boolean': ('citationHasOcr' not in panel
                             and 'source_blocks' not in panel),
        'tri_state_in_module': ('contains_unverified_ocr === true' in module
                                and 'contains_unverified_ocr === false' in module
                                and "'unknown'" in module),
    }


class CitationOcrWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_citation_ocr.py`（真的用 node 跑）；这里钉接线。"""

    def setUp(self):
        self.panel = read(CHAT_PANEL)
        self.module = read(CITATION_HONESTY)

    def test_the_panel_renders_the_source_type_through_the_shared_module(self):
        wiring = citation_ocr_wiring(self.panel, self.module)
        self.assertTrue(wiring['imports_the_module'], '判定必须来自 chat/citationHonesty.ts')
        self.assertTrue(wiring['renders_through_the_module'],
                        '模板必须渲染模块给出的状态与措辞')
        self.assertTrue(wiring['no_local_boolean'],
                        '面板里又出现了从 source_blocks 本地推导的布尔值：未知会被渲染成「已核对」')
        self.assertTrue(wiring['tri_state_in_module'], '三态判定必须在模块里')

    def test_the_field_is_declared_in_the_api_type(self):
        # 前端依赖的字段必须在契约里写出来，否则下一个人不知道它有第三个取值。
        self.assertRegex(read(UPLOAD_TYPES), r'contains_unverified_ocr\?:\s*boolean\s*\|\s*null',
                         'api/types.ts 未声明 contains_unverified_ocr 的三态')

    def test_the_two_states_are_visually_distinguished(self):
        code = strip_comments(self.panel)
        self.assertIn('cite-ocr-', code, '两种来源提示需要可区分的类名')
        self.assertIn('data-testid="cite-ocr-notice"', code,
                      '浏览器验收需要一个稳定的定位点')

    def test_the_wiring_check_is_not_vacuous(self):
        base = citation_ocr_wiring(self.panel, self.module)
        self.assertEqual(base, {'imports_the_module': True, 'renders_through_the_module': True,
                                'no_local_boolean': True, 'tri_state_in_module': True})
        # 1) 面板改回本地推导（替换**全部**调用点，否则还剩一处就仍然算通过）
        mutated_panel = self.panel.replace('citationOcrText(c)', 'citationHasOcr(c)')
        self.assertNotEqual(mutated_panel, self.panel, '变异没有生效，判据失去意义')
        wiring = citation_ocr_wiring(mutated_panel, self.module)
        self.assertFalse(wiring['renders_through_the_module'],
                         '模板不再渲染模块措辞，判据却没变红')
        self.assertFalse(wiring['no_local_boolean'],
                         '面板重新出现本地布尔推导，判据却没变红')
        # 2) 不再从共享模块导入
        mutated_import = self.panel.replace("from './citationHonesty'", "from './other'")
        self.assertNotEqual(mutated_import, self.panel)
        self.assertFalse(citation_ocr_wiring(mutated_import, self.module)['imports_the_module'])
        # 3) 模块把三态压成两态（未知并入「没问题」）：必须变红
        mutated_module = self.module.replace('contains_unverified_ocr === false',
                                             'contains_unverified_ocr !== true', 1)
        self.assertNotEqual(mutated_module, self.module, '变异没有生效，判据失去意义')
        self.assertFalse(citation_ocr_wiring(self.panel, mutated_module)['tri_state_in_module'])


# ══════════════════════════════════════════════════════════════════════════
# 4e) 失败运行：错误码必须被渲染，运行记录必须可达
# ══════════════════════════════════════════════════════════════════════════

RUN_ERRORS = FRONTEND / 'components' / 'chat' / 'runErrors.ts'


def run_error_wiring(panel_source, runs_source):
    """两条接线：失败消息/思考步骤渲染码，运行记录深链接得住。"""
    panel = strip_comments(panel_source)
    runs = strip_comments(runs_source)
    return {
        'message_shows_code': bool(re.search(r'runErrorLine\(\s*m\.error\s*\)', panel)),
        'trace_shows_code': bool(re.search(r'traceErrorLine\(\s*ev\.error_code\s*\)', panel)),
        'link_goes_through_helper': ('openRun(' in panel
                                     and 'runRecordLink(' in panel
                                     and "'/runs'" not in panel),
        'page_opens_the_linked_run': bool(re.search(r'route\.query\.run', runs))
                                      and bool(re.search(r'\bopen\(', runs)),
    }


class RunErrorWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_run_errors.py`（真的用 node 跑）；这里钉接线。"""

    def setUp(self):
        self.panel = read(CHAT_PANEL)
        self.runs = read(RUNS_PAGE)

    def test_the_failed_run_and_its_steps_show_their_codes(self):
        wiring = run_error_wiring(self.panel, self.runs)
        self.assertTrue(wiring['message_shows_code'],
                        '失败消息没有渲染服务端错误码：三种失败在界面上长得一样')
        self.assertTrue(wiring['trace_shows_code'],
                        '思考过程里失败的那一步没带上错误码')

    def test_the_run_record_is_reachable_from_the_failed_message(self):
        wiring = run_error_wiring(self.panel, self.runs)
        self.assertTrue(wiring['link_goes_through_helper'],
                        '运行记录深链必须经过 runRecordLink（无 run_id 时不造空链接）')
        self.assertTrue(wiring['page_opens_the_linked_run'],
                        '运行记录页没有处理 ?run=：点了深链只会落在列表顶部')
        self.assertIn('data-testid="chat-run-link"', strip_comments(self.panel))
        self.assertIn('data-testid="chat-run-error"', strip_comments(self.panel))

    def test_the_page_does_not_require_the_run_to_be_in_the_loaded_page(self):
        # 详情接口按 id 取数；深链不得依赖「那条运行恰好在前 30 条里」。
        body = function_body(self.runs, 'openFromQuery')
        self.assertIn('open(', body, '深链必须直接打开详情')
        self.assertNotRegex(body, r'runs\.value\.(find|some)',
                            '深链在列表里找了一遍：不在本页就直接打不开')

    def test_the_wiring_check_is_not_vacuous(self):
        base = run_error_wiring(self.panel, self.runs)
        self.assertEqual(base, {'message_shows_code': True, 'trace_shows_code': True,
                                'link_goes_through_helper': True,
                                'page_opens_the_linked_run': True})
        cases = (
            ('message_shows_code', r'runErrorLine\(\s*m\.error\s*\)',
             'runErrorLine(undefined)', self.panel),
            ('trace_shows_code', r'traceErrorLine\(\s*ev\.error_code\s*\)',
             'traceErrorLine(undefined)', self.panel),
            ('link_goes_through_helper', r'runRecordLink\(', 'handBuiltLink(', self.panel),
            ('page_opens_the_linked_run', r'route\.query\.run', 'route.query.other', self.runs),
        )
        for key, pattern, replacement, source in cases:
            with self.subTest(case=key):
                # 替换**全部**出现处：这些判据在模板里本来就有两处调用，
                # 只抹掉一处还剩一处，变异会假绿。
                mutated = re.sub(pattern, replacement, source)
                self.assertNotEqual(mutated, source, '变异没有生效，判据失去意义')
                panel, runs = (mutated, self.runs) if source is self.panel else (self.panel, mutated)
                self.assertFalse(run_error_wiring(panel, runs)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4f) 限定文件：身份校验镜像服务端、刷新入口真的存在、选择不会被悄悄换掉
# ══════════════════════════════════════════════════════════════════════════

DOCUMENT_SELECTION = FRONTEND / 'components' / 'chat' / 'documentSelection.ts'


def document_selection_wiring(panel_source, module_source):
    """四条接线：校验走镜像、刷新有调用点、选择记身份、刷新后如实说明。"""
    panel = strip_comments(panel_source)
    module = strip_comments(module_source)
    return {
        'selectable_uses_the_mirror': bool(re.search(r'selectionProblem\(\s*d\s*\)', panel)),
        'refresh_has_a_caller': bool(re.search(r'loadDocuments\(\s*true\s*\)', panel)),
        'selection_records_identity': bool(re.search(r'identityOf\(\s*d\s*\)', panel)),
        'prune_reports_the_reason': ('pruneSelection(' in panel
                                     and 'selectionPruneNotice(' in panel
                                     and 'SELECTION_UNUSABLE_TEXT' in module),
    }


class DocumentSelectionWiringTests(unittest.TestCase):
    """行为与跨语言镜像判据在 `test_frontend_document_selection.py`；这里钉接线。"""

    def setUp(self):
        self.panel = read(CHAT_PANEL)
        self.module = read(DOCUMENT_SELECTION)

    def test_the_selector_validates_through_the_shared_mirror(self):
        self.assertTrue(document_selection_wiring(self.panel, self.module)['selectable_uses_the_mirror'],
                        '勾选条件没有走 selectionProblem：只查 parser_version 时，'
                        'doc_version/sha256 不合规的行仍可勾选，提交后被 422 拒')
        self.assertEqual(self.panel.count('parser_version.length > 0'), 0,
                         '面板里又留着只判 parser_version 的旧判据')

    def test_the_refresh_entry_point_exists_and_is_wired(self):
        wiring = document_selection_wiring(self.panel, self.module)
        self.assertTrue(wiring['refresh_has_a_caller'],
                        'loadDocuments(force) 的 force 没有调用点：刷新入口是个死参数')
        page = strip_comments(self.panel)
        self.assertIn('data-testid="chat-doc-refresh"', page)
        self.assertIn('data-testid="chat-doc-retry"', page,
                      '读取失败时也要能重试，而不是只能关掉菜单再开一次')

    def test_a_refresh_cannot_silently_change_the_selected_version(self):
        wiring = document_selection_wiring(self.panel, self.module)
        self.assertTrue(wiring['selection_records_identity'],
                        '选择时没有记下身份，刷新后无法判断同一个 id 是否换了版本')
        self.assertTrue(wiring['prune_reports_the_reason'])
        page = strip_comments(self.panel)
        self.assertIn('data-testid="chat-doc-selection-notice"', page,
                      '取消选择必须说出来，不能让已选数量悄悄变少')

    def test_the_module_mirrors_every_server_field(self):
        module = strip_comments(self.module)
        for token in ('DOCUMENT_ID_RE', 'SHA256_RE', 'MAX_PARSER_VERSION_CHARS',
                      'Number.isInteger(version)'):
            self.assertIn(token, module, f'镜像缺少 {token}')
        # 点名镜像对象是**注释**的职责，所以这里看原文（strip_comments 会把它抹掉）。
        self.assertIn('document_selection', self.module,
                      '模块必须点名它镜像的是服务端哪个函数')

    def test_the_wiring_check_is_not_vacuous(self):
        base = document_selection_wiring(self.panel, self.module)
        self.assertEqual(base, {'selectable_uses_the_mirror': True,
                                'refresh_has_a_caller': True,
                                'selection_records_identity': True,
                                'prune_reports_the_reason': True})
        cases = (
            ('selectable_uses_the_mirror', r'selectionProblem\(\s*d\s*\)',
             'true', self.panel),
            ('refresh_has_a_caller', r'loadDocuments\(\s*true\s*\)', 'loadDocuments()', self.panel),
            ('selection_records_identity', r'identityOf\(\s*d\s*\)', '{}', self.panel),
            ('prune_reports_the_reason', r'selectionPruneNotice\(', 'noNotice(', self.panel),
        )
        for key, pattern, replacement, source in cases:
            with self.subTest(case=key):
                mutated = re.sub(pattern, replacement, source)
                self.assertNotEqual(mutated, source, '变异没有生效，判据失去意义')
                panel, module = (mutated, self.module) if source is self.panel else (self.panel, mutated)
                self.assertFalse(document_selection_wiring(panel, module)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4g) 证据链接必须钉在登记的那一版上（来源权威「依据」+ 字段复核「定位原页」）
# ══════════════════════════════════════════════════════════════════════════

USE_AUTHORITY = FRONTEND / 'components' / 'authority' / 'useAuthority.ts'
LOCATOR_OVERLAY = FRONTEND / 'components' / 'fields' / 'LocatorOverlay.vue'


def evidence_link_wiring(authority_source, overlay_source, fields_source, page_source, client_source):
    authority = strip_comments(authority_source)
    overlay = strip_comments(overlay_source)
    fields = strip_comments(fields_source)
    page = strip_comments(page_source)
    client = strip_comments(client_source)
    return {
        'basis_pins_the_identity': ('document_version' in function_body(authority, 'basisHref')
                                    and 'source_sha256' in function_body(authority, 'basisHref')),
        'one_url_implementation': 'documentFileUrl(' in function_body(authority, 'basisPageHref'),
        'draft_pins_when_parseable': 'selectionFromDraft(' in page,
        'overlay_takes_a_selection': ':selection=' in fields and 'props.selection' in overlay,
        'both_or_neither': bool(re.search(r'version != null && sha != null', client)),
    }


class EvidenceLinkWiringTests(unittest.TestCase):
    """行为与交叉语言判据在 `test_frontend_evidence_links.py`；这里钉接线。"""

    def setUp(self):
        self.authority = read(USE_AUTHORITY)
        self.overlay = read(LOCATOR_OVERLAY)
        self.fields_page = read(FIELDS_PAGE)
        self.authority_page = read(AUTHORITY_PAGE)
        self.client = read(CLIENT_TS)

    def wiring(self):
        return evidence_link_wiring(self.authority, self.overlay, self.fields_page,
                                    self.authority_page, self.client)

    def test_the_authority_basis_link_is_version_pinned(self):
        self.assertTrue(self.wiring()['basis_pins_the_identity'],
                        '依据链接没有带上登记时的 document_version/source_sha256：'
                        '文档一改版，点开看到的就是另一版内容')
        self.assertTrue(self.wiring()['one_url_implementation'],
                        'URL 必须复用 client.ts 的 documentFileUrl，别再手抄一份 query 拼法')
        self.assertTrue(self.wiring()['draft_pins_when_parseable'],
                        '登记表单里的依据预览也要尽量钉住（能解析出合法版本/哈希时）')

    def test_the_fields_page_overlay_is_version_pinned(self):
        self.assertTrue(self.wiring()['overlay_takes_a_selection'],
                        '定位原页没有接收事实所属版本：页面图按当前头取，可能不是这条事实的那一版')
        self.assertIn('expected_version', strip_comments(self.overlay),
                      '浮层的失败文案必须说明它是按登记版本索取的（失败可能是 409）')

    def test_a_one_sided_identity_is_never_sent_to_the_server(self):
        # 服务端 `_expected_document` 对「只给一个」直接 422：URL 构造必须是「两个都给」或「都不给」。
        self.assertTrue(self.wiring()['both_or_neither'],
                        'selectionQuery 仍可能只带一个 expected_*，那是一个必然被拒的地址')
        self.assertNotIn('if (selection.version != null) search.set', strip_comments(self.client))

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'basis_pins_the_identity': True, 'one_url_implementation': True,
                                'draft_pins_when_parseable': True,
                                'overlay_takes_a_selection': True, 'both_or_neither': True})
        cases = (
            ('basis_pins_the_identity', r'document_version', 'documentVersion', self.authority),
            ('one_url_implementation', r'documentFileUrl\(', 'handBuiltFileUrl(', self.authority),
            ('draft_pins_when_parseable', r'selectionFromDraft\(', 'noSelection(', self.authority_page),
            ('overlay_takes_a_selection', r'props\.selection', 'props.documentId', self.overlay),
            ('both_or_neither', r'version != null && sha != null', 'version != null', self.client),
        )
        for key, pattern, replacement, source in cases:
            with self.subTest(case=key):
                mutated = re.sub(pattern, replacement, source)
                self.assertNotEqual(mutated, source, '变异没有生效，判据失去意义')
                parts = {'authority': self.authority, 'overlay': self.overlay,
                         'fields': self.fields_page, 'page': self.authority_page,
                         'client': self.client}
                parts[{self.authority: 'authority', self.overlay: 'overlay',
                       self.authority_page: 'page', self.client: 'client'}[source]] = mutated
                self.assertFalse(
                    evidence_link_wiring(parts['authority'], parts['overlay'], parts['fields'],
                                         parts['page'], parts['client'])[key],
                    f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4h) 对话页的两条常规交互：停止生成 + 只在底部时跟随滚动
# ══════════════════════════════════════════════════════════════════════════

SCROLL_FOLLOW = FRONTEND / 'components' / 'chat' / 'scrollFollow.ts'


def chat_controls_wiring(panel_source, main_source, client_source):
    """四条接线：能停、停止如实说、只在底部时跟随、回到底部有入口。"""
    panel = strip_comments(panel_source)
    main = strip_comments(main_source)
    client = strip_comments(client_source)
    return {
        'panel_emits_stop': bool(re.search(r"\(e:\s*'stop'\)", panel))
                            and 'chat-stop' in panel
                            and bool(re.search(r"emit\('stop'\)", panel)),
        'stopped_is_not_a_failure': ('runStoppedNotice(' in panel
                                     and "m.status === 'stopped'" in panel),
        'page_can_abort_the_stream': (bool(re.search(r'new AbortController\(\)', main))
                                      and 'controller.signal' in main
                                      and 'ChatAbortedError' in main
                                      and '@stop="stopGeneration"' in main),
        'client_forwards_the_signal': ('options.signal' in client
                                       and 'ChatAbortedError' in client),
        'scroll_follows_only_at_the_bottom': (bool(re.search(r'@scroll\.passive="onMessagesScroll"', panel))
                                             and 'isAtBottom(' in panel
                                             and 'chat-jump-bottom' in panel),
    }


class ChatControlsWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_chat_controls.py`；这里钉接线。"""

    def setUp(self):
        self.panel = read(CHAT_PANEL)
        self.main = read(MAIN_PAGE)
        self.client = read(CLIENT_TS)

    def wiring(self):
        return chat_controls_wiring(self.panel, self.main, self.client)

    def test_the_running_state_offers_a_stop_control(self):
        self.assertTrue(self.wiring()['panel_emits_stop'],
                        '运行中仍然只有一个 disabled 的发送键：用户无法停止生成')
        self.assertTrue(self.wiring()['page_can_abort_the_stream'],
                        '外壳没有 AbortController / 没有处理 @stop：停止按钮点了也没用')

    def test_the_client_actually_forwards_the_abort_signal(self):
        self.assertTrue(self.wiring()['client_forwards_the_signal'],
                        'streamChat 没有把 signal 交给 fetch，也没有把中断换成可识别的错误：'
                        '界面无法区分「用户停止」与「服务端失败」')

    def test_a_stopped_run_is_reported_as_stopped_not_failed(self):
        self.assertTrue(self.wiring()['stopped_is_not_a_failure'],
                        '停止被渲染成失败（或有停止态却没有如实措辞）')
        page = strip_comments(self.panel)
        self.assertIn('data-testid="chat-stopped"', page)
        self.assertNotIn("m.status === 'error' && m.stopped", page)

    def test_the_scroll_follow_is_position_aware(self):
        self.assertTrue(self.wiring()['scroll_follows_only_at_the_bottom'],
                        '滚动仍然无条件跟随：用户往上读旧内容时会被拽回底部')
        page = strip_comments(self.panel)
        self.assertIn('data-testid="chat-jump-bottom"', page, '缺少回到底部的入口')
        body = function_body(page, 'scrollToEnd')
        self.assertRegex(body, r'if \(!force && !followBottom\.value\) return',
                         'scrollToEnd 必须默认受 followBottom 约束（只有显式 force 才强制）')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'panel_emits_stop': True, 'stopped_is_not_a_failure': True,
                                'page_can_abort_the_stream': True,
                                'client_forwards_the_signal': True,
                                'scroll_follows_only_at_the_bottom': True})
        cases = (
            ('panel_emits_stop', r"emit\('stop'\)", 'noop()', self.panel),
            ('stopped_is_not_a_failure', r'runStoppedNotice\(', 'noNotice(', self.panel),
            ('page_can_abort_the_stream', r'new AbortController\(\)', 'null', self.main),
            ('client_forwards_the_signal', r'options\.signal', 'undefined', self.client),
            ('scroll_follows_only_at_the_bottom', r'isAtBottom\(', 'alwaysTrue(', self.panel),
        )
        for key, pattern, replacement, source in cases:
            with self.subTest(case=key):
                mutated = re.sub(pattern, replacement, source)
                self.assertNotEqual(mutated, source, '变异没有生效，判据失去意义')
                panel, main, client = self.panel, self.main, self.client
                if source is self.panel:
                    panel = mutated
                elif source is self.main:
                    main = mutated
                else:
                    client = mutated
                self.assertFalse(chat_controls_wiring(panel, main, client)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4i) 答案渲染（安全 Markdown）与复制
# ══════════════════════════════════════════════════════════════════════════

CLIPBOARD = FRONTEND / 'components' / 'chat' / 'clipboard.ts'


def answer_render_wiring(panel_source):
    """安全渲染 + 复制的接线：v-html 只能接安全渲染器的输出。

    第 21 轮加代码块复制按钮时，这里从「v-html 直接是 renderMarkdown(...)」变成了
    「v-html 是 answerHtml(...)，而 answerHtml = decorateCodeBlocks(renderMarkdown(...))」——
    安全性质没变（装饰只是往**已转义**的 HTML 里插常量按钮），所以判据改成追这条不变量：
    唯一的 v-html 必须走 answerHtml，且 answerHtml 里必须以 renderMarkdown 为唯一来源。
    """
    panel = strip_comments(panel_source)
    interpolations = re.findall(r'v-html="([^"]*)"', panel)
    answer_body = function_body(panel, 'answerHtml')
    return {
        'imports_the_shared_renderer': "from '../wiki/markdown'" in panel,
        'v_html_only_from_the_renderer': (len(interpolations) == 1
                                          and interpolations[0].strip().startswith('answerHtml(')
                                          and 'decorateCodeBlocks(renderMarkdown(' in answer_body),
        'user_bubble_stays_plain': bool(re.search(r'user-bubble">\{\{ m\.content \}\}', panel)),
        'copy_uses_the_shared_helper': ('copyPlainText(' in panel
                                        and "from './clipboard'" in panel),
        'copy_state_is_visible': bool(re.search(r'copyState\[m\.id\]', panel)),
        'rendered_html_is_styled': ':deep(' in panel,
        'code_blocks_are_styled': bool(re.search(r'pre\.md-pre', panel))
                                  and bool(re.search(r"attr\(data-lang\)", panel)),
    }


class AnswerRenderWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_answer_markdown.py`；这里钉接线与安全边界。"""

    def setUp(self):
        self.panel = read(CHAT_PANEL)

    def test_the_answer_is_rendered_through_the_safe_renderer_only(self):
        wiring = answer_render_wiring(self.panel)
        self.assertTrue(wiring['imports_the_shared_renderer'],
                        '没有复用 components/wiki/markdown.ts 的安全渲染器')
        self.assertTrue(wiring['v_html_only_from_the_renderer'],
                        'v-html 接到了渲染器以外的东西：模型输出是不可信文本，'
                        '直接插进 DOM 就是注入面')
        self.assertTrue(wiring['user_bubble_stays_plain'],
                        '用户气泡必须保持纯文本：用户敲什么就显示什么')

    def test_rendered_markup_is_actually_styled(self):
        # scoped 样式打不到 v-html 的内容：没有 :deep() 时表格/列表/代码块会没有边框与缩进，
        # 「渲染了」和「排版了」是两件事。
        self.assertTrue(answer_render_wiring(self.panel)['rendered_html_is_styled'],
                        '渲染后的块没有任何 :deep() 样式：等于只去了标记、没排版')

    def test_the_copy_action_can_report_failure(self):
        wiring = answer_render_wiring(self.panel)
        self.assertTrue(wiring['copy_uses_the_shared_helper'],
                        '复制必须走 chat/clipboard.ts（失败要能说出来）')
        self.assertTrue(wiring['copy_state_is_visible'],
                        '复制按钮的文案没有接到结果状态：失败也会显示「已复制」')
        self.assertIn('data-testid="chat-copy"', strip_comments(self.panel))

    def test_the_safety_pin_is_not_vacuous(self):
        base = answer_render_wiring(self.panel)
        self.assertEqual(base, {'imports_the_shared_renderer': True,
                                'v_html_only_from_the_renderer': True,
                                'user_bubble_stays_plain': True,
                                'copy_uses_the_shared_helper': True,
                                'copy_state_is_visible': True,
                                'rendered_html_is_styled': True,
                                'code_blocks_are_styled': True})
        cases = (
            ('v_html_only_from_the_renderer', r'v-html="answerHtml\(m\.content\)"',
             'v-html="m.content"'),
            ('user_bubble_stays_plain', r'user-bubble">\{\{ m\.content \}\}',
             'user-bubble" v-html="renderMarkdown(m.content)">'),
            ('copy_uses_the_shared_helper', r'copyPlainText\(', 'navigator.clipboard.writeText('),
            ('copy_state_is_visible', r"copyState\[m\.id\]", "'复制'"),
            ('rendered_html_is_styled', r':deep\(', '>'),
            ('code_blocks_are_styled', r'pre\.md-pre', 'pre'),
            ('imports_the_shared_renderer', r"from '\.\./wiki/markdown'", "from 'marked'"),
        )
        for key, pattern, replacement in cases:
            with self.subTest(case=key):
                mutated = re.sub(pattern, replacement, self.panel)
                self.assertNotEqual(mutated, self.panel, '变异没有生效，判据失去意义')
                self.assertFalse(answer_render_wiring(mutated)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4j) 重新生成：判定同源、参数记在当时、与 send 共用同一条运行路径
# ══════════════════════════════════════════════════════════════════════════

REGENERATE = FRONTEND / 'components' / 'chat' / 'regenerate.ts'


def regenerate_wiring(panel_source, main_source, types_source):
    """四条接线：按钮与动作同源、参数记在当时、共用运行路径、契约有字段。"""
    panel = strip_comments(panel_source)
    main = strip_comments(main_source)
    return {
        'button_uses_the_shared_check': bool(re.search(r'canRegenerate\(m\)', panel))
                                        and 'regenerateSource(' in panel,
        # 事件负载的形状必须两边对上：模板 `@regenerate="regenerate"` 会把**负载对象**传进
        # 处理器，而第 9 轮处理器按裸 id 写（`messageId: string`）→ 永远匹配不到消息 →
        # 「重新生成」是个静默空操作，只有用浏览器点一下才会发现。
        'panel_emits_regenerate': bool(re.search(r"emit\('regenerate', \{ messageId:", panel)),
        'page_reads_the_payload': bool(re.search(r'payload\?\.messageId', main)),
        'records_the_request': bool(re.search(r'request:\s*\{\s*question', main)),
        'shares_the_run_path': ('runInto(' in function_body(main, 'send')
                                and 'runInto(' in function_body(main, 'regenerate')),
        'contract_has_the_field': 'request?:' in types_source,
    }


class RegenerateWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_regenerate.py`；这里钉接线。"""

    def setUp(self):
        self.panel = read(CHAT_PANEL)
        self.main = read(MAIN_PAGE)
        self.types = read(UPLOAD_TYPES).replace('UploadListItem', 'DocumentSummary')

    def wiring(self):
        return regenerate_wiring(self.panel, self.main, read(UPLOAD_TYPES))

    def test_the_button_and_the_action_use_one_decision(self):
        self.assertTrue(self.wiring()['button_uses_the_shared_check'],
                        '按钮的显示条件没有走 regenerateSource：会出现「点了没反应」的按钮')
        self.assertTrue(self.wiring()['panel_emits_regenerate'])
        self.assertIn('data-testid="chat-regenerate"', strip_comments(self.panel))

    def test_regeneration_reuses_the_question_it_is_regenerating(self):
        self.assertTrue(self.wiring()['records_the_request'],
                        '发送时没有把提问参数（模式/限定文件）记在用户消息上：'
                        '重新生成只能拿当前选择器里的值凑，那会变成另一个问题')
        self.assertTrue(self.wiring()['contract_has_the_field'],
                        'ChatMessage 契约里没有 request 字段')

    def test_send_and_regenerate_share_one_run_path(self):
        # 停止、错误码、证据图、置信度这些处理必须只有一处；否则重新生成会长成第二份
        # handler，两处的行为必然漂移（例如停止按钮对新生成的那次不生效）。
        self.assertTrue(self.wiring()['shares_the_run_path'],
                        'send 与 regenerate 没有共用 runInto：同一件事有了两份实现')
        self.assertIn('@regenerate="regenerate"', strip_comments(self.main))

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'button_uses_the_shared_check': True,
                                'panel_emits_regenerate': True,
                                'page_reads_the_payload': True,
                                'records_the_request': True,
                                'shares_the_run_path': True,
                                'contract_has_the_field': True})
        cases = (
            ('button_uses_the_shared_check', r'canRegenerate\(m\)', 'true', self.panel),
            ('panel_emits_regenerate', r"emit\('regenerate', \{ messageId: m\.id \}\)",
             'emit(\'noop\')', self.panel),
            ('page_reads_the_payload', r'payload\?\.messageId', 'payload', self.main),
            ('records_the_request', r'request:\s*\{\s*question', 'noop: { question', self.main),
            ('shares_the_run_path', r'await runInto\(assistant, decision\.request',
             'await noRun(assistant, decision.request', self.main),
            ('contract_has_the_field', r'request\?:', 'noRequest?:', read(UPLOAD_TYPES)),
        )
        for key, pattern, replacement, source in cases:
            with self.subTest(case=key):
                mutated = re.sub(pattern, replacement, source)
                self.assertNotEqual(mutated, source, '变异没有生效，判据失去意义')
                panel, main, types = self.panel, self.main, read(UPLOAD_TYPES)
                if source is self.panel:
                    panel = mutated
                elif source is self.main:
                    main = mutated
                else:
                    types = mutated
                self.assertFalse(regenerate_wiring(panel, main, types)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4k) 编辑已发问题：与重新生成同源判定、原位重跑、共用清空逻辑
# ══════════════════════════════════════════════════════════════════════════

def edit_wiring(panel_source, main_source):
    """五条接线：入口同源、有原位编辑器、外壳接管、原位重跑、与重新生成共用清空。"""
    panel = strip_comments(panel_source)
    main = strip_comments(main_source)
    edit_body = function_body(main, 'editQuestion')
    return {
        'entry_uses_the_shared_check': bool(re.search(r'canEdit\(m\)', panel))
                                        and 'editSource(' in panel,
        'panel_emits_edit': bool(re.search(r"emit\('edit'", panel)),
        'inline_editor_present': all(token in panel for token in (
            'chat-edit-input', 'chat-edit-submit', 'chat-edit-cancel', 'chat-edit-hint')),
        'page_handles_edit': '@edit="editQuestion"' in main and 'editQuestion(' in main,
        'edit_reruns_in_place': 'resetAnswer(' in edit_body and 'runInto(' in edit_body,
        # 被拒时不许静默丢掉用户刚写的内容：编辑器保持打开并显示原因
        'refusal_is_visible_in_the_editor': ('editError.value = decision.reason' in panel
                                             and 'data-testid="chat-edit-error"' in panel
                                             and 'editError' in panel),
        'page_surfaces_a_refused_edit': bool(re.search(r'这次编辑没有提交', main)),
        'shares_the_reset_with_regenerate': 'resetAnswer(' in function_body(main, 'regenerate'),
    }


class EditQuestionWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_regenerate.py`（EditQuestionBehaviourTests）；这里钉接线。"""

    def setUp(self):
        self.panel = read(CHAT_PANEL)
        self.main = read(MAIN_PAGE)

    def wiring(self):
        return edit_wiring(self.panel, self.main)

    def test_the_edit_entry_is_gated_by_the_shared_decision(self):
        self.assertTrue(self.wiring()['entry_uses_the_shared_check'],
                        '编辑按钮没有走 editSource：会出现「点了没反应」或改到不该改的提问')
        self.assertTrue(self.wiring()['panel_emits_edit'])
        self.assertIn('data-testid="chat-edit"', strip_comments(self.panel))

    def test_the_inline_editor_is_complete(self):
        self.assertTrue(self.wiring()['inline_editor_present'],
                        '原位编辑器缺东西（输入框 / 提交 / 取消 / 参数提示）——'
                        '少了提示，用户不知道会按哪个模式重问')

    def test_editing_reruns_in_place_with_the_shared_reset(self):
        self.assertTrue(self.wiring()['page_handles_edit'])
        self.assertTrue(self.wiring()['edit_reruns_in_place'],
                        '编辑没有在**原位**重跑：旧回答会与新运行的结果混在一起')
        self.assertTrue(self.wiring()['shares_the_reset_with_regenerate'],
                        '编辑与重新生成的清空逻辑各写一份：两处必然漂移')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'entry_uses_the_shared_check': True,
                                'panel_emits_edit': True,
                                'inline_editor_present': True,
                                'page_handles_edit': True,
                                'edit_reruns_in_place': True,
                                'shares_the_reset_with_regenerate': True,
                                'refusal_is_visible_in_the_editor': True,
                                'page_surfaces_a_refused_edit': True})
        cases = (
            ('entry_uses_the_shared_check', r'canEdit\(m\)', 'true', self.panel),
            ('panel_emits_edit', r"emit\('edit'", 'noop(', self.panel),
            ('inline_editor_present', r'chat-edit-submit', 'chat-submit', self.panel),
            ('page_handles_edit', r'@edit="editQuestion"', '@edit="noop"', self.main),
            ('edit_reruns_in_place', r'await runInto\(assistant, \{ \.\.\.decision\.request, question \}',
             'await noRun(assistant, question', self.main),
            # 锚点必须落在**含注释的原文**上（判据内部会 strip_comments，变异却是在原文上做的），
            # 而且第 24 轮在 resetAnswer 与 runInto 之间插了 rerunNotice 一行——旧的「两者相邻」
            # 锚点在 regenerate 里已经匹配不上（那里还隔着一行注释）。直接替换所有调用点：
            # 「不再共用清空逻辑」这件事本来指的就是两处都用它。
            ('shares_the_reset_with_regenerate', r'resetAnswer\(assistant\)',
             'noReset(assistant)', self.main),
            ('refusal_is_visible_in_the_editor', r'editError\.value = decision\.reason',
             'noop()', self.panel),
            ('page_surfaces_a_refused_edit', r'这次编辑没有提交', 'noop', self.main),
        )
        for key, pattern, replacement, source in cases:
            with self.subTest(case=key):
                mutated = re.sub(pattern, replacement, source)
                self.assertNotEqual(mutated, source, '变异没有生效，判据失去意义')
                panel, main = self.panel, self.main
                if source is self.panel:
                    panel = mutated
                else:
                    main = mutated
                self.assertFalse(edit_wiring(panel, main)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4l) 键盘与失败重试：Esc 停止生成、打开即聚焦、没跑起来的说「重试」
# ══════════════════════════════════════════════════════════════════════════

def chat_polish_wiring(panel_source):
    """三条主流期望：Esc 能停止、打开就能输入、失败重试与重新生成分开说。"""
    panel = strip_comments(panel_source)
    keydown = function_body(panel, 'onWindowKeydown')
    return {
        'escape_stops_generation': ("event.key !== 'Escape'" in keydown
                                    and 'props.running' in keydown
                                    and "emit('stop')" in keydown),
        'escape_does_not_fight_the_editor': 'editingId.value !== null' in keydown,
        'listener_is_removed': "removeEventListener('keydown', onWindowKeydown)" in panel,
        'composer_is_focused_on_open': 'textarea.value?.focus()' in panel,
        'retry_is_labelled_honestly': bool(re.search(r'\{\{ regenerateLabel\(m\) \}\}', panel)),
    }


class ChatPolishWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_regenerate.py`（RegenerateLabelBehaviourTests）；这里钉接线。"""

    def setUp(self):
        self.panel = read(CHAT_PANEL)

    def wiring(self):
        return chat_polish_wiring(self.panel)

    def test_escape_stops_generation(self):
        wiring = self.wiring()
        self.assertTrue(wiring['escape_stops_generation'],
                        'Esc 没有接到「停止生成」：主流 AI 应用里这是最常用的中断方式')
        self.assertTrue(wiring['escape_does_not_fight_the_editor'],
                        'Esc 同时被编辑框与全局处理器处理：取消编辑时会顺手停掉一次运行')

    def test_the_keyboard_listener_is_cleaned_up_and_the_composer_is_focused(self):
        wiring = self.wiring()
        self.assertTrue(wiring['listener_is_removed'],
                        '全局 keydown 没有在卸载时移除：离开页面后仍在监听')
        self.assertTrue(wiring['composer_is_focused_on_open'],
                        '打开对话没有聚焦输入框：用户要多点一次才能输入')

    def test_a_failed_request_is_labelled_retry_not_regenerate(self):
        self.assertTrue(self.wiring()['retry_is_labelled_honestly'],
                        '按钮文案写死了：网络失败时会说「重新生成」，让用户以为刚才有过回答')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'escape_stops_generation': True,
                                'escape_does_not_fight_the_editor': True,
                                'listener_is_removed': True,
                                'composer_is_focused_on_open': True,
                                'retry_is_labelled_honestly': True})
        cases = (
            ('escape_stops_generation', r'props\.running', 'false', self.panel),
            ('escape_does_not_fight_the_editor', r'editingId\.value !== null', 'false', self.panel),
            ('listener_is_removed', r"removeEventListener\('keydown', onWindowKeydown\)",
             "removeEventListener('keydown', noop)", self.panel),
            ('composer_is_focused_on_open', r'textarea\.value\?\.focus\(\)', 'noop()', self.panel),
            ('retry_is_labelled_honestly', r'\{\{ regenerateLabel\(m\) \}\}', '重新生成', self.panel),
        )
        for key, pattern, replacement, source in cases:
            with self.subTest(case=key):
                mutated = re.sub(pattern, replacement, source)
                self.assertNotEqual(mutated, source, '变异没有生效，判据失去意义')
                self.assertFalse(chat_polish_wiring(mutated)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4m) 模型未配置的前置提示：读配置事实、按判定显示、只出现在对话页
# ══════════════════════════════════════════════════════════════════════════

MODEL_NOTICE = FRONTEND / 'components' / 'chat' / 'modelNotice.ts'


def model_notice_wiring(main_source):
    """五条接线：读配置事实、判定同源、把 has_key 传进去、有动作链接、只在对话页。"""
    main = strip_comments(main_source)
    return {
        'reads_the_config_fact': ('configState: modelConfigState' in main
                                  and 'config: modelConfigView' in main),
        'gates_on_the_shared_decision': ('modelNotice(' in main
                                         and 'modelNoticeState.show' in main),
        'passes_the_key_fact_through': bool(re.search(r'modelConfigView\.value\?\.has_key', main)),
        'links_to_the_model_page': ('data-testid="chat-model-notice-link"' in main
                                    and ':to="modelNoticeState.to"' in main),
        'only_on_the_chat_tab': "activeView === 'chat' && modelNoticeState.show" in main,
    }


class ModelNoticeWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_model_notice.py`；这里钉接线。"""

    def setUp(self):
        self.main = read(MAIN_PAGE)

    def test_the_page_reads_the_config_fact_before_asking(self):
        wiring = model_notice_wiring(self.main)
        self.assertTrue(wiring['reads_the_config_fact'],
                        '问数页仍然只读服务健康：没配密钥的用户要先失败一次才知道')
        self.assertTrue(wiring['passes_the_key_fact_through'],
                        '没有把 has_key 交给判定，提示会与实际配置无关')
        self.assertTrue(wiring['gates_on_the_shared_decision'],
                        '显示条件没有走 modelNotice：措辞与判定会长出第二份')

    def test_the_notice_offers_the_action_and_stays_on_the_chat_tab(self):
        wiring = model_notice_wiring(self.main)
        self.assertTrue(wiring['links_to_the_model_page'],
                        '只给一句话没有入口：用户知道原因却不知道去哪儿配')
        self.assertTrue(wiring['only_on_the_chat_tab'],
                        '提示在证据轨迹页也显示：那是与提问无关的噪音')

    def test_the_wiring_check_is_not_vacuous(self):
        base = model_notice_wiring(self.main)
        self.assertEqual(base, {'reads_the_config_fact': True,
                                'gates_on_the_shared_decision': True,
                                'passes_the_key_fact_through': True,
                                'links_to_the_model_page': True,
                                'only_on_the_chat_tab': True})
        cases = (
            ('reads_the_config_fact', r'config: modelConfigView', 'config: null'),
            ('gates_on_the_shared_decision', r'modelNoticeState\.show', 'true'),
            ('passes_the_key_fact_through', r'modelConfigView\.value\?\.has_key', 'true'),
            ('links_to_the_model_page', r'data-testid="chat-model-notice-link"', 'class="mn-link"'),
            ('only_on_the_chat_tab', r"activeView === 'chat' && modelNoticeState\.show",
             'modelNoticeState.show'),
        )
        for key, pattern, replacement in cases:
            with self.subTest(case=key):
                mutated = re.sub(pattern, replacement, self.main)
                self.assertNotEqual(mutated, self.main, '变异没有生效，判据失去意义')
                self.assertFalse(model_notice_wiring(mutated)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4n) 服务状态灯可点（重新检测）+ 模型提示必须在顶栏**之外**
# ══════════════════════════════════════════════════════════════════════════

MODEL_ACCESS = FRONTEND / 'composables' / 'useModelAccess.ts'


def service_recheck_wiring(main_source, composable_source):
    """四条接线：外面能重新检测、检测中如实、点击真的重测、提示不挤进顶栏。"""
    main = strip_comments(main_source)
    composable = strip_comments(composable_source)
    refresh_body = function_body(composable, 'refresh')
    return {
        'page_takes_the_refresh_action': ('refresh: refreshService' in main
                                          and 'refreshService()' in main),
        'pill_is_a_clickable_button': ('data-testid="service-recheck"' in main
                                       and 'service-recheck' in main
                                       and bool(re.search(r'@click="recheckService"', main))),
        'recheck_reports_in_progress': "serviceState.value = 'checking'" in refresh_body,
        'hint_comes_from_one_place': bool(re.search(r':title="serviceHint"', main))
                                     and 'export function serviceHint(' in composable,
        'notice_sits_outside_the_topbar': bool(
            re.search(r'</header>\s*(?:<!--[^>]*-->\s*)*<p[^>]*data-testid="chat-model-notice"', main)),
    }


class ServiceRecheckWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_service_status.py`；这里钉接线与布局。"""

    def setUp(self):
        self.main = read(MAIN_PAGE)
        self.composable = read(MODEL_ACCESS)

    def wiring(self):
        return service_recheck_wiring(self.main, self.composable)

    def test_the_offline_pill_is_no_longer_a_dead_state(self):
        wiring = self.wiring()
        self.assertTrue(wiring['page_takes_the_refresh_action'],
                        'useModelAccess 导出了 refresh，但问数页从没调过它：'
                        '后端离线时只能刷新整页（能力写了、入口忘了）')
        self.assertTrue(wiring['pill_is_a_clickable_button'],
                        '状态灯仍是不可点的 span')
        self.assertTrue(wiring['recheck_reports_in_progress'],
                        '重新检测没有先进入「检测中」：点完状态灯纹丝不动，用户以为没生效')
        self.assertTrue(wiring['hint_comes_from_one_place'],
                        '提示语没有唯一来源（三个事实的措辞必须与 useModelAccess 一致）')

    def test_the_model_notice_is_not_a_topbar_flex_item(self):
        # 顶栏是 display:flex 的一行（左标题 / 中切换 / 右状态），提示挤进去会变成第四个
        # flex 子项，排版错乱（这是本轮修掉的一处自己引入的问题）。
        self.assertTrue(self.wiring()['notice_sits_outside_the_topbar'],
                        '模型提示在 <header class="topbar"> 里面：它会被当成第四个 flex 子项')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'page_takes_the_refresh_action': True,
                                'pill_is_a_clickable_button': True,
                                'recheck_reports_in_progress': True,
                                'hint_comes_from_one_place': True,
                                'notice_sits_outside_the_topbar': True})
        cases = (
            ('page_takes_the_refresh_action', r'refresh: refreshService', 'refresh: null', self.main),
            ('pill_is_a_clickable_button', r'@click="recheckService"', '@click="noop"', self.main),
            ('recheck_reports_in_progress', r"serviceState\.value = 'checking'\n  ", '', self.composable),
            ('hint_comes_from_one_place', r'export function serviceHint\(', 'function localHint(', self.composable),
        )
        for key, pattern, replacement, source in cases:
            with self.subTest(case=key):
                mutated = re.sub(pattern, replacement, source)
                self.assertNotEqual(mutated, source, '变异没有生效，判据失去意义')
                main, composable = self.main, self.composable
                if source is self.main:
                    main = mutated
                else:
                    composable = mutated
                self.assertFalse(service_recheck_wiring(main, composable)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4o) 证据图失败不再被静默吞掉：状态、原因、重试
# ══════════════════════════════════════════════════════════════════════════

EVIDENCE_STATE = FRONTEND / 'components' / 'chat' / 'evidenceState.ts'


def evidence_state_wiring(main_source):
    """四条接线：不再吞错、原因如实、失败可重试、切换会话先归零。"""
    main = strip_comments(main_source)
    loader = function_body(main, 'loadEvidence')
    return {
        # 只有一处 `getEvidence(` 调用点（在唯一的 loader 里），且它必然记录失败：
        # 再来一处「catch 里什么也不做」的调用就是静默吞错回来了。
        'no_silent_swallow': main.count('getEvidence(') == 1,
        'failure_is_recorded': ("evidenceStatus.state = 'failed'" in loader
                                 and 'errorTextFrom(' in loader),
        'retry_exists': ('data-testid="graph-evidence-retry"' in main
                         and bool(re.search(r'@click="reloadEvidence"', main))
                         and 'loadEvidence(evidenceRunId.value)' in main),
        'notice_is_rendered': 'data-testid="graph-evidence-notice"' in main,
        'history_load_resets_state': ('evidenceStatus.state = \'idle\'' in function_body(
            main, 'showEvidenceForHistory')),
        'one_loader_for_both_paths': (main.count('await loadEvidence(') == 2
                                      and 'getEvidence(' in loader),
    }


class EvidenceStateWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_evidence_state.py`；这里钉接线。"""

    def setUp(self):
        self.main = read(MAIN_PAGE)

    def wiring(self):
        return evidence_state_wiring(self.main)

    def test_an_evidence_read_failure_is_no_longer_silent(self):
        wiring = self.wiring()
        self.assertTrue(wiring['no_silent_swallow'],
                        '仍然有「证据图不可用不阻断」这种静默吞错：'
                        '用户分不清「没有证据」与「没读出来」')
        self.assertTrue(wiring['failure_is_recorded'],
                        '失败没有被记下状态与原因：界面只能显示一张空图')
        self.assertTrue(wiring['notice_is_rendered'])

    def test_a_failed_read_offers_a_retry(self):
        self.assertTrue(self.wiring()['retry_exists'],
                        '失败态没有重试入口：用户只能刷新整页')

    def test_both_paths_share_one_loader(self):
        wiring = self.wiring()
        self.assertTrue(wiring['one_loader_for_both_paths'],
                        '本次运行与历史回放各写一份取证据的逻辑：失败处理必然漂移')
        self.assertTrue(wiring['history_load_resets_state'],
                        '切换会话没有先归零：上一段的失败/为空提示会留在屏幕上说另一个会话的事')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'no_silent_swallow': True, 'failure_is_recorded': True,
                                'retry_exists': True, 'notice_is_rendered': True,
                                'history_load_resets_state': True,
                                'one_loader_for_both_paths': True})
        cases = (
            ('no_silent_swallow', r'await loadEvidence\(runId, \{ forSession: id \}\)',
             'await getEvidence(runId)'),
            ('failure_is_recorded', r"evidenceStatus\.state = 'failed'",
             "evidenceStatus.state = 'idle'"),
            ('retry_exists', r'@click="reloadEvidence"', '@click="noop"'),
            ('notice_is_rendered', r'data-testid="graph-evidence-notice"', 'class="ev-notice"'),
            ('history_load_resets_state', r"evidenceStatus\.state = 'idle'\n", ''),
            ('one_loader_for_both_paths', r'await loadEvidence\(final\.run_id\)',
             'await getEvidence(final.run_id)'),
        )
        for key, pattern, replacement in cases:
            with self.subTest(case=key):
                mutated = re.sub(pattern, replacement, self.main)
                self.assertNotEqual(mutated, self.main, '变异没有生效，判据失去意义')
                self.assertFalse(evidence_state_wiring(mutated)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4p) 错误信封只解码一次：三个手抄点收敛到 apiError
# ══════════════════════════════════════════════════════════════════════════

def error_envelope_wiring(client_source, main_source):
    """三条接线：唯一解码器、三个调用点都走它、聊天把码带到界面。"""
    client = strip_comments(client_source)
    main = strip_comments(main_source)
    stream = function_body(client, 'streamChat')
    return {
        'decoder_is_pure_and_exported': ('export function decodeErrorBody(' in client
                                         and 'export interface DecodedError' in client),
        'stream_uses_the_decoder': 'await apiError(res' in stream,
        # 「手抄信封」的准确特征：在 `if (!res.ok…)` 块里自己 `res.json()` 解析错误体。
        # （正常成功路径的 `return res.json()` 不在此列。）
        'no_hand_rolled_envelope': not re.search(
            r'if \(!res\.ok[^)]*\)\s*\{[^}]*res\.json\(', client, re.S),
        'chat_surfaces_the_code': ("assistant.error = typeof e?.errorCode === 'string'" in main
                                   and 'runNotStartedText(e)' in main),
    }


class ErrorEnvelopeWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_error_envelope.py`；这里钉接线。"""

    def setUp(self):
        self.client = read(CLIENT_TS)
        self.main = read(MAIN_PAGE)

    def wiring(self):
        return error_envelope_wiring(self.client, self.main)

    def test_every_error_path_uses_one_decoder(self):
        wiring = self.wiring()
        self.assertTrue(wiring['decoder_is_pure_and_exported'],
                        '错误信封解码不是可单独跑的纯函数：四种形状无法被直接判定')
        self.assertTrue(wiring['stream_uses_the_decoder'],
                        'streamChat 又在自己解析信封了：它会把整段 JSON 当消息、把码丢掉')
        self.assertTrue(wiring['no_hand_rolled_envelope'],
                        '还有手抄的信封解析（`res.json()` 只应出现在 decodeErrorBody 的调用点里）')

    def test_the_chat_shows_the_server_code(self):
        # 有了码，消息卡片才会显示「错误码：X」；此前抛出的错误只有 message，
        # 用户看到一坨 JSON 却查不到码。
        self.assertTrue(self.wiring()['chat_surfaces_the_code'],
                        '聊天页没有把 errorCode 带到界面，也没有区分「没开始运行」与「运行失败」')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'decoder_is_pure_and_exported': True,
                                'stream_uses_the_decoder': True,
                                'no_hand_rolled_envelope': True,
                                'chat_surfaces_the_code': True})
        cases = (
            ('decoder_is_pure_and_exported', r'export function decodeErrorBody\(', 'function decodeErrorBody('),
            ('stream_uses_the_decoder', r'await apiError\(res, \'/v1/chat/stream\'\)',
             'await res.json()'),
            # 复现原来的手抄形状：在 !res.ok 块里自己 res.json() 解析错误体
            ('no_hand_rolled_envelope', r"throw await apiError\(res, '/v1/chat/stream'\)",
             "const j = await res.json(); throw new Error(JSON.stringify(j))"),
        )
        for key, pattern, replacement in cases:
            with self.subTest(case=key):
                mutated = re.sub(pattern, replacement, self.client)
                self.assertNotEqual(mutated, self.client, '变异没有生效，判据失去意义')
                self.assertFalse(error_envelope_wiring(mutated, self.main)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4q) 输入草稿：按会话隔离、切会话先存旧再读新、发送后清掉
# ══════════════════════════════════════════════════════════════════════════

DRAFT = FRONTEND / 'components' / 'chat' / 'draft.ts'


def draft_wiring(panel_source, main_source):
    """五条接线：按会话、恢复、切换、防抖、发送即清。"""
    panel = strip_comments(panel_source)
    main = strip_comments(main_source)
    watcher = function_body(panel, 'scheduleDraftSave')
    return {
        'session_key_is_a_prop': bool(re.search(r'sessionKey\?:\s*string', panel)),
        'page_passes_the_session': bool(re.search(r':session-key="sessionId \|\| \'\'"', main)),
        'restores_on_mount': 'input.value = readDraft(props.sessionKey)' in panel,
        'saves_both_on_switch': ('writeDraft(previous, input.value)' in panel
                                 and 'input.value = readDraft(props.sessionKey)' in panel),
        # onMounted/onBeforeUnmount 是**箭头函数实参**，function_body 取不到它们，
        # 所以这里直接钉「卸载钩子里确实调了 flushDraft()」。
        'debounced_and_flushed': ('window.setTimeout' in watcher
                                  and 'writeDraft(props.sessionKey, input.value)' in watcher
                                  and bool(re.search(
                                      r'onBeforeUnmount\(\(\) => \{[^}]*flushDraft\(\)', panel, re.S))),
        'cleared_after_send': ('clearDraft(props.sessionKey)' in function_body(panel, 'submit')),
    }


class DraftWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_draft.py`；这里钉时机接线。"""

    def setUp(self):
        self.panel = read(CHAT_PANEL)
        self.main = read(MAIN_PAGE)

    def wiring(self):
        return draft_wiring(self.panel, self.main)

    def test_the_draft_follows_the_conversation(self):
        wiring = self.wiring()
        self.assertTrue(wiring['session_key_is_a_prop'],
                        '聊天组件拿不到会话标识：草稿无法按会话隔离')
        self.assertTrue(wiring['page_passes_the_session'])
        self.assertTrue(wiring['restores_on_mount'],
                        '挂载时没有把草稿放回输入框：切回来还是空的')

    def test_switching_saves_the_old_draft_before_loading_the_new_one(self):
        # 顺序很重要：先按**旧**键存下刚写的内容，再读新会话的草稿；
        # 反过来会把刚写的那段直接丢掉（这正是本轮要修的那个丢字问题）。
        self.assertTrue(self.wiring()['saves_both_on_switch'],
                        '切换会话时没有先存旧键再读新键')

    def test_the_draft_is_saved_while_typing_and_flushed_on_the_way_out(self):
        wiring = self.wiring()
        self.assertTrue(wiring['debounced_and_flushed'],
                        '只在切换时存还不够：关掉标签页/导航离开时也要落盘')
        self.assertTrue(wiring['cleared_after_send'],
                        '发送成功后没有清草稿：下次回到这个会话，输入框里会又冒出已发送的问题')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'session_key_is_a_prop': True,
                                'page_passes_the_session': True,
                                'restores_on_mount': True,
                                'saves_both_on_switch': True,
                                'debounced_and_flushed': True,
                                'cleared_after_send': True})
        cases = (
            ('session_key_is_a_prop', r'sessionKey\?:\s*string', 'sessionKey?: number', self.panel),
            ('page_passes_the_session', r':session-key="sessionId \|\| \'\'"', ':session-key="\'x\'"', self.main),
            ('restores_on_mount', r'input\.value = readDraft\(props\.sessionKey\)', 'noop()', self.panel),
            ('debounced_and_flushed', r'window\.setTimeout', 'setTimeout', self.panel),
            ('cleared_after_send', r'clearDraft\(props\.sessionKey\)', 'noop()', self.panel),
        )
        for key, pattern, replacement, source in cases:
            with self.subTest(case=key):
                mutated = re.sub(pattern, replacement, source)
                self.assertNotEqual(mutated, source, '变异没有生效，判据失去意义')
                panel, main = self.panel, self.main
                if source is self.panel:
                    panel = mutated
                else:
                    main = mutated
                self.assertFalse(draft_wiring(panel, main)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4r) 运行记录页的重试入口 + 详情读取不做开关语义
# ══════════════════════════════════════════════════════════════════════════

RUNS_PAGE = FRONTEND / 'views' / 'RunsPage.vue'
RUN_RETRY = FRONTEND / 'components' / 'runs' / 'runRetry.ts'


def runs_retry_wiring(page_source):
    """四条接线：列表可重试、详情可重试、详情重试不走开关、缺记录不给重试。"""
    page = strip_comments(page_source)
    load_detail = function_body(page, 'loadDetail')
    open_body = function_body(page, 'open')
    return {
        'list_retry_exists': ('data-testid="runs-retry"' in page
                              and bool(re.search(r'@click="retryList"', page))),
        'detail_retry_exists': ('data-testid="run-detail-retry"' in page
                                and bool(re.search(r'@click="retryDetail"', page))),
        'detail_loader_is_shared': ('loadDetail(runId)' in open_body
                                    and 'loadDetail(selectedId.value)' in page),
        'detail_error_code_is_recorded': 'detailErrorCode.value =' in load_detail,
        'missing_record_is_excluded': ('canRetryDetail(detailErrorCode.value' in page
                                       and 'RUN_NOT_FOUND_CODE' in page),
    }


class RunsRetryWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_run_retry.py`；这里钉接线。"""

    def setUp(self):
        self.page = read(RUNS_PAGE)

    def wiring(self):
        return runs_retry_wiring(self.page)

    def test_a_failed_load_has_a_retry_entry(self):
        wiring = self.wiring()
        self.assertTrue(wiring['list_retry_exists'],
                        '列表首次加载失败后「加载更多」是隐藏的：没有重试入口就只能刷新整页')
        self.assertTrue(wiring['detail_retry_exists'],
                        '详情读取失败没有重试入口')

    def test_the_detail_retry_really_reloads_instead_of_toggling(self):
        # `open(runId)` 有开关语义（再点同一行是收起）。若重试走 open(selectedId)，
        # 点「重试」会把详情收起来——看起来像「重试把内容清空了」。
        wiring = self.wiring()
        self.assertTrue(wiring['detail_loader_is_shared'],
                        '详情读取没有抽成共用函数：重试只能走 open 的开关语义')
        self.assertNotRegex(
            function_body(strip_comments(self.page), 'retryDetail'), r'\bopen\(',
            '重试不许调用 open：那会变成收起')

    def test_a_missing_record_is_not_offered_as_retryable(self):
        wiring = self.wiring()
        self.assertTrue(wiring['detail_error_code_is_recorded'],
                        '没有记下详情的错误码，`RUN_NOT_FOUND` 这条例外无法生效')
        self.assertTrue(wiring['missing_record_is_excluded'])

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'list_retry_exists': True, 'detail_retry_exists': True,
                                'detail_loader_is_shared': True,
                                'detail_error_code_is_recorded': True,
                                'missing_record_is_excluded': True})
        cases = (
            ('list_retry_exists', r'@click="retryList"', '@click="noop"'),
            ('detail_retry_exists', r'@click="retryDetail"', '@click="noop"'),
            ('detail_loader_is_shared', r'loadDetail\(selectedId\.value\)', 'open(selectedId.value)'),
            ('detail_error_code_is_recorded', r'detailErrorCode\.value =', 'noop ='),
            ('missing_record_is_excluded', r'canRetryDetail\(detailErrorCode\.value',
             'canRetryDetail(undefined'),
        )
        for key, pattern, replacement in cases:
            with self.subTest(case=key):
                mutated = re.sub(pattern, replacement, self.page)
                self.assertNotEqual(mutated, self.page, '变异没有生效，判据失去意义')
                self.assertFalse(runs_retry_wiring(mutated)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4s) 多轮上文：接上后端早就支持的 history（含裁剪说明）
# ══════════════════════════════════════════════════════════════════════════

HISTORY = FRONTEND / 'components' / 'chat' / 'history.ts'


def history_wiring(main_source, panel_source, types_source):
    """四条接线：组装、排除本次这一轮、只在非空时下发、被裁剪时如实说明。"""
    main = strip_comments(main_source)
    panel = strip_comments(panel_source)
    run_into = function_body(main, 'runInto')
    return {
        'builds_the_plan': 'buildHistory(messages.value' in run_into,
        'excludes_this_turn': bool(re.search(r'excludeIds\.push\(messages\.value\[i\]\.id\)', run_into)),
        'sends_only_when_non_empty': bool(re.search(r'if \(plan\.history\.length\) body\.history = plan\.history', run_into)),
        'explains_trimming': ('historyNotice(plan)' in run_into
                              and bool(re.search(r':history-notice="historyNoticeText"', main))
                              and 'data-testid="chat-history-notice"' in panel),
        'contract_has_the_field': 'history?:' in types_source,
    }


class HistoryWiringTests(unittest.TestCase):
    """行为与跨语言判据在 `test_frontend_history.py`；这里钉接线。"""

    def setUp(self):
        self.main = read(MAIN_PAGE)
        self.panel = read(CHAT_PANEL)
        self.types = read(UPLOAD_TYPES)

    def wiring(self):
        return history_wiring(self.main, self.panel, self.types)

    def test_follow_up_questions_carry_the_previous_turns(self):
        wiring = self.wiring()
        self.assertTrue(wiring['builds_the_plan'],
                        '请求里没有上文：追问（「那 2024 年呢？」）只能凭空回答')
        self.assertTrue(wiring['contract_has_the_field'],
                        'ChatPayload 没有 history 字段')
        self.assertTrue(wiring['sends_only_when_non_empty'],
                        '不该下发空的 history：不传与传 [] 在契约上等价，少一个键更保守')

    def test_this_turn_is_not_duplicated_as_context(self):
        self.assertTrue(self.wiring()['excludes_this_turn'],
                        '没有排除本次这一轮：问题会既作为 question、又出现在上文里')

    def test_a_trimmed_context_is_explained_to_the_user(self):
        self.assertTrue(self.wiring()['explains_trimming'],
                        '上文被裁剪却不说：用户会以为模型「忘了」更早的内容')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'builds_the_plan': True, 'excludes_this_turn': True,
                                'sends_only_when_non_empty': True, 'explains_trimming': True,
                                'contract_has_the_field': True})
        cases = (
            ('builds_the_plan', r'buildHistory\(messages\.value', 'noHistory(messages.value'),
            ('excludes_this_turn', r'excludeIds\.push\(messages\.value\[i\]\.id\)', 'excludeIds.push(assistant.id)'),
            ('sends_only_when_non_empty', r'if \(plan\.history\.length\) body\.history = plan\.history',
             'body.history = plan.history'),
            ('explains_trimming', r'historyNotice\(plan\)', 'noNotice(plan)'),
            ('contract_has_the_field', r'history\?:', 'noHistory?:'),
        )
        for key, pattern, replacement in cases:
            with self.subTest(case=key):
                main, panel, types = self.main, self.panel, self.types
                if key == 'contract_has_the_field':
                    types = re.sub(pattern, replacement, types)
                elif key == 'explains_trimming':
                    panel = re.sub(r'data-testid="chat-history-notice"',
                                   'data-testid="x"', panel)
                else:
                    main = re.sub(pattern, replacement, main)
                self.assertNotEqual((main, panel, types), (self.main, self.panel, self.types),
                                    '变异没有生效，判据失去意义')
                self.assertFalse(history_wiring(main, panel, types)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4t) 会话同步进地址栏（状态 vs 一次性命令）+ 回放出来的历史可作上文
# ══════════════════════════════════════════════════════════════════════════

SESSION_URL = FRONTEND / 'components' / 'chat' / 'sessionUrl.ts'


def session_url_wiring(main_source):
    """四条接线：同步存在、只在需要时导航、清命令时保留会话、回放的历史可用作上文。"""
    main = strip_comments(main_source)
    return {
        'syncs_the_session_into_the_url': bool(re.search(
            r'watch\(\s*sessionId[\s\S]{0,200}?router\.replace\(sessionRoute\(id\)\)', main)),
        'only_navigates_when_needed': 'needsSessionNavigation(route.query, id)' in main,
        'keeps_the_session_when_clearing': 'query: stateQuery(sessionId.value)' in main,
        'replayed_history_is_usable': bool(re.search(
            r"status:\s*pending \? 'running' : answer \? 'done'", main)),
    }


class SessionUrlWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_session_url.py`；这里钉接线。"""

    def setUp(self):
        self.main = read(MAIN_PAGE)

    def wiring(self):
        return session_url_wiring(self.main)

    def test_the_current_conversation_is_in_the_address_bar(self):
        wiring = self.wiring()
        self.assertTrue(wiring['syncs_the_session_into_the_url'],
                        '会话变化没有同步进地址栏：用户没法复制地址分享这段对话')
        self.assertTrue(wiring['only_navigates_when_needed'],
                        '没有「已经一致就不导航」的判断：replace 会在地址已经正确时反复写')

    def test_one_shot_commands_are_cleared_but_the_session_stays(self):
        # `?q=` 这类命令必须清掉（否则刷新会重放那次提问），而 `session` 是状态要保留。
        self.assertTrue(self.wiring()['keeps_the_session_when_clearing'],
                        '清一次性参数时把会话一起抹了：刷新会丢掉当前对话')

    def test_a_resumed_session_is_usable_context_for_follow_ups(self):
        # 多轮上文只带 `status === 'done'` 的回答；回放出来的助手消息必须就是 done，
        # 否则「打开旧会话接着追问」又会退化成没有上下文。
        self.assertTrue(self.wiring()['replayed_history_is_usable'],
                        '回放出来的回答没有标成 done：恢复会话后的追问没有上下文')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'syncs_the_session_into_the_url': True,
                                'only_navigates_when_needed': True,
                                'keeps_the_session_when_clearing': True,
                                'replayed_history_is_usable': True})
        cases = (
            ('syncs_the_session_into_the_url', r'router\.replace\(sessionRoute\(id\)\)',
             'router.replace({ path: \'/app\' })'),
            ('only_navigates_when_needed', r'needsSessionNavigation\(route\.query, id\)', 'true'),
            ('keeps_the_session_when_clearing', r'query: stateQuery\(sessionId\.value\)', 'query: {}'),
            ('replayed_history_is_usable', r"answer \? 'done'", "answer ? 'error'"),
        )
        for key, pattern, replacement in cases:
            with self.subTest(case=key):
                mutated = re.sub(pattern, replacement, self.main)
                self.assertNotEqual(mutated, self.main, '变异没有生效，判据失去意义')
                self.assertFalse(session_url_wiring(mutated)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4u) 代码块复制：装饰在渲染之后、委派点击、复制的是这一块
# ══════════════════════════════════════════════════════════════════════════

CODE_BLOCKS = FRONTEND / 'components' / 'chat' / 'codeBlocks.ts'


def code_copy_wiring(panel_source, module_source):
    """四条接线：装饰、委派、复制该块、结果写在按钮上。"""
    panel = strip_comments(panel_source)
    module = strip_comments(module_source)
    answer = function_body(panel, 'answerHtml')
    handler = function_body(panel, 'onAnswerClick')
    return {
        'decorates_after_rendering': ('decorateCodeBlocks(renderMarkdown(' in answer),
        'click_is_delegated': bool(re.search(r'@click="onAnswerClick"', panel)),
        'copies_this_block_only': ("button.closest('pre.md-pre')" in handler
                                   and "querySelector('code')" in handler),
        'result_is_shown_on_the_button': ('button.textContent = outcome.text' in handler),
        'inserts_a_constant': ("export const CODE_COPY_CLASS = 'md-copy'" in module
                               and 'PRE_OPEN' in module),
    }


class CodeCopyWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_code_copy.py`；这里钉接线。"""

    def setUp(self):
        self.panel = read(CHAT_PANEL)
        self.module = read(CODE_BLOCKS)

    def wiring(self):
        return code_copy_wiring(self.panel, self.module)

    def test_the_button_is_added_after_rendering(self):
        wiring = self.wiring()
        self.assertTrue(wiring['decorates_after_rendering'],
                        '装饰必须发生在 renderMarkdown 之后（渲染器是共用的，不该塞界面关切）')
        self.assertTrue(wiring['inserts_a_constant'],
                        '插入的内容必须是常量类名/文案，不能碰代码正文')
        self.assertIn('class="answer md"', strip_comments(self.panel))

    def test_the_click_handler_copies_that_block(self):
        wiring = self.wiring()
        self.assertTrue(wiring['click_is_delegated'],
                        '没有委派点击：v-html 内容里的按钮点不动')
        self.assertTrue(wiring['copies_this_block_only'],
                        '复制的是整条回答而不是这一块代码：用户要的是那段 SQL/命令')
        self.assertTrue(wiring['result_is_shown_on_the_button'],
                        '复制结果没有反馈（失败也看不出来）')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'decorates_after_rendering': True, 'click_is_delegated': True,
                                'copies_this_block_only': True,
                                'result_is_shown_on_the_button': True,
                                'inserts_a_constant': True})
        cases = (
            ('decorates_after_rendering', r'decorateCodeBlocks\(renderMarkdown\(',
             'renderMarkdown(decorateCodeBlocks('),
            ('click_is_delegated', r'@click="onAnswerClick"', '@click="noop"'),
            ('copies_this_block_only', r"button\.closest\('pre\.md-pre'\)", "button.closest('.answer')"),
            ('result_is_shown_on_the_button', r'button\.textContent = outcome\.text', 'noop()'),
            ('inserts_a_constant', r"export const CODE_COPY_CLASS = 'md-copy'",
             "export const CODE_COPY_CLASS = 'x'"),
        )
        for key, pattern, replacement in cases:
            with self.subTest(case=key):
                panel, module = self.panel, self.module
                if key == 'inserts_a_constant':
                    module = re.sub(pattern, replacement, module)
                else:
                    panel = re.sub(pattern, replacement, panel)
                self.assertNotEqual((panel, module), (self.panel, self.module),
                                    '变异没有生效，判据失去意义')
                self.assertFalse(code_copy_wiring(panel, module)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4v) 思考步骤的状态标记：只有真的成功才画 ✓
# ══════════════════════════════════════════════════════════════════════════

TRACE_MARK = FRONTEND / 'components' / 'chat' / 'traceMark.ts'


def trace_mark_wiring(panel_source):
    """两条接线：标记走纯函数、样式能区分进行中与未知。"""
    panel = strip_comments(panel_source)
    return {
        'mark_uses_the_mapping': bool(re.search(r'traceMark\(ev\.status\)\.glyph', panel)),
        'mark_no_longer_defaults_to_a_check': ("'✕' : ev.status === 'warning' ? '!' : '✓'" not in panel),
        'running_and_unknown_are_styled': ('.mark.running' in panel and '.mark.unknown' in panel),
    }


class TraceMarkWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_trace_mark.py`；这里钉接线。"""

    def setUp(self):
        self.panel = read(CHAT_PANEL)

    def wiring(self):
        return trace_mark_wiring(self.panel)

    def test_the_mark_comes_from_the_mapping(self):
        wiring = self.wiring()
        self.assertTrue(wiring['mark_uses_the_mapping'],
                        '状态标记没有走 traceMark：未知状态会静默变成 ✓')
        self.assertTrue(wiring['mark_no_longer_defaults_to_a_check'],
                        '模板里还留着「兜底即成功」的三元表达式')

    def test_running_and_unknown_look_different_from_success(self):
        self.assertTrue(self.wiring()['running_and_unknown_are_styled'],
                        '进行中/未知没有自己的样式：无法与成功区分')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'mark_uses_the_mapping': True,
                                'mark_no_longer_defaults_to_a_check': True,
                                'running_and_unknown_are_styled': True})
        cases = (
            ('mark_uses_the_mapping', r'traceMark\(ev\.status\)\.glyph', 'ev.status'),
            ('mark_no_longer_defaults_to_a_check', r'traceMark\(ev\.status\)',
             "'✕' : ev.status === 'warning' ? '!' : '✓'"),
            ('running_and_unknown_are_styled', r'\.mark\.running', '.mark-x.running'),
        )
        for key, pattern, replacement in cases:
            with self.subTest(case=key):
                # 不加 count：同一个锚点常出现多次（例如 .mark.running 在样式与
                # prefers-reduced-motion 里各一份），只换第一处会留下第二处，变异就白做了。
                mutated = re.sub(pattern, replacement, self.panel)
                self.assertNotEqual(mutated, self.panel, '变异没有生效，判据失去意义')
                self.assertFalse(trace_mark_wiring(mutated)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4w) 新建会话失败时不许把「空聊天」留在屏幕上
# ══════════════════════════════════════════════════════════════════════════

def new_chat_wiring(main_source):
    """三条接线：建会话有结果判断、失败要回到原会话、失败要说出原因。"""
    main = strip_comments(main_source)
    body = function_body(main, 'newChat')
    return {
        'uses_the_create_result': 'const created = await createSession()' in body,
        'restores_on_failure': 'sessionId.value = previous' in body and 'showTranscript(previous)' in body,
        'explains_the_failure': '新建会话失败' in body,
    }


class NewChatFailureWiringTests(unittest.TestCase):
    """失败路径的判据（浏览器里 POST 会成功，这条路径只能在代码层钉住）。"""

    def setUp(self):
        self.main = read(MAIN_PAGE)

    def wiring(self):
        return new_chat_wiring(self.main)

    def test_a_failed_new_chat_does_not_leave_a_fake_empty_chat(self):
        # 若只清本地数组、不管建会话的结果：会留下「屏幕是空的、activeId 还是旧会话」的半状态，
        # 下一个问题会落进旧会话（并带上它的历史作为上文）。
        wiring = self.wiring()
        self.assertTrue(wiring['uses_the_create_result'], '没有判断建会话的结果')
        self.assertTrue(wiring['restores_on_failure'],
                        '建会话失败后没有回到原来的会话：空聊天会骗人')
        self.assertTrue(wiring['explains_the_failure'], '失败没有说出来')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'uses_the_create_result': True,
                                'restores_on_failure': True,
                                'explains_the_failure': True})
        cases = (
            ('uses_the_create_result', r'const created = await createSession\(\)',
             'await createSession()'),
            ('restores_on_failure', r'sessionId\.value = previous', 'noop()'),
            ('explains_the_failure', r'新建会话失败', 'noop'),
        )
        for key, pattern, replacement in cases:
            with self.subTest(case=key):
                mutated = re.sub(pattern, replacement, self.main)
                self.assertNotEqual(mutated, self.main, '变异没有生效，判据失去意义')
                self.assertFalse(new_chat_wiring(mutated)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4x) 引用角标可点：跳到并高亮那条来源
# ══════════════════════════════════════════════════════════════════════════

def citation_marker_wiring(panel_source):
    """四条接线：角标先判、来源带序号、找不到要说出来、命中的来源要闪。"""
    panel = strip_comments(panel_source)
    handler = function_body(panel, 'onAnswerClick')
    jump = function_body(panel, 'jumpToCitation')
    return {
        'marker_is_checked_first': "closest?.('.wkm-marker')" in handler
                                   and handler.index('.wkm-marker') < handler.index('CODE_COPY_CLASS'),
        'cite_carries_its_index': ':data-cite-index="ci + 1"' in panel,
        'jump_targets_that_cite': 'cite[data-cite-index=' in jump,
        'missing_source_is_explained': 'MARKER_MISSING_HINT' in jump,
        'a_hit_flashes': 'is-flash' in jump and '.cite.is-flash' in panel,
    }


class CitationMarkerWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_citation_marker.py`；这里钉接线。"""

    def setUp(self):
        self.panel = read(CHAT_PANEL)

    def wiring(self):
        return citation_marker_wiring(self.panel)

    def test_the_marker_is_wired_before_the_code_copy_branch(self):
        wiring = self.wiring()
        self.assertTrue(wiring['marker_is_checked_first'],
                        '角标没有接上（或有代码块的回答里角标会被代码分支吃掉）')

    def test_a_click_reaches_that_citation(self):
        wiring = self.wiring()
        self.assertTrue(wiring['cite_carries_its_index'], '来源没带序号：点角标无从定位')
        self.assertTrue(wiring['jump_targets_that_cite'], '没有按序号找到那条来源')
        self.assertTrue(wiring['a_hit_flashes'], '命中的来源没有可见反馈（闪一下）')
        self.assertTrue(wiring['missing_source_is_explained'],
                        '角标指向的来源不存在时必须说出来，而不是静默无效')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'marker_is_checked_first': True,
                                'cite_carries_its_index': True,
                                'jump_targets_that_cite': True,
                                'missing_source_is_explained': True,
                                'a_hit_flashes': True})
        cases = (
            ('marker_is_checked_first', r"closest\?\.\('\.wkm-marker'\)", "closest?.('.noop')"),
            ('cite_carries_its_index', r':data-cite-index="ci \+ 1"', ''),
            ('jump_targets_that_cite', r'\.cite\[data-cite-index=', '.cite[data-noop='),
            ('missing_source_is_explained', r'MARKER_MISSING_HINT', 'NOOP_HINT'),
            ('a_hit_flashes', r'is-flash', 'is-noop'),
        )
        for key, pattern, replacement in cases:
            with self.subTest(case=key):
                mutated = re.sub(pattern, replacement, self.panel)
                self.assertNotEqual(mutated, self.panel, '变异没有生效，判据失去意义')
                self.assertFalse(citation_marker_wiring(mutated)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4y) 历史会话按需读取运行过程（顺带把早就是死导出的 getEvents 接上）
# ══════════════════════════════════════════════════════════════════════════

TRACE_RESTORE = FRONTEND / 'components' / 'chat' / 'traceRestore.ts'


def trace_restore_wiring(panel_source, main_source, client_source):
    """四条接线：入口在面板、三种状态各自可见、页面真的去取、取用的正是那个死导出。"""
    panel = strip_comments(panel_source)
    main = strip_comments(main_source)
    loader = function_body(main, 'loadTrace')
    return {
        'panel_offers_the_entry': ('data-testid="chat-trace-load"' in panel
                                   and 'canLoadTrace(m)' in panel),
        'panel_shows_loading_and_failure': ('chat-trace-loading' in panel
                                            and 'chat-trace-error' in panel),
        'page_fetches_on_demand': 'getEvents(payload.runId)' in loader,
        'dead_export_is_now_used': ('export async function getEvents(' in client_source
                                    and "from '../api/client'" in main
                                    and 'getEvents' in main.split('from \'../api/client\'')[0]),
        'session_switch_is_guarded': 'messages.value.includes(assistant)' in loader,
    }


class TraceRestoreWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_trace_restore.py`；这里钉接线。"""

    def setUp(self):
        self.panel = read(CHAT_PANEL)
        self.main = read(MAIN_PAGE)
        self.client = read(CLIENT_TS)

    def wiring(self):
        return trace_restore_wiring(self.panel, self.main, self.client)

    def test_a_replayed_answer_offers_to_load_its_process(self):
        wiring = self.wiring()
        self.assertTrue(wiring['panel_offers_the_entry'],
                        '刷新后「思考过程」不见了，却没有任何入口能取回来')
        self.assertTrue(wiring['panel_shows_loading_and_failure'],
                        '读取中/失败必须各有可见状态（失败要能看出为什么）')
        self.assertTrue(wiring['page_fetches_on_demand'], '没有真的去取（按需就要在点击时才请求）')

    def test_the_long_dead_export_is_actually_used_now(self):
        # `getEvents()` 自第 1 轮起就导出着、全仓没人调用；本轮的入口用的就是它。
        self.assertTrue(self.wiring()['dead_export_is_now_used'],
                        'getEvents 仍然是个死导出，或者页面没有从 client 引入它')

    def test_a_session_switch_during_the_fetch_is_guarded(self):
        self.assertTrue(self.wiring()['session_switch_is_guarded'],
                        '读取期间切走会话后仍写回：会把上一段的步骤显示在新会话里')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'panel_offers_the_entry': True,
                                'panel_shows_loading_and_failure': True,
                                'page_fetches_on_demand': True,
                                'dead_export_is_now_used': True,
                                'session_switch_is_guarded': True})
        cases = (
            ('panel_offers_the_entry', r'data-testid="chat-trace-load"', 'data-testid="x"', 'panel'),
            ('panel_shows_loading_and_failure', r'chat-trace-error', 'x', 'panel'),
            ('page_fetches_on_demand', r'getEvents\(payload\.runId\)', 'noFetch()', 'main'),
            ('session_switch_is_guarded', r'messages\.value\.includes\(assistant\)', 'true', 'main'),
        )
        for key, pattern, replacement, where in cases:
            with self.subTest(case=key):
                panel, main, client = self.panel, self.main, self.client
                if where == 'panel':
                    panel = re.sub(pattern, replacement, panel)
                else:
                    main = re.sub(pattern, replacement, main)
                self.assertNotEqual((panel, main), (self.panel, self.main),
                                    '变异没有生效，判据失去意义')
                self.assertFalse(trace_restore_wiring(panel, main, client)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4z) 输入法合成期间的按键：先判合成、再 preventDefault
# ══════════════════════════════════════════════════════════════════════════

IME = FRONTEND / 'components' / 'chat' / 'ime.ts'


def ime_wiring(panel_source):
    """四条接线：三条键盘路径都判合成，且发送键不再用 `.prevent` 修饰符。"""
    panel = strip_comments(panel_source)
    composer = function_body(panel, 'onComposerKeydown')
    edit = function_body(panel, 'onEditKeydown')
    window = function_body(panel, 'onWindowKeydown')
    return {
        'composer_guards_composition': ('isComposingKey(event)' in composer
                                        and composer.index('isComposingKey(event)') < composer.index('preventDefault')),
        'composer_bound_without_prevent_modifier': ('@keydown.enter.exact.prevent="submit"' not in panel
                                                    and '@keydown="onComposerKeydown"' in panel),
        'edit_guards_composition': 'isComposingKey(event)' in edit and edit.index('isComposingKey') < edit.index("Escape"),
        'stop_guards_composition': 'isComposingKey(event)' in window,
    }


class ImeGuardWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_ime.py`；这里钉接线与顺序。"""

    def setUp(self):
        self.panel = read(CHAT_PANEL)

    def wiring(self):
        return ime_wiring(self.panel)

    def test_sending_does_not_fire_while_composing(self):
        wiring = self.wiring()
        self.assertTrue(wiring['composer_guards_composition'],
                        '输入框没有先判输入法合成：按 Enter 选字会把半句话发出去')
        self.assertTrue(wiring['composer_bound_without_prevent_modifier'],
                        '仍用 @keydown.enter.exact.prevent：.prevent 会先于判断执行，打断输入法')

    def test_escape_shortcuts_do_not_fire_while_composing(self):
        wiring = self.wiring()
        self.assertTrue(wiring['edit_guards_composition'],
                        '编辑框的 Esc/Ctrl+Enter 没判合成：按 Esc 取消候选会丢掉改写')
        self.assertTrue(wiring['stop_guards_composition'],
                        '全局 Esc（停止生成）没判合成：选字时按 Esc 会误停这次运行')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'composer_guards_composition': True,
                                'composer_bound_without_prevent_modifier': True,
                                'edit_guards_composition': True,
                                'stop_guards_composition': True})
        cases = (
            ('composer_guards_composition', r'if \(isComposingKey\(event\)\) return\n  if \(event\.key !== .Enter.\) return',
             'if (false) return'),
            ('composer_bound_without_prevent_modifier', r'@keydown="onComposerKeydown"',
             '@keydown.enter.exact.prevent="submit"'),
            ('edit_guards_composition', r'// 合成中：Esc 是「取消候选」、Enter 是「选字」——都不能当成编辑框的快捷键\n  if \(isComposingKey\(event\)\) return\n',
             ''),
            ('stop_guards_composition', r'// 正在用输入法选字时按 Esc 是「取消候选」，绝不能顺手把正在生成的回答停掉\n  if \(isComposingKey\(event\)\) return\n',
             ''),
        )
        for key, pattern, replacement in cases:
            with self.subTest(case=key):
                mutated = re.sub(pattern, replacement, self.panel)
                self.assertNotEqual(mutated, self.panel, '变异没有生效，判据失去意义')
                self.assertFalse(ime_wiring(mutated)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4za) 提问长度预算：输入框实时拦、其它入口兜住
# ══════════════════════════════════════════════════════════════════════════

INPUT_BUDGET = FRONTEND / 'components' / 'chat' / 'inputBudget.ts'


def input_budget_wiring(panel_source, main_source):
    """七条接线：实时预算（输入框+编辑框）、可见说明、三处拒发、按钮禁用、不静默截断。"""
    panel = strip_comments(panel_source)
    main = strip_comments(main_source)
    submit = function_body(panel, 'submit')
    send = function_body(main, 'send')
    edit_question = function_body(main, 'editQuestion')
    commit = function_body(panel, 'commitEdit')
    return {
        'panel_tracks_the_budget': 'questionBudget(input.value)' in panel,
        'panel_shows_the_notice': ('data-testid="chat-budget"' in panel
                                   and 'v-if="budget.notice"' in panel
                                   and '{{ budget.notice }}' in panel),
        'submit_refuses_when_over': "budget.value.level === 'over'" in submit,
        'send_button_is_disabled_when_over': "budget.level === 'over'" in panel,
        'send_refuses_for_other_entries': 'withinQuestionBudget(question)' in send,
        # 编辑也是一次提问：两条路径都要判，否则「编辑框能绕过长度预算」
        'edit_refuses_when_over': 'withinQuestionBudget(question)' in edit_question,
        'editor_shows_the_budget': ('questionBudget(editDraft.value)' in panel
                                    and 'data-testid="chat-edit-budget"' in panel
                                    and "editBudget.value.level === 'over'" in commit),
        'never_silently_truncates': 'maxlength' not in panel.split('<textarea', 1)[1].split('>', 1)[0],
    }


class InputBudgetWiringTests(unittest.TestCase):
    """行为与跨语言判据在 `test_frontend_input_budget.py`；这里钉接线。"""

    def setUp(self):
        self.panel = read(CHAT_PANEL)
        self.main = read(MAIN_PAGE)

    def wiring(self):
        return input_budget_wiring(self.panel, self.main)

    def test_the_composer_refuses_before_the_server_has_to(self):
        wiring = self.wiring()
        self.assertTrue(wiring['panel_tracks_the_budget'], '输入框没有实时算预算')
        self.assertTrue(wiring['panel_shows_the_notice'], '超限/接近上限没有可见说明')
        self.assertTrue(wiring['submit_refuses_when_over'], 'submit 里没有拦截（只靠按钮状态不够）')
        self.assertTrue(wiring['send_button_is_disabled_when_over'], '发送键在超限时没有禁用')

    def test_other_entry_points_are_guarded_too(self):
        # 推荐问题与深链 `#/app?q=…` 都走 MainPage.send，不经过输入框
        self.assertTrue(self.wiring()['send_refuses_for_other_entries'],
                        '只有输入框有拦截：推荐问题/深链仍会撞服务端 422')

    def test_the_input_is_never_silently_truncated(self):
        # 加 maxlength 会让浏览器**悄悄吃掉**粘贴内容的后半段——用户以为问题完整发出去了。
        # 这里宁可拒发并说清（原文留在输入框里让用户自己删）。
        self.assertTrue(self.wiring()['never_silently_truncates'],
                        '输入框加了 maxlength：粘贴长文本会被静默截断')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'panel_tracks_the_budget': True,
                                'panel_shows_the_notice': True,
                                'submit_refuses_when_over': True,
                                'send_button_is_disabled_when_over': True,
                                'send_refuses_for_other_entries': True,
                                'edit_refuses_when_over': True,
                                'editor_shows_the_budget': True,
                                'never_silently_truncates': True})
        cases = (
            ('panel_tracks_the_budget', r'questionBudget\(input\.value\)', 'noBudget(input.value)'),
            ('panel_shows_the_notice', r'data-testid="chat-budget"', 'data-testid="x"'),
            ('submit_refuses_when_over', r"if \(budget\.value\.level === 'over'\) return", 'noop()'),
            ('send_button_is_disabled_when_over', r"budget\.level === 'over'", 'false'),
            ('send_refuses_for_other_entries', r'withinQuestionBudget\(question\)', 'true'),
            ('edit_refuses_when_over', r'withinQuestionBudget\(question\)', 'true'),
            ('editor_shows_the_budget', r'questionBudget\(editDraft\.value\)', 'noBudget(editDraft.value)'),
        )
        for key, pattern, replacement in cases:
            with self.subTest(case=key):
                panel, main = self.panel, self.main
                if key in ('send_refuses_for_other_entries', 'edit_refuses_when_over'):
                    # 这两条的锚点是同一段文本、分别落在 send 与 editQuestion 里：
                    # 只替换**各自的函数体**，否则一个变异会连带改掉另一处，判据失去意义。
                    body_name = 'send' if key == 'send_refuses_for_other_entries' else 'editQuestion'
                    body = function_body(main, body_name)
                    mutated_body = re.sub(pattern, replacement, body)
                    self.assertNotEqual(mutated_body, body, '变异没有生效，判据失去意义')
                    main = main.replace(body, mutated_body, 1)
                else:
                    panel = re.sub(pattern, replacement, panel)
                self.assertNotEqual((panel, main), (self.panel, self.main),
                                    '变异没有生效，判据失去意义')
                self.assertFalse(input_budget_wiring(panel, main)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4zb) 消息时间：回放用服务端时间、实时用本机时间并标出来源
# ══════════════════════════════════════════════════════════════════════════

MESSAGE_TIME = FRONTEND / 'components' / 'chat' / 'messageTime.ts'


def message_time_wiring(panel_source, main_source, types_source):
    """五条接线：字段、回放时间、三处盖时间、渲染。"""
    panel = strip_comments(panel_source)
    main = strip_comments(main_source)
    return {
        'types_carry_both_clocks': ('startedAt?: string' in types_source
                                    and 'localAt?: number' in types_source),
        'replay_uses_the_server_time': 'startedAt: typeof row?.started_at' in main,
        'run_start_is_stamped': main.count('stampRun(assistant)') >= 3,
        'stamp_clears_the_stale_server_time': 'message.startedAt = undefined' in main,
        'panel_renders_the_time': ('data-testid="chat-when"' in panel
                                   and 'messageTime(m.startedAt, m.localAt)' in panel),
    }


class MessageTimeWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_message_time.py`；这里钉接线。"""

    def setUp(self):
        self.panel = read(CHAT_PANEL)
        self.main = read(MAIN_PAGE)
        self.types = read(UPLOAD_TYPES)

    def wiring(self):
        return message_time_wiring(self.panel, self.main, self.types)

    def test_the_server_time_is_preferred_and_survives_replay(self):
        wiring = self.wiring()
        self.assertTrue(wiring['types_carry_both_clocks'], '两个时钟的字段没有都定义')
        self.assertTrue(wiring['replay_uses_the_server_time'],
                        '回放没有带上服务端的 started_at（那是权威时间）')

    def test_every_run_start_stamps_a_local_time(self):
        # send / regenerate / editQuestion 三处都会**真的发起一次运行**，都要盖时间；
        # 重跑时必须清掉上一次的 startedAt（留着就是显示错的时间）。
        wiring = self.wiring()
        self.assertTrue(wiring['run_start_is_stamped'], '有发起运行的路径没盖时间')
        self.assertTrue(wiring['stamp_clears_the_stale_server_time'],
                        '重跑没有清掉旧的 startedAt：会显示上一次运行的时间')

    def test_the_panel_renders_it(self):
        self.assertTrue(self.wiring()['panel_renders_the_time'], '时间没有渲染出来')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'types_carry_both_clocks': True,
                                'replay_uses_the_server_time': True,
                                'run_start_is_stamped': True,
                                'stamp_clears_the_stale_server_time': True,
                                'panel_renders_the_time': True})
        cases = (
            ('types_carry_both_clocks', r'localAt\?: number', 'noLocalAt?: number', 'types'),
            ('replay_uses_the_server_time', r'startedAt: typeof row\?\.started_at', 'startedAt: undefined', 'main'),
            ('stamp_clears_the_stale_server_time', r'message\.startedAt = undefined', 'true', 'main'),
            ('panel_renders_the_time', r'data-testid="chat-when"', 'data-testid="x"', 'panel'),
        )
        for key, pattern, replacement, where in cases:
            with self.subTest(case=key):
                panel, main, types = self.panel, self.main, self.types
                if where == 'panel':
                    panel = re.sub(pattern, replacement, panel)
                elif where == 'main':
                    main = re.sub(pattern, replacement, main)
                else:
                    types = re.sub(pattern, replacement, types)
                self.assertNotEqual((panel, main, types), (self.panel, self.main, self.types),
                                    '变异没有生效，判据失去意义')
                self.assertFalse(message_time_wiring(panel, main, types)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4zc) 限定文件筛选：本地筛（列表一次全量返回，所以这里是诚实的）
# ══════════════════════════════════════════════════════════════════════════

DOC_FILTER = FRONTEND / 'components' / 'chat' / 'documentFilter.ts'


def document_filter_wiring(panel_source, module_source):
    """四条接线：筛选框、按筛选结果渲染、无匹配要说、藏了已选要说。"""
    panel = strip_comments(panel_source)
    module = strip_comments(module_source)
    return {
        'has_a_filter_box': 'data-testid="chat-doc-filter"' in panel,
        'renders_the_filtered_list': 'v-for="d in visibleDocuments"' in panel,
        'shows_no_match': 'data-testid="chat-doc-no-match"' in panel and 'NO_MATCH_TEXT' in panel,
        'says_when_selected_is_hidden': ('data-testid="chat-doc-hidden-selected"' in panel
                                         and 'hiddenSelectedCount' in panel),
        'filter_never_touches_selection': ('selectedIds' not in module
                                           and 'filterDocuments' in module),
    }


class DocumentFilterWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_document_filter.py`；这里钉接线。"""

    def setUp(self):
        self.panel = read(CHAT_PANEL)
        self.module = read(DOC_FILTER)

    def wiring(self):
        return document_filter_wiring(self.panel, self.module)

    def test_the_picker_can_be_filtered(self):
        wiring = self.wiring()
        self.assertTrue(wiring['has_a_filter_box'], '选择器没有筛选框（29 份文件只能靠眼睛找）')
        self.assertTrue(wiring['renders_the_filtered_list'], '列表没有按筛选结果渲染')
        self.assertTrue(wiring['shows_no_match'], '筛不到时没有明确说明')

    def test_the_filter_is_honest_about_what_it_hides(self):
        wiring = self.wiring()
        self.assertTrue(wiring['says_when_selected_is_hidden'],
                        '被筛掉的已选文件没有被说明：用户会以为选择丢了')
        self.assertTrue(wiring['filter_never_touches_selection'],
                        '筛选模块碰了选中状态：筛选只该影响显示')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'has_a_filter_box': True,
                                'renders_the_filtered_list': True,
                                'shows_no_match': True,
                                'says_when_selected_is_hidden': True,
                                'filter_never_touches_selection': True})
        cases = (
            ('has_a_filter_box', r'data-testid="chat-doc-filter"', 'data-testid="x"', 'panel'),
            ('renders_the_filtered_list', r'v-for="d in visibleDocuments"', 'v-for="d in documents"', 'panel'),
            ('shows_no_match', r'data-testid="chat-doc-no-match"', 'data-testid="x"', 'panel'),
            # 变异要打在那条判据**真正**检查的两处之一上：testid 唯一，改它才会让判据变红
            ('says_when_selected_is_hidden', r'data-testid="chat-doc-hidden-selected"', 'data-testid="x"', 'panel'),
            ('filter_never_touches_selection', r'export function filterDocuments',
             'export function filterDocuments\n  selectedIds', 'module'),
        )
        for key, pattern, replacement, where in cases:
            with self.subTest(case=key):
                panel, module = self.panel, self.module
                if where == 'panel':
                    panel = re.sub(pattern, replacement, panel)
                else:
                    module = re.sub(pattern, replacement, module)
                self.assertNotEqual((panel, module), (self.panel, self.module),
                                    '变异没有生效，判据失去意义')
                self.assertFalse(document_filter_wiring(panel, module)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4zd) 快捷键提示按平台：⌘K / Ctrl K 由同一个探测决定
# ══════════════════════════════════════════════════════════════════════════

SHORTCUT = FRONTEND / 'components' / 'chat' / 'shortcut.ts'
SIDENAV = FRONTEND / 'components' / 'SideNav.vue'


def shortcut_wiring(sidenav_source, panel_source, module_source):
    """四条接线：两处提示都走同一个探测、模块是唯一来源、不残留写死的文案。"""
    sidenav = strip_comments(sidenav_source)
    panel = strip_comments(panel_source)
    module = strip_comments(module_source)
    return {
        'sidenav_badge_uses_the_helper': ('{{ newChatKey }}' in sidenav
                                          and 'newChatShortcutLabel(currentPlatformBlob())' in sidenav),
        'panel_tip_uses_the_helper': ('{{ newChatKey }}' in panel
                                      and 'newChatShortcutLabel(currentPlatformBlob())' in panel),
        'edit_submit_uses_the_helper': ('{{ editSubmitKey }}' in panel
                                        and 'editSubmitShortcutLabel(currentPlatformBlob())' in panel),
        'one_owner_for_the_wording': ('NEW_CHAT_SHORTCUT_MAC' in module
                                      and 'NEW_CHAT_SHORTCUT_OTHER' in module
                                      and "Ctrl K" not in panel),
    }


class ShortcutWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_shortcut.py`；这里钉接线（含「不再写死文案」）。"""

    def setUp(self):
        self.sidenav = read(SIDENAV)
        self.panel = read(CHAT_PANEL)
        self.module = read(SHORTCUT)

    def wiring(self):
        return shortcut_wiring(self.sidenav, self.panel, self.module)

    def test_both_hints_follow_the_platform(self):
        wiring = self.wiring()
        self.assertTrue(wiring['sidenav_badge_uses_the_helper'],
                        '侧边栏的快捷键提示没有按平台显示')
        self.assertTrue(wiring['panel_tip_uses_the_helper'], '输入框下的提示没有按平台显示')
        self.assertTrue(wiring['edit_submit_uses_the_helper'], '编辑提交按钮没有按平台显示')

    def test_the_wording_lives_in_one_place(self):
        self.assertTrue(self.wiring()['one_owner_for_the_wording'],
                        '文案还散在组件里（写死的「Ctrl K」会让 macOS 用户按错键）')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'sidenav_badge_uses_the_helper': True,
                                'panel_tip_uses_the_helper': True,
                                'edit_submit_uses_the_helper': True,
                                'one_owner_for_the_wording': True})
        cases = (
            ('sidenav_badge_uses_the_helper', r'\{\{ newChatKey \}\}', 'Ctrl K', 'sidenav'),
            ('panel_tip_uses_the_helper', r'\{\{ newChatKey \}\}', 'Ctrl K', 'panel'),
            ('edit_submit_uses_the_helper', r'\{\{ editSubmitKey \}\}', 'Ctrl+Enter', 'panel'),
            # 这条判据禁止的是「组件里又出现写死的 Ctrl K」：把提示改回硬编码才能让它变红
            ('one_owner_for_the_wording', r'\{\{ newChatKey \}\}', 'Ctrl K', 'panel'),
        )
        for key, pattern, replacement, where in cases:
            with self.subTest(case=key):
                sidenav, panel, module = self.sidenav, self.panel, self.module
                if where == 'sidenav':
                    sidenav = re.sub(pattern, replacement, sidenav)
                elif where == 'panel':
                    panel = re.sub(pattern, replacement, panel)
                else:
                    module = re.sub(pattern, replacement, module)
                self.assertNotEqual((sidenav, panel, module), (self.sidenav, self.panel, self.module),
                                    '变异没有生效，判据失去意义')
                self.assertFalse(shortcut_wiring(sidenav, panel, module)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4ze) 深链带来的范围要显示在控件上
# ══════════════════════════════════════════════════════════════════════════

MODES = FRONTEND / 'components' / 'chat' / 'modes.ts'


def requested_mode_wiring(panel_source, main_source, module_source):
    """四条接线：prop、落到控件、只认界面取值、深链把它传下去。"""
    panel = strip_comments(panel_source)
    main = strip_comments(main_source)
    module = strip_comments(module_source)
    watcher = re.search(r'watch\(\s*\(\) => props\.requestedMode[\s\S]{0,260}?mode\.value = String\(value\)'
                         r'[\s\S]{0,80}?immediate: true', panel)
    return {
        'panel_has_the_prop': 'requestedMode?: string' in panel,
        'panel_applies_it_to_the_control': bool(watcher),
        'only_known_values_are_applied': 'isUiMode(value)' in panel,
        'main_passes_the_deep_link_mode': (':requested-mode="deepLinkMode"' in main
                                           and 'deepLinkMode.value = wanted' in main),
        # 顺序：**先**把范围写进 ref（控件随之下移），**再**发那次提问。反过来写的话，
        # 那次提问发出去了、控件却还是旧范围，界面与实际又不一致（本轮的顺序判据）。
        'scope_is_set_before_sending': bool(re.search(
            r'deepLinkMode\.value = wanted[\s\S]{0,80}?await send\(\{ question: q, mode: wanted \}\)', main)),
        'one_owner_for_the_mode_list': 'MODE_OPTIONS' in panel and 'export const MODE_OPTIONS' in module,
    }


class RequestedModeWiringTests(unittest.TestCase):
    """行为与覆盖判据在 `test_frontend_modes.py`；这里钉接线。"""

    def setUp(self):
        self.panel = read(CHAT_PANEL)
        self.main = read(MAIN_PAGE)
        self.module = read(MODES)

    def wiring(self):
        return requested_mode_wiring(self.panel, self.main, self.module)

    def test_a_deep_link_scope_shows_up_on_the_control(self):
        # 否则：界面写「自动判断」，而那次提问其实按零售问数/文档问答问的——界面与实际不一致
        wiring = self.wiring()
        self.assertTrue(wiring['panel_has_the_prop'], '没有承接深链范围的入口')
        self.assertTrue(wiring['panel_applies_it_to_the_control'], '深链范围没有落到控件上')
        self.assertTrue(wiring['main_passes_the_deep_link_mode'], '外壳没有把深链范围传下去')

    def test_only_known_ui_values_are_applied(self):
        self.assertTrue(self.wiring()['only_known_values_are_applied'],
                        '未知取值也被写进控件：控件会显示一个不存在的范围')

    def test_the_mode_list_has_one_owner(self):
        self.assertTrue(self.wiring()['one_owner_for_the_mode_list'],
                        '选项列表又散回组件里了（映射覆盖判据会跟着失效）')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'panel_has_the_prop': True,
                                'panel_applies_it_to_the_control': True,
                                'only_known_values_are_applied': True,
                                'main_passes_the_deep_link_mode': True,
                                'one_owner_for_the_mode_list': True,
                                'scope_is_set_before_sending': True})
        cases = (
            ('panel_has_the_prop', r'requestedMode\?: string', 'noMode?: string', 'panel'),
            ('only_known_values_are_applied', r'isUiMode\(value\)', 'true', 'panel'),
            ('main_passes_the_deep_link_mode', r'deepLinkMode\.value = wanted', 'noop()', 'main'),
            ('scope_is_set_before_sending',
             r'deepLinkMode\.value = wanted\n    await send\(\{ question: q, mode: wanted \}\)',
             'await send({ question: q, mode: wanted })\n    deepLinkMode.value = wanted', 'main'),
            ('one_owner_for_the_mode_list', r'export const MODE_OPTIONS',
             'export const OTHER_OPTIONS', 'module'),
        )
        for key, pattern, replacement, where in cases:
            with self.subTest(case=key):
                panel, main, module = self.panel, self.main, self.module
                if where == 'panel':
                    panel = re.sub(pattern, replacement, panel)
                elif where == 'main':
                    main = re.sub(pattern, replacement, main)
                else:
                    module = re.sub(pattern, replacement, module)
                self.assertNotEqual((panel, main, module), (self.panel, self.main, self.module),
                                    '变异没有生效，判据失去意义')
                self.assertFalse(requested_mode_wiring(panel, main, module)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4zf) 「需要澄清」的结构化补充：服务端早就有，前端此前一条都没接
# ══════════════════════════════════════════════════════════════════════════

CLARIFY = FRONTEND / 'components' / 'chat' / 'clarification.ts'


def clarification_wiring(panel_source, main_source, types_source):
    """五条接线：类型、终态存契约、面板渲染候选、页面合成并发送、沿用原范围。"""
    panel = strip_comments(panel_source)
    main = strip_comments(main_source)
    clarify_body = function_body(main, 'clarify')
    return {
        'types_carry_the_contract': ('clarification_missing_slots?: string[]' in types_source
                                     and 'clarification_candidates?: Record<string, string[]>' in types_source),
        'final_result_is_stored_on_the_message': 'clarificationFrom(final as unknown as Record<string, any>)' in main,
        'panel_renders_slots_and_candidates': ('data-testid="chat-clarify"' in panel
                                               and 'data-testid="chat-clarify-option"' in panel
                                               and 'slotsOf(m)' in panel),
        'panel_composes_and_emits': ("emit('clarify'" in panel
                                     and 'composeFollowUp(originalQuestionOf(m)' in panel),
        'page_sends_it_as_a_new_question': 'await send({ question, mode })' in clarify_body,
        'page_reuses_the_original_scope': "user?.request?.mode" in clarify_body,
        'no_candidates_is_not_faked': '这一项服务端没有给出候选值' in panel,
    }


class ClarificationWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_clarification.py`；这里钉接线。"""

    def setUp(self):
        self.panel = read(CHAT_PANEL)
        self.main = read(MAIN_PAGE)
        self.types = read(UPLOAD_TYPES)

    def wiring(self):
        return clarification_wiring(self.panel, self.main, self.types)

    def test_the_contract_from_the_server_reaches_the_user(self):
        wiring = self.wiring()
        self.assertTrue(wiring['types_carry_the_contract'], '类型里没有这四个键，数据到不了界面')
        self.assertTrue(wiring['final_result_is_stored_on_the_message'], '终态结果里的契约没有存到消息上')
        self.assertTrue(wiring['panel_renders_slots_and_candidates'], '澄清块/候选没有渲染')

    def test_one_supplement_completes_the_question(self):
        wiring = self.wiring()
        self.assertTrue(wiring['panel_composes_and_emits'], '没有把选择合成一条新提问发出去')
        self.assertTrue(wiring['page_sends_it_as_a_new_question'], '外壳没有真的发出补充后的提问')
        self.assertTrue(wiring['page_reuses_the_original_scope'],
                        '补充后的提问没有沿用原范围：会用另一个数据源回答同一个问题')

    def test_candidates_are_never_faked(self):
        self.assertTrue(self.wiring()['no_candidates_is_not_faked'],
                        '服务端没给候选时必须说明「自己写」，不许造候选')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'types_carry_the_contract': True,
                                'final_result_is_stored_on_the_message': True,
                                'panel_renders_slots_and_candidates': True,
                                'panel_composes_and_emits': True,
                                'page_sends_it_as_a_new_question': True,
                                'page_reuses_the_original_scope': True,
                                'no_candidates_is_not_faked': True})
        cases = (
            ('types_carry_the_contract', r'clarification_missing_slots\?: string\[\]',
             'noSlots?: string[]', 'types'),
            ('final_result_is_stored_on_the_message', r'clarificationFrom\(final', 'noop(final', 'main'),
            ('panel_renders_slots_and_candidates', r'data-testid="chat-clarify"', 'data-testid="x"', 'panel'),
            ('panel_composes_and_emits', r"emit\('clarify'", 'noop(', 'panel'),
            ('page_reuses_the_original_scope', r"user\?\.request\?\.mode", "'auto'", 'main'),
        )
        for key, pattern, replacement, where in cases:
            with self.subTest(case=key):
                panel, main, types = self.panel, self.main, self.types
                if where == 'panel':
                    panel = re.sub(pattern, replacement, panel)
                elif where == 'main':
                    main = re.sub(pattern, replacement, main)
                else:
                    types = re.sub(pattern, replacement, types)
                self.assertNotEqual((panel, main, types), (self.panel, self.main, self.types),
                                    '变异没有生效，判据失去意义')
                self.assertFalse(clarification_wiring(panel, main, types)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4zg) 答案的执行事实：语义校验 + 上文实际用量
# ══════════════════════════════════════════════════════════════════════════

ANSWER_FACTS = FRONTEND / 'components' / 'chat' / 'answerFacts.ts'


def answer_facts_wiring(panel_source, main_source, types_source):
    """五条接线：类型、终态取字段、面板渲染两种事实、客户端记录带上文条数。"""
    panel = strip_comments(panel_source)
    main = strip_comments(main_source)
    return {
        'types_carry_the_fields': ('turns_used?: number' in types_source
                                   and 'semantically_verified?: boolean' in types_source
                                   and 'historySent?: number' in types_source),
        'final_result_is_recorded': ('assistant.turnsUsed = typeof final.turns_used' in main
                                     and 'assistant.historySent = plan.history.length' in main),
        'panel_renders_verification_and_context': ('verificationFact(m.sqlResult' in panel
                                                   and 'contextFact(m.historySent, m.turnsUsed)' in panel),
        # 数据快照与耗时（同样是服务端在发、前端此前没读的字段）
        # 三条路线的耗时字段不同名（sql_result / ragElapsedMs / industrial_result），
        # 所以要求三条**各自**取到值——只写一条路线会让另外两条的标签变成死代码
        'panel_renders_snapshot_and_elapsed': ('snapshotFact(m.sqlResult' in panel
                                               and "elapsedFact('sql'" in panel
                                               and "elapsedFact('rag'" in panel
                                               and "elapsedFact('industrial'" in panel),
        'rag_elapsed_is_recorded': 'assistant.ragElapsedMs = typeof ragMs' in main,
        # 回放路径同样要带上（否则刷新后事实凭空消失：只在实时路径记录是 R41/R42 的真实缺陷）
        'replay_carries_the_facts': ('turnsUsed: typeof final?.turns_used' in main
                                     and 'ragElapsedMs: typeof final?.rag_result?.elapsed_ms' in main),
        'facts_have_a_testid_and_tone_classes': ('data-testid="chat-facts"' in panel
                                                 and '`is-${fact.tone}`' in panel),
        'empty_facts_are_hidden': 'factsOf(m).length' in panel,
    }


class AnswerFactsWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_answer_facts.py`；这里钉接线。

    两个面（聊天 / 运行记录详情）必须用**同一条**事实措辞：审计面不该比聊天面少说。
    """

    def setUp(self):
        self.panel = read(CHAT_PANEL)
        self.main = read(MAIN_PAGE)
        self.types = read(UPLOAD_TYPES)
        self.runs = read(RUNS_PAGE)

    def wiring(self):
        return answer_facts_wiring(self.panel, self.main, self.types)

    def test_the_server_facts_reach_the_reader(self):
        wiring = self.wiring()
        self.assertTrue(wiring['types_carry_the_fields'], '类型里没有这些字段')
        self.assertTrue(wiring['final_result_is_recorded'], '终态结果里的字段没有记到消息上')
        self.assertTrue(wiring['panel_renders_verification_and_context'], '两种事实没有渲染')

    def test_the_facts_are_visible_but_not_noisy(self):
        wiring = self.wiring()
        self.assertTrue(wiring['facts_have_a_testid_and_tone_classes'],
                        '没有 testid/色调类：警示与通过就分不出来')
        self.assertTrue(wiring['empty_facts_are_hidden'], '没有内容时仍然渲染出空块（噪音）')

    def test_the_run_detail_shows_the_same_facts(self):
        runs = strip_comments(self.runs)
        self.assertIn("from '../components/chat/answerFacts'", runs,
                      '运行记录详情没有复用同一批事实（措辞会分叉）')
        for call in ('snapshotFact(sql)', 'verificationFact(sql)', 'elapsedFact(\'sql\'', 'contextFact(undefined, d.turns_used)'):
            with self.subTest(call=call):
                self.assertIn(call, runs, f'详情缺少 {call}')
        self.assertIn('data-testid="run-fact"', runs)
        # 事实的**真来源**是终态事件：`GET /v1/runs/{id}` 不返回 sql_result/turns_used（实测），
        # 只靠它取，这一行永远是空的（本轮第一版就是这样成了死代码）。
        self.assertIn('getEvents(runId)', runs, '详情没有读终态事件，执行事实永远取不到')
        self.assertIn("from '../api/client'", runs)
        # 取事件失败不能算「这条运行读不到」：另存错误并如实显示
        self.assertIn('detailResultError', runs)
        self.assertIn('data-testid="run-fact-error"', runs)


    def test_the_run_detail_shows_what_the_run_produced(self):
        """审计面要能看到「跑了什么查询、引了哪些材料」。

        数据本来就在手上（`detailResult` 就是终态事件），此前却只有元信息 + 回答正文，
        要看查询得跳到会话里。
        """
        runs = strip_comments(self.runs)
        self.assertIn('data-testid="run-sql"', runs, '详情没有渲染查询语句')
        self.assertIn('data-testid="run-citations"', runs, '详情没有渲染引用')
        self.assertIn('detailResult.value?.sql_result', runs)
        self.assertIn('detailResult.value?.rag_result?.citations', runs)
        # OCR 未核验的引用要标出来，且用**同一处实现**（措辞分叉就会两处说法不一致）
        self.assertIn("from '../components/chat/citationHonesty'", runs)
        self.assertIn("citationOcrState(c) === 'ocr'", runs)

    def test_the_run_output_check_is_not_vacuous(self):
        cases = (
            ('sqlBlock', r'data-testid="run-sql"'),
            ('citationsBlock', r'data-testid="run-citations"'),
            ('ocrMark', r"citationOcrState\(c\) === 'ocr'"),
        )
        for name, pattern in cases:
            with self.subTest(case=name):
                mutated = re.sub(pattern, 'noop', self.runs)
                self.assertTrue(mutated != self.runs, '变异没有生效，判据失去意义')
                self.assertFalse(bool(re.search(pattern, mutated)))


    def test_the_detail_facts_check_is_not_vacuous(self):
        cases = (
            ('snapshotRow', r'snapshotFact\(sql\)'),
            ('verificationRow', r'verificationFact\(sql\)'),
            ('testid', r'data-testid="run-fact"'),
            ('terminalEventFetch', r'const events = await getEvents\(runId\)'),
            ('separateFailure', r'data-testid="run-fact-error"'),
        )
        for name, pattern in cases:
            with self.subTest(case=name):
                mutated = re.sub(pattern, 'noop()', self.runs)
                self.assertTrue(mutated != self.runs, '变异没有生效，判据失去意义')
                self.assertFalse(bool(re.search(pattern, mutated)),
                                 '把该处去掉后判据仍能匹配，说明它没有真正检查这一项')

    def test_the_wiring_check_is_not_vacuous(self):
        base = self.wiring()
        self.assertEqual(base, {'types_carry_the_fields': True,
                                'final_result_is_recorded': True,
                                'panel_renders_verification_and_context': True,
                                'panel_renders_snapshot_and_elapsed': True,
                                'rag_elapsed_is_recorded': True,
                                'replay_carries_the_facts': True,
                                'facts_have_a_testid_and_tone_classes': True,
                                'empty_facts_are_hidden': True})
        cases = (
            ('types_carry_the_fields', r'turns_used\?: number', 'noTurns?: number', 'types'),
            ('final_result_is_recorded', r'assistant\.turnsUsed = typeof final\.turns_used',
             'noop()', 'main'),
            ('panel_renders_verification_and_context', r'verificationFact\(m\.sqlResult',
             'noop(m.sqlResult', 'panel'),
            ('facts_have_a_testid_and_tone_classes', r'data-testid="chat-facts"',
             'data-testid="x"', 'panel'),
            ('empty_facts_are_hidden', r'factsOf\(m\)\.length', 'true', 'panel'),
            ('panel_renders_snapshot_and_elapsed', r"elapsedFact\('industrial'", "elapsedFact('x'", 'panel'),
            ('rag_elapsed_is_recorded', r'assistant\.ragElapsedMs = typeof ragMs', 'noop()', 'main'),
            ('replay_carries_the_facts', r'turnsUsed: typeof final\?\.turns_used', 'noop: 0', 'main'),
        )
        for key, pattern, replacement, where in cases:
            with self.subTest(case=key):
                panel, main, types = self.panel, self.main, self.types
                if where == 'panel':
                    panel = re.sub(pattern, replacement, panel)
                elif where == 'main':
                    main = re.sub(pattern, replacement, main)
                else:
                    types = re.sub(pattern, replacement, types)
                self.assertNotEqual((panel, main, types), (self.panel, self.main, self.types),
                                    '变异没有生效，判据失去意义')
                self.assertFalse(answer_facts_wiring(panel, main, types)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4zh) 侧边栏会话列表失败要有出路（与第 18 轮的运行记录同一条纪律）
# ══════════════════════════════════════════════════════════════════════════


def sidebar_retry_wiring(sidenav_source):
    """三条：错误提示仍在、重试按钮调的是组合式函数的 refresh、重试期间有反馈。"""
    sidenav = strip_comments(sidenav_source)
    body = function_body(sidenav, 'retrySessions')
    return {
        'error_message_kept': 'data-testid="session-error"' in sidenav,
        'retry_button_present': 'data-testid="session-retry"' in sidenav,
        'retry_calls_the_composable_refresh': 'refreshSessions()' in body,
        'no_double_click_feedback': '重试中…' in sidenav and 'v-if="!sessionLoading"' in sidenav,
    }


class SidebarRetryWiringTests(unittest.TestCase):
    """侧边栏的会话列表失败此前只有一句提示、**没有出路**（只能刷整页）。

    `refreshSessions` 的契约是「失败只写 `error`，不抛异常」，所以重试失败会更新那句提示，
    不会静默——这一点由组合式函数的实现保证，这里钉接线。
    """

    def setUp(self):
        self.sidenav = read(FRONTEND / 'components' / 'SideNav.vue')

    def wiring(self):
        return sidebar_retry_wiring(self.sidenav)

    def test_a_failed_session_list_offers_a_way_out(self):
        wiring = self.wiring()
        self.assertTrue(wiring['error_message_kept'], '连错误提示都没了')
        self.assertTrue(wiring['retry_button_present'], '会话列表失败没有重试入口')
        self.assertTrue(wiring['retry_calls_the_composable_refresh'],
                        '重试没有调用组合式函数的 refresh（会静默什么都不做）')
        self.assertTrue(wiring['no_double_click_feedback'],
                        '重试期间没有反馈，用户会连点')

    def test_the_sidebar_retry_check_is_not_vacuous(self):
        cases = (
            ('retry_button_present', r'data-testid="session-retry"', 'data-testid="x"'),
            ('retry_calls_the_composable_refresh', r'refreshSessions\(\)', 'noop()'),
            ('no_double_click_feedback', r'重试中…', 'x'),
        )
        for key, pattern, replacement in cases:
            with self.subTest(case=key):
                mutated = re.sub(pattern, replacement, self.sidenav)
                self.assertNotEqual(mutated, self.sidenav, '变异没有生效，判据失去意义')
                self.assertFalse(sidebar_retry_wiring(mutated)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4zi) 窄屏：侧栏离屏抽屉（8 个页面共用 SideNav，所以改一处就够）
# ══════════════════════════════════════════════════════════════════════════

STYLE_CSS = FRONTEND / 'style.css'


def nav_drawer_wiring(sidenav_source, css_source):
    """五条：☰ 平时不显示、点开/点遮罩关、抽屉类、选中后收起、顶栏让位。"""
    sidenav = strip_comments(sidenav_source)
    css = strip_comments(css_source)
    narrow = re.search(r'@media \(max-width: 768px\)[\s\S]*?\n\}', sidenav)
    narrow_block = narrow.group(0) if narrow else ''
    backdrop_handler = re.search(
        r'data-testid="nav-backdrop"[\s\S]{0,200}?@click="([A-Za-z_$][\w$]*)"', sidenav)
    return {
        'toggle_hidden_by_default': bool(re.search(
            r'\.nav-toggle \{\s*display: none;', sidenav)),
        'toggle_in_narrow_drawer_and_hides_backdrop': ('data-testid="nav-toggle"' in sidenav
                                                      and '.sidenav.is-open' in sidenav
                                                      and 'data-testid="nav-backdrop"' in sidenav),
        # 遮罩的处理函数名不再内联（改成 onBackdropClick，因为它还要复位历史视图）：
        # 判据改为「遮罩确实挂了一个处理函数，且那个函数体里把抽屉关掉」。
        'backdrop_closes': bool(
            backdrop_handler and
            'navOpen.value = false' in function_body(sidenav, backdrop_handler.group(1))
        ),
        'narrow_block_only_affects_narrow': ('position: fixed' in narrow_block
                                             and 'translateX(-100%)' in narrow_block),
        # ⚠️ 不能用注释文字当锚点：本判据先 `strip_comments()`，`//` 后面的说明已经没了。
        # 两处**脚本**收起点（选中会话、新对话）都写 `navOpen.value = false`；
        # 模板里的遮罩是 `navOpen = false`（没有 .value），所以数它正好是 2。
        'picking_a_session_closes_it': sidenav.count('navOpen.value = false') >= 2,
        'topbar_makes_room': bool(re.search(r'@media \(max-width: 768px\)[\s\S]*?\.topbar', css)),
    }


class NavDrawerWiringTests(unittest.TestCase):
    """窄屏抽屉：`240px` 固定侧栏在 390px 下只剩约 150px 主区（可见但读不了答案）。

    宽屏行为必须**一点不变**：☰ 默认 `display:none`、抽屉规则只写在 `@media` 里。
    """

    def setUp(self):
        self.sidenav = read(FRONTEND / 'components' / 'SideNav.vue')
        self.css = read(STYLE_CSS)

    def wiring(self):
        return nav_drawer_wiring(self.sidenav, self.css)

    def test_the_sidebar_becomes_a_drawer_on_narrow_screens(self):
        wiring = self.wiring()
        self.assertTrue(wiring['toggle_hidden_by_default'], '窄屏开关在宽屏也会显示出来')
        self.assertTrue(wiring['toggle_in_narrow_drawer_and_hides_backdrop'])
        self.assertTrue(wiring['backdrop_closes'], '遮罩点了不关，抽屉会挡住整个页面')
        self.assertTrue(wiring['narrow_block_only_affects_narrow'],
                        '抽屉规则没有写在 @media 里，宽屏布局会被改掉')
        self.assertTrue(wiring['picking_a_session_closes_it'], '选中会话后抽屉没收起')

    def test_the_topbar_makes_room_for_the_toggle(self):
        self.assertTrue(self.wiring()['topbar_makes_room'],
                        '顶栏没给左上角的开关让位（会压住标题）')

    def test_the_drawer_check_is_not_vacuous(self):
        cases = (
            ('sidenav', 'toggle_hidden_by_default', r'\.nav-toggle \{\s*display: none;',
             '.nav-toggle { display: flex;'),
            ('sidenav', 'toggle_in_narrow_drawer_and_hides_backdrop',
             r'data-testid="nav-backdrop"', 'data-testid="x"'),
            ('sidenav', 'backdrop_closes',
             r'(function onBackdropClick\(\): void \{)[\s\S]*?\n\}',
             r'\1\n}'),
            ('sidenav', 'picking_a_session_closes_it', r'\s*navOpen\.value = false', ''),
            ('sidenav', 'narrow_block_only_affects_narrow', r'translateX\(-100%\)', 'none'),
            ('css', 'topbar_makes_room', r'@media \(max-width: 768px\)[\s\S]*?\.topbar', 'noop'),
        )
        for where, key, pattern, replacement in cases:
            with self.subTest(case=key):
                sidenav, css = self.sidenav, self.css
                if where == 'sidenav':
                    sidenav = re.sub(pattern, replacement, sidenav)
                else:
                    css = re.sub(pattern, replacement, css)
                self.assertNotEqual((sidenav, css), (self.sidenav, self.css),
                                    '变异没有生效，判据失去意义')
                self.assertFalse(nav_drawer_wiring(sidenav, css)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4zj) 运行状态说法只有一份：聊天页与运行记录页同词
# ══════════════════════════════════════════════════════════════════════════

RUN_STATUS = FRONTEND / 'components' / 'runs' / 'runStatus.ts'


def run_status_wiring(runs_source, panel_source, module_source):
    """四条：两处都调共享函数、都不再自带一套说法、记录页给出错误码（原因）。"""
    runs = strip_comments(runs_source)
    panel = strip_comments(panel_source)
    module = strip_comments(module_source)
    return {
        'one_owner_has_the_mapping': 'RUN_STATUS_TEXT' in module and 'ABSTAINED' in module,
        'runs_page_uses_the_owner': ("from '../components/runs/runStatus'" in runs
                                     and 'runStatusText(r.status)' in runs
                                     and 'runStatusTone(r.status)' in runs),
        'chat_uses_the_owner': ("from '../runs/runStatus'" in panel
                                and 'runStatusText(m.runStatus)' in panel),
        'no_local_second_copy': ('const STATUS_TEXT' not in runs
                                 and "=== 'ABSTAINED'" not in panel),
        'detail_shows_the_reason': ('data-testid="run-error-code"' in runs
                                    and 'runOwnErrorCode' in runs
                                    and 'detailResult.value?.error_code' in runs),
    }


class RunStatusWiringTests(unittest.TestCase):
    """行为与跨语言判据在 `test_frontend_run_status.py`；这里钉接线。"""

    def setUp(self):
        self.runs = read(RUNS_PAGE)
        self.panel = read(CHAT_PANEL)
        self.module = read(RUN_STATUS)

    def wiring(self):
        return run_status_wiring(self.runs, self.panel, self.module)

    def test_both_surfaces_speak_the_same_words(self):
        wiring = self.wiring()
        self.assertTrue(wiring['one_owner_has_the_mapping'], '唯一来源里没有映射表')
        self.assertTrue(wiring['runs_page_uses_the_owner'], '运行记录页没有用共享函数')
        self.assertTrue(wiring['chat_uses_the_owner'], '聊天页没有用共享函数')
        self.assertTrue(wiring['no_local_second_copy'],
                        '还有第二份说法（`ABSTAINED` 曾因此两处不同词）')

    def test_the_reason_is_visible_next_to_the_status(self):
        self.assertTrue(self.wiring()['detail_shows_the_reason'],
                        '详情只给状态词、不给原因（error_code 本来就在终态事件里）')

    def test_the_run_status_wiring_check_is_not_vacuous(self):
        cases = (
            ('runs_page_uses_the_owner', r'runStatusText\(r\.status\)', 'statusText(r.status)', 'runs'),
            ('chat_uses_the_owner', r'runStatusText\(m\.runStatus\)', 'evidenceText(m.runStatus)', 'panel'),
            # 这条判据管的是「有没有第二份说法」：最像的回退就是**又写一张本地映射表**
            ('no_local_second_copy', r'const PAGE_SIZE = 30',
             'const STATUS_TEXT: Record<string, string> = {}\nconst PAGE_SIZE = 30', 'runs'),
            ('detail_shows_the_reason', r'data-testid="run-error-code"', 'data-testid="x"', 'runs'),
        )
        for key, pattern, replacement, where in cases:
            with self.subTest(case=key):
                runs, panel, module = self.runs, self.panel, self.module
                if where == 'runs':
                    runs = re.sub(pattern, replacement, runs)
                elif where == 'panel':
                    panel = re.sub(pattern, replacement, panel)
                else:
                    module = re.sub(pattern, replacement, module)
                self.assertNotEqual((runs, panel, module), (self.runs, self.panel, self.module),
                                    '变异没有生效，判据失去意义')
                self.assertFalse(run_status_wiring(runs, panel, module)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 4zk) 逐字草稿：没有 delta 就什么都不发生；有也只是草稿
# ══════════════════════════════════════════════════════════════════════════

ANSWER_DRAFT = FRONTEND / 'components' / 'chat' / 'answerDraft.ts'


def answer_draft_wiring(panel_source, main_source, types_source):
    """五条：SSE 里累加、终态清掉、面板渲染并标未校验、截断要说、没有就不渲染。"""
    panel = strip_comments(panel_source)
    main = strip_comments(main_source)
    return {
        'sse_accumulates': ('deltaText(ev as' in main and 'appendDraft(assistant.draft, delta)' in main),
        'terminal_clears_it': ('assistant.draft = undefined' in main
                               and 'assistant.draftTruncated = false' in main),
        'panel_renders_labelled_draft': ('data-testid="chat-draft"' in panel
                                        and 'DRAFT_LABEL' in panel
                                        and '{{ m.draft }}' in panel),
        'truncation_is_said': ('data-testid="chat-draft-truncated"' in panel
                               and 'm.draftTruncated' in panel),
        'nothing_without_delta': 'v-if="m.draft"' in panel and 'draft?: string' in types_source,
    }


class AnswerDraftWiringTests(unittest.TestCase):
    """行为判据在 `test_frontend_answer_draft.py`；这里钉接线与「没 delta 不改行为」。"""

    def setUp(self):
        self.panel = read(CHAT_PANEL)
        self.main = read(MAIN_PAGE)
        self.types = read(UPLOAD_TYPES)

    def wiring(self):
        return answer_draft_wiring(self.panel, self.main, self.types)

    def test_the_draft_path_is_wired_end_to_end(self):
        wiring = self.wiring()
        self.assertTrue(wiring['sse_accumulates'], 'SSE 里没有累加草稿')
        self.assertTrue(wiring['panel_renders_labelled_draft'], '草稿没有渲染或没有标明未校验')
        self.assertTrue(wiring['truncation_is_said'], '截断了却不说')

    def test_the_terminal_answer_always_wins(self):
        self.assertTrue(self.wiring()['terminal_clears_it'],
                        '终态没有清掉草稿：会把未经校验的草稿留在界面上')

    def test_without_deltas_nothing_changes(self):
        self.assertTrue(self.wiring()['nothing_without_delta'],
                        '草稿没有「没有就不渲染」的开关，可能在没增量时也显示空块')

    def test_the_draft_wiring_check_is_not_vacuous(self):
        cases = (
            ('sse_accumulates', r'appendDraft\(assistant\.draft, delta\)', 'noop()', 'main'),
            ('terminal_clears_it', r'assistant\.draft = undefined', 'noop()', 'main'),
            ('panel_renders_labelled_draft', r'data-testid="chat-draft"', 'data-testid="x"', 'panel'),
            ('truncation_is_said', r'data-testid="chat-draft-truncated"', 'data-testid="x"', 'panel'),
            ('nothing_without_delta', r'v-if="m\.draft"', 'v-if="true"', 'panel'),
        )
        for key, pattern, replacement, where in cases:
            with self.subTest(case=key):
                panel, main, types = self.panel, self.main, self.types
                if where == 'panel':
                    panel = re.sub(pattern, replacement, panel)
                elif where == 'main':
                    main = re.sub(pattern, replacement, main)
                else:
                    types = re.sub(pattern, replacement, types)
                self.assertNotEqual((panel, main, types), (self.panel, self.main, self.types),
                                    '变异没有生效，判据失去意义')
                self.assertFalse(answer_draft_wiring(panel, main, types)[key],
                                 f'把 {key} 去掉后判据仍为真，说明它没有真正检查这一项')


# ══════════════════════════════════════════════════════════════════════════
# 5) 密钥纪律：掩码只进 placeholder，__clear__ 绝不是 api_key 的哨兵
# ══════════════════════════════════════════════════════════════════════════

RE_BIND_VALUE_KEY_MASKED = re.compile(
    r'''(?:v-model|:value|v-bind:value|value)\s*=\s*"[^"]*(?:key_masked|keyMasked|loadedKeyMasked)''')


def mask_only_reaches_the_placeholder(source):
    """掩码是否**只**流向 placeholder：不绑进 value，且 placeholder 由掩码推导。"""
    code = strip_comments(source)
    if 'key_masked' not in code:
        return False
    if RE_BIND_VALUE_KEY_MASKED.search(code):
        return False
    # 掩码变量（loadedKeyMasked，来自 profile.key_masked）被喂给 placeholder 计算属性；
    # 两者之间隔着 computed(() =>\n  loadedKeyMasked.value，所以不能按单行匹配。
    return bool(re.search(r'apiKeyPlaceholder[\s\S]{0,200}?loadedKeyMasked', code))


class ModelSecretBindingTests(unittest.TestCase):
    """模型接入页的密钥纪律：回填掩码会永久毁掉用户真实密钥。"""

    def setUp(self):
        self.page_source = read(MODEL_PAGE)
        self.page_code = strip_comments(self.page_source)
        self.editor_source = read(PROFILE_EDITOR)
        self.editor_code = strip_comments(self.editor_source)

    def test_key_masked_is_never_bound_into_an_input_value(self):
        for name, source in (('ModelPage.vue', self.page_source),
                             ('ProfileEditor.vue', self.editor_source)):
            code = strip_comments(source)
            self.assertIsNone(RE_BIND_VALUE_KEY_MASKED.search(code),
                              '%s 把密钥掩码绑进了输入框的 value' % name)
            for number, line in enumerate(code.splitlines(), 1):
                # 掩码既可能叫 key_masked（服务端字段），也可能叫 loadedKeyMasked（本组件的 ref）。
                if 'key_masked' in line or 'KeyMasked' in line:
                    self.assertNotIn('v-model', line, '%s:%d' % (name, number))

    def test_key_masked_only_flows_into_the_placeholder(self):
        # 规则 (a)：输入框的值永远来自用户输入（apiKey），掩码只喂给 placeholder 计算属性。
        self.assertRegex(self.editor_code, r'v-model="apiKey"')
        self.assertRegex(self.editor_code, r':placeholder="apiKeyPlaceholder"')
        self.assertRegex(self.editor_code, r'loadedKeyMasked\.value\s*=[^\n]*key_masked')
        self.assertTrue(mask_only_reaches_the_placeholder(self.editor_source),
                        'placeholder 必须由掩码推导，且掩码不得绑进任何 value；'
                        '否则掩码会被回填并提交，把真实密钥覆盖成掩码字符串')
        self.assertRegex(self.editor_code, r"apiKey\.value\s*=\s*''",
                         '读取配置时必须先把输入框清空，不能从掩码回填')

    def test_the_key_masked_placeholder_check_is_not_vacuous(self):
        # 用一个自足的正例证明判据可能为真，再把「掩码只喂 placeholder」改成
        # 「掩码直接绑进输入框」，判据必须变红。不依赖当前源码是否有该规则。
        good = ("const loadedKeyMasked = ref('')\n"
                "function load(profile) { loadedKeyMasked.value = profile.key_masked || '' }\n"
                'const apiKeyPlaceholder = computed(() =>\n'
                '  loadedKeyMasked.value ? `已保存 ${loadedKeyMasked.value}` : \'\',\n'
                ')\n'
                '<input v-model="apiKey" :placeholder="apiKeyPlaceholder" />\n')
        self.assertTrue(mask_only_reaches_the_placeholder(good))
        mutated = good.replace('v-model="apiKey"', 'v-model="loadedKeyMasked"')
        self.assertFalse(mask_only_reaches_the_placeholder(mutated),
                         '掩码被绑进输入框后判据必须变红，否则断言是空转')

    def test_the_clear_sentinel_is_never_submitted_as_an_api_key(self):
        # __clear__ 只对敏感请求头与代理有效；把它当 api_key 提交，
        # 服务端会把字面量当成新密钥存下来。
        self.assertNotRegex(self.editor_code,
                            r'''api_key\s*=\s*(?:CLEAR_SENTINEL|['"]__clear__)''')
        self.assertNotRegex(self.editor_code, r'payload\.api_key\s*=[^\n]*__clear__')
        self.assertRegex(self.editor_code, r'payload\.api_key\s*=\s*key\b')
        # 哨兵只允许用在 header/proxy 上。
        self.assertRegex(self.editor_code, r'headers\[row\.name\]\s*=\s*CLEAR_SENTINEL')
        self.assertRegex(self.editor_code, r'payload\.proxy\s*=\s*CLEAR_SENTINEL')

    def test_clear_sentinel_never_shares_a_code_line_with_api_key(self):
        # 规格：__clear__ 不得与 api_key 出现在同一行。注释里解释「为什么不能用」
        # 是必须保留的说明（ModelPage.vue 的块注释、messages.ts 的告警文案），
        # 所以这里只对**代码**逐行判定；渲染文案里的同现是解释，不是提交。
        for name, code in (('ModelPage.vue', self.page_code),
                           ('ProfileEditor.vue', self.editor_code)):
            offenders = [(number, line.strip())
                         for number, line in enumerate(code.splitlines(), 1)
                         if '__clear__' in line and 'api_key' in line]
            self.assertEqual(offenders, [], '%s 里 __clear__ 与 api_key 同处一行：%r'
                             % (name, offenders))


# ══════════════════════════════════════════════════════════════════════════
# 6) 诚实文案：这些句子就是功能本身
# ══════════════════════════════════════════════════════════════════════════

class HonestyCopyTests(unittest.TestCase):
    """六条必须活下来的中文断言：删掉它们，屏幕就开始过度声称。"""

    def test_files_page_keeps_parse_review_and_searchability_apart(self):
        # 解析完成 ≠ 人工复核 ≠ 可检索。这三件事混成一个「已完成」，用户就会
        # 以为刚上传的文件已经能拿来问答。
        source = read(FILES_PAGE)
        self.assertIn('可检索', source)
        self.assertIn('后台处理器未运行', source)

    def test_the_files_screen_still_says_approval_is_not_searchability(self):
        # 「审批 ≠ 可检索」是本屏的核心。文案落在 FilesPage 真正加载的**视图层**模块里
        # （当前是 components/files/uploadHonesty.ts），而不是必须写死在页面文件本身。
        # WHY 只认 components/files/：共享的 api/client.ts 也会在两个词的注释里同现，
        # 若把扫描面放宽到整张依赖图，这条断言会在文案被删掉后仍然变绿（空转）。
        self.assertRegex(read(FILES_PAGE), r'components/files/uploadHonesty')
        holders = sorted(str(path.relative_to(ROOT))
                         for path, text in files_view_modules(FILES_PAGE).items()
                         if '审批' in text and '可检索' in text)
        self.assertTrue(holders, '「审批」与「可检索」必须同框出现，说明二者不是同一件事')

    def test_the_files_screen_reports_the_vector_index_honestly(self):
        # 解析波次现在真的会写 chunks 与向量（ingestion/upload_index.py），所以界面
        # **不得**再说「vector_index 恒为 deferred / 未建立向量索引」——那是旧事实。
        # 但也不能反过来把「复核通过」当成「索引已建立」：建索引失败必须单独说清。
        # 用 strip_comments 判定真正的代码，避免只有注释里提到这些词也能变绿。
        code = '\n'.join(strip_comments(text)
                         for text in files_view_modules(FILES_PAGE).values())
        self.assertNotIn('vector_index 恒为', code,
                         '解析波次已建立索引，不能说 vector_index 恒为某个值')
        self.assertIn('建索引失败', code, '建索引失败必须有一句可读的说明')
        self.assertIn('indexErrorText', code, '建索引失败码必须经过映射函数渲染')

    def test_the_chat_screen_can_limit_the_answer_to_selected_files(self):
        """上传闭环的用户可见终点：按文件提问，并提交 document_refs 四元组。

        没有这块，用户上传并复核了文件，问答仍然只会用固定集合——文件「可用」这件事
        在界面上不存在。四条必须留在代码里的事实：拉取 /v1/documents、只允许
        searchable 的文件、组装四元组、以文档问答提交。
        """
        chat = strip_comments(read(CHAT_PANEL))
        main = strip_comments(read(MAIN_PAGE))
        self.assertIn('listDocuments', chat, '文件选择器必须从 /v1/documents 拉取')
        self.assertIn('d.searchable === true', chat,
                      '只有检索器读得到的文件才允许勾选')
        for field in ('document_id', 'document_version', 'source_sha256', 'parser_version'):
            self.assertIn(field, chat, f'document_refs 四元组缺 {field}')
        self.assertIn('document_refs', main, '选中的文件必须真正随问答提交')
        self.assertIn("mode: 'rag'", main,
                      '指定文件只能走文档问答路由（服务端对其它路由 fail closed）')

    def test_authority_page_keeps_the_registry_integrity_warning(self):
        # 注册表里有校验不过的规则时，运行时整体 fail closed——必须明说，
        # 不能让用户以为「其余的规则还在正常裁决」。
        self.assertIn('登记完整性校验失败', read(AUTHORITY_PAGE))

    def test_fields_page_keeps_the_historical_unauthenticated_label(self):
        # reviewer_user_id 为空的复核是历史未认证记录，不能显示成一次正常复核，
        # 也不能作为审批依据。
        self.assertIn('历史未认证', read(FIELDS_PAGE))


# ══════════════════════════════════════════════════════════════════════════
# 7) 历史会话的富内容：打开旧会话不能只剩纯文本
# ══════════════════════════════════════════════════════════════════════════

#: 历史重建时必须从终态负载里补回来的三块富内容（与 send() 流式路径同名同源）。
HISTORY_RICH_FIELDS = ('sqlResult', 'citations', 'industrialResult')


def history_rich_fields_restored(source):
    """``rebuildMessages`` 是否把三块富内容从 run 的终态负载里补进气泡。

    只认**重建函数体内**的赋值：写在别处（例如只在流式路径里赋值）等于历史会话
    打开后仍然只剩纯文本——那正是这条护栏要防的回归。
    """
    body = function_body(source, 'rebuildMessages')
    if not body:
        return False
    return all(re.search(r'\b' + re.escape(field) + r'\s*:', body) for field in HISTORY_RICH_FIELDS)


class HistoryRichContentTests(unittest.TestCase):
    """历史会话的富内容必须真的被还原，而不是「接口有了、页面没用」。"""

    def setUp(self):
        self.source = read(MAIN_PAGE)

    def test_rebuild_messages_restores_the_three_rich_fields(self):
        self.assertTrue(history_rich_fields_restored(self.source),
                        'rebuildMessages 没有再挂回 sqlResult / citations / industrialResult：'
                        '打开历史会话会退回纯文本')

    def test_the_rich_field_check_is_not_vacuous(self):
        """删掉任意一块赋值，判据必须变红——否则这条断言只是恰好为真。"""
        for field in HISTORY_RICH_FIELDS:
            with self.subTest(field=field):
                mutated = re.sub(r'\b' + re.escape(field) + r'\s*:', 'removedField:', self.source)
                self.assertNotEqual(mutated, self.source, '变异没有生效，判据失去意义')
                self.assertFalse(history_rich_fields_restored(mutated),
                                 f'{field} 被删掉后判据仍为真，说明它没有真正检查这一项')

    def test_rich_content_is_fetched_from_the_results_endpoint(self):
        """富内容只能来自 /results（终态事件），不能在客户端凭正文重新拼一个。"""
        composable = read(SESSIONS_COMPOSABLE)
        self.assertIn('listSessionResults', composable)
        self.assertRegex(composable, r'Promise\.all')

    def test_history_evidence_only_lights_runs_that_reached_a_terminal_state(self):
        """证据图只点亮「有终态负载」的最近一个 run。

        没有这条限定，空图的会话会退化成「对每个 run 各发一次 evidence 请求」，
        打开一个 200 轮的会话就是 200 次请求。
        """
        body = function_body(self.source, 'showEvidenceForHistory')
        self.assertIn('withResult', body, '缺少「只取走到终态的那个 run」的限定')
        self.assertIn('for ', body, '必须显式从最近往回找')
        self.assertNotRegex(
            body, r'\.map\([^)]*getEvidence',
            '不得对每个 run 都发一次证据请求：那是打开长会话时的请求爆炸')

    def test_history_evidence_write_is_guarded_against_session_switching(self):
        """证据请求回来时会话可能已经切走：写 graph 之前必须重新校验 activeId。

        没有这道校验就是「消息是 B 的、星图停在 A 的」；而在 showTranscript 末尾补一次
        resetEvidence 兜底又会把 B 刚点亮的证据一起清掉——两步组合的净效果是**空图**。
        所以这里同时钉住「有校验」与「不靠事后 reset 兜底」。

        校验的**位置**在本轮变过：本次运行与历史回放现在共用一个 `loadEvidence`，
        写 graph 的那一处就在它里面，因此校验也跟着落到写点的紧前方（就近才不会被绕过）。
        随之多出一条必须钉住的东西：历史路径要**显式传 `forSession`**，否则这道校验
        是「可选」的，漏传就等于没有校验。
        """
        loader = function_body(self.source, 'loadEvidence')
        self.assertRegex(loader, r'sessionId\.value\s*!==\s*options\.forSession',
                         '写 graph 之前没有重新校验会话归属')
        # 校验必须落在 getEvidence 之后、写 graph 之前，否则等于没校验。
        self.assertLess(loader.index('getEvidence'), loader.index('sessionId.value'))
        self.assertLess(loader.index('sessionId.value'), loader.index('graph.nodes'))
        history = function_body(self.source, 'showEvidenceForHistory')
        self.assertIn('forSession: id', history,
                      '历史路径没有武装这道校验（漏传 forSession 等于没有校验）')
        self.assertNotIn('resetEvidence()', function_body(self.source, 'showTranscript'),
                         'showTranscript 不得用事后 resetEvidence 兜底：会清掉新会话的证据')


def history_bucket_uses_calendar_days(source):
    """时间分档是否按**本地日历日**算（`getDate() - n`），而不是减固定毫秒数。

    WHY 这是一条红线：减 `n * 86400000` 在夏令时切换那天会把「昨天」算错一档；
    而这两种写法在**功能测试里都看不出来**（只有那一天、那个时区才暴露）。
    """
    body = function_body(source, 'historyBucket')
    if not body:
        return False
    if 'getDate() - offsetDays' not in body:
        return False
    return '86400000' not in body.replace('_', '')


class ConversationHistoryTests(unittest.TestCase):
    """历史对话的 P0 四项：入口与命名 / 重命名 / 时间分组 / 深链。

    设计依据：docs/CONVERSATION_HISTORY_DESIGN.md（验收 A1–A5）。
    """

    def setUp(self):
        self.side_nav = read(SIDE_NAV)
        self.composable = read(SESSIONS_COMPOSABLE)
        self.main_page = read(MAIN_PAGE)
        self.landing = read(LANDING_PAGE)
        self.runs = read(RUNS_PAGE)

    # ---------- A1 入口与命名 ----------

    def test_sidebar_has_exactly_one_history_entry(self):
        """A1（2026-12-03 改版）：侧栏内嵌常驻「会话历史」区块，支持折叠并落盘。

        侧栏不再用互斥分支把主导航整栏替换成历史列表，而是将「会话历史」常驻在主导航下方、
        默认展开并可一键折叠收回空间，收起态（64px）通过 `rail-history` 展开侧栏并聚焦搜索。
        """
        self.assertEqual(self.side_nav.count('data-testid="history-toggle"'), 1,
                         '「会话历史」折叠开关必须唯一')
        self.assertEqual(self.side_nav.count('data-testid="session-list"'), 1,
                         '「会话历史」区块必须唯一')
        self.assertIn('会话历史', self.side_nav)
        self.assertIn('COLLAPSED_STORAGE_KEY', self.composable)
        self.assertIn('datamind.sessions.collapsed', self.composable)
        self.assertIn('historyCollapsed', self.composable)
        for action in ('openHistory', 'closeHistory', 'toggleHistoryCollapsed', 'revealHistory'):
            self.assertIn(action, self.composable)

    def test_the_single_entry_claim_is_not_vacuous(self):
        mutated = self.side_nav + '\n<button data-testid="history-toggle"></button>\n'
        self.assertEqual(mutated.count('data-testid="history-toggle"'), 2,
                         '变异没有生效，判据失去意义')

    def test_landing_page_links_to_history_without_rendering_any_session(self):
        """落地页只能放**跳转按钮**：它是对外页面，渲染会话标题等于把私有记录搬上公开入口。"""
        self.assertIn('data-testid="landing-history"', self.landing)
        self.assertIn("panel: 'history'", self.landing)
        # 红线：落地页不得取会话列表/引用会话状态（变异见下一条）
        for forbidden in ('useSessions', 'listSessions', 'session_id'):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, strip_comments(self.landing),
                                 f'落地页不得出现 {forbidden}：那是私有会话数据')

    def test_the_nav_has_no_separate_history_entry(self):
        """导航里**仍然没有**独立的「历史对话」条目，历史以侧栏内嵌区块呈现。"""
        items = re.findall(r"\{[^{}]*key:\s*'history'[^{}]*\}", strip_comments(self.side_nav))
        self.assertEqual(items, [], '侧栏导航里不应再有「历史对话」条目')
        self.assertNotIn('data-testid="nav-history"', self.side_nav)
        self.assertNotIn('function openHistory', self.side_nav)
        self.assertIn('data-testid="session-list"', self.side_nav)
        self.assertIn('class="sessions"', self.side_nav)
        self.assertIn('data-testid="history-toggle"', self.side_nav)

    def test_the_landing_page_privacy_rule_is_not_vacuous(self):
        mutated = self.landing + '\nconst rows = useSessions().rows\n'
        self.assertIn('useSessions', mutated)
        with self.assertRaises(AssertionError):
            self.assertNotIn('useSessions', strip_comments(mutated))

    # ---------- A2 重命名 ----------

    def test_rename_is_reachable_from_the_sidebar(self):
        """后端 PATCH、组合式函数的 rename() 都早已存在，此前**界面零入口**。"""
        self.assertIn('rename: renameSession', self.side_nav)
        self.assertIn('data-testid="session-rename"', self.side_nav)
        self.assertIn('data-testid="session-rename-input"', self.side_nav)
        self.assertIn('commitRename', self.side_nav)
        # 改名必须真的调用组合式函数，而不是只改本地数组
        self.assertIn('await renameSession(id, next)', self.side_nav)

    def test_esc_cancels_rename_without_saving(self):
        """Esc 取消后那次 blur 不能再保存一次（否则「取消」会变成「保存」）。"""
        body = function_body(self.side_nav, 'commitRename')
        self.assertTrue(body)
        # 开头就用 editingId 兜住「已经取消过」的那次 blur
        self.assertRegex(body, r'if\s*\(!id\)\s*return')
        self.assertLess(body.index('if (!id) return'), body.index('renameSession'))

    def test_row_menu_replaces_the_always_visible_delete_button(self):
        """行内操作改为悬停/聚焦直显重命名与删除图标，删除保留两步双行确认（防误触不降级）。"""
        self.assertIn('class="sess-actions"', self.side_nav)
        self.assertIn('data-testid="session-rename"', self.side_nav)
        self.assertIn('data-testid="session-delete"', self.side_nav)
        self.assertIn('data-testid="session-delete-confirm"', self.side_nav)
        self.assertNotIn('class="sess-del"', self.side_nav)

    # ---------- A3 时间分组 ----------

    def test_history_groups_and_search_state_are_both_present(self):
        for name in ('今天', '昨天', '前 7 天', '更早'):
            with self.subTest(group=name):
                self.assertIn(f"'{name}'", self.composable)
        body = function_body(self.composable, 'useSessions')
        grouped = re.search(r'groupedRows\s*=\s*computed', self.composable)
        self.assertIsNotNone(grouped, '缺少 groupedRows 计算属性')
        self.assertIn('query.value.trim()', self.composable,
                      '搜索态必须绕过分组（结果顺序是 updated_at，不是相关度）')
        self.assertIsNotNone(body)

    def test_history_buckets_use_calendar_days_not_fixed_milliseconds(self):
        self.assertTrue(history_bucket_uses_calendar_days(self.composable),
                        '时间分档必须按本地日历日算（夏令时那天才不会错一档）')

    def test_the_calendar_day_rule_is_not_vacuous(self):
        mutated = self.composable.replace('getDate() - offsetDays', 'getDate()')
        self.assertNotEqual(mutated, self.composable, '变异没有生效，判据失去意义')
        self.assertFalse(history_bucket_uses_calendar_days(mutated))
        mutated = self.composable.replace('getDate() - offsetDays',
                                          'getDate() - offsetDays * 86400000')
        self.assertFalse(history_bucket_uses_calendar_days(mutated))

    # ---------- A4 深链 ----------

    def test_main_page_accepts_a_session_deep_link_and_keeps_it_as_state(self):
        """深链要能进来；而**一次性命令参数**清掉、`session` 作为状态留在地址里。

        这里在 19→20 轮变过一次，值得写清：原先是「消费一次就把整个 query 清成 `/app`」，
        理由是「不想让深链在刷新后劫持用户手动切走的会话」。那个担心的正确解法是**让 URL
        一直等于当前会话**（`chat/sessionUrl.ts` 的 `watch(sessionId)` 同步），于是 URL 永不
        过期、刷新回到同一段对话、复制地址即可分享；而 `q`/`mode`/`panel` 仍必须清掉，
        否则刷新会重放那次提问。
        """
        self.assertIn('route.query.session', self.main_page)
        self.assertRegex(self.main_page, r'SESSION_ID_RE\s*=\s*/\^sess-')
        self.assertIn('query: stateQuery(sessionId.value)', self.main_page,
                      '清一次性命令时应当保留会话本身')
        self.assertNotIn("router.replace({ path: '/app' })", self.main_page,
                         '不能再把整个 query 清掉：那会把会话从地址栏抹掉')
        # 深链必须先于 bootstrap 写入 activeId，否则会被 localStorage 里的旧会话盖掉
        self.assertLess(self.main_page.index('sessionId.value = deepLink'),
                        self.main_page.index('await bootstrapSessions()'))

    def test_main_page_expands_history_for_the_landing_entry(self):
        self.assertIn("route.query.panel === 'history'", self.main_page)
        self.assertIn('revealHistory()', self.main_page)

    def test_runs_page_writes_the_selected_run_into_the_url(self):
        """第 4 轮只做了「进来能按 query 打开」；选中状态此前不写回地址——刷新就丢详情。"""
        body = function_body(self.runs, 'open')
        self.assertIn('syncUrl(runId)', body, '展开详情后没有把选中的运行写进地址')
        self.assertIn('syncUrl(null)', body, '收起详情后没有把地址清干净（刷新会把详情又拉回来）')
        sync = function_body(self.runs, 'syncUrl')
        self.assertIn('needsRunNavigation(route.query, runId)', sync,
                      '没有「已经一致就不导航」的判断：本页 watch 着 query，会自激')

    def test_the_run_url_check_is_not_vacuous(self):
        cases = (
            ('expand writes the url', r'syncUrl\(runId\)', 'syncUrl(runId)'),
            ('collapse clears the url', r'syncUrl\(null\)', 'syncUrl(null)'),
        )
        for name, pattern, needle in cases:
            with self.subTest(case=name):
                mutated = re.sub(pattern, 'noop()', self.runs)
                self.assertNotEqual(mutated, self.runs, '变异没有生效，判据失去意义')
                self.assertNotIn(needle, function_body(mutated, 'open'),
                                 f'去掉 {needle} 之后判据仍为真，说明它没有真正检查这一项')
        # 第三条：把「已经一致就不导航」的判断拿掉，syncUrl 的判据必须变红
        mutated = re.sub(r'needsRunNavigation\(route\.query, runId\)', 'true', self.runs)
        self.assertNotEqual(mutated, self.runs, '变异没有生效，判据失去意义')
        self.assertNotIn('needsRunNavigation(route.query, runId)', function_body(mutated, 'syncUrl'))

    def test_runs_deep_link_to_an_offpage_run_is_rendered(self):
        """深链指向「不在当前加载页」的运行（或不存在）时，此前**什么都不显示**：

        详情面板渲染在**列表行内部**（`v-if="selectedId === r.run_id"`），选中项不在已加载行里
        就没有任何东西渲染——没有详情、没有错误、没有说明。第 4 轮的契约是「按 query 直接打开
        详情」，聊天里的失败链接也指向它；一个 3 小时前的旧运行正好在第一页之外。
        """
        self.assertIn('v-for="r in displayRows"', self.runs,
                      '列表没有用 displayRows：合成行不会出现，深链又会「无处可渲染」')
        self.assertIn('displayRowsFor(runs.value, selectedId.value, detail.value)', self.runs)
        self.assertIn('data-testid="run-offpage-note"', self.runs, '合成行没有说明自己不在当前页')
        self.assertIn('r.__offPage', self.runs)
        # 详情仍必须渲染在行内部（保留「展开在行下方」的版式）
        self.assertIn('v-if="selectedId === r.run_id"', self.runs)

    def test_the_offpage_check_is_not_vacuous(self):
        # ⚠️ 锚点里有正则元字符（括号、点），必须 re.escape。每条变异只断言**它自己**的锚点消失，
        # 且用布尔比较——之前用 assertNotIn 撞上另一条锚点，断言把整个文件打进了输出。
        cases = (
            ('v-for="r in displayRows"', 'v-for="r in runs"'),
            (re.escape('displayRowsFor(runs.value, selectedId.value, detail.value)'), 'runs.value'),
        )
        for pattern, replacement in cases:
            with self.subTest(case=pattern):
                mutated = re.sub(pattern, replacement, self.runs)
                self.assertTrue(mutated != self.runs, '变异没有生效，判据失去意义')
                self.assertFalse(bool(re.search(pattern, mutated)),
                                 '把该处去掉后判据仍能匹配，说明它没有真正检查这一项')

    def test_runs_page_can_open_the_owning_session(self):
        body = function_body(self.runs, 'openSession')
        self.assertTrue(body, '运行记录缺少「打开该会话」的入口')
        self.assertIn("path: '/app'", body)
        self.assertIn('session: conversationId', body)
        self.assertIn('data-testid="open-session"', self.runs)


#: 侧栏历史区的可用高度下限（CSS 里是 216px；这里只要求「不是 0」这类明显退化）
HISTORY_MIN_HEIGHT_RE = re.compile(r'\.sessions\s*\{[^}]*min-height:\s*(\d+)px', re.S)


def history_min_height(source):
    """`.sessions` 的最小高度（px）；没有声明或退化成 0 都返回 0。"""
    block = re.search(r'\.sessions\s*\{([^}]*)\}', source, re.S)
    if not block:
        return 0
    matched = re.search(r'min-height:\s*(\d+)px', block.group(1))
    return int(matched.group(1)) if matched else 0


class SidebarLayoutRegressionTests(unittest.TestCase):
    """钉住两个**真实发生过**的侧栏布局缺陷（源码级判据 + 浏览器级脚本）。

    源码判据只是快筛，真正的判据在 `scripts/verify_frontend_layout.py`：它用无头 Chrome
    量高度、做命中测试、发真实鼠标事件。原因见下面每条测试的 docstring —— 这两个缺陷
    **元素都在 DOM 里**，源码与 DOM 断言全都看不出来。
    """

    def setUp(self):
        self.side_nav = read(SIDE_NAV)

    def test_history_area_cannot_be_squeezed_to_nothing(self):
        """缺陷一：历史区被 flex 压成 4px，连「历史对话」标题都被裁掉。

        侧栏里导航（449px）与底部状态区（298px）的 `min-height` 都是 auto、缩不动，
        空间不足时压力全落在 `.sessions` 上；`min-height: 0` 等于允许它变成 0。
        实测 1440x900 与 800x600 **都是 4px、完整可见行 0**。
        """
        self.assertGreaterEqual(history_min_height(self.side_nav), 120,
                                '`.sessions` 必须有可用的 min-height，否则会被压没')

    def test_the_min_height_guard_is_not_vacuous(self):
        self.assertEqual(history_min_height(''), 0)
        self.assertEqual(history_min_height('.sessions { min-height: 0; }'), 0)
        mutated = re.sub(r'(\.sessions\s*\{[^}]*min-height:\s*)216px', r'\g<1>0px',
                         self.side_nav, count=1, flags=re.S)
        self.assertNotEqual(mutated, self.side_nav, '变异没有生效，判据失去意义')
        self.assertLess(history_min_height(mutated), 120)

    def test_sidebar_scrolls_instead_of_clipping_the_bottom(self):
        """缺陷一的下半段：`overflow: hidden` 让底部状态区在矮窗口永远够不到。"""
        block = re.search(r'\.sidenav\s*\{([^}]*)\}', self.side_nav, re.S).group(1)
        self.assertRegex(block, r'overflow-y:\s*auto',
                         '侧栏必须可滚：否则矮窗口下底部状态区被裁掉且无法到达')

    def test_row_menu_flips_up_near_the_bottom_of_the_list(self):
        """缺陷二已从根因消除：移除易被滚动容器裁切的 ⋯ 下拉浮层，改为行内悬停直显图标。

        行内直接提供重命名与删除图标（不溢出滚动容器，底部行同样直接可点），
        且移动端/触屏通过媒体查询保持可见，验证脚本继续保留 `elementFromPoint` 命中测试。
        """
        self.assertNotIn('data-testid="session-menu-popup"', self.side_nav)
        self.assertIn('class="sess-actions"', self.side_nav)
        self.assertIn('data-testid="session-rename"', self.side_nav)
        self.assertIn('data-testid="session-delete"', self.side_nav)
        self.assertIn('elementFromPoint', read(ROOT / 'scripts' / 'verify_frontend_layout.py'),
                      '浏览器级验证脚本必须保留命中测试（这是唯一能发现裁切缺陷的判据）')

    def test_history_header_stays_outside_the_scroll_container(self):
        """标题与搜索框必须钉在滚动容器**之外**，否则列表一滚就滚没了。"""
        head = self.side_nav.index('class="sess-head"')
        body = self.side_nav.index('class="sess-body"')
        self.assertLess(head, body, '标题应在滚动容器之前（同级，不在其中）')
        block = re.search(r'\.sess-body\s*\{([^}]*)\}', self.side_nav, re.S).group(1)
        self.assertRegex(block, r'overflow-y:\s*auto', '.sess-body 才是滚动容器')
        sessions_block = re.search(r'\.sessions\s*\{([^}]*)\}', self.side_nav, re.S).group(1)
        self.assertRegex(sessions_block, r'overflow:\s*hidden',
                         '外层历史区不滚：两层各司其职，避免嵌套滚动条')

    def test_the_history_view_replaces_the_rail_rather_than_sharing_it(self):
        """缺陷四回归守卫：内嵌历史区展开时有可用最小高度，折叠时必须真实归还空间。"""
        code = strip_comments(self.side_nav)
        self.assertIn('data-testid="history-toggle"', code, '折叠开关不见了')
        self.assertIn('data-testid="session-list"', code, '内嵌历史列表不见了')
        self.assertGreaterEqual(history_min_height(self.side_nav), 120,
                                '展开态 `.sessions` 必须保留不可压没的最小高度')
        collapsed_block = re.search(r'\.sessions\.is-collapsed\s*\{([^}]*)\}', code, re.S)
        self.assertIsNotNone(collapsed_block, '缺少 `.sessions.is-collapsed` 折叠态样式')
        self.assertRegex(collapsed_block.group(1), r'min-height:\s*0',
                         '折叠态必须取消 min-height 才能把空间还给侧栏')

    def test_the_view_split_check_is_not_vacuous(self):
        mutated = re.sub(r'\.sessions\.is-collapsed\s*\{[^}]*\}', '', self.side_nav)
        self.assertNotEqual(mutated, self.side_nav, '变异没有生效，判据失去意义')
        self.assertIsNone(re.search(r'\.sessions\.is-collapsed\s*\{([^}]*)\}',
                                    strip_comments(mutated), re.S))


if __name__ == '__main__':
    unittest.main()
