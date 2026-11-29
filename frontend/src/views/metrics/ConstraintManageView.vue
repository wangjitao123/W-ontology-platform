<template>
  <div class="ct-page">
    <header class="ct-head">
      <div>
        <h2 class="ct-title">约束管理</h2>
        <p class="ct-sub">
          约束决定「什么情况下的数字不能信」。检测器是固定的一组检查，
          你只能配它的<strong>参数</strong> —— 所以这里按检测器类型渲染表单，不让人手写 JSON。
        </p>
      </div>
      <button class="btn-primary" @click="startCreate">+ 新建约束</button>
    </header>

    <div v-if="!catalog?.consistent" class="ct-alert ct-alert--warn">
      ⚠️ 检测器注册表与实现不一致，缺失：{{ catalog?.missingImplementations.join('、') }}
    </div>

    <!-- 语义层总览：原来单独一个「语义层」页面，内容就是这几个数字 +
         同一批约束的只读列表。合并到这里，少一个菜单。 -->
    <div v-if="overview" class="ct-stats">
      <div class="ct-stat">
        <div class="ct-stat__num">{{ overview.constraints.total }}</div>
        <div class="ct-stat__label">业务约束</div>
        <div class="ct-stat__hint">
          拦截 {{ overview.constraints.bySeverity.block || 0 }} ·
          提示 {{ overview.constraints.bySeverity.warn || 0 }}
        </div>
      </div>
      <div class="ct-stat">
        <div class="ct-stat__num">{{ overview.evidence.total }}</div>
        <div class="ct-stat__label">证据</div>
        <div class="ct-stat__hint">每条约束背后的实际查询</div>
      </div>
      <div class="ct-stat">
        <div class="ct-stat__num">
          {{ overview.terms.withAliases }}/{{ overview.terms.entities }}
        </div>
        <div class="ct-stat__label">实体有别名</div>
        <div class="ct-stat__hint">口语 → 概念的桥梁</div>
      </div>
      <div class="ct-stat">
        <div class="ct-stat__num">
          {{ overview.terms.withGrain }}/{{ overview.terms.attributes }}
        </div>
        <div class="ct-stat__label">属性标了粒度</div>
        <div class="ct-stat__hint">
          聚合语义 {{ overview.terms.withAggregation }} 个 ·
          有源字段 {{ overview.terms.withSourceField }} 个
        </div>
      </div>
    </div>

    <div v-if="errorMsg" class="ct-alert ct-alert--error">{{ errorMsg }}</div>
    <div v-if="okMsg" class="ct-alert ct-alert--ok">{{ okMsg }}</div>

    <div class="ct-body">
      <!-- 左：约束列表 -->
      <aside class="ct-side">
        <div class="ct-side__head">
          <h3>现有约束（{{ rows.length }}）</h3>
          <button class="btn-link" @click="loadAll">刷新</button>
        </div>
        <div class="ct-list">
          <button
            v-for="c in rows"
            :key="c.id"
            class="ct-item"
            :class="{ 'ct-item--on': selectedId === c.id }"
            @click="selectRow(c)"
          >
            <div class="ct-item__top">
              <span class="sev" :class="`sev--${c.severity}`">{{ sevLabel(c.severity) }}</span>
              <span v-if="c.enforce" class="tag tag--enforce">会拦截</span>
              <span v-else-if="c.detector" class="tag">只提示</span>
              <span v-else class="tag tag--dim">无检测器</span>
            </div>
            <div class="ct-item__name">{{ c.name }}</div>
            <div class="ct-item__meta">
              {{ c.targetKind }}<span v-if="c.targetId">: {{ c.targetId }}</span>
              · {{ detectorLabel(c) }}
            </div>
          </button>
          <div v-if="!rows.length" class="ct-empty">还没有约束</div>
        </div>
      </aside>

      <!-- 右：详情 / 表单 -->
      <main class="ct-main">
        <section v-if="!formOpen" class="ct-card">
          <div v-if="!selected" class="ct-empty ct-empty--big">
            从左边选一条约束查看，或点「新建约束」
          </div>
          <template v-else>
            <div class="ct-card__head">
              <h3>{{ selected.name }}</h3>
              <div class="ct-ops">
                <button
                  v-if="selected.severity === 'block' && selected.detector"
                  class="btn-ghost"
                  :disabled="busy"
                  @click="toggleEnforce(selected)"
                >{{ selected.enforce ? '关闭拦截' : '开启拦截' }}</button>
                <button class="btn-ghost" @click="startEdit(selected)">编辑</button>
                <button class="btn-link btn-link--danger" :disabled="busy" @click="doRemove(selected)">删除</button>
              </div>
            </div>

            <dl class="ct-dl">
              <dt>严重级别</dt>
              <dd><span class="sev" :class="`sev--${selected.severity}`">{{ sevLabel(selected.severity) }}</span></dd>
              <dt>是否拦截</dt>
              <dd>
                <span v-if="selected.enforce" class="tag tag--enforce">会拒绝返回数字</span>
                <span v-else class="tag">只提示</span>
              </dd>
              <dt>适用范围</dt>
              <dd>{{ selected.targetKind }}<span v-if="selected.targetId">: <code>{{ selected.targetId }}</code></span></dd>
              <dt>检测器</dt>
              <dd>
                <template v-if="selected.detector">
                  <div>{{ detectorLabel(selected) }}</div>
                  <div class="ct-params">
                    <span v-for="(v, k) in paramsOf(selected.detector)" :key="k" class="ct-param">
                      <em>{{ k }}</em> {{ fmt(v) }}
                    </span>
                  </div>
                </template>
                <span v-else class="ct-dim">无 —— 这条约束不会被自动检查，只作为说明</span>
              </dd>
              <dt>说明</dt><dd>{{ selected.description || '—' }}</dd>
              <dt>怎么改</dt><dd>{{ selected.remedy || '—' }}</dd>
              <dt>触发词</dt>
              <dd><span v-for="k in selected.triggerKeywords || []" :key="k" class="tag">{{ k }}</span>
                <span v-if="!(selected.triggerKeywords || []).length" class="ct-dim">—</span></dd>
              <dt>证据</dt>
              <dd>
                <div v-for="e in selected.evidence || []" :key="e.id" class="ct-ev">
                  <div class="ct-ev__title">{{ e.title }}</div>
                  <pre v-if="e.query" class="ct-pre">{{ e.query }}</pre>
                  <div v-if="e.result" class="ct-ev__result">{{ e.result }}</div>
                </div>
                <span v-if="!(selected.evidence || []).length" class="ct-dim">没有证据（拦截类约束建议补上）</span>
              </dd>
            </dl>
          </template>
        </section>

        <!-- 新建 / 编辑 -->
        <section v-if="formOpen" class="ct-card">
          <div class="ct-card__head">
            <h3>{{ editingId ? '编辑约束' : '新建约束' }}</h3>
            <button class="btn-link" @click="cancelForm">取消</button>
          </div>

          <label class="ct-field">
            <span>约束名称</span>
            <input v-model="form.name" class="ct-input" placeholder="例如：库龄表跨天聚合会翻倍" />
          </label>

          <div class="ct-row">
            <label class="ct-field">
              <span>严重级别</span>
              <select v-model="form.severity" class="ct-input">
                <option v-for="s in catalog?.severities || []" :key="s.value" :value="s.value">
                  {{ s.label }}（{{ s.value }}）— {{ s.hint }}
                </option>
              </select>
            </label>
            <label class="ct-field">
              <span>类别</span>
              <select v-model="form.constraintType" class="ct-input">
                <option v-for="t in catalog?.constraintTypes || []" :key="t" :value="t">{{ t }}</option>
              </select>
            </label>
            <label class="ct-field">
              <span>优先级</span>
              <input v-model.number="form.priority" type="number" class="ct-input" />
            </label>
          </div>

          <div class="ct-row">
            <label class="ct-field">
              <span>适用范围</span>
              <select v-model="form.targetKind" class="ct-input">
                <option v-for="k in catalog?.targetKinds || []" :key="k" :value="k">{{ k }}</option>
              </select>
            </label>
            <label class="ct-field ct-field--grow">
              <span>对象 id <em>如 wms_detail / ContractVehicle，可留空</em></span>
              <input v-model="form.targetId" class="ct-input" placeholder="wms_detail" />
            </label>
          </div>

          <label class="ct-field">
            <span>检测器类型 <em>决定这条规则能不能自动检查</em></span>
            <select v-model="form.detectorType" class="ct-input" @change="onDetectorChange">
              <option value="">— 不配置（只作说明）—</option>
              <option v-for="d in catalog?.detectors || []" :key="d.type" :value="d.type">
                {{ d.label }} — {{ d.hint }}
              </option>
            </select>
          </label>

          <div v-if="currentDetector" class="ct-det">
            <div class="ct-det__title">{{ currentDetector.label }}</div>
            <div class="ct-det__hint">
              {{ currentDetector.hint }}
              <span class="ct-dim">（适用：{{ currentDetector.appliesTo.join(' / ') }}）</span>
            </div>
            <label v-for="p in currentDetector.params" :key="p.key" class="ct-field">
              <span>
                {{ p.label }}
                <em v-if="p.help">{{ p.help }}</em>
                <em v-if="p.required" class="ct-req">必填</em>
              </span>
              <input
                v-if="p.type !== 'bool'"
                v-model="detectorParams[p.key]"
                class="ct-input"
                :placeholder="p.examples.length ? `例如 ${p.examples.join('、')}` : (p.default ? String(p.default) : '')"
              />
              <label v-else class="ct-bool">
                <input type="checkbox" v-model="detectorParams[p.key]" />
                {{ p.label }}
              </label>
            </label>
          </div>

          <label class="ct-field">
            <span>说明 <em>为什么会算错</em></span>
            <textarea v-model="form.description" class="ct-input ct-area" rows="2"
              placeholder="例如：库龄明细表按天存快照，跨天 SUM 会重复累加" />
          </label>
          <label class="ct-field">
            <span>怎么改 <em>出现时告诉用户该怎么做</em></span>
            <textarea v-model="form.remedy" class="ct-input ct-area" rows="2"
              placeholder="例如：加 WHERE record_date = (SELECT MAX(record_date) ...)" />
          </label>
          <label class="ct-field">
            <span>触发词 <em>逗号分隔，用户问题里出现这些词就提示</em></span>
            <input v-model="form.triggerKeywords" class="ct-input" placeholder="库龄, 库存, 在库" />
          </label>

          <label v-if="form.severity === 'block'" class="ct-bool ct-bool--block">
            <input type="checkbox" v-model="form.enforce" />
            开启拦截（违反时<strong>拒绝返回数字</strong>）
            <span class="ct-dim">建议先不勾，观察一阵确认不误拦再打开</span>
          </label>

          <div class="ct-ev-box">
            <div class="ct-ev-box__head">
              <span>证据（可选）</span>
            </div>
            <input v-model="form.evidenceTitle" class="ct-input" placeholder="证据标题" />
            <textarea v-model="form.evidenceQuery" class="ct-input ct-area" rows="2"
              placeholder="实际跑过的查询 SQL" />
            <input v-model="form.evidenceResult" class="ct-input" placeholder="查询结果（例如：143 天，141 亿 vs 1.4 亿）" />
          </div>

          <div class="ct-ev-box">
            <div class="ct-ev-box__head">
              <span>试跑示例（可选，但强烈建议填）</span>
            </div>
            <div class="ct-tabs">
              <button :class="{ on: testMode === 'sql' }" @click="testMode = 'sql'">SQL 示例</button>
              <button :class="{ on: testMode === 'cube' }" @click="testMode = 'cube'">Cube 示例</button>
            </div>
            <textarea
              v-if="testMode === 'sql'"
              v-model="form.testSql"
              class="ct-input ct-area ct-mono"
              rows="3"
              placeholder="SELECT SUM(wms_total_value) FROM dwd_sap_inv_wms_aging_detail_1da"
            />
            <template v-else>
              <input v-model="form.testCube" class="ct-input" placeholder="cube 名，如 wms_detail" />
              <textarea v-model="form.testCubeQuery" class="ct-input ct-area ct-mono" rows="3"
                placeholder='{"measures":["wms_detail.material_total_qty"],"dimensions":[]}' />
            </template>
            <div class="ct-dim">
              填一段「你希望被拦住」的查询。校验时会用它真跑一遍检测器 ——
              如果没触发，说明参数填得不对。
            </div>
          </div>

          <div class="ct-actions">
            <button class="btn-ghost" :disabled="busy" @click="doValidate">
              {{ busy === 'validate' ? '校验中…' : '校验（含试跑）' }}
            </button>
            <button class="btn-primary" :disabled="busy" @click="doSave">
              {{ busy === 'save' ? '保存中…' : '保存' }}
            </button>
          </div>

          <div v-if="checks.length" class="ct-checks">
            <div class="ct-checks__title">校验结果</div>
            <div v-for="(c, i) in checks" :key="i" class="ct-check" :class="{ 'ct-check--bad': !c.ok }">
              <span class="ct-check__mark">{{ c.ok ? '✓' : '✗' }}</span>
              <span class="ct-check__name">{{ c.name }}</span>
              <span class="ct-check__detail">{{ c.detail }}</span>
            </div>
          </div>

          <div v-if="warnings.length" class="ct-warns">
            <div v-for="(w, i) in warnings" :key="i" class="ct-warn">{{ w }}</div>
          </div>

          <div v-if="firing" class="ct-firing" :class="{ 'ct-firing--ok': firing.violated }">
            <div class="ct-firing__title">
              试跑：{{ firing.violated ? '✓ 规则生效，会拦住这个查询' : '✗ 这个示例没被拦住' }}
              <span class="tag">{{ firing.confidence }} 置信</span>
            </div>
            <div class="ct-firing__reason">{{ firing.reason }}</div>
            <div v-if="firing.remedy" class="ct-firing__remedy">建议：{{ firing.remedy }}</div>
          </div>
        </section>
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import {
  semanticsApi,
  constraintApi,
  type ConstraintCheck,
  type DetectorCatalog,
  type DetectorSpec,
  type SemanticConstraint,
  type SemanticsOverview,
} from '../../api/semantics'

