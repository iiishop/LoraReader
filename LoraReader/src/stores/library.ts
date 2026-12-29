import { computed, ref, shallowRef, reactive, watch, onScopeDispose } from 'vue'
import {
  request,
  libraryChanged,
  onLibraryChange,
  Failure,
  message,
  type Settings,
  type Scan,
  type ScanPhase,
  type ScanTask,
  type Asset,
} from '../api'
import { defaults, indexAssets, select } from './catalog'
export const settings = ref<Settings>({ lora_path: '' }),
  library = computed(() => settings.value.library_id || '')
export const assets = shallowRef<Asset[]>([]),
  folders = shallowRef<string[]>([]),
  revision = ref(0),
  catalogRevision = ref(0)
// An empty array alone cannot distinguish a verified empty library from a failed read.
export const scanned = ref(false)
export const scopeUncertain = ref(false)
export const busy = ref(''),
  problem = ref(''),
  page = ref('全部 LoRA'),
  query = ref(''),
  filters = reactive(defaults())
export type ScanState = {
  active: boolean
  jobId: string
  phase: ScanPhase
  force: boolean
  discovered: number
  processed: number
  total: number
  readyCount: number
  hasCached: boolean
  partial: boolean
  lastCompletedJobId: string
}
export const scanState = reactive<ScanState>({
  active: false,
  jobId: '',
  phase: 'idle',
  force: false,
  discovered: 0,
  processed: 0,
  total: 0,
  readyCount: 0,
  hasCached: false,
  partial: false,
  lastCompletedJobId: '',
})
function resetScanState() {
  scanState.active = false
  scanState.jobId = ''
  scanState.phase = 'idle'
  scanState.force = false
  scanState.discovered = 0
  scanState.processed = 0
  scanState.total = 0
  scanState.readyCount = 0
  scanState.hasCached = false
  scanState.partial = false
}
export function patchAsset(relPath: string, updater: (asset: Asset) => Asset) {
  const list = assets.value
  const index = list.findIndex((item) => item.rel_path === relPath)
  if (index < 0) return false
  const next = list.slice()
  next[index] = updater(list[index])
  assets.value = next
  catalogRevision.value++
  return true
}
watch(
  () => filters.recursive,
  (value) => {
    try {
      window.localStorage.setItem('gallery.recursive', String(value))
    } catch {}
  },
)
const index = computed(() => indexAssets(assets.value))
export const results = computed(() => select(index.value, filters))
export const duplicate = computed(() => {
  const seen = new Set<string>(),
    duplicates = new Set<string>()
  for (const a of assets.value) {
    if (seen.has(a.name)) duplicates.add(a.name)
    seen.add(a.name)
  }
  return duplicates
})
export function reset() {
  query.value = ''
  Object.assign(filters, defaults())
  page.value = '全部 LoRA'
}
export const notices = ref<{ id: number; text: string }[]>([])
let serial = 0
export function notify(text: string) {
  notices.value = [...notices.value.slice(-2), { id: ++serial, text }]
}
export const scanAction = ref('')
// expected belongs to the originating write. A manual refresh must adopt
// the current configuration, even if another window switched libraries.
let retryArgs: { force: boolean; path?: string; baseLibrary?: string } = {
  force: false,
}
export function retryScan() {
  if (!busy.value)
    return scan(retryArgs.force, retryArgs.path, undefined, 'retry')
}
export function discardResults() {
  scanned.value = false
  assets.value = []
  folders.value = []
  notices.value = []
  scanState.lastCompletedJobId = ''
}
function adopt(config: Settings) {
  if (config.library_id !== library.value) {
    discardResults()
    reset()
    if (!library.value) {
      try {
        filters.recursive =
          window.localStorage.getItem('gallery.recursive') !== 'false'
      } catch {}
    }
    revision.value++
    catalogRevision.value++
  }
  scopeUncertain.value = false
  settings.value = config
}
let generation = 0
let scanController: AbortController | undefined
let activeScanPromise: Promise<void> | undefined
let activeScanKey = ''

function progressLabel(task: ScanTask) {
  if (task.phase === 'discovering') {
    return task.discovered > 0
      ? '正在扫描 · 已发现 ' + task.discovered + ' 枚'
      : '正在扫描'
  }
  if (task.phase === 'indexing' || task.phase === 'finalizing') {
    return task.total > 0
      ? '正在扫描 ' + task.processed + ' / ' + task.total
      : '正在扫描'
  }
  return '正在扫描'
}

