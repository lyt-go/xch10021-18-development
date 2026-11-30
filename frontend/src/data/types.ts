/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  /** 证书模块专用：导入弹窗只采集这些字段，版本/状态由后端核验生成。 */
  importFields?: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow | null
  receipt?: {
    accepted?: boolean
    duplicate?: boolean
    recheck_required?: boolean
    certificate_no?: string
    instrument_no?: string
    version_no?: number
    version_status?: string
    pending_versions?: number[]
    superseded_versions?: number[]
    checks?: Record<string, string>
    warnings?: string[]
    errors?: string[]
    [key: string]: unknown
  } | null
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
