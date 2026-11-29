import { get, post, put, del } from './client'

export interface SemanticEvidence {
  id: string
  title: string
  source: string
  query: string
  result: string
  validationMethod: string
  observedAt?: string | null
}

export interface SemanticConstraint {
  id: string
  name: string
  targetKind: string
  targetId: string
  constraintType: string
  severity: 'block' | 'warn' | 'info'
  description: string
  remedy: string
  triggerKeywords: string[]
  scope: string
  autoSurface: boolean
  evidence?: SemanticEvidence[]
}

export interface SemanticsOverview {
  constraints: { total: number; bySeverity: Record<string, number>; byType: Record<string, number> }
  evidence: { total: number }
  terms: {
    entities: number
    withAliases: number
    attributes: number
    withGrain: number
    withAggregation: number
    withSourceField: number
  }
  relations: { total: number; bySemanticType: Record<string, number> }
}

export const semanticsApi = {
  overview: () => get<SemanticsOverview>('/semantics/overview'),
  constraints: (params?: { target_kind?: string; target_id?: string; severity?: string }) => {
    const q = new URLSearchParams()
    if (params?.target_kind) q.set('target_kind', params.target_kind)
    if (params?.target_id) q.set('target_id', params.target_id)
    if (params?.severity) q.set('severity', params.severity)
    const s = q.toString()
    return get<SemanticConstraint[]>('/semantics/constraints' + (s ? `?${s}` : ''))
  },
  evidence: () => get<SemanticEvidence[]>('/semantics/evidence'),
}

// ── 约束的增删改（原来只有只读）────────────────────────────
// 检测器是后端 Python 函数，参数形状固定。前端不让人手写 JSON，
// 而是按 /semantics/detectors 返回的 params 动态渲染表单。

export interface DetectorParam {
  key: string
  label: string
  /** string / string_list / bool —— 前端只实现这三种控件 */
  type: 'string' | 'string_list' | 'bool'
  required: boolean
  default: unknown
  help: string
  examples: string[]
}

export interface DetectorSpec {
  type: string
  label: string
  hint: string
  appliesTo: string[]
  params: DetectorParam[]
}

export interface DetectorCatalog {
  detectors: DetectorSpec[]
  severities: Array<{ value: string; label: string; hint: string }>
  constraintTypes: string[]
  targetKinds: string[]
  consistent: boolean
  missingImplementations: string[]
}

export interface ConstraintCheck {
  name: string
  ok: boolean
  detail: string
}

export interface ConstraintPayload {
  name: string
  severity: string
  constraintType: string
  targetKind: string
  targetId?: string
  description?: string
  remedy?: string
  triggerKeywords?: string[]
  scope?: string
  priority?: number
  autoSurface?: boolean
  enforce?: boolean
  detector?: Record<string, unknown> | null
  evidenceIds?: string[]
  evidence?: Record<string, unknown> | null
  /** 试跑示例：给 sql 或 cubeQuery 之一 */
  test?: { sql?: string; cubeName?: string; cubeQuery?: unknown } | null
}

export interface ConstraintValidateResult {
  ok: boolean
  spec: Record<string, unknown>
  checks: ConstraintCheck[]
  firing: {
    violated: boolean
    confidence: string
    reason: string
    remedy: string
  } | null
  warnings: string[]
}

export const constraintApi = {
  detectors: () => get<DetectorCatalog>('/semantics/detectors'),
  validate: (body: ConstraintPayload) =>
    post<ConstraintValidateResult>('/semantics/constraints/validate', body),
  create: (body: ConstraintPayload) =>
    post<{ ok: boolean; id: string; evidenceIds: string[]; message: string }>(
      '/semantics/constraints', body),
  update: (id: string, body: ConstraintPayload) =>
    put<{ ok: boolean; id: string; message: string }>(
      `/semantics/constraints/${encodeURIComponent(id)}`, body),
  remove: (id: string) =>
    del<{ ok: boolean; id: string; message: string }>(
      `/semantics/constraints/${encodeURIComponent(id)}`),
  setEnforce: (id: string, enforce: boolean) =>
    post<{ ok: boolean; id: string; enforce: boolean }>(
      `/semantics/constraints/${encodeURIComponent(id)}/enforce?enforce=${enforce}`),
}