function syncScanState(task: ScanTask) {
  scanState.active = task.status === 'running'
  scanState.jobId = task.job_id
  scanState.phase = task.phase
  scanState.force = task.force
  scanState.discovered = task.discovered
  scanState.processed = task.processed
  scanState.total = task.total
  scanState.readyCount = task.ready_count
  scanState.hasCached = task.has_cached
  scanState.partial = task.partial
}

function isScanTask(response: Scan | ScanTask): response is ScanTask {
  return 'job_id' in response && typeof response.job_id === 'string'
}

function isAbortError(error: unknown) {
  return error instanceof DOMException && error.name === 'AbortError'
}

export type Health = {
  base_models: Record<string, number>
  missing_preview: string[]
  missing_trigger: string[]
  missing_note: string[]
  duplicates: string[][]
}

const drafts = reactive(new Set<symbol>())
export const protectedDraft = computed(() => drafts.size > 0)

export function useDraftProtection(active: () => boolean) {
  const token = Symbol()
  function release() {
    if (drafts.delete(token) && scopeUncertain.value && !protectedDraft.value)
      discardResults()
  }
  watch(
    active,
    (value) => {
      if (value) drafts.add(token)
      else release()
    },
    { immediate: true, flush: 'sync' },
  )
  onScopeDispose(release)
}

function invalidateScope(scope: string, error: Failure, turn: number) {
  if (scope !== library.value || turn !== generation) return
  // Retire other pending responses, including an in-flight scan.
  generation++
  scanController?.abort()
  scanController = undefined
  activeScanPromise = undefined
  activeScanKey = ''
  resetScanState()
  busy.value = ''
  scanAction.value = ''
  scopeUncertain.value = true
  retryArgs = { force: false }
  problem.value = message(error)
  notices.value = []
  if (!protectedDraft.value) discardResults()
}
onLibraryChange((scope) => {
  const turn = generation
  return (error) => invalidateScope(scope, error, turn)
})

export function readHealth() {
  const headers =
    !scanState.active && scanState.lastCompletedJobId
      ? { 'X-Scan-Job': scanState.lastCompletedJobId }
      : undefined
  return request<Health>(
    'health',
    library.value,
    undefined,
    'GET',
    undefined,
    headers,
  )
}

