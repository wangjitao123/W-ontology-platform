<template>
  <aside class="sidebar">
    <div class="sidebar__logo">
      <img src="/images/ontology/deepway-logo.png" alt="深向 Deepway" class="sidebar__logo-img" />
      <span class="sidebar__logo-divider"></span>
      <span class="sidebar__logo-text">Deep Way Ontology</span>
    </div>

    <nav class="sidebar__nav">
      <template v-for="(group, gi) in navGroups" :key="gi">
        <div v-if="gi > 0" class="sidebar__divider"></div>
        <div v-if="group.label" class="sidebar__section-label">{{ group.label }}</div>
        <template v-for="item in group.items" :key="item.path">
          <!-- 有子菜单 -->
          <template v-if="item.children">
            <RouterLink
              :to="item.path"
              class="sidebar__item sidebar__item--parent"
              :class="{ 'sidebar__item--active': route.path.startsWith(item.path) }"
              @click.prevent="toggleSubmenu(item.path)"
            >
              <span class="sidebar__item-icon" v-html="item.icon"></span>
              <span class="sidebar__item-label">{{ item.label }}</span>
              <svg class="sidebar__sub-arrow" :class="{ 'sidebar__sub-arrow--open': expandedSubmenus[item.path] }" width="10" height="10" viewBox="0 0 12 12" fill="none">
                <path d="M4 3l4 3-4 3" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
              </svg>
            </RouterLink>
            <div v-show="expandedSubmenus[item.path]" class="sidebar__submenu-items">
              <RouterLink
                v-for="child in item.children"
                :key="child.path"
                :to="child.path"
                class="sidebar__item sidebar__item--child"
                :class="{ 'sidebar__item--active': isActive(child.path, child.exact) }"
              >
                <span class="sidebar__item-label">{{ child.label }}</span>
              </RouterLink>
            </div>
          </template>
          <!-- 普通菜单项 -->
          <RouterLink
            v-else
            :to="item.path"
            class="sidebar__item"
            :class="{ 'sidebar__item--active': isActive(item.path, item.exact) }"
          >
            <span class="sidebar__item-icon" v-html="item.icon"></span>
            <span class="sidebar__item-label">{{ item.label }}</span>
          </RouterLink>
        </template>
      </template>
    </nav>

  </aside>
</template>

<script setup lang="ts">
import { reactive, computed } from 'vue'
import { useRoute } from 'vue-router'

const route = useRoute()

function isActive(path: string, exact?: boolean) {
  return exact ? route.path === path : route.path.startsWith(path)
}

const expandedSubmenus = reactive<Record<string, boolean>>({})

function toggleSubmenu(path: string) {
  expandedSubmenus[path] = !expandedSubmenus[path]
}

