<template>
  <div class="md-page">
    <header class="md-head">
      <div>
        <h2 class="md-title">指标定义</h2>
        <p class="md-sub">
          在平台上直接新建指标。口径的唯一真相仍然在 Cube 的 YAML 里 ——
          这里做的是「写对 YAML 并验证它在 Cube 里真能跑」。
        </p>
      </div>
      <div class="md-head__stats" v-if="list">
        <span>{{ list.cubeCount }} 个 cube</span>
        <span>{{ list.measureCount }} 个指标</span>
      </div>
    </header>

    <div v-if="errorMsg" class="md-alert md-alert--error">{{ errorMsg }}</div>
    <div v-if="okMsg" class="md-alert md-alert--ok">{{ okMsg }}</div>
    <div v-if="result?.warning" class="md-alert md-alert--warn">
      ⚠️ {{ result.warning }}
    </div>

    <div class="md-body">
      <!-- 左：cube 列表 -->
      <aside class="md-side">
        <div class="md-side__head">
          <h3>Cube</h3>
          <button class="btn-link" @click="startNewCube">+ 新建 cube</button>
        </div>
        <div class="md-cube-list">
          <button
            v-for="c in list?.cubes || []"
            :key="c.cube"
            class="md-cube"
            :class="{ 'md-cube--on': selectedCube === c.cube }"
            @click="selectCube(c.cube)"
          >
            <div class="md-cube__name">
              {{ c.cube }}
              <span v-if="c.generated" class="tag tag--gen" title="由 build_cube_model.py 生成，重新生成会覆盖">生成物</span>
            </div>
            <div class="md-cube__meta">{{ c.title || '—' }} · {{ c.measureCount }} 指标</div>
          </button>
        </div>
      </aside>

      <!-- 右：指标 + 新建表单 -->
      <main class="md-main">
        <!-- 选中 cube 的指标列表 -->
        <section v-if="currentCube && !creating" class="md-card">
          <div class="md-card__head">
            <h3>
              {{ currentCube.cube }}
              <span class="md-card__file">{{ currentCube.fileName }}</span>
              <span v-if="currentCube.generated" class="tag tag--gen">生成物</span>
            </h3>
            <button class="btn-primary" @click="startAddMeasure">+ 在这个 cube 里加指标</button>
          </div>
          <div v-if="currentCube.generated" class="md-hint">
            这个文件由 <code>build_cube_model.py</code> 生成。在这里加的指标**重新生成会丢**，
            平台会把改动记进 <code>metric_definitions</code> 表，便于重新施加。
          </div>
          <table class="md-table">
            <thead>
              <tr><th>指标</th><th>类型</th><th>表达式</th><th>说明</th><th></th></tr>
            </thead>
            <tbody>
              <tr v-for="m in currentCube.measures" :key="m.name">
                <td>
                  <code>{{ m.name }}</code>
                  <div class="md-table__title">{{ m.title }}</div>
                </td>
                <td><span class="tag">{{ m.type }}</span></td>
                <td><code class="md-sql">{{ m.sql || '—' }}</code></td>
                <td class="md-desc">{{ m.description || '—' }}</td>
                <td class="md-ops">
                  <button
                    v-if="m.createdByPlatform"
                    class="btn-link btn-link--danger"
                    :disabled="busy"
                    @click="removeMeasure(m)"
                  >删除</button>
                  <span v-else class="md-locked" title="人手写的指标请直接改 YAML">—</span>
                </td>
              </tr>
            </tbody>
          </table>
        </section>

        <!-- 新建表单 -->
        <section v-if="creating" class="md-card md-form">
          <div class="md-card__head">
            <h3>{{ form.newCube ? '新建 cube + 指标' : `在 ${form.cube} 里新增指标` }}</h3>
            <button class="btn-link" @click="cancelForm">取消</button>
          </div>

          <label v-if="form.newCube" class="md-field">
            <span>cube 名 <em>小写字母开头，字母数字下划线</em></span>
            <input v-model="form.cube" class="md-input" placeholder="例如 mom_workorder" />
          </label>
          <label v-if="form.newCube" class="md-field">
            <span>cube 标题</span>
            <input v-model="form.cubeTitle" class="md-input" placeholder="例如 MOM 工单" />
          </label>
          <label v-if="form.newCube" class="md-field">
            <span>源表 SQL <em>新 cube 必须给</em></span>
            <textarea
              v-model="form.cubeSql"
              class="md-input md-input--area"
              rows="3"
              placeholder="SELECT * FROM mom.work_order"
            ></textarea>
          </label>

          <div v-if="form.newCube" class="md-field">
            <span>
              维度
              <button class="btn-link" @click="addDim">+ 加一行</button>
            </span>
            <div v-for="(d, i) in form.dimensions" :key="i" class="md-dim">
              <input v-model="d.name" class="md-input" placeholder="name (如 factory_code)" />
              <input v-model="d.title" class="md-input" placeholder="标题" />
              <input v-model="d.sql" class="md-input" placeholder="sql 列名" />
              <select v-model="d.type" class="md-input">
                <option value="string">string</option>
                <option value="number">number</option>
                <option value="time">time</option>
                <option value="boolean">boolean</option>
              </select>
              <button class="btn-link btn-link--danger" @click="form.dimensions.splice(i, 1)">删</button>
            </div>
            <div v-if="!form.dimensions.length" class="md-hint">还没有维度。没有维度也能建，但只能整体聚合。</div>
          </div>

          <hr class="md-hr" />

          <label class="md-field">
            <span>指标名 <em>小写字母开头</em></span>
            <input v-model="form.measure" class="md-input" placeholder="例如 wo_on_time_rate" />
          </label>
          <label class="md-field">
            <span>指标标题</span>
            <input v-model="form.title" class="md-input" placeholder="例如 工单准时完成率" />
          </label>
          <label class="md-field">
            <span>聚合类型</span>
            <select v-model="form.type" class="md-input">
              <option v-for="t in TYPES" :key="t" :value="t">{{ t }}</option>
            </select>
          </label>
          <label class="md-field">
            <span>度量表达式 <em>列名或 SQL 表达式</em></span>
            <textarea
              v-model="form.sql"
              class="md-input md-input--area"
              rows="3"
              placeholder="total_stock_value  或  SUM(CASE WHEN actual_end &lt;= plan_end THEN 1 ELSE 0 END) / COUNT(*)"
            ></textarea>
          </label>
          <label class="md-field">
            <span>口径说明 <em>写清楚"怎么算的"，这比什么都重要</em></span>
            <textarea
              v-model="form.description"
              class="md-input md-input--area"
              rows="2"
              placeholder="例如：按实际完工时间 ≤ 计划完工时间的工单数 ÷ 总完工工单数"
            ></textarea>
          </label>

          <div class="md-actions">
            <button class="btn-ghost" :disabled="busy" @click="doValidate">
              {{ busy === 'validate' ? '校验中...' : '校验（不保存）' }}
            </button>
            <button class="btn-primary" :disabled="busy" @click="doSave">
              {{ busy === 'save' ? '保存中...' : '保存并生效' }}
            </button>
          </div>
          <div class="md-hint">
            校验会真的往 Cube 写一次临时文件、等它编译、跑一条真实查询，然后还原。
            Cube <strong>编译阶段不校验列名</strong>，所以只有真跑查询才能发现"列不存在"这类错。
          </div>
        </section>

        <section v-if="!currentCube && !creating" class="md-empty">
          从左边选一个 cube，或点「新建 cube」
        </section>
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import {
  metricDefinitionsApi,
  type MetricDefinitionCube,
  type MetricDefinitionList,
  type MetricDefinitionResult,
} from '../../api/metrics'

