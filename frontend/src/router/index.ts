import { createRouter, createWebHashHistory } from 'vue-router'

// 用 hash 模式：构建产物由后端挂在 8000 上（/assets/vue/），
// 后端没有 SPA 回退路由，history 模式刷新子路径会 404，hash 模式则不受影响。
const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: '/', name: 'landing', component: () => import('../views/LandingPage.vue') },
    { path: '/app', name: 'app', component: () => import('../views/MainPage.vue') },
    { path: '/runs', name: 'runs', component: () => import('../views/RunsPage.vue') },

    // 以下六项原先只有侧栏里的旧版 hash 深链（/#model、/#fields …），点进去是白屏。
    // 现在它们都是真正的站内路由：全部 lazy import，保持首屏体积不变。
    { path: '/model', name: 'model', component: () => import('../views/ModelPage.vue') },
    { path: '/fields', name: 'fields', component: () => import('../views/FieldsPage.vue') },
    { path: '/authority', name: 'authority', component: () => import('../views/AuthorityPage.vue') },
    { path: '/cad', name: 'cad', component: () => import('../views/CadPage.vue') },
    { path: '/dimensions', name: 'dimensions', component: () => import('../views/DimensionsPage.vue') },
    { path: '/impact', name: 'impact', component: () => import('../views/ImpactPage.vue') },
    { path: '/files', name: 'files', component: () => import('../views/FilesPage.vue') },

    // 数据治理：侧栏那 4 条（/fields、/authority、/cad、/dimensions）合并后的唯一入口，
    // 四个板块在页内用分栏切换，当前板块写在 query 上（/governance?tab=cad），
    // 因此刷新与分享链接都能停在同一个分栏。
    //
    // WHY 上面四条旧路由原样保留、不 redirect：它们是深链，可能被书签、docs/ 与测试引用，
    // 「合并入口」不应该以让旧链接失效为代价。旧链接进去仍然渲染原来那一屏（只是它自己的
    // 侧栏已经只剩 1 个「数据治理」入口），与新入口并存。
    { path: '/governance', name: 'governance', component: () => import('../views/GovernancePage.vue') },

    // 旧书签映射到同一工作台，Wiki 搜索词使用独立参数；保留 session 以便点「← 工作台」或刷新自愈后回到原会话。
    { path: '/wiki', name: 'wiki', redirect: to => ({
      name: 'app', query: { panel: 'wiki', session: to.query.session, select: to.query.select, wikiQ: to.query.q, layer: to.query.layer },
    }) },
    { path: '/wiki/:entryId', name: 'wiki-entry', redirect: to => ({
      name: 'app', query: { panel: 'wiki', read: '1', session: to.query.session, select: to.params.entryId, revision: to.query.revision, wikiQ: to.query.q, layer: to.query.layer },
    }) },

    // 兜底必须留在最后：旧版深链（/#runs、/#model、/#fields …）没有前导斜杠，会被
    // 解析成 /runs、/model 这类路径；真正未知的路径也要给出**明确说明**而不是渲染
    // 一个空 <router-view>（那就是白屏，用户只会以为页面坏了）。
    { path: '/:pathMatch(.*)*', name: 'not-migrated', component: () => import('../views/NotMigrated.vue') },
  ],
})

export default router
