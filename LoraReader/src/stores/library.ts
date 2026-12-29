import { computed, ref, shallowRef, reactive, watch, onScopeDispose } from 'vue'
import {
  request,
  libraryChanged,
  onLibraryChange,
  onMutationSeq,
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
type PatchedEntry = {
  mutationSeq: number
  apply: (asset: Asset) => Asset
}
const patchedAssets = new Map<string, PatchedEntry>()
const coverVersions = reactive(new Map<string, number>())
let lastSeenMutationSeq = 0
let confirmedMutationSeq = 0

export function latestMutationSeq() {
  return Math.max(lastSeenMutationSeq, confirmedMutationSeq)
}

export function dropAssetPatch(relPath: string) {
  patchedAssets.delete(relPath)
}

onMutationSeq((scope, seq) => {
  if (scope === library.value) {
    confirmedMutationSeq = Math.max(confirmedMutationSeq, seq)
  }
})

export function coverVersion(relPath: string) {
  return coverVersions.get(relPath) ?? revision.value
}

export function bumpCoverVersion(relPath: string) {
  coverVersions.set(relPath, coverVersion(relPath) + 1)
}

function syncCoverVersions(previous: Asset[], next: Asset[]) {
  if (!previous.length) return
  const priorStamps = new Map(
    previous.map((item) => [item.rel_path, item.cover_stamps]),
  )
  for (const item of next) {
    const oldStamps = priorStamps.get(item.rel_path)
    const newStamps = item.cover_stamps
    if (!oldStamps || !newStamps) continue
    if (
      oldStamps.length !== newStamps.length ||
      oldStamps.some((s, i) => s !== newStamps[i])
    ) {
      bumpCoverVersion(item.rel_path)
    }
  }
}

function mergePatchedAssets(incoming: Asset[], serverMutationSeq: number) {
  if (serverMutationSeq >= 0) {
    lastSeenMutationSeq = Math.max(lastSeenMutationSeq, serverMutationSeq)
    for (const [path, entry] of patchedAssets) {
      if (serverMutationSeq >= entry.mutationSeq) patchedAssets.delete(path)
    }
  }
  if (!patchedAssets.size) return incoming
  return incoming.map((item) => {
    const entry = patchedAssets.get(item.rel_path)
    return entry ? entry.apply(item) : item
  })
}

export function patchAsset(
  relPath: string,
  updater: (asset: Asset) => Asset,
  mutationSeq?: number,
) {
  const existing = patchedAssets.get(relPath)
  const seq =
    mutationSeq !== undefined
      ? Math.max(mutationSeq, existing?.mutationSeq ?? 0)
      : Math.max(
          lastSeenMutationSeq,
          confirmedMutationSeq,
          existing?.mutationSeq ?? 0,
        ) + 1
  confirmedMutationSeq = Math.max(confirmedMutationSeq, seq)
  const combined = existing
    ? (asset: Asset) => updater(existing.apply(asset))
    : updater
  patchedAssets.set(relPath, { mutationSeq: seq, apply: combined })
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
type Notice = { id: number; text: string; kind?: 'scan-complete' }
export const notices = ref<Notice[]>([])
let serial = 0
export function notify(text: string, kind?: Notice['kind']) {
  notices.value = [...notices.value.slice(-2), { id: ++serial, text, kind }]
}
function notifyScanComplete() {
  if (page.value === '库体检' && matchMedia('(max-width: 959px)').matches)
    return
  notify('扫描完成 · ' + assets.value.length + ' 枚', 'scan-complete')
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
  patchedAssets.clear()
  coverVersions.clear()
  lastSeenMutationSeq = 0
  confirmedMutationSeq = 0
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
let activeScanStartSeq = 0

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

const LIBRARY_SWITCH_KEY = 'lorareader.library_switch'
const LIBRARY_SWITCH_CHANNEL = 'lorareader.library'
const windowId =
  typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : 'win-' +
      Math.random().toString(36).slice(2) +
      '-' +
      Date.now().toString(36)

export type LibrarySwitchNotice = {
  sender: string
  token: string
  libraryId?: string
  librarySeq?: number
  stateId?: string
  invalidatedLibraryId?: string
  uncertain?: boolean
}

type LibraryEpoch = {
  libraryId: string
  librarySeq?: number
  stateId?: string
}

type SwitchBaseline = {
  storageToken: string
  externalEpoch: number
}

let switchSerial = 0
let lastHandledSwitchToken = ''
let externalSwitchEpoch = 0
let latestExternalSwitch: LibrarySwitchNotice | undefined
let switchingPostCount = 0
let libraryChannel: BroadcastChannel | undefined

const externalSwitchErrors = new WeakSet<Failure>()
function externalSwitchFailure() {
  const error = new Failure(409, 'Library changed')
  externalSwitchErrors.add(error)
  return error
}

function currentEpoch(): LibraryEpoch {
  return {
    libraryId: library.value,
    librarySeq: settings.value.library_seq,
    stateId: settings.value.state_id,
  }
}

function parseSwitchNotice(raw: unknown): LibrarySwitchNotice | undefined {
  let value = raw
  if (typeof raw === 'string') {
    if (!raw) return undefined
    try {
      value = JSON.parse(raw)
    } catch {
      return undefined
    }
  }
  if (!value || typeof value !== 'object') return undefined
  const record = value as Record<string, unknown>
  if (
    typeof record.sender !== 'string' ||
    typeof record.token !== 'string' ||
    !record.sender ||
    !record.token
  ) {
    return undefined
  }
  return {
    sender: record.sender,
    token: record.token,
    libraryId:
      typeof record.libraryId === 'string' && record.libraryId
        ? record.libraryId
        : undefined,
    librarySeq:
      typeof record.librarySeq === 'number' &&
      Number.isInteger(record.librarySeq) &&
      record.librarySeq >= 0
        ? record.librarySeq
        : undefined,
    stateId:
      typeof record.stateId === 'string' && record.stateId
        ? record.stateId
        : undefined,
    invalidatedLibraryId:
      typeof record.invalidatedLibraryId === 'string' &&
      record.invalidatedLibraryId
        ? record.invalidatedLibraryId
        : undefined,
    uncertain: record.uncertain === true,
  }
}

function readSwitchNotice(): LibrarySwitchNotice | undefined {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return undefined
    return parseSwitchNotice(window.localStorage.getItem(LIBRARY_SWITCH_KEY))
  } catch {
    return undefined
  }
}

function captureSwitchBaseline(): SwitchBaseline {
  return {
    storageToken: readSwitchNotice()?.token ?? '',
    externalEpoch: externalSwitchEpoch,
  }
}

function isStrictlyNewerEpoch(
  candidate: { stateId?: string; librarySeq?: number },
  reference: { stateId?: string; librarySeq?: number },
): boolean | undefined {
  if (
    candidate.stateId &&
    reference.stateId &&
    candidate.stateId === reference.stateId &&
    typeof candidate.librarySeq === 'number' &&
    typeof reference.librarySeq === 'number'
  ) {
    return candidate.librarySeq > reference.librarySeq
  }
  return undefined
}

function noticePhase(notice: LibrarySwitchNotice): number {
  return notice.uncertain && !notice.libraryId ? 1 : 0
}

function shouldPreserveStoredNotice(
  stored: LibrarySwitchNotice | undefined,
  incoming: LibrarySwitchNotice,
): boolean {
  if (!stored) return false
  if (
    stored.stateId &&
    incoming.stateId &&
    stored.stateId === incoming.stateId &&
    typeof stored.librarySeq === 'number' &&
    typeof incoming.librarySeq === 'number'
  ) {
    if (stored.librarySeq > incoming.librarySeq) return true
    // Within the same library_seq, an invalidation tombstone (phase 1) strictly
    // outranks the earlier alive record (phase 0), so a tombstone replaces an
    // alive record at the same seq, while a stale alive record cannot resurrect
    // a tombstoned seq.
    if (
      stored.librarySeq === incoming.librarySeq &&
      noticePhase(stored) > noticePhase(incoming)
    ) {
      return true
    }
  }
  return false
}

function doesSwitchInvalidate(
  notice: LibrarySwitchNotice,
  target: LibraryEpoch,
): boolean {
  if (notice.sender === windowId) return false
  if (notice.libraryId) {
    if (!target.libraryId || notice.libraryId === target.libraryId) return false
    const newer = isStrictlyNewerEpoch(notice, target)
    if (newer !== undefined) return newer
    return true
  }
  if (notice.uncertain) {
    if (notice.invalidatedLibraryId) {
      if (!target.libraryId) return true
      if (notice.invalidatedLibraryId !== target.libraryId) return false
      if (
        notice.stateId &&
        target.stateId &&
        notice.stateId === target.stateId &&
        typeof notice.librarySeq === 'number' &&
        typeof target.librarySeq === 'number' &&
        notice.librarySeq < target.librarySeq
      ) {
        return false
      }
      return true
    }
    return true
  }
  return false
}

function hasExternalSwitchSince(
  baseline: SwitchBaseline,
  target: LibraryEpoch,
): boolean {
  const stored = readSwitchNotice()
  if (stored) {
    if (
      stored.sender !== windowId &&
      stored.libraryId &&
      target.libraryId &&
      stored.libraryId !== target.libraryId &&
      isStrictlyNewerEpoch(stored, target) === true
    ) {
      return true
    }
    if (
      stored.token !== baseline.storageToken &&
      doesSwitchInvalidate(stored, target)
    ) {
      return true
    }
  }
  if (latestExternalSwitch) {
    if (
      latestExternalSwitch.sender !== windowId &&
      latestExternalSwitch.libraryId &&
      target.libraryId &&
      latestExternalSwitch.libraryId !== target.libraryId &&
      isStrictlyNewerEpoch(latestExternalSwitch, target) === true
    ) {
      return true
    }
    if (
      externalSwitchEpoch !== baseline.externalEpoch &&
      doesSwitchInvalidate(latestExternalSwitch, target)
    ) {
      return true
    }
  }
  return false
}

function assertNoExternalSwitch(
  baseline: SwitchBaseline,
  target: LibraryEpoch,
) {
  if (hasExternalSwitchSince(baseline, target)) {
    throw externalSwitchFailure()
  }
}

function publishLibrarySwitch(
  payload: Omit<LibrarySwitchNotice, 'sender' | 'token'>,
): SwitchBaseline {
  const token = windowId + ':' + ++switchSerial
  const notice: LibrarySwitchNotice = {
    sender: windowId,
    token,
    ...payload,
  }
  const stored = readSwitchNotice()
  if (
    shouldPreserveStoredNotice(stored, notice) ||
    shouldPreserveStoredNotice(latestExternalSwitch, notice)
  ) {
    return captureSwitchBaseline()
  }
  try {
    if (typeof window !== 'undefined' && window.localStorage) {
      window.localStorage.setItem(LIBRARY_SWITCH_KEY, JSON.stringify(notice))
    }
  } catch {}
  try {
    if (libraryChannel) {
      libraryChannel.postMessage(notice)
    } else if (
      typeof window !== 'undefined' &&
      typeof BroadcastChannel === 'function'
    ) {
      const channel = new BroadcastChannel(LIBRARY_SWITCH_CHANNEL)
      try {
        channel.postMessage(notice)
      } finally {
        channel.close()
      }
    }
  } catch {}
  return {
    storageToken: readSwitchNotice()?.token ?? token,
    externalEpoch: externalSwitchEpoch,
  }
}

function invalidateScope(
  scope: string,
  error: Failure,
  turn: number,
  remote = false,
) {
  if (scope !== library.value || turn !== generation) return
  if (!remote && scope) {
    publishLibrarySwitch({
      invalidatedLibraryId: scope,
      librarySeq: settings.value.library_seq,
      stateId: settings.value.state_id,
      uncertain: true,
    })
  }
  // Retire other pending responses, including an in-flight scan.
  generation++
  scanController?.abort()
  scanController = undefined
  activeScanPromise = undefined
  activeScanKey = ''
  activeScanStartSeq = 0
  resetScanState()
  busy.value = ''
  scanAction.value = ''
  scopeUncertain.value = true
  retryArgs = { force: false }
  problem.value = message(error)
  notices.value = []
  if (!protectedDraft.value) discardResults()
}

export function applyExternalLibrarySwitch(raw: unknown): boolean {
  const notice = parseSwitchNotice(raw)
  if (!notice || notice.sender === windowId) return false
  if (notice.token === lastHandledSwitchToken) return false
  lastHandledSwitchToken = notice.token
  if (!shouldPreserveStoredNotice(latestExternalSwitch, notice)) {
    externalSwitchEpoch++
    latestExternalSwitch = notice
  }
  if (switchingPostCount > 0) return false
  const current = currentEpoch()
  const affected = current.libraryId
    ? doesSwitchInvalidate(notice, current)
    : scanState.active && !!notice.uncertain
  if (!affected) return false
  invalidateScope(current.libraryId, externalSwitchFailure(), generation, true)
  return true
}

if (typeof window !== 'undefined') {
  window.addEventListener('storage', (event) => {
    if (event.key === LIBRARY_SWITCH_KEY && event.newValue) {
      applyExternalLibrarySwitch(event.newValue)
    }
  })
  if (typeof BroadcastChannel === 'function') {
    try {
      libraryChannel = new BroadcastChannel(LIBRARY_SWITCH_CHANNEL)
      libraryChannel.onmessage = (event) => {
        applyExternalLibrarySwitch(event.data)
      }
    } catch {
      libraryChannel = undefined
    }
  }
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

export type ScanOptions = {
  /**
   * Authoritative post-write or post-conflict refresh:
   * - Never attaches to an already-in-flight scan promise.
   * - Asks the server for a fresh catalog scan rather than a stale cached snapshot.
   * - When `minMutationSeq` is set, refuses pre-mutation snapshots until a
   *   completed result with `mutation_seq >= minMutationSeq` arrives.
   */
  fresh?: boolean
  minMutationSeq?: number
}

export function refreshCatalog(
  expected?: string,
  minMutationSeq?: number,
): Promise<void> {
  return scan(false, undefined, expected, 'refresh', {
    fresh: true,
    minMutationSeq,
  })
}

export async function scan(
  force = false,
  path?: string,
  expected?: string,
  action = path ? 'path' : force ? 'force' : '',
  options?: ScanOptions,
): Promise<void> {
  const fresh = !!options?.fresh
  const minMutationSeq = options?.minMutationSeq
  if (expected && (scopeUncertain.value || expected !== library.value)) return
  // Deduplicate identical read-only scans on the live library, but NEVER reuse
  // an in-flight promise for an authoritative post-write/post-conflict refresh
  // or after a newer mutation has been confirmed in this window.
  let precheckedConfig: Settings | undefined
  let precheckBaseline: SwitchBaseline | undefined
  if (
    !path &&
    !fresh &&
    activeScanPromise &&
    scanState.active &&
    (!force || scanState.force) &&
    activeScanKey &&
    activeScanKey === library.value &&
    activeScanStartSeq >= confirmedMutationSeq
  ) {
    precheckBaseline = captureSwitchBaseline()
    try {
      precheckedConfig = await request<Settings>('config')
    } catch {
      precheckedConfig = undefined
    }
    if (
      precheckedConfig &&
      (scopeUncertain.value ||
        hasExternalSwitchSince(precheckBaseline, {
          libraryId: precheckedConfig.library_id || '',
          librarySeq: precheckedConfig.library_seq,
          stateId: precheckedConfig.state_id,
        }))
    ) {
      precheckedConfig = undefined
      precheckBaseline = undefined
    }
    if (
      precheckedConfig &&
      precheckedConfig.library_id === activeScanKey &&
      scanState.active &&
      activeScanPromise &&
      activeScanStartSeq >= confirmedMutationSeq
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
  const baseLibrarySeq =
    settings.value.library_id === baseLibrary
      ? settings.value.library_seq
      : undefined
  const baseStateId = settings.value.state_id
  retryArgs = { force, path, baseLibrary }
  const turn = ++generation
  let switchBaseline = precheckBaseline ?? captureSwitchBaseline()
  const startedOnSettings = force && !path && page.value === '设置'
  let leftSettings = false
  const stopSettingsWatch = startedOnSettings
    ? watch(page, (next) => {
        if (next !== '设置') leftSettings = true
      })
    : undefined
  if (notices.value.some((n) => n.kind === 'scan-complete'))
    notices.value = notices.value.filter((n) => n.kind !== 'scan-complete')
  resetScanState()
  scanState.active = true
  scanState.phase = path ? 'switching' : 'discovering'
  scanState.force = force
  busy.value = path ? '正在切换目录' : '正在扫描'
  problem.value = ''

  const run = (async () => {
    let savedLibraryId = ''
    let savedEpoch: LibraryEpoch | undefined
    let supersededDuringPost = false
    let publishedSavedSwitch = false
    let postReturnedBaseline: SwitchBaseline | undefined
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
        switchingPostCount++
        try {
          const saved = await request<{
            library_id: string
            library_seq?: number
            state_id?: string
          }>(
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
          savedLibraryId = saved.library_id
          savedEpoch = {
            libraryId: saved.library_id,
            librarySeq: saved.library_seq,
            stateId: saved.state_id,
          }
          const orderedByServer =
            typeof saved.library_seq === 'number' && !!saved.state_id
          supersededDuringPost = hasExternalSwitchSince(
            switchBaseline,
            savedEpoch,
          )
          if (supersededDuringPost && orderedByServer) {
            // A strictly higher server library_seq was already committed by a
            // sibling window: do not publish, adopt, or overwrite the winner.
            throw externalSwitchFailure()
          }
          if (!supersededDuringPost) {
            // Broadcast immediately upon POST commit so sibling scanning tabs
            // cannot announce stale completions while GET /config is still in flight.
            // Server-monotonic (state_id, library_seq) ensures an out-of-order older
            // commit never invalidates a window already holding a higher sequence.
            switchBaseline = publishLibrarySwitch({
              libraryId: saved.library_id,
              librarySeq: saved.library_seq,
              stateId: saved.state_id,
            })
            publishedSavedSwitch = true
            // The switch is committed even if the following config GET fails.
            adopt({
              ...settings.value,
              library_id: saved.library_id,
              library_seq: saved.library_seq,
              state_id: saved.state_id,
              lora_path: path,
            })
            // Navigate into the new library immediately upon switch commit,
            // never asynchronously on scan completion.
            page.value = '全部 LoRA'
          }
          postReturnedBaseline = captureSwitchBaseline()
        } catch (error) {
          if (turn !== generation || isAbortError(error)) return
          if (error instanceof Failure && externalSwitchErrors.has(error))
            throw error
          // A lost POST response can hide a committed switch. Keep the retry
          // precondition but never offer the old catalog as a fallback.
          if (
            !(error instanceof Failure) ||
            error.status >= 500 ||
            libraryChanged(error)
          ) {
            if (
              baseLibrary &&
              !hasExternalSwitchSince(switchBaseline, { libraryId: '' })
            ) {
              switchBaseline = publishLibrarySwitch({
                invalidatedLibraryId: baseLibrary,
                librarySeq: baseLibrarySeq,
                stateId: baseStateId,
                uncertain: true,
              })
            }
            scopeUncertain.value = true
            discardResults()
            page.value = '设置'
          }
          if (!retrySwitch || !libraryChanged(error)) throw error
        } finally {
          switchingPostCount--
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
      const activeBaseline = postReturnedBaseline ?? switchBaseline
      const configEpoch: LibraryEpoch = {
        libraryId: config.library_id || '',
        librarySeq: config.library_seq,
        stateId: config.state_id,
      }
      assertNoExternalSwitch(activeBaseline, configEpoch)
      if (savedLibraryId) {
        if (config.library_id !== savedLibraryId) {
          throw externalSwitchFailure()
        }
        if (!publishedSavedSwitch) {
          switchBaseline = publishLibrarySwitch({
            libraryId: savedLibraryId,
            librarySeq: config.library_seq,
            stateId: config.state_id,
          })
          publishedSavedSwitch = true
        }
      } else if (
        config.library_id &&
        config.state_id &&
        typeof config.library_seq === 'number'
      ) {
        const stored = readSwitchNotice()
        if (
          (stored && isStrictlyNewerEpoch(configEpoch, stored) === true) ||
          (latestExternalSwitch &&
            isStrictlyNewerEpoch(configEpoch, latestExternalSwitch) === true)
        ) {
          switchBaseline = publishLibrarySwitch({
            libraryId: config.library_id,
            librarySeq: config.library_seq,
            stateId: config.state_id,
          })
        }
      }
      if (expected && config.library_id !== expected)
        throw new Failure(409, 'Library changed')
      adopt(config)
      if (!library.value) return
      activeScanKey = library.value
      activeScanStartSeq = Math.max(confirmedMutationSeq, minMutationSeq ?? 0)
      const requiredSeq = fresh
        ? Math.max(minMutationSeq ?? 0, confirmedMutationSeq)
        : 0
      scanState.phase = 'discovering'
      busy.value = '正在扫描'

      const body: Record<string, unknown> = { force }
      if (fresh) body.fresh = true
      if (minMutationSeq !== undefined && minMutationSeq > 0) {
        body.min_mutation_seq = minMutationSeq
      }
      const announce = !!path || force || action === 'retry'
      const started = await request<ScanTask | Scan>(
        'scan-tasks' + (force ? '?force=1' : ''),
        library.value,
        body,
        'POST',
        controller.signal,
      )
      if (turn !== generation) return
      if (started.library_id !== library.value)
        throw new Failure(409, 'Library changed')
      assertNoExternalSwitch(switchBaseline, currentEpoch())

      if (!isScanTask(started)) {
        scanned.value = true
        const nextAssets = mergePatchedAssets(started.lora_files, -1)
        syncCoverVersions(assets.value, nextAssets)
        assets.value = nextAssets
        folders.value = started.directories
        catalogRevision.value++
        if (announce) notifyScanComplete()
        return
      }

      let current: ScanTask = started
      let snapshotVersion = -1
      const applySnapshot = (task: ScanTask) => {
        syncScanState(task)
        const serverSeq = task.mutation_seq ?? -1
        const staleRunningSnapshot =
          requiredSeq > 0 &&
          task.status === 'running' &&
          serverSeq >= 0 &&
          serverSeq < requiredSeq
        if (
          task.lora_files !== undefined &&
          task.snapshot_version > snapshotVersion
        ) {
          snapshotVersion = task.snapshot_version
          if (staleRunningSnapshot) return
          const nextAssets = mergePatchedAssets(task.lora_files, serverSeq)
          syncCoverVersions(assets.value, nextAssets)
          assets.value = nextAssets
          if (task.directories !== undefined) folders.value = task.directories
          if (task.has_cached || task.status === 'completed') {
            scanned.value = true
          }
        } else {
          if (
            staleRunningSnapshot &&
            task.lora_files === undefined &&
            task.snapshot_version > snapshotVersion
          ) {
            snapshotVersion = task.snapshot_version
          }
          if (
            task.directories !== undefined &&
            !folders.value.length &&
            task.directories.length
          ) {
            folders.value = task.directories
          }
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
        assertNoExternalSwitch(switchBaseline, currentEpoch())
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
      if (current.status === 'cancelled') {
        // Distinguish same-library superseding (handled above) from an
        // external/cross-window library switch.
        if (current.cancel_reason === 'library_changed') {
          invalidateScope(
            library.value,
            new Failure(409, 'Library changed'),
            turn,
          )
          return
        }
        try {
          const live = await request<Settings>(
            'config',
            '',
            undefined,
            'GET',
            controller.signal,
          )
          if (turn !== generation) return
          if ((live.library_id ?? '') !== library.value) {
            invalidateScope(
              library.value,
              new Failure(409, 'Library changed'),
              turn,
            )
          }
        } catch {
          // Ignore if aborted or offline.
        }
        return
      }
      if (current.status === 'failed') {
        throw new Failure(500, current.error || 'Scan failed')
      }
      if (
        requiredSeq > 0 &&
        current.mutation_seq !== undefined &&
        current.mutation_seq < requiredSeq
      ) {
        throw new Failure(
          500,
          'Scan snapshot is older than the confirmed change',
        )
      }

      assertNoExternalSwitch(switchBaseline, currentEpoch())
      scanned.value = true
      scanState.lastCompletedJobId = patchedAssets.size ? '' : current.job_id
      catalogRevision.value++
      if (announce) {
        // Only return from Settings if the user stayed passively on Settings
        // waiting for the force rescan; never hijack if they left Settings or
        // are typing a path in the Settings input.
        if (
          startedOnSettings &&
          !leftSettings &&
          page.value === '设置' &&
          typeof document !== 'undefined' &&
          !document.activeElement?.closest('.setup input')
        ) {
          page.value = '全部 LoRA'
        }
        notifyScanComplete()
      }
    } catch (e) {
      if (turn !== generation || isAbortError(e)) return
      if (e instanceof Failure && libraryChanged(e))
        return invalidateScope(
          library.value,
          e,
          turn,
          externalSwitchErrors.has(e),
        )
      if (
        savedLibraryId &&
        !publishedSavedSwitch &&
        !supersededDuringPost &&
        baseLibrary &&
        !hasExternalSwitchSince(
          switchBaseline,
          savedEpoch ?? { libraryId: savedLibraryId },
        )
      ) {
        publishLibrarySwitch({
          invalidatedLibraryId: baseLibrary,
          librarySeq: baseLibrarySeq,
          stateId: baseStateId,
          uncertain: true,
        })
      }
      problem.value =
        message(e) + (assets.value.length ? ' · 仍显示上次扫描结果' : '')
    } finally {
      stopSettingsWatch?.()
      if (turn === generation) {
        if (scanController === controller) scanController = undefined
        activeScanPromise = undefined
        activeScanKey = ''
        activeScanStartSeq = 0
        resetScanState()
        busy.value = ''
        scanAction.value = ''
      }
    }
  })()

  activeScanPromise = run
  return run
}
