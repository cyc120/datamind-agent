<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import BrandMark from '../components/ui/BrandMark.vue'

/**
 * 未知路由的 404 兜底页。
 *
 * 保留文件名与路由名 `not-migrated` 以避免破坏既有引用；六项治理与设置视图均已迁移上线，
 * 这里如实告知当前访问的路径不存在，并给出全部现行页面入口。
 */

const route = useRoute()

const attempted = computed(() => route.fullPath)

const AVAILABLE = [
  { to: '/app', label: '问数与问答', note: '自然语言问数、文档检索与证据轨迹' },
  { to: '/runs', label: '运行记录', note: '历史问答、状态与执行轨迹回放' },
  { to: '/governance', label: '数据治理', note: '字段复核、来源权威规则、图纸关联与尺寸核验' },
  { to: '/app?panel=wiki', label: '知识图谱', note: '词条目录、关系图、修订历史与出处溯源' },
  { to: '/files', label: '我的文件', note: '文件上传、解析状态、复核与可检索门禁' },
  { to: '/model', label: '模型配置', note: '多协议上游配置、密钥管理与连通性测试' },
]
</script>

<template>
  <div class="nm">
    <div class="nm-card">
      <div class="nm-brand-row">
        <BrandMark :size="24" />
        <span class="nm-brand-name">DataMind Agent</span>
        <div class="nm-tag">404 · 页面不存在</div>
      </div>
      <h1 class="nm-title">未找到对应页面</h1>
      <p class="nm-path">
        当前地址：<code>{{ attempted }}</code>
      </p>
      <p class="nm-body">
        该路径没有对应的页面路由，可能是链接拼写有误或引用了已下线的旧地址。请从下方现行入口进入。
      </p>

      <h2 class="nm-h">可用入口</h2>
      <ul class="nm-list">
        <li v-for="a in AVAILABLE" :key="a.to">
          <RouterLink class="nm-row" :to="a.to">
            <span class="nm-link">{{ a.label }}</span>
            <span class="nm-note">{{ a.note }}</span>
            <span class="nm-arrow" aria-hidden="true">→</span>
          </RouterLink>
        </li>
      </ul>
    </div>
  </div>
</template>

<style scoped>
/* 类名统一 nm- 前缀，避开 Tailwind @layer utilities 的同名工具类。 */
.nm {
  min-height: 100vh;
  width: 100vw;
  display: grid;
  place-items: center;
  background: var(--color-void);
  padding: 32px;
}
.nm-card {
  max-width: 660px;
  width: 100%;
  padding: 28px 32px 32px;
  border: 1px solid var(--color-line);
  border-radius: 16px;
  background: var(--color-panel);
  box-shadow: var(--shadow-float);
}
.nm-brand-row {
  display: flex;
  align-items: center;
  gap: 8px;
}
.nm-brand-name {
  font-size: 14px;
  font-weight: 600;
  color: var(--color-text);
  letter-spacing: -0.01em;
}
.nm-tag {
  margin-left: auto;
  display: inline-block;
  font-family: var(--font-mono);
  font-size: 12.5px;
  font-weight: 600;
  padding: 2px 10px;
  border-radius: 999px;
  border: 1px solid rgba(180, 83, 9, 0.22);
  color: var(--color-warn);
  background: var(--color-warn-soft);
}
.nm-title {
  margin: 16px 0 8px;
  font-size: 20px;
  font-weight: 650;
  color: var(--color-text);
  letter-spacing: -0.015em;
}
.nm-path {
  margin: 0 0 12px;
  font-size: 13.5px;
  color: var(--color-muted);
}
.nm-body {
  margin: 0 0 22px;
  font-size: 13.5px;
  line-height: 1.75;
  color: var(--color-body);
}
.nm-h {
  margin: 0 0 10px;
  font-size: 15px;
  font-weight: 600;
  color: var(--color-text);
}
.nm-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.nm-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 14px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-surface-subtle);
  text-decoration: none;
  transition: border-color 0.15s, background 0.15s, box-shadow 0.15s;
}
.nm-row:hover {
  border-color: rgba(29, 78, 216, 0.34);
  background: var(--color-panel);
  box-shadow: var(--shadow-xs);
}
.nm-link {
  flex-shrink: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--color-accent);
}
.nm-note {
  flex: 1;
  min-width: 0;
  font-size: 13.5px;
  color: var(--color-muted);
}
.nm-arrow {
  flex-shrink: 0;
  font-size: 14px;
  color: var(--color-muted);
  transition: transform 0.15s, color 0.15s;
}
.nm-row:hover .nm-arrow {
  color: var(--color-accent);
  transform: translateX(2px);
}
code {
  font-family: var(--font-mono);
  font-size: 13px;
  padding: 2px 7px;
  border: 1px solid var(--color-line);
  border-radius: 6px;
  background: var(--color-surface-subtle);
  color: var(--color-text);
}
</style>
