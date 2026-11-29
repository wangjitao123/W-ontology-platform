<template>
  <div class="ob-page">
    <header class="ob-head">
      <div>
        <h2 class="ob-title">对象指标绑定</h2>
        <p class="ob-sub">
          决定「看某个对象的指标时，去 Cube 查哪些指标、用什么列过滤」。
          没有绑定，问数就只能走临时分析，<strong>没有统一口径</strong>。
        </p>
      </div>
      <button class="btn-primary" @click="startCreate">+ 新建绑定</button>
    </header>

    <div v-if="errorMsg" class="ob-alert ob-alert--error">{{ errorMsg }}</div>
    <div v-if="okMsg" class="ob-alert ob-alert--ok">{{ okMsg }}</div>

    <div class="ob-body">
      <!-- 左：绑定列表 -->
      <aside class="ob-side">
        <div class="ob-side__head">
          <h3>现有绑定（{{ rows.length }}）</h3>
          <button class="btn-link" @click="loadAll">刷新</button>
        </div>
        <div class="ob-list">
          <button
            v-for="b in rows"
            :key="b.id"
            class="ob-item"
            :class="{ 'ob-item--on': editingId === b.id, 'ob-item--bad': !b.healthy }"
            @click="selectRow(b)"
          >
            <div class="ob-item__top">
              <span class="ob-item__type">{{ b.objectTypeDisplay }}</span>
              <span v-if="!b.healthy" class="tag tag--bad">有问题</span>
            </div>
            <div class="ob-item__meta">{{ b.label || '—' }}</div>
            <div class="ob-item__sub">{{ b.cube }} / {{ b.keyColumn }} · {{ b.metrics.length }} 指标</div>
            <div v-if="!b.healthy" class="ob-item__problems">
              {{ b.problems.slice(0, 2).join('；') }}
            </div>
          </button>
          <div v-if="!rows.length" class="ob-empty">还没有任何绑定</div>
        </div>
      </aside>

      <!-- 右：表单 / 详情 -->
      <main class="ob-main">
        <section v-if="!formOpen" class="ob-card">
          <div v-if="!selected" class="ob-empty ob-empty--big">
            从左边选一个绑定查看详情，或点「新建绑定」
          </div>
          <template v-else>
            <div class="ob-card__head">
              <h3>{{ selected.objectTypeDisplay }} → {{ selected.cube }}</h3>
              <div class="ob-ops">
                <button class="btn-ghost" :disabled="busy" @click="doProbe(selected.id)">试跑</button>
                <button class="btn-ghost" @click="startEdit(selected)">编辑</button>
                <button class="btn-link btn-link--danger" :disabled="busy" @click="doRemove(selected)">删除</button>
              </div>
            </div>
            <dl class="ob-dl">
              <dt>对象类型</dt><dd>{{ selected.objectTypeDisplay }} <code>{{ selected.objectTypeId }}</code></dd>
              <dt>Cube</dt><dd><code>{{ selected.cube }}</code></dd>
              <dt>过滤属性</dt><dd><code>{{ selected.keyColumn }}</code>（对象上的属性，取它的值去过滤）</dd>
              <dt>过滤维度</dt><dd><code>{{ selected.filterMember }}</code>（Cube 里的维度）</dd>
              <dt>指标</dt><dd><span v-for="m in selected.metrics" :key="m" class="tag">{{ m }}</span></dd>
              <dt>说明</dt><dd>{{ selected.description || '—' }}</dd>
              <dt>健康</dt>
              <dd>
                <span v-if="selected.healthy" class="tag tag--ok">正常</span>
                <span v-else class="tag tag--bad">{{ selected.problems.join('；') }}</span>
              </dd>
            </dl>
            <div v-if="probeResult" class="ob-probe">
              <div class="ob-probe__title">
                试跑结果
                <span v-if="probeResult.ok" class="tag tag--ok">通过</span>
                <span v-else class="tag tag--bad">失败</span>
              </div>
              <div class="ob-probe__meta">
                对象 <code>{{ probeResult.objectKey || '—' }}</code>
                过滤值 <code>{{ probeResult.filterValue || '—' }}</code>
              </div>
              <pre class="ob-pre">{{ pretty(probeResult.data) }}</pre>
              <div v-if="probeResult.error" class="ob-alert ob-alert--error">
                {{ probeResult.error.reason }}：{{ probeResult.error.message }}
              </div>
            </div>
          </template>
        </section>

        <!-- 编辑 / 新建 -->
        <section v-if="formOpen" class="ob-card ob-form">
          <div class="ob-card__head">
            <h3>{{ editingId ? '编辑绑定' : '新建绑定' }}</h3>
            <button class="btn-link" @click="cancelForm">取消</button>
          </div>

          <label class="ob-field">
            <span>对象类型</span>
            <select v-model="form.objectTypeId" class="ob-input" @change="onTypeChange">
              <option value="">— 选择 —</option>
              <option v-for="t in types" :key="t.id" :value="t.id">
                {{ t.name_cn }}（{{ t.id }}）
              </option>
            </select>
          </label>

          <label class="ob-field">
            <span>
              用哪个属性当过滤值
              <em v-if="typeAttrs.length">可选：{{ typeAttrs.slice(0, 6).join(', ') }}</em>
            </span>
            <select v-model="form.keyColumn" class="ob-input" @change="onKeyColumnChange">
              <option value="">— 先选对象类型 —</option>
              <option v-for="a in typeAttrs" :key="a" :value="a">{{ a }}</option>
            </select>
          </label>

          <label class="ob-field">
            <span>Cube</span>
            <select v-model="form.cube" class="ob-input" @change="onCubeChange">
              <option value="">— 选择 —</option>
              <option v-for="c in cubes" :key="c.name" :value="c.name">
                {{ c.name }} — {{ c.title }}
              </option>
            </select>
          </label>

          <label class="ob-field">
            <span>
              过滤维度
              <em>留空则默认 cube.属性名</em>
            </span>
            <select v-model="form.filterMember" class="ob-input">
              <option value="">
                {{ form.cube ? `${form.cube}.${form.keyColumn || '…'}` : '— 先选 cube —' }}
              </option>
              <option v-for="d in cubeDims" :key="d" :value="d">{{ d }}</option>
            </select>
          </label>

          <div class="ob-field">
            <span>
              指标
              <em>可多选；空 = 会报错</em>
            </span>
            <div class="ob-measures">
              <label v-for="m in cubeMeasures" :key="m" class="ob-measure">
                <input type="checkbox" :value="m" v-model="form.metrics" />
                {{ m }}
              </label>
              <div v-if="!cubeMeasures.length" class="ob-hint">先选 cube</div>
            </div>
          </div>

          <label class="ob-field">
            <span>显示名</span>
            <input v-model="form.label" class="ob-input" placeholder="例如 本物料库龄" />
          </label>
          <label class="ob-field">
            <span>说明</span>
            <input v-model="form.description" class="ob-input" placeholder="这个绑定表达什么" />
          </label>

          <div class="ob-actions">
            <button class="btn-ghost" :disabled="busy" @click="doValidate">
              {{ busy === 'validate' ? '校验中…' : '校验（含试跑）' }}
            </button>
            <button class="btn-primary" :disabled="busy" @click="doSave">
              {{ busy === 'save' ? '保存中…' : '保存' }}
            </button>
          </div>

          <div v-if="checks.length" class="ob-checks">
            <div class="ob-checks__title">校验结果</div>
            <div v-for="(c, i) in checks" :key="i" class="ob-check" :class="{ 'ob-check--bad': !c.ok }">
              <span class="ob-check__mark">{{ c.ok ? '✓' : '✗' }}</span>
              <span class="ob-check__name">{{ c.name }}</span>
              <span class="ob-check__detail">{{ c.detail }}</span>
            </div>
          </div>

          <div v-if="probeResult" class="ob-probe">
            <div class="ob-probe__title">
              试跑
              <span v-if="probeResult.ok" class="tag tag--ok">通过</span>
              <span v-else class="tag tag--bad">失败</span>
            </div>
            <div class="ob-probe__meta">
              对象 <code>{{ probeResult.objectKey || '—' }}</code>
              过滤值 <code>{{ probeResult.filterValue || '—' }}</code>
            </div>
            <pre class="ob-pre">{{ pretty(probeResult.data) }}</pre>
            <div v-if="probeResult.error" class="ob-alert ob-alert--error">
              {{ probeResult.error.reason }}：{{ probeResult.error.message }}
            </div>
          </div>
        </section>
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { get } from '../../api/client'
import {
  metricsApi,
  objectBindingApi,
  type BindingCheck,
  type ObjectBindingRow,
} from '../../api/metrics'

