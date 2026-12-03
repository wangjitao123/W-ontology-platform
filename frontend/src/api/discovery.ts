/** 本体自动发现 —— 从 Doris 表结构推对象类型候选 */
import { get, post } from './client'

export interface DiscoveryAttribute {
  name: string
  type: string
  role?: 'key' | 'label' | 'category' | 'status' | 'datetime' | 'measure' | 'other'
  isKey?: boolean
  sourceTable?: string | null
  sourceField?: string | null
}

export interface DiscoveryProposal {
  id: string
  kind: 'entity' | 'snapshot' | 'report' | 'relation'
  name: string
  nameCn: string | null
  nameCnNeedsReview?: boolean
  reason: string
  confidence: 'high' | 'medium' | 'low'
  attributes: DiscoveryAttribute[]
  sources: string[]
  keyField: string | null
  // 实体额外字段
  family?: string
  tableCount?: number
  score?: number
  identityRisk?: boolean
  existing?: boolean
  existingId?: string
  missingAttributes?: string[]
  similarTo?: string[]
  // 快照额外字段
  layer?: string
  dateColumn?: string
  measureCount?: number
  // 关系额外字段
  from?: string
  to?: string
  relType?: string
  cooccurrence?: number
}

export interface DiscoveryScanResult {
  entities: DiscoveryProposal[]
  snapshots: DiscoveryProposal[]
  relations: DiscoveryProposal[]
  stats: {
    tables: number
    columns: number
    entityCandidates: number
    snapshotCandidates: number
    relationCandidates: number
  }
  scannedAt: string
}

export interface AdoptResult {
  ok: boolean
  versionId: string
  versionNumber: number
  copiedFromActive?: number
  created: { name: string; nameCn: string | null; attributeCount: number; identityRisk: boolean }[]
  relations: { name: string; cooccurrence: number }[]
  skipped: { name: string; reason: string }[]
  unknown: string[]
  next?: string
}

export interface TableItem {
  name: string
  schema: string
  columnCount: number
  primaryKey: string[]
}

export interface TablesResult {
  total: number
  tables: TableItem[]
}

export interface EntityFromTablesBody {
  connection_id?: string | null
  name: string
  name_cn?: string
  tables: string[]
  key_column?: string
  version_name?: string | null
}

export interface EntityFromTablesResult {
  ok: boolean
  versionId: string
  versionNumber: number
  copiedFromActive: number
  entity: {
    name: string
    nameCn: string
    tables: string[]
    attributeCount: number
    keyColumn: string
  }
  missingTables: string[]
  next?: string
}

export const discoveryApi = {
  // connectionId 不传时扫默认 doris-dwh（dwd/dws/ads 三层）；传了按该连接的 database 扫
  scan: (refresh = false, connectionId?: string) => {
    const qs = new URLSearchParams({ refresh: refresh ? 'true' : 'false' })
    if (connectionId) qs.set('connection_id', connectionId)
    return get<DiscoveryScanResult>(`/discovery/scan?${qs.toString()}`)
  },
  adopt: (proposalIds: string[], versionName?: string) =>
    post<AdoptResult>('/discovery/adopt', {
      proposal_ids: proposalIds,
      version_name: versionName || null,
    }),
  // 表清单：人工勾选组合成实体（学 ktx，不自动猜实体）
  listTables: (connectionId?: string) => {
    const qs = new URLSearchParams()
    if (connectionId) qs.set('connection_id', connectionId)
    return get<TablesResult>(`/discovery/tables${qs.toString() ? `?${qs}` : ''}`)
  },
  createEntityFromTables: (body: EntityFromTablesBody) =>
    post<EntityFromTablesResult>('/discovery/entity-from-tables', body),
}