const catalog = ref<DetectorCatalog | null>(null)
// 语义层总览（原来在独立的「语义层」页面）
const overview = ref<SemanticsOverview | null>(null)
const rows = ref<SemanticConstraint[]>([])
const selectedId = ref<string | null>(null)
const formOpen = ref(false)
const editingId = ref<string | null>(null)
const busy = ref<'' | 'validate' | 'save'>('')
const errorMsg = ref('')
const okMsg = ref('')
const checks = ref<ConstraintCheck[]>([])
const warnings = ref<string[]>([])
const firing = ref<any>(null)
const testMode = ref<'sql' | 'cube'>('sql')

const form = reactive({
  name: '',
  severity: 'warn',
  constraintType: 'quality',
  targetKind: 'cube',
  targetId: '',
  priority: 100,
  detectorType: '',
  description: '',
  remedy: '',
  triggerKeywords: '',
  enforce: false,
  evidenceTitle: '',
  evidenceQuery: '',
  evidenceResult: '',
  testSql: '',
  testCube: '',
  testCubeQuery: '',
})

const detectorParams = reactive<Record<string, unknown>>({})

const selected = computed<SemanticConstraint | null>(
  () => rows.value.find(r => r.id === selectedId.value) || null,
)
const currentDetector = computed<DetectorSpec | null>(
  () => catalog.value?.detectors.find(d => d.type === form.detectorType) || null,
)

