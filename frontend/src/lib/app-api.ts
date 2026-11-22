// Desktop-app endpoints (/api/app/*), available when the reader runs inside `tieba gui`.
import { API_BASE } from '@/lib/api'

export class AppApiError extends Error {
  code: string
  status: number
  constructor(code: string, message: string, status: number) {
    super(message)
    this.code = code
    this.status = status
  }
}

async function appFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}/api/app${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', 'X-Tieba-App': '1', ...(init?.headers || {}) },
  })
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    const detail = body?.detail
    const code = typeof detail === 'object' && detail?.code ? detail.code : `http_${res.status}`
    const message = typeof detail === 'object' ? detail?.detail || code : detail || res.statusText
    throw new AppApiError(code, message, res.status)
  }
  return res.json()
}

export interface AuthSummary {
  configured: boolean
  user: string
  verified: boolean
  saved_at?: string
}

export interface JobProgress {
  id: string
  forum: string
  state: 'running' | 'stopping' | 'stopped' | 'failed' | 'done'
  stage: 'login' | 'collect' | 'download' | 'merge' | 'par2' | 'finish'
  running: boolean
  started_at: number
  finished_at: number | null
  elapsed: number
  stage_elapsed: number
  collect: { pages_total: number | null; pages_done: number; threads_found: number }
  download: {
    total: number | null
    done: number
    deleted: number
    failed: number
    ok: number
    speed_per_hour: number | null
    eta_hours: number | null
    retry_pass: number
  }
  merge: { total: number | null; done: number; phase: string | null; index_total: number | null; index_done: number }
  current_thread: string | null
  notice: { code: string; at: number } | null
  error: { code: string; detail: string } | null
  warnings: Array<{ code: string; count: number }>
  result: {
    archive_key: string
    archive_dir: string
    raw_kept: boolean
    par2: 'done' | 'skipped' | 'failed' | 'stopped' | null
    threads: number
    full: number
    deleted: number
    failed: number
    added_threads?: number
    added_posts?: number
    refreshed_threads?: number
  } | null
  log_tail: string[]
  log_file: string | null
  mode?: 'new' | 'update'
  archive_dir?: string | null
  raw_dir?: string
}

export interface AppStatus {
  app: true
  version: string
  auth: AuthSummary
  archives_dir: string
  archives_dir_exists: boolean
  default_archives_dir: string
  native_window: boolean
  baidu_login_available: boolean
  can_pick_folder: boolean
  can_quit: boolean
  par2_available: boolean
  job: JobProgress | null
}

export interface UnfinishedJob {
  forum: string
  name: string
  raw_dir: string
  archive_dir: string | null
  total: number | null
  done: number
  updated_at: number
}

export type LoginCheckStatus = 'ok' | 'invalid' | 'network' | 'rate_limited' | 'error' | 'saved_unverified'

/** Resolves to null when the reader is not running inside the desktop app. */
export async function getAppStatus(): Promise<AppStatus | null> {
  try {
    return await appFetch<AppStatus>('/status')
  } catch (err) {
    if (err instanceof AppApiError && (err.status === 404 || err.status === 405)) {
      return null
    }
    if (err instanceof TypeError) {
      return null
    }
    throw err
  }
}

export function saveBduss(bduss: string, skipCheck = false) {
  return appFetch<{ status: LoginCheckStatus; detail?: string; auth: AuthSummary }>('/auth', {
    method: 'POST',
    body: JSON.stringify({ bduss, skip_check: skipCheck }),
  })
}

export function clearBduss() {
  return appFetch<{ auth: AuthSummary }>('/auth', { method: 'DELETE' })
}

export interface BaiduLoginState {
  state: 'idle' | 'waiting' | 'checking' | 'ok' | 'failed' | 'closed'
  user: string
  error: { code: string; detail: string } | null
  auth?: AuthSummary
}

export function startBaiduLogin() {
  return appFetch<BaiduLoginState>('/auth/baidu', { method: 'POST' })
}

export function getBaiduLogin() {
  return appFetch<BaiduLoginState>('/auth/baidu')
}