interface TypeRow { id: string; name_cn: string }
interface CubeRow { name: string; title: string }

const rows = ref<ObjectBindingRow[]>([])
const types = ref<TypeRow[]>([])
const cubes = ref<CubeRow[]>([])
const typeAttrs = ref<string[]>([])
const cubeDims = ref<string[]>([])
const cubeMeasures = ref<string[]>([])

const selected = ref<ObjectBindingRow | null>(null)
const editingId = ref<string | null>(null)
const formOpen = ref(false)
const busy = ref<'' | 'validate' | 'save'>('')
const errorMsg = ref('')
const okMsg = ref('')
const checks = ref<BindingCheck[]>([])
const probeResult = ref<any>(null)

const form = reactive({
  objectTypeId: '',
  keyColumn: '',
  cube: '',
  filterMember: '',
  metrics: [] as string[],
  label: '',
  description: '',
})

onMounted(loadAll)

async function loadAll() {
  try {
    rows.value = await objectBindingApi.list()
    const list = await get<any>('/entities')
    const arr = Array.isArray(list) ? list : list?.items || []
    types.value = arr.map((e: any) => ({ id: e.id, name_cn: e.name_cn || e.name || e.id }))
    const cat = await metricsApi.catalog()
    cubes.value = (cat.cubes || []).map((c: any) => ({ name: c.name, title: c.title || '' }))
    if (selected.value) {
      selected.value = rows.value.find(r => r.id === selected.value!.id) || null
    }
  } catch (e: any) {
    errorMsg.value = pickError(e) || '加载失败'
  }
}