onMounted(loadAll)

async function loadAll() {
  try {
    catalog.value = await constraintApi.detectors()
    rows.value = await semanticsApi.constraints()
    // 总览单独 try：它挂了不该让整个页面打不开
    semanticsApi.overview().then(o => { overview.value = o }).catch(() => {})
    if (selectedId.value) {
      selectedId.value = rows.value.some(r => r.id === selectedId.value) ? selectedId.value : null
    }
  } catch (e: any) {
    errorMsg.value = pickError(e) || '加载失败'
  }
}

function sevLabel(s: string) {
  return ({ block: '拦截级', warn: '提示级', info: '说明级' } as Record<string, string>)[s] || s
}

function detectorLabel(c: SemanticConstraint) {
  const t = (c.detector as any)?.type
  if (!t) return '无检测器'
  return catalog.value?.detectors.find(d => d.type === t)?.label || t
}

function paramsOf(detector: unknown): Record<string, unknown> {
  const d = (detector || {}) as Record<string, unknown>
  const out: Record<string, unknown> = {}
  for (const [k, v] of Object.entries(d)) if (k !== 'type') out[k] = v
  return out
}

function fmt(v: unknown): string {
  if (Array.isArray(v)) return v.join('、') || '（空）'
  if (v === true) return '是'
  if (v === false) return '否'
  if (v === null || v === undefined || v === '') return '—'
  return String(v)
}

