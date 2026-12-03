<template>
  <div class="wiki-page">
    <header class="wiki-head">
      <div>
        <h2 class="wiki-title">口径知识库</h2>
        <p class="wiki-sub">
          <code>wiki/global/*.md</code> 是口径的唯一事实来源。MCP 每 60 秒自动加载，
          这里改完不用重启服务；新加一条 = 新建一个 md 文件。
        </p>
      </div>
      <button class="btn-primary" @click="startCreate">+ 新建口径</button>
    </header>

    <div v-if="stats" class="wiki-stats">
      <div class="wiki-stat">
        <div class="wiki-stat__num">{{ stats.total }}</div>
        <div class="wiki-stat__label">口径条目</div>
      </div>
      <div class="wiki-stat">
        <div class="wiki-stat__num">{{ stats.bySeverity.block || 0 }}</div>
        <div class="wiki-stat__label">强制拦截</div>
        <div class="wiki-stat__hint">block</div>
      </div>
      <div class="wiki-stat">
        <div class="wiki-stat__num">{{ stats.bySeverity.warn || 0 }}</div>
        <div class="wiki-stat__label">口径警示</div>
        <div class="wiki-stat__hint">warn</div>
      </div>
      <div class="wiki-stat">
        <div class="wiki-stat__num">{{ stats.byUsage.always || 0 }}</div>
        <div class="wiki-stat__label">自动挂载</div>
        <div class="wiki-stat__hint">usage_mode=always</div>
      </div>
    </div>

    <div v-if="errorMsg" class="wiki-alert wiki-alert--error">{{ errorMsg }}</div>
    <div v-if="okMsg" class="wiki-alert wiki-alert--ok">{{ okMsg }}</div>

    <div class="wiki-body">
      <aside class="wiki-side">
        <div class="wiki-side__head">
          <input
            v-model="keyword"
            class="wiki-search"
            placeholder="搜索标题 / 标签 / 正文…"
            @input="onSearch"
          />
          <button class="btn-link" @click="loadAll">刷新</button>
        </div>
        <div class="wiki-filters">
          <button
            v-for="f in severityFilters"
            :key="f.value"
            class="wiki-chip"
            :class="{ 'wiki-chip--on': severityFilter === f.value }"
            @click="setSeverity(f.value)"
          >
            {{ f.label }}
          </button>
        </div>
        <div class="wiki-list">
          <button
            v-for="item in filtered"
            :key="item.key"
            class="wiki-item"
            :class="{ 'wiki-item--on': selected?.key === item.key }"
            @click="select(item)"
          >
            <div class="wiki-item__top">
              <span class="sev" :class="`sev--${item.severity}`">{{ sevLabel(item.severity) }}</span>
              <span v-if="item.usage_mode === 'always'" class="tag tag--auto">自动挂载</span>
              <span v-else class="tag tag--dim">{{ item.usage_mode }}</span>
            </div>
            <div class="wiki-item__title">{{ item.title }}</div>
            <div class="wiki-item__meta">
              <template v-if="item.metrics.length">{{ item.metrics.join(' / ') }}</template>
              <template v-else>未绑定指标</template>
              <span v-if="item.sl_refs.length"> · {{ item.sl_refs.join('、') }}</span>
            </div>
          </button>
          <div v-if="!filtered.length" class="wiki-empty">没有匹配的口径</div>
        </div>
      </aside>

      <main class="wiki-main">
        <!-- 详情 -->
        <section v-if="!formOpen && selected" class="wiki-card">
          <div class="wiki-card__head">
            <h3>{{ selected.title }}</h3>
            <div class="wiki-card__actions">
              <button class="btn-ghost" @click="startEdit">编辑</button>
              <button class="btn-danger" @click="removeSelected">删除</button>
            </div>
          </div>
          <dl class="wiki-fields">
            <dt>key</dt><dd><code>{{ selected.key }}</code></dd>
            <dt>id</dt><dd><code>{{ selected.id || '-' }}</code></dd>
            <dt>适用指标</dt><dd>{{ selected.metrics.join('、') || '-' }}</dd>
            <dt>语义源</dt><dd>{{ selected.sl_refs.join('、') || '-' }}</dd>
            <dt>标签</dt><dd>{{ selected.tags.join('、') || '-' }}</dd>
            <dt>级别</dt><dd>{{ sevLabel(selected.severity) }}（{{ selected.severity }}）</dd>
            <dt>加载方式</dt><dd>{{ usageLabel(selected.usage_mode) }}</dd>
            <dt>来源</dt><dd>{{ selected.source || '-' }}</dd>
          </dl>
          <div class="wiki-content">
            <pre>{{ selected.content }}</pre>
          </div>
        </section>

        <section v-else-if="!formOpen" class="wiki-card wiki-empty--big">
          从左侧选择一条口径查看，或点「新建口径」
        </section>

        <!-- 表单 -->
        <section v-if="formOpen" class="wiki-card">
          <h3>{{ form.isNew ? '新建口径' : '编辑口径' }}</h3>
          <form class="wiki-form" @submit.prevent="save">
            <label>
              <span>key（文件名，不含 .md）<em>*</em></span>
              <input v-model="form.key" :disabled="!form.isNew" placeholder="如 MOM 计划产量覆盖率仅 13.5%" />
            </label>
            <label>
              <span>标题</span>
              <input v-model="form.title" placeholder="留空则用 key" />
            </label>
            <label>
              <span>摘要（summary）<em>*</em></span>
              <input v-model="form.summary" placeholder="一句话说清这条口径" />
            </label>
            <div class="wiki-form__row">
              <label>
                <span>级别</span>
                <select v-model="form.severity">
                  <option value="info">info（提示）</option>
                  <option value="warn">warn（警示）</option>
                  <option value="block">block（拦截）</option>
                </select>
              </label>
              <label>
                <span>加载方式</span>
                <select v-model="form.usage_mode">
                  <option value="always">always（MCP 自动挂载）</option>
                  <option value="auto">auto（仅搜索命中）</option>
                  <option value="never">never（仅存档）</option>
                </select>
              </label>
            </div>
            <div class="wiki-form__row">
              <label>
                <span>适用指标（逗号分隔）</span>
                <input v-model="form.metricsText" placeholder="P03, N01" />
              </label>
              <label>
                <span>语义源（逗号分隔）</span>
                <input v-model="form.slRefsText" placeholder="mom_plan" />
              </label>
            </div>
            <label>
              <span>标签（逗号分隔）</span>
              <input v-model="form.tagsText" placeholder="计划, 产量, 覆盖率" />
            </label>
            <label>
              <span>来源</span>
              <input v-model="form.source" placeholder="PRD V2.0 §8" />
            </label>
            <label>
              <span>正文（markdown）</span>
              <textarea v-model="form.content" rows="8" placeholder="口径的完整说明…"></textarea>
            </label>
            <div class="wiki-form__actions">
              <button type="button" class="btn-ghost" @click="cancelEdit">取消</button>
              <button type="submit" class="btn-primary" :disabled="saving">
                {{ saving ? '保存中…' : '保存' }}
              </button>
            </div>
          </form>
        </section>
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { wikiApi } from '../../api/wiki'
import type { WikiPage, WikiSeverity, WikiUsageMode } from '../../api/wiki'

const items = ref<WikiPage[]>([])
const selected = ref<WikiPage | null>(null)
const keyword = ref('')
const severityFilter = ref<'' | WikiSeverity>('')
const errorMsg = ref('')
const okMsg = ref('')
const saving = ref(false)
const formOpen = ref(false)

const severityFilters: Array<{ value: '' | WikiSeverity; label: string }> = [
  { value: '', label: '全部' },
  { value: 'block', label: '拦截' },
  { value: 'warn', label: '警示' },
  { value: 'info', label: '提示' },
]

const form = reactive({
  isNew: true,
  key: '',
  title: '',
  summary: '',
  severity: 'warn' as WikiSeverity,
  usage_mode: 'always' as WikiUsageMode,
  metricsText: '',
  slRefsText: '',
  tagsText: '',
  source: '',
  content: '',
})

const stats = computed(() => {
  if (!items.value.length) return null
  const bySeverity: Record<string, number> = {}
  const byUsage: Record<string, number> = {}
  for (const item of items.value) {
    bySeverity[item.severity] = (bySeverity[item.severity] || 0) + 1
    byUsage[item.usage_mode] = (byUsage[item.usage_mode] || 0) + 1
  }
  return { total: items.value.length, bySeverity, byUsage }
})

const filtered = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return items.value.filter((item) => {
    if (severityFilter.value && item.severity !== severityFilter.value) return false
    if (!kw) return true
    const hay = [item.title, item.key, ...item.tags, ...item.metrics, item.content || '']
      .join(' ')
      .toLowerCase()
    return hay.includes(kw)
  })
})

function sevLabel(sev: string): string {
  return { block: '拦截', warn: '警示', info: '提示' }[sev] || sev
}

function usageLabel(mode: string): string {
  return { always: '自动挂载到 query_*', auto: '仅搜索命中', never: '仅存档' }[mode] || mode
}

function flash(msg: string) {
  okMsg.value = msg
  setTimeout(() => (okMsg.value = ''), 3000)
}

async function loadAll() {
  errorMsg.value = ''
  try {
    const res = await wikiApi.list()
    items.value = res.items
    if (selected.value) {
      selected.value = items.value.find((i) => i.key === selected.value?.key) || null
    }
  } catch (err: any) {
    errorMsg.value = `加载失败：${err?.message || err}`
  }
}

function onSearch() {
  // 本地过滤，不发请求（全量已加载）
}

function setSeverity(value: '' | WikiSeverity) {
  severityFilter.value = value
}

function select(item: WikiPage) {
  selected.value = item
  formOpen.value = false
}

function resetForm() {
  form.isNew = true
  form.key = ''
  form.title = ''
  form.summary = ''
  form.severity = 'warn'
  form.usage_mode = 'always'
  form.metricsText = ''
  form.slRefsText = ''
  form.tagsText = ''
  form.source = ''
  form.content = ''
}

function startCreate() {
  resetForm()
  formOpen.value = true
  selected.value = null
}

function startEdit() {
  const item = selected.value
  if (!item) return
  form.isNew = false
  form.key = item.key
  form.title = item.title
  form.summary = item.summary || item.title
  form.severity = item.severity
  form.usage_mode = item.usage_mode
  form.metricsText = item.metrics.join(', ')
  form.slRefsText = item.sl_refs.join(', ')
  form.tagsText = item.tags.join(', ')
  form.source = item.source
  form.content = item.content || ''
  formOpen.value = true
}

function cancelEdit() {
  formOpen.value = false
}

function splitList(text: string): string[] {
  return text
    .split(/[,，;；、\s]+/)
    .map((s) => s.trim())
    .filter(Boolean)
}

async function save() {
  if (!form.key.trim()) return (errorMsg.value = 'key 不能为空')
  if (!form.summary.trim()) return (errorMsg.value = '摘要（summary）不能为空')
  saving.value = true
  errorMsg.value = ''
  try {
    const body: any = {
      key: form.key.trim(),
      summary: form.summary.trim(),
      title: form.title.trim() || form.key.trim(),
      content: form.content,
      metrics: splitList(form.metricsText),
      sl_refs: splitList(form.slRefsText),
      tags: splitList(form.tagsText),
      severity: form.severity,
      usage_mode: form.usage_mode,
      source: form.source.trim(),
    }
    const res = await wikiApi.write(body)
    formOpen.value = false
    await loadAll()
    selected.value = items.value.find((i) => i.key === res.page.key) || null
    flash(form.isNew ? '已新建' : '已保存')
  } catch (err: any) {
    errorMsg.value = `保存失败：${err?.response?.data?.detail || err?.message || err}`
  } finally {
    saving.value = false
  }
}

async function removeSelected() {
  const item = selected.value
  if (!item) return
  if (!confirm(`确认删除「${item.title}」？文件会被直接删掉。`)) return
  errorMsg.value = ''
  try {
    await wikiApi.remove(item.key)
    selected.value = null
    await loadAll()
    flash('已删除')
  } catch (err: any) {
    errorMsg.value = `删除失败：${err?.response?.data?.detail || err?.message || err}`
  }
}

onMounted(loadAll)
</script>

<style scoped>
.wiki-page { padding: 20px 24px 40px; }
.wiki-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 16px; }
.wiki-title { margin: 0 0 6px; font-size: 20px; }
.wiki-sub { margin: 0; color: #64748b; font-size: 13px; max-width: 760px; line-height: 1.6; }
.wiki-sub code { background: #f1f5f9; padding: 1px 5px; border-radius: 4px; }

.wiki-stats { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 16px; }
.wiki-stat { background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 12px 14px; }
.wiki-stat__num { font-size: 22px; font-weight: 600; }
.wiki-stat__label { font-size: 12px; color: #64748b; margin-top: 2px; }
.wiki-stat__hint { font-size: 11px; color: #94a3b8; margin-top: 4px; }

.wiki-alert { padding: 8px 12px; border-radius: 8px; margin-bottom: 12px; font-size: 13px; }
.wiki-alert--error { background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; }
.wiki-alert--ok { background: #f0fdf4; color: #15803d; border: 1px solid #bbf7d0; }

.wiki-body { display: grid; grid-template-columns: 340px minmax(0, 1fr); gap: 16px; align-items: start; }
.wiki-side { background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; overflow: hidden; }
.wiki-side__head { display: flex; gap: 8px; padding: 10px; border-bottom: 1px solid #eef2f7; }
.wiki-search { flex: 1; border: 1px solid #e2e8f0; border-radius: 8px; padding: 6px 10px; font-size: 13px; }
.wiki-filters { display: flex; gap: 6px; padding: 8px 10px; flex-wrap: wrap; }
.wiki-chip { border: 1px solid #e2e8f0; background: #fff; border-radius: 999px; padding: 2px 10px; font-size: 12px; cursor: pointer; }
.wiki-chip--on { background: #0f172a; color: #fff; border-color: #0f172a; }
.wiki-list { max-height: calc(100vh - 330px); overflow: auto; padding: 4px 8px 10px; }
.wiki-item { display: block; width: 100%; text-align: left; background: none; border: 1px solid transparent; border-radius: 8px; padding: 8px 10px; cursor: pointer; }
.wiki-item:hover { background: #f8fafc; }
.wiki-item--on { background: #eff6ff; border-color: #bfdbfe; }
.wiki-item__top { display: flex; gap: 6px; align-items: center; margin-bottom: 3px; }
.wiki-item__title { font-size: 13px; font-weight: 500; color: #0f172a; line-height: 1.4; }
.wiki-item__meta { font-size: 11px; color: #94a3b8; margin-top: 3px; }
.sev { font-size: 11px; padding: 1px 6px; border-radius: 4px; }
.sev--block { background: #fef2f2; color: #b91c1c; }
.sev--warn { background: #fffbeb; color: #b45309; }
.sev--info { background: #f0f9ff; color: #0369a1; }
.tag { font-size: 11px; padding: 1px 6px; border-radius: 4px; background: #f1f5f9; color: #475569; }
.tag--auto { background: #ecfdf5; color: #047857; }
.tag--dim { color: #94a3b8; }

.wiki-main { min-width: 0; }
.wiki-card { background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 18px; }
.wiki-card__head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 12px; }
.wiki-card__head h3 { margin: 0; font-size: 16px; }
.wiki-card__actions { display: flex; gap: 8px; }

.wiki-fields { display: grid; grid-template-columns: 90px minmax(0, 1fr); gap: 6px 12px; margin: 0 0 16px; font-size: 13px; }
.wiki-fields dt { color: #64748b; }
.wiki-fields dd { margin: 0; color: #0f172a; }
.wiki-fields code { background: #f1f5f9; padding: 1px 5px; border-radius: 4px; }

.wiki-content pre { white-space: pre-wrap; word-break: break-word; background: #f8fafc; border: 1px solid #eef2f7; border-radius: 8px; padding: 12px; font-size: 13px; line-height: 1.7; margin: 0; }

.wiki-form { display: flex; flex-direction: column; gap: 12px; }
.wiki-form label { display: flex; flex-direction: column; gap: 4px; font-size: 13px; }
.wiki-form label span { color: #475569; }
.wiki-form em { color: #dc2626; font-style: normal; }
.wiki-form input, .wiki-form select, .wiki-form textarea {
  border: 1px solid #e2e8f0; border-radius: 8px; padding: 7px 10px; font-size: 13px; font-family: inherit;
}
.wiki-form__row { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.wiki-form__actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 4px; }

.btn-primary { background: #0f172a; color: #fff; border: none; border-radius: 8px; padding: 7px 14px; font-size: 13px; cursor: pointer; }
.btn-primary:disabled { opacity: 0.6; cursor: default; }
.btn-ghost { background: #fff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 6px 12px; font-size: 13px; cursor: pointer; }
.btn-danger { background: #fff; border: 1px solid #fecaca; color: #b91c1c; border-radius: 8px; padding: 6px 12px; font-size: 13px; cursor: pointer; }
.btn-link { background: none; border: none; color: #2563eb; font-size: 12px; cursor: pointer; }

.wiki-empty { color: #94a3b8; font-size: 13px; padding: 14px; text-align: center; }
.wiki-empty--big { display: flex; align-items: center; justify-content: center; min-height: 240px; }
</style>
