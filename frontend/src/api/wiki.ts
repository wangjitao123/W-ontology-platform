import { get, post, del } from './client'

export type WikiSeverity = 'block' | 'warn' | 'info'
export type WikiUsageMode = 'always' | 'auto' | 'never'

export interface WikiPage {
  key: string
  id: string
  title: string
  summary: string
  tags: string[]
  metrics: string[]
  sl_refs: string[]
  severity: WikiSeverity
  usage_mode: WikiUsageMode
  source: string
  content?: string
}

export interface WikiListResult {
  total: number
  items: WikiPage[]
}

export interface WikiSearchResult {
  query: string
  total: number
  results: Array<WikiPage & { score: number }>
}

export interface WikiWriteBody {
  key: string
  summary: string
  title?: string
  content?: string
  tags?: string[]
  metrics?: string[]
  sl_refs?: string[]
  severity?: WikiSeverity
  usage_mode?: WikiUsageMode
  source?: string
}

export const wikiApi = {
  list: () => get<WikiListResult>('/wiki/list'),
  read: (key: string) =>
    get<{ found: boolean } & Partial<WikiPage>>(`/wiki/read?key=${encodeURIComponent(key)}`),
  search: (q: string, limit = 10) =>
    get<WikiSearchResult>(`/wiki/search?q=${encodeURIComponent(q)}&limit=${limit}`),
  write: (body: WikiWriteBody) => post<{ ok: boolean; page: WikiPage }>('/wiki/write', body),
  remove: (key: string) => del<{ ok: boolean }>(`/wiki/${encodeURIComponent(key)}`),
}
