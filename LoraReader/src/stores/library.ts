import { computed, ref, shallowRef, reactive, watch, onScopeDispose } from 'vue'
import {
  request,
  libraryChanged,
  onLibraryChange,
  Failure,
  message,
  type Settings,
  type Scan,
  type Asset,
} from '../api'
import { defaults, indexAssets, select } from './catalog'
export const settings = ref<Settings>({ lora_path: '' }),
  library = computed(() => settings.value.library_id || '')
export const assets = shallowRef<Asset[]>([]),
  folders = shallowRef<string[]>([]),
  revision = ref(0)
// An empty array alone cannot distinguish a verified empty library from a failed read.
export const scanned = ref(false)
export const scopeUncertain = ref(false)
export const busy = ref(''),
  problem = ref(''),
  page = ref('全部 LoRA'),
  query = ref(''),
  filters = reactive(defaults())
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
  }
  scopeUncertain.value = false
  settings.value = config
}
let generation = 0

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
  return request<Health>('health', library.value)
}

export async function scan(
  force = false,
  path?: string,
  expected?: string,
  action = path ? 'path' : force ? 'force' : '',
) {
  if (expected && (scopeUncertain.value || expected !== library.value)) return
  scanAction.value = action
  const retrySwitch = action === 'retry' && !!path
  const baseLibrary = retrySwitch
    ? (retryArgs.baseLibrary ?? '')
    : library.value
  retryArgs = { force, path, baseLibrary }
  const turn = ++generation
  busy.value = path ? '正在切换目录' : '正在扫描'
  problem.value = ''
  try {
    // Every POST creates a new library ID, even for the same directory.
    // After a lost response, only replay if the original library is still
    // current. A changed ID also covers canonical paths and another window.
    let config: Settings | undefined
    if (retrySwitch) {
      const current = await request<Settings>('config')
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
        const saved = await request<{ library_id: string }>('config', '', {
          lora_path: path,
          expected_library_id: retrySwitch ? baseLibrary : undefined,
        })
        if (turn !== generation) return
        // The switch is committed even if the following config GET fails.
        adopt({
          ...settings.value,
          library_id: saved.library_id,
          lora_path: path,
        })
      } catch (error) {
        if (turn !== generation) return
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
    config ??= await request<Settings>('config')
    if (turn !== generation) return
    if (expected && config.library_id !== expected)
      throw new Failure(409, 'Library changed')
    adopt(config)
    if (!library.value) return
    busy.value = '正在扫描'
    const response = await request<Scan>(
      'scan-all-loras' + (force ? '?force=1' : ''),
      library.value,
    )
    if (turn !== generation) return
    if (response.library_id !== library.value)
      throw new Failure(409, 'Library changed')
    scanned.value = true
    assets.value = response.lora_files
    folders.value = response.directories
    revision.value++
    if (path || force || action === 'retry') {
      if (path || (force && page.value !== '库体检')) page.value = '全部 LoRA'
      // On small screens the report's live header is the completion receipt.
      if (page.value === '库体检' && matchMedia('(max-width: 959px)').matches)
        notices.value = []
      else notify('扫描完成 · ' + assets.value.length + ' 枚')
    }
  } catch (e) {
    if (turn === generation) {
      if (e instanceof Failure && libraryChanged(e))
        return invalidateScope(library.value, e, turn)
      problem.value =
        message(e) + (assets.value.length ? ' · 仍显示上次扫描结果' : '')
    }
  } finally {
    if (turn === generation) {
      busy.value = ''
      scanAction.value = ''
    }
  }
}
