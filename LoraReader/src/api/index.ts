export type Config = {
  costumes?: unknown
  activation_text?: string | string[]
  preferred_weight?: number | string
  notes?: string
  civitai_link?: string
  base_model?: string
  error?: string
  works_in_illustrious?: boolean
}
type Detection = {
  base_model: string
  model_info: string[]
  confidence: number
}
export type Asset = {
  name: string
  base_name: string
  rel_path: string
  relative_path: string
  file_size: number
  mtime_ns: number
  global_clicks: number
  config: Config
  has_config: boolean
  metadata: Detection & Record<string, unknown>
  automatic: Detection
  covers: string[]
  cover_stamps?: string[]
}
export type Picture = {
  filename: string
  url: string
  image_id: string
  confirmation: string
}
export type PreviewBinding = Pick<Picture, 'filename' | 'image_id'>
export type Snapshot = {
  library_id: string
  rel_path: string
  items: Picture[]
  config: Config
  has_config: boolean
  mutation_seq?: number
}

// Catalog metadata can refresh independently. Never pair its sidecar with
// images from a different revision, even temporarily during a retry.
export function detailAsset(asset: Asset, snapshot?: Snapshot): Asset {
  return {
    ...asset,
    config: snapshot?.config ?? {},
    has_config: snapshot?.has_config ?? false,
  }
}
export type Scan = {
  library_id: string
  lora_files: Asset[]
  directories: string[]
}
export type ScanPhase =
  | 'idle'
  | 'switching'
  | 'discovering'
  | 'indexing'
  | 'finalizing'
  | 'done'
  | 'error'
  | 'cancelled'
export type ScanTask = {
  job_id: string
  library_id: string
  status: 'running' | 'completed' | 'failed' | 'cancelled'
  phase: ScanPhase
  force: boolean
  discovered: number
  processed: number
  total: number
  ready_count: number
  snapshot_version: number
  mutation_seq?: number
  has_cached: boolean
  partial: boolean
  error: string
  cancel_reason?: string
  lora_files?: Asset[]
  directories?: string[]
  superseded_by?: string
}
export type Settings = {
  library_id?: string
  library_seq?: number
  state_id?: string
  lora_path: string
  desktop?: boolean
}
export type UsedLora = {
  name: string
  weight: number | null
  clip_weight: number | null
  hash: string | null
  source: 'a1111_prompt' | 'a1111_hashes' | 'comfyui'
}
export type Info = {
  loras?: UsedLora[]
  positive: string
  negative: string
  seed: string
  steps: number
  sampler: string
  model: string
  cfg: number
  raw: string
  blocks: Record<string, string>
}
export class Failure extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message)
  }
}
export function libraryChanged(error: unknown) {
  return (
    error instanceof Failure &&
    error.status === 409 &&
    error.message === 'Library changed'
  )
}

// Capture the scan generation at dispatch, without importing the store here.
type ScopeObserver = (scope: string) => (error: Failure) => void
let observeScope: ScopeObserver | undefined
export function onLibraryChange(observer: ScopeObserver) {
  observeScope = observer
}
type MutationObserver = (scope: string, seq: number) => void
let observeMutation: MutationObserver | undefined
export function onMutationSeq(observer: MutationObserver) {
  observeMutation = observer
}
export async function request<T>(
  path: string,
  library = '',
  body?: object,
  method = body ? 'POST' : 'GET',
  signal?: AbortSignal,
  extraHeaders?: Record<string, string>,
): Promise<T> {
  const invalidate = library ? observeScope?.(library) : undefined
  const headers = new Headers(extraHeaders)
  if (library) headers.set('X-Library-Id', library)
  if (body && !(body instanceof FormData))
    headers.set('Content-Type', 'application/json')
  const res = await fetch('/api/' + path, {
    method,
    cache: 'no-store',
    headers,
    body: body instanceof FormData ? body : JSON.stringify(body),
    signal,
  })
  if (!res.ok) {
    const failure = new Failure(
      res.status,
      (await res.json().catch(() => ({}))).error || '',
    )
    if (libraryChanged(failure)) invalidate?.(failure)
    throw failure
  }
  if (library) {
    const header = res.headers?.get?.('X-Mutation-Seq')
    if (header) {
      const seq = Number(header)
      if (Number.isInteger(seq) && seq >= 0) observeMutation?.(library, seq)
    }
  }
  return res.json()
}
export function photo(url: string, id: string, version = 0) {
  return (
    '/api' + url + '&library_id=' + encodeURIComponent(id) + '&v=' + version
  )
}
export function message(e: unknown) {
  if (!(e instanceof Failure) || e.status >= 500)
    return '尚未确认，请刷新核对。检查连接和目录权限'
  if (e.message === 'Library changed') return '其他窗口已切换目录，请刷新核对'
  if (e.message === 'Costume preview name conflict')
    return '目标文件名仍被缺失的服装预览引用，已取消设为主图。请先在管理服装中解绑缺图'
  if (e.message === 'Destination exists') return '目标已有同名文件，请换个目录'
  if (e.status === 409) return '内容已变化或库正忙，请刷新核对'
  if (e.status === 404) return '文件或目录已不存在，请重新扫描'
  if (e.status === 413) return '文件过大，请选择小于 64 MiB 的图片'
  return '操作失败，请检查文件格式和目录权限'
}
