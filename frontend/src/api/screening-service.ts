import { request } from './client'
import type { ActionResult } from '@/data/types'

/** 放映授权与可放映送审副本的专用接口封装（对应后端 /api/screening）。 */

export type ScreeningLicense = {
  id: number
  status: string
  送审号: string
  展演场次: string
  记录影像: string
  影像片段: string
  存储位置: string
  许可经办人: string
  授权依据: string
  已用许可副本: number[]
  [field: string]: string | number | boolean | string[] | number[]
}

export type ScopeClip = {
  license_id: number
  记录影像: string
  影像片段: string
  存储位置?: string
  授权状态?: string
  续办原因?: string
  许可经办人?: string
  授权依据?: string
}

export type ScreeningCopy = {
  id: number
  status: string
  送审号: string
  展演场次: string
  记录影像: string
  展演活动: string
  场务: string
  许可版本号: number
  获准片段数: number
  待续办片段数: number
  获准片段: ScopeClip[]
  待续办片段: ScopeClip[]
  范围变更记录: Record<string, unknown>[]
  失效原因: string | null
  展演确认: Record<string, unknown> | null
  已用许可: Record<string, unknown>[]
  [field: string]: unknown
}

async function unwrap<T>(response: Response): Promise<T> {
  if (!response.ok) {
    let detail = `接口返回 ${response.status}`
    try {
      detail = (await response.json()).detail ?? detail
    } catch {
      /* 忽略非 JSON 错误体 */
    }
    throw new Error(detail)
  }
  return (await response.json()) as T
}

export async function listLicenses(status?: string): Promise<ScreeningLicense[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : ''
  const data = await unwrap<{ items: ScreeningLicense[] }>(
    await request(`/api/screening/licenses${query}`),
  )
  return data.items
}

export async function createLicense(
  values: Record<string, string>,
): Promise<ActionResult> {
  return unwrap<ActionResult>(
    await request('/api/screening/licenses', {
      method: 'POST',
      body: JSON.stringify({ values }),
    }),
  )
}

export async function runLicenseAction(
  id: number,
  action: string,
  remark?: string,
): Promise<ActionResult> {
  return unwrap<ActionResult>(
    await request(`/api/screening/licenses/${id}/actions`, {
      method: 'POST',
      body: JSON.stringify({ action, remark }),
    }),
  )
}

export async function listCopies(status?: string): Promise<ScreeningCopy[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : ''
  const data = await unwrap<{ items: ScreeningCopy[] }>(
    await request(`/api/screening/copies${query}`),
  )
  return data.items
}

export async function createCopyDraft(
  values: Record<string, string>,
): Promise<ActionResult> {
  return unwrap<ActionResult>(
    await request('/api/screening/copies', {
      method: 'POST',
      body: JSON.stringify({ values }),
    }),
  )
}

export async function issueCopy(id: number): Promise<ActionResult> {
  return unwrap<ActionResult>(
    await request(`/api/screening/copies/${id}/issue`, { method: 'POST' }),
  )
}

export async function redeemCopy(
  id: number,
  values: Record<string, unknown>,
): Promise<ActionResult> {
  return unwrap<ActionResult>(
    await request(`/api/screening/copies/${id}/redeem`, {
      method: 'POST',
      body: JSON.stringify({ values }),
    }),
  )
}

export async function fetchScreeningDocument(
  reviewNo: string,
  session: string,
): Promise<{ ok: true; document: Record<string, unknown> } | { ok: false; error: string; status: number }> {
  const query = `review_no=${encodeURIComponent(reviewNo)}&session=${encodeURIComponent(session)}`
  const response = await request(`/api/screening/document?${query}`)
  if (!response.ok) {
    let error = `接口返回 ${response.status}`
    try {
      error = (await response.json()).detail ?? error
    } catch {
      /* 忽略非 JSON 错误体 */
    }
    return { ok: false, error, status: response.status }
  }
  return { ok: true, document: (await response.json()) as Record<string, unknown> }
}

export async function downloadCopyCsv(id: number): Promise<void> {
  const response = await request(`/api/screening/copies/${id}/export`)
  if (!response.ok) {
    let detail = '送审文件导出失败'
    try {
      detail = (await response.json()).detail ?? detail
    } catch {
      /* 忽略非 JSON 错误体 */
    }
    throw new Error(detail)
  }
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `screening_copy_${id}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}