const TYPES = ['sum', 'count', 'countDistinct', 'avg', 'min', 'max', 'number']

const list = ref<MetricDefinitionList | null>(null)
const selectedCube = ref<string | null>(null)
const creating = ref(false)
const busy = ref<'' | 'validate' | 'save'>('')
const errorMsg = ref('')
const okMsg = ref('')
const result = ref<MetricDefinitionResult | null>(null)

const form = reactive({
  newCube: false,
  cube: '',
  cubeTitle: '',
  cubeSql: '',
  dimensions: [] as Array<{ name: string; title: string; sql: string; type: string }>,
  measure: '',
  title: '',
  type: 'sum',
  sql: '',
  description: '',
})

const currentCube = computed<MetricDefinitionCube | null>(() => {
  if (!list.value || !selectedCube.value) return null
  return list.value.cubes.find(c => c.cube === selectedCube.value) || null
})

onMounted(load)

async function load() {
  try {
    list.value = await metricDefinitionsApi.list()
    if (!selectedCube.value && list.value.cubes.length) {
      selectedCube.value = list.value.cubes[0].cube
    }
  } catch (e: any) {
    errorMsg.value = pickError(e) || '加载指标定义失败'
  }
}

function selectCube(name: string) {
  selectedCube.value = name
  creating.value = false
  clearMsgs()
}