export async function scan(
  force = false,
  path?: string,
  expected?: string,
  action = path ? 'path' : force ? 'force' : '',
): Promise<void> {
  if (expected && (scopeUncertain.value || expected !== library.value)) return
  // Check whether an identical scan is already running for the live library.
  // Checking /config first (<1ms) detects cross-window library switches instead
  // of attaching to a stale library's in-flight task.
  let precheckedConfig: Settings | undefined
  if (
    !path &&
    activeScanPromise &&
    scanState.active &&
    (!force || scanState.force) &&
    activeScanKey &&
    activeScanKey === library.value
  ) {
    try {
      precheckedConfig = await request<Settings>('config')
    } catch {
      precheckedConfig = undefined
    }
    if (
      precheckedConfig &&
      precheckedConfig.library_id === activeScanKey &&
      scanState.active &&
      activeScanPromise
    ) {
      return activeScanPromise
    }
  }
  scanController?.abort()
  const controller = new AbortController()
  scanController = controller
  scanAction.value = action
  const retrySwitch = action === 'retry' && !!path
  const baseLibrary = retrySwitch
    ? (retryArgs.baseLibrary ?? '')
    : library.value
  retryArgs = { force, path, baseLibrary }
  const turn = ++generation
  resetScanState()
  scanState.active = true
  scanState.phase = path ? 'switching' : 'discovering'
  scanState.force = force
  busy.value = path ? '正在切换目录' : '正在扫描'
  problem.value = ''

  const run = (async () => {
    try {
      // Every POST creates a new library ID, even for the same directory.
      // After a lost response, only replay if the original library is still
      // current. A changed ID also covers canonical paths and another window.
      let config: Settings | undefined = precheckedConfig
      if (retrySwitch) {
        const current = await request<Settings>(
          'config',
          '',
          undefined,
          'GET',
          controller.signal,
        )
        if (turn !== generation) return
        if (
          current.lora_path === path ||
          (current.library_id ?? '') !== baseLibrary
        )
          config = current
      }
      if (path && !config) {
        // A different window can switch after the GET but before this write.
        // Only a failed selection precondition consumes the retry intent.
        try {
          const saved = await request<{ library_id: string }>(
            'config',
            '',
            {
              lora_path: path,
              expected_library_id: retrySwitch ? baseLibrary : undefined,
            },
            'POST',
            controller.signal,
          )
          if (turn !== generation) return
          // The switch is committed even if the following config GET fails.
          adopt({
            ...settings.value,
            library_id: saved.library_id,
            lora_path: path,
          })
          // Navigate into the new library immediately upon switch commit,
          // never asynchronously on scan completion.
          page.value = '全部 LoRA'
        } catch (error) {
          if (turn !== generation || isAbortError(error)) return
          // A lost POST response can hide a committed switch. Keep the retry
          // precondition but never offer the old catalog as a fallback.
          if (
            !(error instanceof Failure) ||
            error.status >= 500 ||
            libraryChanged(error)
          ) {
            scopeUncertain.value = true
            discardResults()
            page.value = '设置'
          }
          if (!retrySwitch || !libraryChanged(error)) throw error
        }
        if (turn !== generation) return
      }
      retryArgs = { force }
      config ??= await request<Settings>(
        'config',
        '',
        undefined,
        'GET',
        controller.signal,
      )
      if (turn !== generation) return
      if (expected && config.library_id !== expected)
        throw new Failure(409, 'Library changed')
      adopt(config)
      if (!library.value) return
      activeScanKey = library.value
      scanState.phase = 'discovering'
      busy.value = '正在扫描'

      const started = await request<ScanTask | Scan>(
        'scan-tasks' + (force ? '?force=1' : ''),
        library.value,
        { force },
        'POST',
        controller.signal,
      )
      if (turn !== generation) return
      if (started.library_id !== library.value)
        throw new Failure(409, 'Library changed')

      if (!isScanTask(started)) {
        scanned.value = true
        assets.value = started.lora_files
        folders.value = started.directories
        catalogRevision.value++
        if (path || force || action === 'retry') {
          if (
            page.value === '库体检' &&
            matchMedia('(max-width: 959px)').matches
          )
            notices.value = []
          else notify('扫描完成 · ' + assets.value.length + ' 枚')
        }
        return
      }

      let current: ScanTask = started
      let snapshotVersion = -1
      const applySnapshot = (task: ScanTask) => {
        syncScanState(task)
        if (
          task.lora_files !== undefined &&
          task.snapshot_version > snapshotVersion
        ) {
          snapshotVersion = task.snapshot_version
          assets.value = task.lora_files
          if (task.directories !== undefined) folders.value = task.directories
          if (task.has_cached || task.status === 'completed') {
            scanned.value = true
          }
        } else if (
          task.directories !== undefined &&
          !folders.value.length &&
          task.directories.length
        ) {
          folders.value = task.directories
        }
      }

      applySnapshot(current)

      while (turn === generation && current.status === 'running') {
        busy.value = progressLabel(current)
        const next = await request<ScanTask>(
          'scan-tasks/' +
            encodeURIComponent(current.job_id) +
            '?since=' +
            snapshotVersion +
            '&wait=200',
          library.value,
          undefined,
          'GET',
          controller.signal,
        )
        if (turn !== generation) return
        if (next.library_id !== library.value)
          throw new Failure(409, 'Library changed')
        current = next
        applySnapshot(current)
        if (current.status === 'cancelled' && current.superseded_by) {
          current = {
            ...current,
            job_id: current.superseded_by,
            status: 'running',
            superseded_by: undefined,
          }
          snapshotVersion = -1
        }
      }

      if (turn !== generation) return
      if (current.status === 'cancelled') return
      if (current.status === 'failed') {
        throw new Failure(500, current.error || 'Scan failed')
      }

      scanned.value = true
      scanState.lastCompletedJobId = current.job_id
      catalogRevision.value++
      if (path || force || action === 'retry') {
        // Never hijack page.value or focus on completion; stay on whichever
        // view the user chose while the scan ran.
        if (page.value === '库体检' && matchMedia('(max-width: 959px)').matches)
          notices.value = []
        else notify('扫描完成 · ' + assets.value.length + ' 枚')
      }
    } catch (e) {
      if (turn !== generation || isAbortError(e)) return
      if (e instanceof Failure && libraryChanged(e))
        return invalidateScope(library.value, e, turn)
      problem.value =
        message(e) + (assets.value.length ? ' · 仍显示上次扫描结果' : '')
    } finally {
      if (turn === generation) {
        if (scanController === controller) scanController = undefined
        activeScanPromise = undefined
        activeScanKey = ''
        resetScanState()
        busy.value = ''
        scanAction.value = ''
      }
    }
  })()

  activeScanPromise = run
  return run
}