function clearMsgs() {
  errorMsg.value = ''
  okMsg.value = ''
  checks.value = []
  warnings.value = []
  firing.value = null
}

function resetForm() {
  Object.assign(form, {
    name: '', severity: 'warn', constraintType: 'quality', targetKind: 'cube',
    targetId: '', priority: 100, detectorType: '', description: '', remedy: '',
    triggerKeywords: '', enforce: false,
    evidenceTitle: '', evidenceQuery: '', evidenceResult: '',
    testSql: '', testCube: '', testCubeQuery: '',
  })
  for (const k of Object.keys(detectorParams)) delete detectorParams[k]
}

function startCreate() {
  clearMsgs()
  resetForm()
  editingId.value = null
  selectedId.value = null
  formOpen.value = true
}

function startEdit(c: SemanticConstraint) {
  clearMsgs()
  resetForm()
  editingId.value = c.id
  formOpen.value = true
  form.name = c.name
  form.severity = c.severity
  form.constraintType = c.constraintType
  form.targetKind = c.targetKind
  form.targetId = c.targetId || ''
  form.description = c.description || ''
  form.remedy = c.remedy || ''
  form.triggerKeywords = (c.triggerKeywords || []).join(', ')
  form.enforce = !!c.enforce
  const d = (c.detector || {}) as Record<string, unknown>
  form.detectorType = String(d.type || '')
  for (const [k, v] of Object.entries(paramsOf(d))) {
    detectorParams[k] = Array.isArray(v) ? v.join(', ') : v
  }
}