function resetForm() {
  form.cube = ''
  form.cubeTitle = ''
  form.cubeSql = ''
  form.dimensions = []
  form.measure = ''
  form.title = ''
  form.type = 'sum'
  form.sql = ''
  form.description = ''
}

function startNewCube() {
  resetForm()
  form.newCube = true
  creating.value = true
  clearMsgs()
}

function startAddMeasure() {
  if (!currentCube.value) return
  resetForm()
  form.newCube = false
  form.cube = currentCube.value.cube
  // 如果这个 cube 有维度，提示用户按维度思考口径
  creating.value = true
  clearMsgs()
}

function cancelForm() {
  creating.value = false
  clearMsgs()
}

function addDim() {
  form.dimensions.push({ name: '', title: '', sql: '', type: 'string' })
}

function clearMsgs() {
  errorMsg.value = ''
  okMsg.value = ''
  result.value = null
}

function pickError(e: any): string {
  const d = e?.response?.data?.detail
  if (!d) return e?.message || ''
  if (typeof d === 'string') return d
  if (d.message) return d.detail ? `${d.message}：${d.detail}` : d.message
  return JSON.stringify(d).slice(0, 300)
}

function buildPayload() {
  const body: Record<string, unknown> = {
    cube: form.cube.trim(),
    measure: form.measure.trim(),
    title: form.title.trim() || undefined,
    type: form.type,
    sql: form.sql,
    description: form.description.trim() || undefined,
  }
  if (form.newCube) {
    body.cubeSql = form.cubeSql.trim()
    body.cubeTitle = form.cubeTitle.trim() || undefined
    body.dimensions = form.dimensions
      .filter(d => d.name.trim())
      .map(d => ({
        name: d.name.trim(),
        title: d.title.trim() || d.name.trim(),
        sql: d.sql.trim() || d.name.trim(),
        type: d.type,
      }))
  }
  return body
}

async function doValidate() {
  clearMsgs()
  busy.value = 'validate'
  try {
    const r = await metricDefinitionsApi.validate(buildPayload() as any)
    result.value = r
    okMsg.value = r.message || '校验通过（未保存）'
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
    const r = await metricDefinitionsApi.save(buildPayload() as any)
    result.value = r
    okMsg.value = r.message || '已保存'
    creating.value = false
    await load()
    selectedCube.value = r.cube
  } catch (e: any) {
    errorMsg.value = pickError(e) || '保存失败'
  } finally {
    busy.value = ''
  }
}

async function removeMeasure(m: { name: string }) {
  if (!currentCube.value) return
  if (!confirm(`确认删除 ${currentCube.value.cube}.${m.name}？会改 YAML 文件（自动备份）。`)) return
  clearMsgs()
  busy.value = 'save'
  try {
    const r = await metricDefinitionsApi.remove(currentCube.value.cube, m.name)
    okMsg.value = r.message
    result.value = r
    await load()
  } catch (e: any) {
    errorMsg.value = pickError(e) || '删除失败'
  } finally {
    busy.value = ''
  }
}
</script>

<style scoped>
.md-page { padding: 24px; height: 100%; display: flex; flex-direction: column; }
.md-head { display: flex; align-items: flex-start; justify-content: space-between; margin-bottom: 14px; }
.md-title { margin: 0; font-size: 20px; font-weight: 700; color: var(--neutral-900); }
.md-sub { margin: 6px 0 0; font-size: 13px; color: var(--neutral-500); max-width: 720px; line-height: 1.6; }
.md-head__stats { display: flex; gap: 14px; font-size: 12px; color: var(--neutral-500); }

