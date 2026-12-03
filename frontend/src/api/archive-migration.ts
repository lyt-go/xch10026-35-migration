/** R7 归档报告号迁移切换窗口的接口封装。 */
import { request } from './client'

export type MigrationResult = {
  ok: boolean
  code?: string
  message?: string
  [key: string]: unknown
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  const data = (await response.json().catch(() => null)) as unknown
  if (!response.ok) {
    const detail =
      data && typeof data === 'object' && 'detail' in data
        ? String((data as { detail: unknown }).detail)
        : `接口返回 ${response.status}`
    throw new Error(detail)
  }
  return data as T
}

function postJson<T>(path: string, body: Record<string, unknown>): Promise<T> {
  return call<T>(path, { method: 'POST', body: JSON.stringify(body) })
}

export const migrationApi = {
  window: (reportNo = 'R7') =>
    call<Record<string, any>>(`/api/migration/window?report_no=${encodeURIComponent(reportNo)}`),

  interfaceStatus: () => call<Record<string, any>>('/api/migration/interface/status'),

  switchMode: (mode: string, operator = '库管') =>
    postJson<MigrationResult>('/api/migration/interface/switch', { mode, operator }),

  rollback: (operator = '调度员') =>
    postJson<MigrationResult>('/api/migration/rollback', { operator }),

  legacyByReport: (reportNo: string) =>
    call<Record<string, any>>(`/api/legacy/archive/by-report/${encodeURIComponent(reportNo)}`),

  legacyBackup: (ref: string | number) =>
    call<Record<string, any>>(`/api/legacy/archive/backups/${encodeURIComponent(String(ref))}`),

  legacyReceipt: (ref: string) =>
    call<Record<string, any>>(`/api/legacy/archive/receipts/${encodeURIComponent(ref)}`),

  legacyBorrow: (borrowNo: string) =>
    call<Record<string, any>>(`/api/legacy/archive/borrow/${encodeURIComponent(borrowNo)}`),

  supplement: (backupRef: string | number, drawingNo: string, operator = '库管（王库管）') =>
    postJson<MigrationResult & { backup?: Record<string, any>; bound_version?: Record<string, any> }>(
      `/api/migration/backups/${encodeURIComponent(String(backupRef))}/supplement`,
      { drawing_no: drawingNo, operator },
    ),

  retrieve: (backupRef: string | number, borrowNo: string, operator = '库管（王库管）') =>
    postJson<MigrationResult & { backup?: Record<string, any>; actual_backup?: Record<string, any> }>(
      `/api/migration/backups/${encodeURIComponent(String(backupRef))}/retrieve`,
      { borrow_no: borrowNo, operator },
    ),

  archiveNew: (reportNo = 'R7', operator = '归档员·陈档') =>
    postJson<MigrationResult & { archive?: Record<string, any>; receipt?: Record<string, any> }>(
      `/api/migration/reports/${encodeURIComponent(reportNo)}/archive`,
      { operator },
    ),
}