function onDetectorChange() {
  for (const k of Object.keys(detectorParams)) delete detectorParams[k]
  const d = currentDetector.value
  if (!d) return
  for (const p of d.params) {
    detectorParams[p.key] =
      p.type === 'bool' ? Boolean(p.default) : (p.default ?? '')
  }
}

function cancelForm() {
  formOpen.value = false
  clearMsgs()
}

function selectRow(c: SemanticConstraint) {
  selectedId.value = c.id
  formOpen.value = false
  clearMsgs()
}

function buildDetector(): Record<string, unknown> | null {
  const d = currentDetector.value
  if (!d) return null
  const out: Record<string, unknown> = { type: d.type }
  for (const p of d.params) {
    const raw = detectorParams[p.key]
    if (p.type === 'string_list') {
      const arr = String(raw ?? '')
        .split(/[,\n]/)
        .map(s => s.trim())
        .filter(Boolean)
      if (arr.length) out[p.key] = arr
    } else if (p.type === 'bool') {
      out[p.key] = Boolean(raw)
    } else {
      const s = String(raw ?? '').trim()
      if (s) out[p.key] = s
    }
  }
  return out
}

function buildPayload() {
  const body: Record<string, unknown> = {
    name: form.name.trim(),
    severity: form.severity,
    constraintType: form.constraintType,
    targetKind: form.targetKind,
    targetId: form.targetId.trim() || null,
    priority: form.priority,
    description: form.description,
    remedy: form.remedy,
    triggerKeywords: form.triggerKeywords.split(/[,\n]/).map(s => s.trim()).filter(Boolean),
    enforce: form.enforce,
    detector: buildDetector(),
  }
  if (form.evidenceTitle.trim() || form.evidenceQuery.trim()) {
    body.evidence = {
      title: form.evidenceTitle.trim() || form.name.trim(),
      query: form.evidenceQuery,
      result: form.evidenceResult,
    }
  }
  const test: Record<string, unknown> = {}
  if (testMode.value === 'sql' && form.testSql.trim()) test.sql = form.testSql.trim()
  if (testMode.value === 'cube' && form.testCube.trim()) {
    test.cubeName = form.testCube.trim()
    if (form.testCubeQuery.trim()) {
      try {
        test.cubeQuery = JSON.parse(form.testCubeQuery)
      } catch {
        throw new Error('Cube 示例不是合法 JSON')
      }
    }
  }
  if (Object.keys(test).length) body.test = test
  return body
}