.md-alert { border-radius: 8px; padding: 10px 14px; font-size: 13px; margin-bottom: 12px; }
.md-alert--error { background: #fef2f2; border: 1px solid #fecaca; color: #991b1b; }
.md-alert--ok { background: #f0fdf4; border: 1px solid #bbf7d0; color: #166534; }
.md-alert--warn { background: #fffbeb; border: 1px solid #fde68a; color: #92400e; }

.md-body { flex: 1; display: flex; gap: 18px; min-height: 0; }
.md-side { width: 280px; flex-shrink: 0; display: flex; flex-direction: column; }
.md-side__head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
.md-side__head h3 { margin: 0; font-size: 13px; color: var(--neutral-700); }
.md-cube-list { flex: 1; overflow-y: auto; display: flex; flex-direction: column; gap: 6px; }
.md-cube { text-align: left; background: #fff; border: 1px solid var(--neutral-100); border-radius: 8px; padding: 9px 11px; cursor: pointer; }
.md-cube:hover { border-color: var(--semantic-200); }
.md-cube--on { border-color: var(--semantic-400); background: #f8fbff; }
.md-cube__name { font-size: 12.5px; font-weight: 600; color: var(--neutral-800); display: flex; align-items: center; gap: 6px; }
.md-cube__meta { font-size: 11px; color: var(--neutral-400); margin-top: 3px; }

.md-main { flex: 1; overflow-y: auto; min-width: 0; }
.md-card { background: #fff; border: 1px solid var(--neutral-100); border-radius: 10px; padding: 16px 18px; }
.md-card__head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 10px; }
.md-card__head h3 { margin: 0; font-size: 14px; color: var(--neutral-800); display: flex; align-items: center; gap: 8px; }
.md-card__file { font-size: 11px; color: var(--neutral-400); font-family: monospace; }

.tag { font-size: 10px; padding: 1px 7px; border-radius: 3px; background: var(--neutral-100); color: var(--neutral-600); }
.tag--gen { background: #fef3c7; color: #92400e; }

.md-hint { font-size: 12px; color: var(--neutral-500); background: var(--neutral-50); border-radius: 6px; padding: 8px 10px; margin: 8px 0; line-height: 1.6; }
.md-hint code { background: #fff; border: 1px solid var(--neutral-200); border-radius: 3px; padding: 0 4px; }

.md-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.md-table th { text-align: left; font-size: 11px; color: var(--neutral-500); padding: 6px 8px; border-bottom: 1px solid var(--neutral-200); font-weight: 600; }
.md-table td { padding: 7px 8px; border-bottom: 1px solid var(--neutral-100); vertical-align: top; }
.md-table code { background: var(--neutral-50); border-radius: 3px; padding: 1px 5px; font-size: 11.5px; }
.md-table__title { font-size: 11.5px; color: var(--neutral-500); margin-top: 2px; }
.md-sql { display: inline-block; max-width: 260px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; vertical-align: bottom; }
.md-desc { color: var(--neutral-500); max-width: 300px; }
.md-ops { text-align: right; white-space: nowrap; }
.md-locked { color: var(--neutral-300); }

.md-field { display: flex; flex-direction: column; gap: 4px; margin-bottom: 12px; }
.md-field > span { font-size: 12px; color: var(--neutral-600); font-weight: 500; }
.md-field em { font-style: normal; font-weight: 400; color: var(--neutral-400); font-size: 11px; margin-left: 6px; }
.md-input { font-size: 12.5px; padding: 7px 9px; border: 1px solid var(--neutral-200); border-radius: 6px; background: #fff; }
.md-input--area { font-family: ui-monospace, monospace; resize: vertical; }
.md-dim { display: grid; grid-template-columns: 1.2fr 1fr 1.2fr 0.8fr auto; gap: 6px; margin-bottom: 6px; }
.md-hr { border: none; border-top: 1px solid var(--neutral-100); margin: 14px 0; }
.md-actions { display: flex; gap: 10px; justify-content: flex-end; margin-top: 6px; }
.md-empty { color: var(--neutral-400); font-size: 13px; padding: 40px; text-align: center; }

.btn-primary { padding: 8px 18px; border-radius: 6px; border: none; background: var(--semantic-600); color: #fff; font-size: 13px; font-weight: 500; cursor: pointer; }
.btn-primary:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-ghost { padding: 8px 16px; border-radius: 6px; border: 1px solid var(--neutral-200); background: #fff; font-size: 13px; cursor: pointer; }
.btn-ghost:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-link { background: none; border: none; font-size: 12px; cursor: pointer; color: var(--semantic-600); }
.btn-link--danger { color: #dc2626; }
</style>