async function onTypeChange() {
  typeAttrs.value = []
  form.keyColumn = ''
  if (!form.objectTypeId) return
  try {
    const d = await get<any>(`/entities/${encodeURIComponent(form.objectTypeId)}`)
    typeAttrs.value = (d.attributes || []).map((a: any) => a.name)
  } catch {
    typeAttrs.value = []
  }
}

function onKeyColumnChange() {
  // 过滤维度默认跟着属性走
  if (form.cube && form.keyColumn) form.filterMember = ''
}

async function onCubeChange() {
  cubeDims.value = []
  cubeMeasures.value = []
  form.metrics = []
  form.filterMember = ''
  if (!form.cube) return
  try {
    const c = await metricsApi.cube(form.cube)
    cubeDims.value = (c.dimensions || []).map(d => d.name)
    cubeMeasures.value = (c.measures || []).map(m => m.name)
  } catch {
    /* ignore */
  }
}

function clearMsgs() {
  errorMsg.value = ''
  okMsg.value = ''
  checks.value = []
  probeResult.value = null
}

function startCreate() {
  clearMsgs()
  editingId.value = null
  selected.value = null
  formOpen.value = true
  Object.assign(form, {
    objectTypeId: '', keyColumn: '', cube: '', filterMember: '',
    metrics: [], label: '', description: '',
  })
  typeAttrs.value = []
  cubeDims.value = []
  cubeMeasures.value = []
}

function startEdit(b: ObjectBindingRow) {
  clearMsgs()
  editingId.value = b.id
  formOpen.value = true
  Object.assign(form, {
    objectTypeId: b.objectTypeId,
    keyColumn: b.keyColumn,
    cube: b.cube,
    filterMember: b.filterMember,
    metrics: [...b.metrics],
    label: b.label,
    description: b.description,
  })
  onTypeChange()
  metricsApi.cube(b.cube).then(c => {
    cubeDims.value = (c.dimensions || []).map(d => d.name)
    cubeMeasures.value = (c.measures || []).map(m => m.name)
  }).catch(() => {})
}