async function doValidate() {
  clearMsgs()
  busy.value = 'validate'
  try {
    const r = await constraintApi.validate(buildPayload() as any)
    checks.value = r.checks || []
    warnings.value = r.warnings || []
    firing.value = r.firing
    if (r.ok) okMsg.value = '校验通过'
    else errorMsg.value = '校验未通过，见下方结果'
  } catch (e: any) {
    errorMsg.value = pickError(e) || '校验失败'
  } finally {
    busy.value = ''
  }
}

async function doSave() {
  clearMsgs()
  busy.value = 'save'
  try {
    const body = buildPayload() as any
    const r = editingId.value
      ? await constraintApi.update(editingId.value, body)
      : await constraintApi.create(body)
    okMsg.value = r.message
    formOpen.value = false
    await loadAll()
    selectedId.value = r.id
  } catch (e: any) {
    errorMsg.value = pickError(e) || '保存失败'
  } finally {
    busy.value = ''
  }
}

async function toggleEnforce(c: SemanticConstraint) {
  clearMsgs()
  busy.value = 'save'
  try {
    const r = await constraintApi.setEnforce(c.id, !c.enforce)
    okMsg.value = r.enforce ? '已开启拦截' : '已关闭拦截（只提示）'
    await loadAll()
  } catch (e: any) {
    errorMsg.value = pickError(e) || '操作失败'
  } finally {
    busy.value = ''
  }
}

async function doRemove(c: SemanticConstraint) {
  if (!confirm(`确认删除约束「${c.name}」？`)) return
  clearMsgs()
  busy.value = 'save'
  try {
    const r = await constraintApi.remove(c.id)
    okMsg.value = r.message
    selectedId.value = null
    await loadAll()
  } catch (e: any) {
    errorMsg.value = pickError(e) || '删除失败'
  } finally {
    busy.value = ''
  }
}

function pickError(e: any): string {
  const d = e?.response?.data?.detail
  if (!d) return e?.message || ''
  if (typeof d === 'string') return d
  if (d.message) return d.detail ? `${d.message}：${d.detail}` : d.message
  return JSON.stringify(d).slice(0, 300)
}
</script>

<style scoped>
.ct-page { padding: 24px; height: 100%; display: flex; flex-direction: column; }
.ct-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 20px; margin-bottom: 14px; }
.ct-title { margin: 0; font-size: 20px; font-weight: 700; color: var(--neutral-900); }
.ct-sub { margin: 6px 0 0; font-size: 13px; color: var(--neutral-500); max-width: 760px; line-height: 1.6; }