const ico = {
  define: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M2.5 4.5h5M2.5 8h5M2.5 11.5h3" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><path d="M11 4.2l2.3 2.3-4.6 4.6-2.6.3.3-2.6z" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/></svg>`,
  discover: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><circle cx="8" cy="8" r="2" stroke="currentColor" stroke-width="1.4"/><path d="M8 2v1.6M8 12.4V14M2 8h1.6M12.4 8H14" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><path d="M3.8 3.8l1.1 1.1M11.1 11.1l1.1 1.1M12.2 3.8l-1.1 1.1M4.9 11.1l-1.1 1.1" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" opacity="0.6"/></svg>`,
  dashboard: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><rect x="1.5" y="1.5" width="13" height="13" rx="2.5" stroke="currentColor" stroke-width="1.4"/><path d="M5 5v6M8 7.5v3.5M11 4v7" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>`,
  sysBoard: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M2.5 10.5a6 6 0 1111 0" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><path d="M8 9.5l2.5-4" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><circle cx="8" cy="10" r="1.2" fill="currentColor"/></svg>`,
  datasource: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M6 2v3M10 2v3" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><rect x="4" y="5" width="8" height="4" rx="1.5" stroke="currentColor" stroke-width="1.4"/><path d="M6 9v2a2 2 0 004 0V9" stroke="currentColor" stroke-width="1.4"/><path d="M8 11v3" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>`,
  catalog: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M2 4.5A1.5 1.5 0 013.5 3H6l1.5 1.5h5A1.5 1.5 0 0114 6v6.5a1.5 1.5 0 01-1.5 1.5h-9A1.5 1.5 0 012 12.5v-8z" stroke="currentColor" stroke-width="1.4"/><path d="M6 9h4" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>`,
  pipeline: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><rect x="1.5" y="5" width="4" height="6" rx="1" stroke="currentColor" stroke-width="1.4"/><rect x="10.5" y="5" width="4" height="6" rx="1" stroke="currentColor" stroke-width="1.4"/><path d="M5.5 7h5M5.5 9h5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><path d="M8.5 5.5l1.5 1.5-1.5 1.5" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  lineage: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><circle cx="3" cy="4" r="1.8" stroke="currentColor" stroke-width="1.4"/><circle cx="3" cy="12" r="1.8" stroke="currentColor" stroke-width="1.4"/><circle cx="13" cy="8" r="1.8" stroke="currentColor" stroke-width="1.4"/><path d="M4.8 4.6C7 5.2 9.5 6.5 11.2 7.6M4.8 11.4C7 10.8 9.5 9.5 11.2 8.4" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>`,
  quality: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M8 1.5L3 3.5v4c0 3.5 2.5 5.8 5 7 2.5-1.2 5-3.5 5-7v-4L8 1.5z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M5.5 8l2 2 3-3.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  model: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M8 1.5l5.5 3v7L8 14.5 2.5 11.5v-7L8 1.5z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M8 7.5v7M2.5 4.5L8 7.5l5.5-3" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/></svg>`,
  ontologyMgr: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><circle cx="8" cy="3" r="1.8" stroke="currentColor" stroke-width="1.4"/><circle cx="4" cy="13" r="1.8" stroke="currentColor" stroke-width="1.4"/><circle cx="12" cy="13" r="1.8" stroke="currentColor" stroke-width="1.4"/><path d="M8 4.8V8M8 8l-4 3.2M8 8l4 3.2" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>`,
  graph: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><circle cx="8" cy="8" r="2" stroke="currentColor" stroke-width="1.4"/><circle cx="3" cy="3.5" r="1.5" stroke="currentColor" stroke-width="1.4"/><circle cx="13.5" cy="4.5" r="1.5" stroke="currentColor" stroke-width="1.4"/><circle cx="4" cy="13" r="1.5" stroke="currentColor" stroke-width="1.4"/><path d="M4.3 4.8L6.5 6.8M10 7.2l2.2-1.8M5.3 11.8L6.8 9.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>`,
  version: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M8 1.5c0 0-4.5 3-4.5 8h9c0-5-4.5-8-4.5-8z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M6 14.5v-2.5a2 2 0 014 0v2.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><circle cx="8" cy="7" r="1.2" fill="currentColor"/></svg>`,
  api: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><rect x="5" y="2" width="6" height="12" rx="1.5" stroke="currentColor" stroke-width="1.4"/><path d="M7.5 5h1M7.5 7.5h1" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><path d="M2 6h3M2 10h3M11 6h3M11 10h3" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>`,
  agent: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><rect x="3" y="5" width="10" height="8" rx="2.5" stroke="currentColor" stroke-width="1.4"/><circle cx="6" cy="9" r="1" fill="currentColor"/><circle cx="10" cy="9" r="1" fill="currentColor"/><path d="M8 2v3" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><circle cx="8" cy="1.5" r="1" stroke="currentColor" stroke-width="1.2"/></svg>`,
  tool: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M9 1.5L4 9h4l-1 5.5L12 7H8l1-5.5z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/></svg>`,
  orchestrate: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><circle cx="8" cy="2.5" r="1.8" stroke="currentColor" stroke-width="1.4"/><circle cx="3.5" cy="13" r="1.8" stroke="currentColor" stroke-width="1.4"/><circle cx="12.5" cy="13" r="1.8" stroke="currentColor" stroke-width="1.4"/><rect x="5.5" y="7" width="5" height="3" rx="1" stroke="currentColor" stroke-width="1.4"/><path d="M8 4.3V7M6.5 10l-3 1.2M9.5 10l3 1.2" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>`,
  scene: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M3 2h7l3 3v9a1 1 0 01-1 1H3a1 1 0 01-1-1V3a1 1 0 011-1z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M10 2v3h3" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><circle cx="7.5" cy="9.5" r="2" stroke="currentColor" stroke-width="1.4"/><path d="M9 11l1.5 1.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>`,
  monitor: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><rect x="1.5" y="2.5" width="13" height="11" rx="2" stroke="currentColor" stroke-width="1.4"/><path d="M4 8.5h2l1-2.5 1.5 5L10 6l1 2.5h2" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  audit: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M2 3h8M2 6h6M2 9h5M2 12h4" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><circle cx="11.5" cy="10.5" r="3" stroke="currentColor" stroke-width="1.4"/><path d="M11.5 9v1.5l1.2 1" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  permissions: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><circle cx="5.5" cy="6.5" r="3" stroke="currentColor" stroke-width="1.4"/><path d="M8 8.5l5 5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><path d="M11 11.5l1.5 1.5M12 10.5l1.5 1.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><circle cx="5.5" cy="6.5" r="1" fill="currentColor"/></svg>`,
  config: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M2 4h4M10 4h4M2 8h7M12 8h2M2 12h2M7 12h7" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><circle cx="8" cy="4" r="1.8" stroke="currentColor" stroke-width="1.4"/><circle cx="10.5" cy="8" r="1.8" stroke="currentColor" stroke-width="1.4"/><circle cx="5" cy="12" r="1.8" stroke="currentColor" stroke-width="1.4"/></svg>`,
  metrics: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M2 13V7M6 13V3M10 13V9M14 13V5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>`,
}

// 侧栏菜单：按「看数 / 建模 / 运维」三层重排。
//
// 原来是 37 个菜单平铺在 7 个分组里，混了三种东西：
//   · 原厂平台自带的模块（Agent / 技能 / 编排 / 宽带稽核）
//   · 往你们场景加的本体 + 指标 + 语义层
//   · 我早先按需求填的空壳（规则 / 函数 / 行动管理，只有种子数据没有实现）
// 结果业务方打开侧栏看到一堆带"指标""本体"字样的入口，不知道点哪个。
//
// 现在只留真有数据、真能跑通的入口。**被收起来的模块没有删代码**，
// 路由全部保留，直接敲地址还能打开；以后要用，在下面把这一行加回来即可。
//
// 收起来的有：
//   /data/pipeline        数据管道（4 条全是电信项目示例，对不上现有资产）
//   /data/quality         数据质量（0 条规则、0 个指标，完全空）
//   /logic/rules          规则管理（3 条种子，点了不执行）
//   /logic/functions      函数管理（3 条种子，算不出结果）
//   /logic/actions        行动管理（3 条种子，发不出通知）
//   /agent/manage         智能体管理（0 条）
//   /agent/toolbox        技能管理（0 条）
//   /aip                  流程编排（3 条演示场景）
//   /scene/broadband      宽带退单稽核（电信场景，与当前业务无关）
//   /ops/log-audit        日志与审计（只有 1 个用户、25 条日志）
//   /ops/permissions      权限管理（单用户，暂时用不上）
//   /metrics/semantics    已并入「约束管理」（路由重定向过去）
//   /metrics/explore      已收进「指标定义」的子菜单
//   /builder 四个构建方式  已收进「本体管理」的子菜单
//   /studio /service/api  已收进「本体管理」的子菜单
const navGroups = [
  { label: '工作台', items: [
    { path: '/workspace/business', label: '业务总览', icon: ico.dashboard },
    { path: '/dashboard', label: '系统看板', icon: ico.sysBoard, exact: true },
  ]},
  { label: '看数', items: [
    { path: '/metrics/ask', label: '问数', icon: ico.metrics },
    { path: '/metrics/objects', label: '对象指标', icon: ico.model },
    { path: '/data/lineage', label: '数据血缘', icon: ico.lineage },
  ]},
  { label: '建模', items: [
    { path: '/ontology/discovery', label: '自动发现', icon: ico.discover },
    { path: '/browser', label: '本体管理', icon: ico.ontologyMgr, children: [
      { path: '/browser', label: '对象列表', exact: true },
      { path: '/builder', label: '可视化构建' },
      { path: '/builder/template', label: '模板构建' },
      { path: '/builder/doc', label: '文档构建' },
      { path: '/builder/ai', label: '资产构建' },
      { path: '/studio', label: '图谱探索' },
      { path: '/service/api', label: '本体服务' },
    ]},
    { path: '/data/mapping', label: '映射管理', icon: ico.tool },
    { path: '/metrics/definitions', label: '指标定义', icon: ico.define, children: [
      { path: '/metrics/definitions', label: '指标目录', exact: true },
      { path: '/metrics/explore', label: '指标探查' },
    ]},
    { path: '/metrics/object-bindings', label: '对象指标绑定', icon: ico.agent },
    { path: '/metrics/constraints', label: '约束管理', icon: ico.audit },
    { path: '/metrics/wiki', label: '口径知识库', icon: ico.catalog },
  ]},
  { label: '运维', items: [
    { path: '/data/connections', label: '数据接入', icon: ico.datasource },
    { path: '/data/assets', label: '资产目录', icon: ico.catalog },
    { path: '/ontology/publish', label: '本体发布', icon: ico.version },
    { path: '/ops/config', label: '系统配置', icon: ico.config },
  ]},
]
</script>

<style scoped>
.sidebar {
  width: var(--sidebar-width, 240px);
  min-width: var(--sidebar-width, 240px);
  height: 100vh;
  background: var(--sidebar-bg);
  border-right: 1px solid var(--sidebar-border);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.sidebar__logo {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 20px 20px 16px;
  flex-shrink: 0;
}
.sidebar__logo-img {
  /* 新 logo 是「三个菱形 + 深向」的横版（250x72，比例 3.47:1）。
     原来 18px 是给纯文字标 BONC 的，这个尺寸下「深向」两字笔画会糊，
     提到 20px：宽约 69px，侧栏 240px 内还放得下后面的产品名。 */
  height: 20px;
  width: auto;
  object-fit: contain;
  flex-shrink: 0;
}
/* 深色主题：logo 墨色是 #000F17，压在 #1a1b1e 侧栏上几乎看不见，反色成白色。
   这里刻意**不用** <picture media="prefers-color-scheme">——那跟的是操作系统主题，
   而应用主题由 data-theme 控制：系统深色 + 应用浅色时会贴一个白 logo 在浅底上，
   反而看不见。只按 data-theme 走才和界面实际一致。 */
[data-theme='dark'] .sidebar__logo-img {
  filter: brightness(0) invert(1);
}
.sidebar__logo-divider {
  width: 1px;
  height: 14px;
  background: var(--sidebar-border);
  flex-shrink: 0;
}
.sidebar__logo-text {
  /* 品牌名「Deep Way Ontology」比原来的「元枢 Ontology」长一倍多。
     侧栏 240px 减掉内边距/logo/分隔线后只剩约 116px，单行放不下 13px 的这个名字。
     直接省略号会看不到全名，所以改成**按空格换行**：
         Deep Way
         Ontology
     两行各自约 60px，轻松放得下。
     min-width: 0 是必须的——flex 子项默认 min-width:auto 会撑开不肯收缩，
     加了它才能真正折行而不是溢出。 */
  font-size: 13px;
  font-weight: 700;
  color: var(--sidebar-text-active);
  letter-spacing: 0;
  line-height: 1.3;
  white-space: normal;
  overflow-wrap: break-word;
  min-width: 0;
  flex: 1 1 auto;
}
.sidebar__nav {
  flex: 1;
  overflow-y: auto;
  padding: 4px 12px 12px;
}
.sidebar__section-label {
  font-size: 10px;
  font-weight: 600;
  color: var(--sidebar-text-muted);
  text-transform: uppercase;
  letter-spacing: 0.6px;
  padding: 16px 10px 6px;
}
.sidebar__item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 12px;
  border-radius: 8px;
  color: var(--sidebar-text);
  text-decoration: none;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  border: none;
  background: transparent;
  width: 100%;
  transition: background var(--transition-fast), color var(--transition-fast);
}
.sidebar__item:hover {
  background: var(--sidebar-bg-hover);
  color: var(--sidebar-text-active);
}
.sidebar__item--active {
  background: var(--sidebar-bg-active);
  color: var(--sidebar-text-active);
  font-weight: 600;
  border-left: none;
  padding-left: 12px;
  position: relative;
}
.sidebar__item--active::before {
  content: '';
  position: absolute;
  left: 0;
  top: 6px;
  bottom: 6px;
  width: 3px;
  border-radius: 0 3px 3px 0;
  background: var(--sidebar-accent, var(--semantic-600));
}
.sidebar__item--active .sidebar__item-icon { color: var(--semantic-600); }
.sidebar__item-icon {
  width: 18px; height: 18px; flex-shrink: 0;
  display: flex; align-items: center; justify-content: center;
}
.sidebar__item-label { flex: 1; }
.sidebar__sub-arrow {
  margin-left: auto;
  transition: transform var(--transition-fast);
  flex-shrink: 0;
  color: var(--sidebar-text-muted);
}
.sidebar__sub-arrow--open { transform: rotate(90deg); }
.sidebar__submenu-items { padding-left: 30px; }
.sidebar__item--child {
  font-size: 12px;
  padding: 6px 10px;
  color: var(--sidebar-text-muted);
  border-radius: 6px;
}
.sidebar__item--child.sidebar__item--active {
  color: var(--sidebar-text-active);
  background: var(--sidebar-bg-active);
  border-left: none;
  padding-left: 10px;
}
.sidebar__item--child.sidebar__item--active::before {
  content: '';
  position: absolute;
  left: 0;
  top: 8px;
  bottom: 8px;
  width: 2px;
  border-radius: 0 2px 2px 0;
  background: var(--semantic-400);
}
.sidebar__divider {
  height: 1px;
  background: var(--sidebar-border);
  margin: 8px 12px;
}
</style>