export function cancelBaiduLogin() {
  return appFetch<BaiduLoginState>('/auth/baidu', { method: 'DELETE' })
}

export function updateSettings(archives_dir: string) {
  return appFetch<{ archives_dir: string }>('/settings', { method: 'PUT', body: JSON.stringify({ archives_dir }) })
}

export function pickFolder() {
  return appFetch<{ path: string | null }>('/settings/pick-folder', { method: 'POST' })
}

export function openFolder(path?: string, select = false) {
  return appFetch<{ ok: boolean }>('/open-folder', {
    method: 'POST',
    body: JSON.stringify({ path: path ?? null, select }),
  })
}

export function startJob(target: { forum?: string; archive_dir?: string | null }) {
  return appFetch<JobProgress>('/jobs', { method: 'POST', body: JSON.stringify(target) })
}

export interface OtherSource {
  path: string
  exists: boolean
}

export function getOtherSources() {
  return appFetch<{ items: OtherSource[] }>('/sources')
}

export function relocateSource(old: string, next: string) {
  return appFetch<{ items: OtherSource[] }>('/sources/relocate', {
    method: 'POST',
    body: JSON.stringify({ old, new: next }),
  })
}

export function deleteArchive(path: string) {
  return appFetch<{ ok: boolean }>('/archives/delete', { method: 'POST', body: JSON.stringify({ path }) })
}

export function getCurrentJob() {
  return appFetch<{ job: JobProgress | null }>('/jobs/current')
}

export function stopJob() {
  return appFetch<{ job: JobProgress | null }>('/jobs/current/stop', { method: 'POST' })
}

export function getUnfinishedJobs() {
  return appFetch<{ items: UnfinishedJob[] }>('/jobs/unfinished')
}

export function quitApp() {
  return appFetch<{ ok: boolean }>('/quit', { method: 'POST' })
}

// ── Copy ────────────────────────────────────────────────────

/** Plain-language explanation for a job error code. */
export function jobErrorMessage(code: string, forum: string): { title: string; body: string } {
  switch (code) {
    case 'bduss_invalid':
      return { title: '百度登录已失效', body: '登录状态过期或者不对。请重新登录百度账号，然后在「我的存档」里点「继续」，会从停下的地方接着下载。' }
    case 'bduss_missing':
      return { title: '还没有设置百度登录', body: '归档需要先登录百度账号。' }
    case 'forum_not_found':
      return { title: `没有找到「${forum}吧」`, body: '请检查吧名是否写对。只写名字，不用加「吧」字。' }
    case 'network':
      return { title: '连不上百度贴吧', body: '请检查网络。网络恢复后在「我的存档」里点「继续」，会从停下的地方接着下载。' }
    case 'rate_limited':
      return { title: '百度暂时限制了访问', body: '请过一段时间（比如半小时）在「我的存档」里点「继续」，会从停下的地方接着下载。' }
    case 'merge_failed':
      return { title: '整理存档时出错', body: '已下载的内容都还在，没有删除。可以点「重试」；如果一直出错，请把运行日志发给开发者。' }
    case 'already_running':
      return { title: '这个吧已经在下载了', body: '另一个程序正在下载同一个吧。请先关掉它，再点「重试」。' }
    default:
      return { title: '任务没有完成', body: '已下载的内容都还在。可以点「重试」；如果一直出错，请把运行日志发给开发者。' }
  }
}

export function loginCheckMessage(status: LoginCheckStatus | string, detail?: string): string {
  switch (status) {
    case 'invalid':
      return '百度没有接受这个登录信息，可能已经过期，或者复制得不完整。'
    case 'network':
      return '现在连不上百度，没法检查这个登录信息。请检查网络后重试。'
    case 'rate_limited':
      return '百度暂时限制了访问，请过一会儿再试。'
    case 'error':
      return `检查登录时出错：${detail || '未知错误'}`
    default:
      return ''
  }
}

export function formatDuration(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = s % 60
  if (h > 0) return `${h} 小时 ${m} 分`
  if (m > 0) return `${m} 分 ${sec} 秒`
  return `${sec} 秒`
}