function cancelForm() {
  formOpen.value = false
  clearMsgs()
}

function selectRow(b: ObjectBindingRow) {
  selected.value = b
  formOpen.value = false
  checks.value = []
  probeResult.value = null
  clearMsgs()
}

function payload() {
  return {
    objectTypeId: form.objectTypeId,
    cube: form.cube,
    keyColumn: form.keyColumn,
    metrics: form.metrics,
    label: form.label || undefined,
    description: form.description || undefined,
    filterMember: form.filterMember || undefined,
  }
}

async function doValidate() {
  clearMsgs()
  busy.value = 'validate'
  try {
    const r = await objectBindingApi.validate(payload())
    checks.value = r.checks || []
    probeResult.value = r.probe
    if (r.ok) okMsg.value = '校验通过（含试跑）'
    else errorMsg.value = r.message || '校验未通过'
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
    const r = editingId.value
      ? await objectBindingApi.update(editingId.value, payload())
      : await objectBindingApi.create(payload())
    okMsg.value = r.message
    formOpen.value = false
    await loadAll()
    selected.value = rows.value.find(x => x.id === r.id) || null
  } catch (e: any) {
    errorMsg.value = pickError(e) || '保存失败'
  } finally {
    busy.value = ''
  }
}

async function doProbe(id: string) {
  clearMsgs()
  busy.value = 'validate'
  try {
    probeResult.value = await objectBindingApi.probe(id)
  } catch (e: any) {
    errorMsg.value = pickError(e) || '试跑失败'
  } finally {
    busy.value = ''
  }
}