/* 语义层总览卡片（从已合并的「语义层」页面搬过来） */
.ct-stats { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 12px; }
.ct-stat { background: #fff; border: 1px solid var(--neutral-100); border-radius: 10px; padding: 12px 14px; }
.ct-stat__num { font-size: 22px; font-weight: 700; color: var(--neutral-900); line-height: 1.1; }
.ct-stat__label { font-size: 12px; color: var(--neutral-600); margin-top: 4px; }
.ct-stat__hint { font-size: 11px; color: var(--neutral-400); margin-top: 2px; }
@media (max-width: 1200px) { .ct-stats { grid-template-columns: repeat(2, 1fr); } }
.ct-alert { border-radius: 8px; padding: 9px 13px; font-size: 12.5px; margin-bottom: 10px; }
.ct-alert--error { background: #fef2f2; border: 1px solid #fecaca; color: #991b1b; }
.ct-alert--ok { background: #f0fdf4; border: 1px solid #bbf7d0; color: #166534; }
.ct-alert--warn { background: #fffbeb; border: 1px solid #fde68a; color: #92400e; }

.ct-body { flex: 1; display: flex; gap: 18px; min-height: 0; }
.ct-side { width: 300px; flex-shrink: 0; display: flex; flex-direction: column; }
.ct-side__head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
.ct-side__head h3 { margin: 0; font-size: 13px; color: var(--neutral-700); }
.ct-list { flex: 1; overflow-y: auto; display: flex; flex-direction: column; gap: 6px; }
.ct-item { text-align: left; background: #fff; border: 1px solid var(--neutral-100); border-radius: 8px; padding: 9px 11px; cursor: pointer; }
.ct-item:hover { border-color: var(--semantic-200); }
.ct-item--on { border-color: var(--semantic-400); background: #f8fbff; }
.ct-item__top { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }
.ct-item__name { font-size: 12.5px; font-weight: 600; color: var(--neutral-800); margin-top: 4px; line-height: 1.4; }
.ct-item__meta { font-size: 11px; color: var(--neutral-400); margin-top: 2px; }

.sev { font-size: 10px; padding: 1px 6px; border-radius: 3px; font-weight: 600; }
.sev--block { background: #fee2e2; color: #991b1b; }
.sev--warn { background: #fef3c7; color: #92400e; }
.sev--info { background: var(--neutral-100); color: var(--neutral-600); }

.tag { font-size: 10px; padding: 1px 7px; border-radius: 3px; background: var(--neutral-100); color: var(--neutral-600); }
.tag--enforce { background: #fee2e2; color: #991b1b; }
.tag--dim { background: var(--neutral-50); color: var(--neutral-400); }

.ct-main { flex: 1; overflow-y: auto; min-width: 0; }
.ct-card { background: #fff; border: 1px solid var(--neutral-100); border-radius: 10px; padding: 16px 18px; }
.ct-card__head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 12px; }
.ct-card__head h3 { margin: 0; font-size: 14px; color: var(--neutral-800); }
.ct-ops { display: flex; align-items: center; gap: 10px; }

.ct-dl { display: grid; grid-template-columns: 88px 1fr; gap: 9px 14px; margin: 0; font-size: 12.5px; }
.ct-dl dt { color: var(--neutral-500); }
.ct-dl dd { margin: 0; color: var(--neutral-800); }
.ct-dl code { background: var(--neutral-50); border-radius: 3px; padding: 1px 5px; font-size: 11.5px; }
.ct-params { margin-top: 4px; display: flex; flex-wrap: wrap; gap: 6px 12px; }
.ct-param { font-size: 11.5px; color: var(--neutral-600); }
.ct-param em { font-style: normal; color: var(--neutral-400); }
.ct-dim { color: var(--neutral-400); font-size: 11.5px; }
.ct-ev { margin-bottom: 8px; }
.ct-ev__title { font-size: 12px; font-weight: 500; }
.ct-ev__result { font-size: 11.5px; color: var(--neutral-600); margin-top: 3px; }
.ct-pre { margin: 4px 0 0; font-size: 11px; background: var(--neutral-50); border-radius: 5px; padding: 6px 8px; overflow: auto; max-height: 100px; }

.ct-field { display: flex; flex-direction: column; gap: 4px; margin-bottom: 12px; flex: 1; }
.ct-field > span { font-size: 12px; color: var(--neutral-600); font-weight: 500; }
.ct-field em { font-style: normal; font-weight: 400; color: var(--neutral-400); font-size: 11px; margin-left: 6px; }
.ct-req { color: #dc2626 !important; }
.ct-input { font-size: 12.5px; padding: 7px 9px; border: 1px solid var(--neutral-200); border-radius: 6px; background: #fff; width: 100%; }
.ct-area { font-family: inherit; resize: vertical; }
.ct-mono { font-family: ui-monospace, monospace; }
.ct-row { display: flex; gap: 12px; }
.ct-field--grow { flex: 2; }
.ct-bool { display: flex; align-items: center; gap: 6px; font-size: 12.5px; color: var(--neutral-700); margin-bottom: 12px; }
.ct-bool--block { background: #fef2f2; border: 1px solid #fecaca; border-radius: 6px; padding: 8px 10px; flex-wrap: wrap; }

.ct-det { background: var(--neutral-50); border-radius: 8px; padding: 12px; margin-bottom: 12px; }
.ct-det__title { font-size: 13px; font-weight: 600; color: var(--neutral-800); }
.ct-det__hint { font-size: 11.5px; color: var(--neutral-500); margin: 4px 0 10px; line-height: 1.6; }

.ct-ev-box { border: 1px dashed var(--neutral-200); border-radius: 8px; padding: 10px 12px; margin-bottom: 12px; }
.ct-ev-box__head { font-size: 12px; color: var(--neutral-600); font-weight: 500; margin-bottom: 8px; }
.ct-ev-box .ct-input { margin-bottom: 6px; }
.ct-tabs { display: flex; gap: 6px; margin-bottom: 8px; }
.ct-tabs button { font-size: 11.5px; padding: 3px 10px; border-radius: 5px; border: 1px solid var(--neutral-200); background: #fff; cursor: pointer; color: var(--neutral-600); }
.ct-tabs button.on { background: var(--semantic-600); border-color: var(--semantic-600); color: #fff; }

.ct-actions { display: flex; gap: 10px; justify-content: flex-end; margin-top: 8px; }
.ct-checks { margin-top: 14px; border-top: 1px solid var(--neutral-100); padding-top: 10px; }
.ct-checks__title { font-size: 12px; color: var(--neutral-600); margin-bottom: 6px; }
.ct-check { display: flex; gap: 8px; font-size: 12px; padding: 4px 0; color: var(--neutral-700); }
.ct-check--bad { color: #b91c1c; }
.ct-check__mark { width: 12px; flex-shrink: 0; }
.ct-check__name { flex-shrink: 0; font-weight: 500; }
.ct-check__detail { color: var(--neutral-500); }

.ct-warns { margin-top: 10px; }
.ct-warn { font-size: 11.5px; color: #92400e; background: #fffbeb; border: 1px solid #fde68a; border-radius: 6px; padding: 7px 10px; margin-bottom: 6px; line-height: 1.6; }

.ct-firing { margin-top: 12px; border-radius: 8px; padding: 10px 12px; background: #fef2f2; border: 1px solid #fecaca; }
.ct-firing--ok { background: #f0fdf4; border-color: #bbf7d0; }
.ct-firing__title { font-size: 12.5px; font-weight: 600; display: flex; align-items: center; gap: 8px; }
.ct-firing__reason { font-size: 12px; color: var(--neutral-600); margin-top: 6px; line-height: 1.6; }
.ct-firing__remedy { font-size: 11.5px; color: var(--neutral-500); margin-top: 4px; }

.ct-empty { font-size: 12.5px; color: var(--neutral-400); padding: 20px; text-align: center; }
.ct-empty--big { padding: 60px 20px; }

.btn-primary { padding: 8px 18px; border-radius: 6px; border: none; background: var(--semantic-600); color: #fff; font-size: 13px; font-weight: 500; cursor: pointer; }
.btn-primary:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-ghost { padding: 6px 14px; border-radius: 6px; border: 1px solid var(--neutral-200); background: #fff; font-size: 12.5px; cursor: pointer; }
.btn-ghost:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-link { background: none; border: none; font-size: 12px; cursor: pointer; color: var(--semantic-600); }
.btn-link--danger { color: #dc2626; }
</style>