async function doRemove(b: ObjectBindingRow) {
  if (!confirm(`确认删除绑定「${b.objectTypeDisplay} → ${b.cube}」？`)) return
  clearMsgs()
  busy.value = 'save'
  try {
    const r = await objectBindingApi.remove(b.id)
    okMsg.value = r.message
    selected.value = null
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

function pretty(v: unknown) {
  try {
    return JSON.stringify(v, null, 2)
  } catch {
    return String(v)
  }
}
</script>

<style scoped>
.ob-page { padding: 24px; height: 100%; display: flex; flex-direction: column; }
.ob-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 20px; margin-bottom: 14px; }
.ob-title { margin: 0; font-size: 20px; font-weight: 700; color: var(--neutral-900); }
.ob-sub { margin: 6px 0 0; font-size: 13px; color: var(--neutral-500); max-width: 720px; line-height: 1.6; }

.ob-alert { border-radius: 8px; padding: 9px 13px; font-size: 12.5px; margin-bottom: 10px; }
.ob-alert--error { background: #fef2f2; border: 1px solid #fecaca; color: #991b1b; }
.ob-alert--ok { background: #f0fdf4; border: 1px solid #bbf7d0; color: #166534; }

.ob-body { flex: 1; display: flex; gap: 18px; min-height: 0; }
.ob-side { width: 300px; flex-shrink: 0; display: flex; flex-direction: column; }
.ob-side__head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
.ob-side__head h3 { margin: 0; font-size: 13px; color: var(--neutral-700); }
.ob-list { flex: 1; overflow-y: auto; display: flex; flex-direction: column; gap: 6px; }
.ob-item { text-align: left; background: #fff; border: 1px solid var(--neutral-100); border-radius: 8px; padding: 9px 11px; cursor: pointer; }
.ob-item:hover { border-color: var(--semantic-200); }
.ob-item--on { border-color: var(--semantic-400); background: #f8fbff; }
.ob-item--bad { border-color: #fecaca; background: #fffbfb; }
.ob-item__top { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.ob-item__type { font-size: 12.5px; font-weight: 600; color: var(--neutral-800); }
.ob-item__meta { font-size: 11.5px; color: var(--neutral-600); margin-top: 3px; }
.ob-item__sub { font-size: 11px; color: var(--neutral-400); margin-top: 2px; }
.ob-item__problems { font-size: 11px; color: #b91c1c; margin-top: 4px; }

.ob-main { flex: 1; overflow-y: auto; min-width: 0; }
.ob-card { background: #fff; border: 1px solid var(--neutral-100); border-radius: 10px; padding: 16px 18px; }
.ob-card__head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 12px; }
.ob-card__head h3 { margin: 0; font-size: 14px; color: var(--neutral-800); }
.ob-ops { display: flex; align-items: center; gap: 10px; }

.ob-dl { display: grid; grid-template-columns: 92px 1fr; gap: 8px 14px; margin: 0; font-size: 12.5px; }
.ob-dl dt { color: var(--neutral-500); }
.ob-dl dd { margin: 0; color: var(--neutral-800); }
.ob-dl code, .ob-probe code { background: var(--neutral-50); border-radius: 3px; padding: 1px 5px; font-size: 11.5px; }

.tag { font-size: 10px; padding: 1px 7px; border-radius: 3px; background: var(--neutral-100); color: var(--neutral-600); margin-right: 4px; }
.tag--ok { background: #dcfce7; color: #166534; }
.tag--bad { background: #fee2e2; color: #991b1b; }

.ob-field { display: flex; flex-direction: column; gap: 4px; margin-bottom: 12px; }
.ob-field > span { font-size: 12px; color: var(--neutral-600); font-weight: 500; }
.ob-field em { font-style: normal; font-weight: 400; color: var(--neutral-400); font-size: 11px; margin-left: 6px; }
.ob-input { font-size: 12.5px; padding: 7px 9px; border: 1px solid var(--neutral-200); border-radius: 6px; background: #fff; }
.ob-measures { display: flex; flex-wrap: wrap; gap: 6px 14px; max-height: 180px; overflow-y: auto; padding: 8px 10px; border: 1px solid var(--neutral-200); border-radius: 6px; }
.ob-measure { font-size: 12px; color: var(--neutral-700); display: flex; align-items: center; gap: 4px; }
.ob-hint { font-size: 11.5px; color: var(--neutral-400); }

.ob-actions { display: flex; gap: 10px; justify-content: flex-end; margin-top: 8px; }
.ob-checks { margin-top: 14px; border-top: 1px solid var(--neutral-100); padding-top: 10px; }
.ob-checks__title { font-size: 12px; color: var(--neutral-600); margin-bottom: 6px; }
.ob-check { display: flex; gap: 8px; font-size: 12px; padding: 4px 0; color: var(--neutral-700); }
.ob-check--bad { color: #b91c1c; }
.ob-check__mark { width: 12px; flex-shrink: 0; }
.ob-check__name { flex-shrink: 0; font-weight: 500; }
.ob-check__detail { color: var(--neutral-400); }

.ob-probe { margin-top: 14px; background: var(--neutral-50); border-radius: 8px; padding: 10px 12px; }
.ob-probe__title { font-size: 12.5px; font-weight: 600; color: var(--neutral-800); display: flex; align-items: center; gap: 8px; }
.ob-probe__meta { font-size: 11.5px; color: var(--neutral-500); margin-top: 6px; }
.ob-pre { margin: 8px 0 0; font-size: 11px; background: #fff; border: 1px solid var(--neutral-200); border-radius: 6px; padding: 8px; max-height: 160px; overflow: auto; }
.ob-empty { font-size: 12.5px; color: var(--neutral-400); padding: 20px; text-align: center; }
.ob-empty--big { padding: 60px 20px; }

.btn-primary { padding: 8px 18px; border-radius: 6px; border: none; background: var(--semantic-600); color: #fff; font-size: 13px; font-weight: 500; cursor: pointer; }
.btn-primary:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-ghost { padding: 6px 14px; border-radius: 6px; border: 1px solid var(--neutral-200); background: #fff; font-size: 12.5px; cursor: pointer; }
.btn-ghost:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-link { background: none; border: none; font-size: 12px; cursor: pointer; color: var(--semantic-600); }
.btn-link--danger { color: #dc2626; }
</style>
