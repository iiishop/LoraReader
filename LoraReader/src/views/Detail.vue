<script setup lang="ts">
import {
  shallowRef,
  ref,
  computed,
  onMounted,
  onBeforeUnmount,
  watch,
  nextTick,
} from 'vue'
import {
  Check,
  X,
  ChevronLeft,
  ChevronRight,
  Trash2,
  FolderInput,
  ImagePlus,
} from 'lucide-vue-next'
import {
  request,
  libraryChanged,
  detailAsset,
  message,
  photo,
  Failure,
  type Asset,
  type Config,
  type Snapshot,
  type PreviewBinding,
  type Picture,
} from '../api'
import {
  library,
  scopeUncertain,
  useDraftProtection,
  coverVersion,
  bumpCoverVersion,
  assets,
  refreshCatalog,
  scanState,
  patchAsset,
  dropAssetPatch,
  latestMutationSeq,
  folders,
  filters,
  reset,
  problem,
  notify,
} from '../stores/library'
import { useLatest } from '../composables/latest'
import {
  canAnimate,
  detailDuration,
  detailEase,
  capturePendingHero,
  drawCover,
  motion,
  useFlight,
  type CardOrigin,
  capture,
  currentFlight,
  inView,
  stopFlight,
} from '../composables/motion'
import { useThumbnailRing } from '../components/CostumePanel.vue'
import TransferReceipt from '../components/TransferReceipt.vue'
import { usePreviewDrag, type Transfer } from '../composables/previewDrag'
import Layer from '../components/Layer.vue'
import Badge from '../components/Badge.vue'
import { readCostumes } from '../utils/costumes'
import Editor from '../components/Editor.vue'
import Inspector from './Inspector.vue'
const props = defineProps<{
  asset: Asset
  repair?: string
  initial: number
  origin: CardOrigin | null
}>()
const emit = defineEmits<{
  lookup: [target: Asset | string]
  close: [index: number, shot?: ReturnType<typeof capture>]
}>()
const id = library.value,
  model = props.asset
const target = { path: model.relative_path, lora_name: model.base_name }
const { data, load, error, loading } = useLatest<Snapshot>()
const current = computed(() =>
  detailAsset(
    assets.value.find((a) => a.rel_path === model.rel_path) ?? model,
    data.value,
  ),
)
// Keep the locked strip mounted while useLatest clears data on readback.
const swapping = shallowRef<Picture[]>()
const items = computed(() => swapping.value ?? data.value?.items ?? []),
  index = ref(props.initial),
  picture = computed((): Picture | undefined => visible.value[ordinal.value])
const writing = ref(false),
  locked = computed(() => writing.value || loading.value),
  issue = ref(''),
  viewer = ref(false),
  dragging = ref(false)
const alertBox = ref<HTMLElement>()
const readError = ref<HTMLElement>()
const editor = ref<InstanceType<typeof Editor>>(),
  slot = ref<HTMLButtonElement>(),
  hero = ref<HTMLImageElement>(),
  addPreview = ref<HTMLButtonElement>(),
  file = ref<HTMLInputElement>()
const deletion = ref<Picture>(),
  moving = ref(false),
  destination = ref(model.relative_path),
  confirm = ref(false)
const thumbnails = computed(() => {
  const positions = new Map(items.value.map((p, i) => [p, i]))
  const counts = new Map<string, number>()
  return visible.value.map((p) => {
    const n = counts.get(p.image_id) ?? 0
    counts.set(p.image_id, n + 1)
    return { p, full: positions.get(p)!, key: p.image_id + ':' + n }
  })
})
const training = ref(false)
const details = ref<HTMLDetailsElement>()
function toggleTraining(event: MouseEvent) {
  if (training.value)
    (event.currentTarget as HTMLElement).focus({ preventScroll: true })
  else details.value!.open = true
  training.value = !training.value
}
function finishCollapse() {
  if (!training.value && details.value) details.value.open = false
}
type Upload = {
  key: symbol
  file: File
  bind?: (binding: PreviewBinding) => void
  phase: 'waiting' | 'sending' | 'unknown' | 'failed' | 'done' | 'skipped'
  status: string
}
const queue = ref<Upload[]>([])

const flight = useFlight()
const version = coverVersion(model.rel_path)
const initial = model.covers[props.initial]
const origin = props.origin?.image
const waitingForHero = ref(true)
const initialUrl = initial && photo(initial, id, version)
function validOrigin(opening = false) {
  const scroll = origin?.closest<HTMLElement>('.scroll')
  return (
    origin &&
    origin.complete &&
    origin.naturalWidth &&
    origin.currentSrc === origin.src &&
    scroll &&
    id === library.value &&
    version === coverVersion(model.rel_path) &&
    origin.closest('article')?.dataset.path === model.rel_path &&
    origin.getAttribute('src') === initialUrl &&
    (opening ? props.origin?.shot?.key === initialUrl : inView(origin, scroll))
  )
}
const coverUrl = computed(() => {
  const asset = current.value
  const cover = asset.covers[index.value]
  if (
    !cover ||
    (picture.value &&
      picture.value.url !== cover + '&image_id=' + picture.value.image_id)
  )
    return ''
  return photo(cover, id, coverVersion(model.rel_path))
})

// Keep the already decoded card visible while the snapshot or its digest URL
// is loading. A reactive class binding would erase the flight's target class.
const pendingCover = computed(() =>
  waitingForHero.value &&
  !error.value &&
  !outfit.value &&
  initialUrl &&
  coverUrl.value === initialUrl &&
  validOrigin(true)
    ? origin
    : undefined,
)
const vPendingCover = {
  mounted(canvas: HTMLCanvasElement) {
    if (origin && !drawCover(canvas, origin)) canvas.hidden = true
  },
}
const costumes = computed(() =>
  readCostumes(data.value?.config.costumes, items.value, true),
)
const choice = shallowRef<{
  index: number
  source: HTMLElement
  top: number
}>()
const outfit = computed(
  () => choice.value && costumes.value?.[choice.value.index],
)
const preview = ref(0)
const outfitImages = computed(
  () =>
    outfit.value?.previews.map((name) =>
      items.value.find((p) => p.filename === name),
    ) ?? [],
)
// The inspector owns retry and stepping even when the underlying hero fails.
const selectedPicture = computed(() =>
  outfit.value ? outfitImages.value[preview.value] : picture.value,
)
const failedPreview = ref<string>()
const shown = computed(() =>
  outfit.value && selectedPicture.value?.url === failedPreview.value
    ? undefined
    : selectedPicture.value,
)
function imageFailed() {
  waitingForHero.value = false
  flight.stop()
  if (outfit.value) failedPreview.value = shown.value?.url
}
const available = computed(() =>
  outfitImages.value.flatMap((p, i) => (p ? [i] : [])),
)
const back = ref<HTMLButtonElement>()
let zoom: ReturnType<typeof motion>
function stopZoom() {
  zoom?.kill()
}
function expand(from: DOMRect, to: HTMLElement, returning = false) {
  const dialog = to.closest('dialog')
  if (!dialog || !canAnimate(returning)) return
  const b = to.getBoundingClientRect()
  if (!b.width || !from.width) return
  // The side fan is outside the dialog clip used by gallery flights. Keep
  // both hit targets stationary and fly only a non-interactive copy.
  const image = to.querySelector('img')
  const frame = document.createElement('div')
  frame.className = 'costume-flight'
  frame.setAttribute('aria-hidden', 'true')
  if (image) frame.append(image.cloneNode())
  Object.assign(frame.style, {
    left: b.left + 'px',
    top: b.top + 'px',
    width: b.width + 'px',
    height: b.height + 'px',
  })
  dialog.append(frame)
  to.classList.add('flight-target')
  const initialTop = dialog.scrollTop
  const scrolled = () => {
    if (dialog.scrollTop !== initialTop) stopZoom()
  }
  dialog.addEventListener('scroll', scrolled)
  zoom = motion(
    frame,
    {
      x: from.left + from.width / 2 - b.left - b.width / 2,
      y: from.top + from.height / 2 - b.top - b.height / 2,
      scale: Math.min(from.width / b.width, from.height / b.height),
      opacity: 0.7,
      ease: detailEase,
    },
    detailDuration,
    {
      returning,
      onCleanup() {
        dialog.removeEventListener('scroll', scrolled)
        frame.remove()
        to.classList.remove('flight-target')
      },
    },
  )
}
async function openCostume(index: number, source: HTMLElement) {
  const row = costumes.value?.[index]
  const dialog = source.closest('dialog')
  if (!dialog || !row || choice.value || locked.value) return
  stopZoom()
  stopFlight()
  const from = source.getBoundingClientRect()
  choice.value = { index, source, top: dialog.scrollTop }
  failedPreview.value = undefined
  preview.value = row.main_preview_index
  dragging.value = false
  await nextTick()
  if (!slot.value || choice.value?.source !== source) return
  dialog.scrollTop = 0
  back.value?.focus({ preventScroll: true })
  expand(from, slot.value)
}
async function leaveCostume(manage = false) {
  const old = choice.value
  if (!old) return
  const from = slot.value?.getBoundingClientRect()
  stopZoom()
  stopFlight()
  choice.value = undefined
  viewer.value = false
  if (manage) return
  await nextTick()
  const dialog = slot.value?.closest('dialog')
  if (!dialog || choice.value) return
  dialog.scrollTop = old.top
  const original = old.source.isConnected
    ? old.source
    : dialog.querySelector<HTMLElement>(
        '.fan-card[data-index="' + old.index + '"]',
      )
  const card = editor.value?.focusCard(original ?? old.source)
  if (!card) dialog.querySelector<HTMLElement>('.close-detail')?.focus()
  else if (from && card === old.source) expand(from, card, true)
}
watch(costumes, () => {
  if (data.value && data.value === accepted) {
    accepted = undefined
    return
  }
  leaveCostume()
})
watch(preview, () => {
  failedPreview.value = undefined
  stopZoom()
})
const uncertain = ref(false)
const all = ref(false)
const assigned = computed(
  () => new Set(costumes.value?.flatMap((row) => row.previews)),
)
const visible = computed(() =>
  all.value || !costumes.value?.length
    ? items.value
    : items.value.filter((p) => !assigned.value.has(p.filename)),
)
const ordinal = computed(() => visible.value.indexOf(items.value[index.value]))
const strip = useThumbnailRing(
  () => visible.value,
  () => ordinal.value,
)
function range(showAll: boolean) {
  all.value = showAll
  if (ordinal.value < 0)
    index.value = Math.max(0, items.value.indexOf(visible.value[0]))
}
const owners = computed(() =>
  costumes.value
    ?.filter(
      (row) => picture.value && row.previews.includes(picture.value.filename),
    )
    .map((row) => row.name || '未命名')
    .join('、'),
)
const browsing = computed(
  () =>
    !!data.value &&
    !scopeUncertain.value &&
    !current.value.config.error &&
    !editor.value?.editing &&
    editor.value?.managing === undefined &&
    !viewer.value &&
    !moving.value &&
    !confirm.value &&
    !deletion.value,
)
const { active, tooltip, ghost, down, hint, canDrag, label, cancel } =
  usePreviewDrag(
    () => costumes.value ?? [],
    () =>
      browsing.value &&
      !!costumes.value?.length &&
      !locked.value &&
      !uncertain.value,
    () => choice.value?.index ?? editor.value?.selected ?? 0,
    (i) => {
      // Display may fall back to slot zero. The write API requires an explicit index.
      const raw = data.value?.config.costumes
      const cover = Array.isArray(raw) ? raw[i]?.main_preview_index : undefined
      return Number.isInteger(cover) && !!costumes.value?.[i]?.previews[cover]
    },
    assign,
  )
type Notice = InstanceType<typeof TransferReceipt>['$props']['notice'] & {
  last?: { action: string; run: () => void }
}
const notice = shallowRef<Notice>()
function dismissNotice() {
  const last = notice.value?.error && notice.value.last
  notice.value = last ? { text: '上次操作已保存', ...last, last } : undefined
}
const saving = ref(false)
let accepted: Snapshot | undefined
watch(
  [data, scopeUncertain],
  () => {
    if (!saving.value) notice.value = undefined
  },
  { flush: 'sync' },
)
watch(
  () => editor.value?.editing || editor.value?.managing !== undefined,
  (editing) => {
    if (editing) notice.value = undefined
  },
)

function bookmark() {
  const focus = document.activeElement as HTMLElement | null
  return {
    all: all.value,
    index: index.value,
    ordinal: ordinal.value,
    preview: preview.value,
    selected: editor.value!.selected,
    local: editor.value!.panel?.local,
    choice: choice.value,
    focus,
    thumbnail: focus?.dataset.previewKey,
    top: slot.value!.closest('dialog')!.scrollTop,
    left: strip.value?.scrollLeft,
  }
}
type Place = ReturnType<typeof bookmark>
function assign(item: Transfer, to: number) {
  transfer(item, to, bookmark())
}
type Result = {
  status: string
  changed: boolean
  costumes: unknown[]
  has_config: boolean
  undo?: object
  mutation_seq?: number
}
async function transfer(
  item: Transfer,
  to: number,
  place: Place,
  undo?: object,
) {
  const snapshot = data.value
  if (!snapshot || !canDrag.value || !editor.value || active.value) return
  const { filename, image_id } = item.picture
  const destination = label(to)
  const before = costumes.value!
  const last = notice.value?.last
  saving.value = writing.value = true
  issue.value = ''
  notice.value = {
    text: undo ? '正在撤销…' : '正在保存到 ' + destination + '…',
    pending: true,
  }
  const valid = () =>
    snapshot === data.value && library.value === id && !scopeUncertain.value
  try {
    const result = await request<Result>('costume-preview', id, {
      ...target,
      expected_costumes: snapshot.config.costumes,
      ...(undo
        ? { action: 'undo', undo }
        : { filename, image_id, target_index: to, source_index: item.source }),
    })
    if (!valid()) return
    const rows = readCostumes(result.costumes, snapshot.items, true)
    if (
      result.status !== 'success' ||
      typeof result.changed !== 'boolean' ||
      !rows ||
      rows.length !== before.length ||
      (result.changed && !undo && !result.undo)
    )
      throw new Error()
    if (!result.changed) {
      notice.value = {
        text: '已在此套 · 归属未变',
        ...last,
        last,
      }
      return
    }
    function updated<T extends Snapshot | Asset>(old: T) {
      return {
        ...old,
        has_config: result.has_config,
        config: { ...old.config, costumes: result.costumes },
      }
    }
    data.value = accepted = updated(snapshot)
    patchAsset(model.rel_path, updated, latestMutationSeq())
    if (undo) {
      all.value = place.all
      index.value = place.index
      editor.value.selected = place.selected
      choice.value = place.choice
      preview.value = place.preview
      notice.value = { text: '已撤销 · 归属已恢复' }
    } else {
      if (ordinal.value < 0 && visible.value.length && place.ordinal >= 0)
        index.value = items.value.indexOf(
          visible.value[Math.min(place.ordinal, visible.value.length - 1)],
        )
      editor.value.selected = to
      if (
        choice.value &&
        item.source !== null &&
        choice.value.index === item.source
      ) {
        const source = rows[item.source]
        const old = before[item.source].previews
        const next =
          place.preview -
          old.slice(0, place.preview).filter((n) => n === filename).length
        const available = source.previews.flatMap((n, i) => (n ? [i] : []))
        preview.value =
          available.find((i) => i >= next) ?? available.at(-1) ?? 0
      }
      const cover =
        rows[to].previews[rows[to].main_preview_index] === filename &&
        !before[to].previews.includes(filename)
      const operation = (item.source === null ? '归入 ' : '移到 ') + destination
      const run = () => transfer(item, to, place, result.undo)
      notice.value = {
        text: '已' + operation + (cover ? ' · 已设封面' : ''),
        action: '撤销',
        run,
        last: { action: '撤销上次' + operation, run },
      }
    }
    await nextTick()
    if (undo && place.local !== undefined)
      editor.value?.panel?.setLocal(place.local)
    await nextTick()
    if (undo && slot.value) {
      slot.value.closest('dialog')!.scrollTop = place.top
      if (strip.value && place.left !== undefined)
        strip.value.scrollLeft = place.left
    }
    if (undo || document.activeElement === document.body) {
      writing.value = false
      await nextTick()
      if (slot.value) {
        // Filtering unmounts the moved thumbnail. A reused slot may also
        // represent another file, so resolve by scope and picture identity.
        const target = place.thumbnail
          ? Array.from(
              slot.value
                .closest('dialog')!
                .querySelectorAll<HTMLElement>('[data-preview-key]'),
            ).find((el) => el.dataset.previewKey === place.thumbnail)
          : place.focus
        const focus =
          target?.isConnected &&
          target.offsetWidth &&
          !target.matches(':disabled')
            ? target
            : shown.value
              ? slot.value
              : (back.value ?? addPreview.value)
        focus?.focus({ preventScroll: true })
      }
    }
  } catch (e) {
    if (!valid()) return
    if (
      !(e instanceof Failure) ||
      e.status >= 500 ||
      [404, 409].includes(e.status)
    ) {
      uncertain.value = true
      notice.value = undefined
      issue.value = '保存结果待核对'
      nextTick(() => alertBox.value?.focus())
    } else {
      notice.value = {
        error: true,
        last,
        text: undo ? '撤销失败，已保存的归属未变' : '未保存，原归属未变',
        action: '重试',
        run: () => transfer(item, to, undo ? place : bookmark(), undo),
      }
    }
  } finally {
    saving.value = writing.value = false
    if (scopeUncertain.value) notice.value = undefined
  }
}

useDraftProtection(() => !!editor.value?.dirty || writing.value)
watch(scopeUncertain, (invalid) => {
  if (!invalid) return
  stopZoom()
  viewer.value = moving.value = confirm.value = false
  choice.value = deletion.value = undefined
  pending = undefined
  nextTick(() => alertBox.value?.focus())
})
// Canvas panning captures pointerdown and would redirect a retry click
// away from its button. Let the native click reach the control instead.
function protectRetry(e: PointerEvent) {
  if (outfit.value && (e.target as Element).closest('.canvas button'))
    e.stopPropagation()
}
function returnFromViewer(image?: HTMLImageElement) {
  viewer.value = false
  if (outfit.value && !shown.value) {
    if (image?.naturalWidth) failedPreview.value = undefined
    nextTick(() => (shown.value ? slot.value : back.value)?.focus())
    return
  }
  if (image && hero.value?.clientWidth && image.src === hero.value.src)
    flight.fly(
      capture(
        image,
        outfit.value ? image.src : coverUrl.value || image.src,
        'contain',
        true,
      ),
      hero.value,
      0.2,
      'contain',
      true,
    )
}
async function reconcile() {
  if (scopeUncertain.value || locked.value || !uncertain.value) return
  writing.value = true
  try {
    await verifySnapshot()
  } finally {
    writing.value = false
  }
}
async function verifySnapshot() {
  await refreshCatalog(id)
  if (problem.value) {
    issue.value = problem.value
    return
  }
  if (!assets.value.some((a) => a.rel_path === model.rel_path)) {
    issue.value = '原位置已无此模型，请关闭详情核对目标目录'
    return
  }
  await refresh()
  if (!error.value) {
    const lost = queue.value.find((item) => item.phase === 'unknown')
    if (lost) {
      // Presence is enough to avoid a duplicate. The response was lost, so
      // we cannot attribute a matching image to this particular request.
      try {
        const digest = await crypto.subtle.digest(
          'SHA-256',
          await lost.file.arrayBuffer(),
        )
        const hash = Array.from(new Uint8Array(digest), (v) =>
          v.toString(16).padStart(2, '0'),
        ).join('')
        const found = items.value.findIndex((p) => p.image_id === hash)
        if (found >= 0) {
          index.value = found
          if (ordinal.value < 0) all.value = true
          lost.bind?.(items.value[found])
          lost.phase = 'done'
          lost.status = '已核对 · 图集中已有相同内容'
        } else {
          lost.phase = 'failed'
          lost.status = '已核对 · 未找到此图，可手动重试'
        }
      } catch {
        lost.phase = 'skipped'
        lost.status = '无法核对，已跳过。请检查图集再决定是否重新添加'
      }
    }
    issue.value = ''
    uncertain.value = false
  }
}
let pending: (() => void) | undefined
function guard(action: () => void) {
  if (writing.value) return
  if (editor.value?.dirty) {
    pending = action
    confirm.value = true
  } else action()
}
function lookup(target: Asset | string) {
  if (typeof target !== 'string' && target.rel_path === model.rel_path) {
    viewer.value = false
    return
  }
  // Keep the viewer mounted under the confirmation. Closing it while
  // mounting another dialog would send its history back event to that dialog.
  guard(() => {
    viewer.value = false
    emit('lookup', target)
  })
}
function close() {
  if (active.value) return cancel()
  if (saving.value) return
  if (choice.value) return leaveCostume()
  stopZoom()
  guard(() => {
    const img = hero.value
    let shot: ReturnType<typeof capture>
    if (
      !scopeUncertain.value &&
      validOrigin() &&
      coverUrl.value &&
      !error.value
    ) {
      if (
        img &&
        picture.value &&
        img.getAttribute('src') === photo(picture.value.url, id)
      ) {
        shot =
          currentFlight(coverUrl.value) ??
          capture(img, coverUrl.value, 'contain', true)
      }
      if (!shot && pendingCover.value && slot.value && origin) {
        shot =
          currentFlight(coverUrl.value) ??
          capturePendingHero(slot.value, origin, coverUrl.value)
      }
    }
    emit('close', index.value, shot)
  })
}
function keepEditing() {
  viewer.value = false
  confirm.value = false
  pending = undefined
}
function proceed(save = false) {
  viewer.value = false
  confirm.value = false
  const action = pending
  pending = undefined
  if (scopeUncertain.value) {
    if (!save) editor.value?.cancel()
    return
  }
  if (save) {
    nextTick(() => {
      pending = action
      editor.value?.save()
      pending = undefined
    })
  } else {
    editor.value?.cancel()
    action?.()
  }
}
async function refresh(identity?: string, filename?: string) {
  if (scopeUncertain.value) return
  const first = !data.value && !swapping.value
  const snap = await load(async () => {
    const s = await request<Snapshot>(
      'previews?' +
        new URLSearchParams({ path: target.path, name: target.lora_name }),
      id,
    )
    if (s.library_id !== id || s.rel_path !== model.rel_path)
      throw new Failure(409, 'Library changed')
    // Resolve the initial range before publishing the first frame of the hero.
    if (first) {
      const name = s.items[index.value]?.filename
      all.value =
        !!name &&
        !!readCostumes(s.config.costumes, s.items)?.some((row) =>
          row.previews.includes(name),
        )
    }
    return s
  })
  if (!snap) return
  const i = snap.items.findIndex((p) =>
    identity ? p.image_id === identity : p.filename === filename,
  )
  index.value =
    i >= 0 ? i : Math.max(0, Math.min(snap.items.length - 1, index.value))
  if (ordinal.value < 0 && snap.items.length) all.value = true
}
async function write(action: () => Promise<void>) {
  if (scopeUncertain.value || locked.value || uncertain.value) return
  notice.value = undefined
  writing.value = true
  issue.value = ''
  try {
    await action()
  } catch (e) {
    if (scopeUncertain.value || libraryChanged(e)) return
    const conflict =
      e instanceof Failure && e.message === 'Config field changed'
    issue.value = conflict ? '' : message(e)
    if (!(e instanceof Failure) || e.status >= 500) uncertain.value = true
    if (editor.value?.managing !== undefined && issue.value) {
      if (e instanceof Failure && e.message === 'Costume preview changed')
        issue.value = '服装图已变化，草稿已保留。请解绑后重新选图'
      if (e instanceof Failure && e.status === 422) {
        issue.value = '操作失败，草稿已保留。请核对图集与服装信息'
        await refresh()
      }
    }
    if (e instanceof Failure && [409, 404].includes(e.status)) {
      if (
        e.message.startsWith('Preview changed') ||
        e.message.startsWith('Preview no longer')
      ) {
        issue.value = '预览已变化，已取消操作。请核对后重新确认'
      }
      await refresh()
      if (!error.value) await refreshCatalog(id)
      if (conflict) editor.value?.showConflict()
    }
  } finally {
    writing.value = false
    if (issue.value || error.value)
      nextTick(() => (alertBox.value ?? readError.value)?.focus())
  }
}
function applySnapshotToAsset(asset: Asset, snap: Snapshot): Asset {
  const nextConfig = snap.config
  const explicitBase =
    typeof nextConfig.base_model === 'string' && nextConfig.base_model
  const baseMeta = explicitBase
    ? {
        base_model: nextConfig.base_model!,
        confidence: 1,
        model_info: ['sidecar.base_model'],
      }
    : asset.automatic
  const modelInfo = nextConfig.works_in_illustrious
    ? [...baseMeta.model_info, 'SDXL-Illustrious']
    : baseMeta.model_info
  return {
    ...asset,
    config: nextConfig,
    has_config: snap.has_config,
    metadata: {
      ...asset.metadata,
      base_model: baseMeta.base_model,
      confidence: baseMeta.confidence,
      model_info: modelInfo,
    },
    covers: snap.items.map((p) => p.url.split('&image_id=')[0]),
  }
}
async function syncCatalog() {
  // Always record the confirmed snapshot locally with its authoritative
  // mutation_seq so a late scan batch/completion generated earlier can never
  // overwrite this confirmed edit or preview change.
  const beforeCover = coverVersion(model.rel_path)
  const seq = Math.max(data.value?.mutation_seq ?? 0, latestMutationSeq())
  if (data.value) {
    const snap = data.value
    patchAsset(
      model.rel_path,
      (asset) => applySnapshotToAsset(asset, snap),
      seq,
    )
    if (scanState.active) {
      bumpCoverVersion(model.rel_path)
      return
    }
  }
  await refreshCatalog(id, seq > 0 ? seq : undefined)
  if (coverVersion(model.rel_path) === beforeCover) {
    bumpCoverVersion(model.rel_path)
  }
}
async function reloadPictures(identity?: string, filename?: string) {
  await refresh(identity, filename)
  await syncCatalog()
  if (problem.value) issue.value = problem.value
}
function remove() {
  const p = deletion.value!
  deletion.value = undefined
  write(async () => {
    await request(
      'preview',
      id,
      {
        rel_path: model.rel_path,
        filename: p.filename,
        confirmation: p.confirmation,
      },
      'DELETE',
    )
    await reloadPictures()
  })
}
function swap() {
  const p = picture.value!
  write(async () => {
    await request('swap-preview', id, {
      ...target,
      preview_index: index.value,
      confirmation: p.confirmation,
    })
    swapping.value = items.value
    try {
      await refresh(p.image_id)
    } finally {
      swapping.value = undefined
      if (ordinal.value < 0 && items.value.length) all.value = true
    }
    await syncCatalog()
    if (problem.value) issue.value = problem.value
  })
}
function upload(
  files?: FileList | null,
  phase: 'waiting' | 'failed' = 'waiting',
  bind?: (binding: PreviewBinding) => void,
) {
  dragging.value = false
  if (scopeUncertain.value || locked.value || uncertain.value) return
  if (files)
    queue.value = Array.from(files, (f) => ({
      key: Symbol(),
      file: f,
      bind,
      status: '等待',
      phase: 'waiting',
    }))
  if (file.value) file.value.value = ''
  write(async () => {
    let last: string | undefined
    for (const item of queue.value) {
      if (scopeUncertain.value) return
      if (item.phase !== phase) continue
      const form = new FormData()
      form.append('path', target.path)
      form.append('lora_name', target.lora_name)
      form.append('file', item.file)
      item.status = '上传中'
      item.phase = 'sending'
      try {
        const uploaded = await request<PreviewBinding>(
          'upload-preview',
          id,
          form,
        )
        if (scopeUncertain.value) return
        last = uploaded.filename
        item.bind?.(uploaded)
        item.phase = 'done'
        item.status = '完成'
      } catch (e) {
        if (scopeUncertain.value || libraryChanged(e)) return
        item.status = message(e)
        item.phase =
          e instanceof Failure && e.status < 500 ? 'failed' : 'unknown'
        if (item.phase === 'unknown') {
          uncertain.value = true
          issue.value = item.status
          break
        }
      }
    }
    if (last) await reloadPictures(undefined, last)
  })
}
function save(
  config: Config,
  expected: Record<string, unknown>,
  preview_versions?: Record<string, string>,
) {
  const action = pending
  pending = undefined
  write(async () => {
    await request('update-config', id, {
      ...target,
      config,
      expected,
      preview_versions,
    })
    await refresh()
    if (!data.value) uncertain.value = true
    await syncCatalog()
    if (problem.value) issue.value = problem.value
    if (!data.value || problem.value) return
    editor.value?.saved()
    if (action) action()
  })
}
function move() {
  write(async () => {
    await request('move-lora', id, {
      sourcePath: target.path,
      targetPath: destination.value,
      loraName: target.lora_name,
    })
    dropAssetPatch(model.rel_path)
    moving.value = false
    const moveSeq = latestMutationSeq()
    await refreshCatalog(id, moveSeq > 0 ? moveSeq : undefined)
    if (scopeUncertain.value) return
    if (problem.value) {
      uncertain.value = true
      issue.value = '已移动，请重新扫描核对位置'
      return
    }
    if (!props.repair) {
      reset()
      filters.folder = destination.value
    }
    notify('已移至 ' + (destination.value || '/'))
    emit('close', 0)
  })
}
function step(d: number) {
  if (saving.value) return
  if (outfit.value) {
    const list = available.value
    if (list.length)
      preview.value =
        list[(list.indexOf(preview.value) + d + list.length) % list.length]
    return
  }
  if (!locked.value && visible.value.length)
    index.value = items.value.indexOf(
      visible.value[
        (ordinal.value + d + visible.value.length) % visible.value.length
      ],
    )
}
function key(e: KeyboardEvent) {
  if (saving.value || active.value) return
  if (
    scopeUncertain.value ||
    viewer.value ||
    moving.value ||
    deletion.value ||
    confirm.value ||
    e.isComposing ||
    (e.target as Element).closest('input,textarea,select')
  )
    return
  // Repeated native dialog cancel events may be non-cancelable. Consume
  // Escape before the browser closes the shared dialog under the costume.
  if (choice.value && e.key === 'Escape') {
    e.preventDefault()
    leaveCostume()
    return
  }
  if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
    e.preventDefault()
    step(e.key === 'ArrowLeft' ? -1 : 1)
  }
}
function unload(e: BeforeUnloadEvent) {
  if (editor.value?.dirty || writing.value) {
    e.preventDefault()
    e.returnValue = true
  }
}
// The gallery uses a revision URL while the hero verifies an image digest.
// Warm the exact card resource on step, so restore never waits on the network.
watch(picture, (_, old, onCleanup) => {
  if (origin && coverUrl.value && coverUrl.value !== initialUrl) {
    const returningCover = new Image()
    returningCover.src = coverUrl.value
    onCleanup(() => {
      if (!returningCover.complete) returningCover.removeAttribute('src')
    })
  }
  if (old || coverUrl.value !== initialUrl) {
    waitingForHero.value = false
    stopFlight()
  }
  // scrollIntoView would also scroll the dialog while its shell expands.
  nextTick(() => {
    const row = strip.value
    const active = row?.querySelector<HTMLElement>('.on')
    if (!row || !active) return
    const left = active.offsetLeft - 4,
      right = left + active.offsetWidth + 8
    if (left < row.scrollLeft) row.scrollLeft = left
    else if (right > row.scrollLeft + row.clientWidth)
      row.scrollLeft = right - row.clientWidth
  })
})
// The first successful snapshot may arrive through Retry. Subsequent
// refreshes must never restart an active diagnostics draft.
watch(
  data,
  (snapshot) => {
    if (snapshot && (props.repair === 'trigger' || props.repair === 'note'))
      editor.value?.edit(props.repair)
  },
  { once: true, flush: 'post' },
)
onMounted(async () => {
  window.addEventListener('beforeunload', unload)
  window.addEventListener('resize', stopZoom)
  const pending = refresh()
  // Layer.showModal runs in the parent mount hook. Never wait for I/O here.
  await nextTick()
  if (
    !scopeUncertain.value &&
    validOrigin(true) &&
    slot.value &&
    initialUrl === coverUrl.value &&
    slot.value.closest('dialog')?.open
  ) {
    flight.fly(props.origin?.shot, slot.value, detailDuration)
  }
  await pending
  if (!picture.value) flight.stop()
  if (props.repair === 'preview') addPreview.value?.focus()
})
onBeforeUnmount(() => {
  stopZoom()
  window.removeEventListener('resize', stopZoom)
  window.removeEventListener('beforeunload', unload)
})
defineExpose({ close, key })
</script>
<template>
  <div
    class="detail-content"
    :class="{ 'viewing-costume': outfit, arranging: active }"
    @pointerdown.capture="stopZoom"
  >
    <div class="head" :class="{ 'model-head': !outfit }">
      <div class="row">
        <button
          v-if="outfit"
          ref="back"
          aria-label="返回"
          title="返回"
          @click="close"
        >
          <ChevronLeft />
        </button>
        <h2>
          {{ model.base_name
          }}<template v-if="outfit"> / {{ outfit.name || '未命名' }}</template>
        </h2>
        <Badge v-if="!outfit" plain :name="current.metadata.base_model" />
        <small v-if="!outfit && !current.metadata.confidence">待核对</small>
      </div>
      <strong
        v-if="editor?.editing || editor?.managing !== undefined"
        class="edit-status"
      >
        {{ editor.dirty ? '未保存' : editor.editing ? '编辑信息' : '管理服装' }}
      </strong>
      <details v-else-if="!outfit">
        <summary>文件路径</summary>
        <code>{{ model.rel_path }}</code>
      </details>
    </div>
    <button
      v-if="!outfit"
      class="close-detail"
      autofocus
      title="关闭详情"
      :disabled="writing || saving"
      @click="close"
    >
      <X />
    </button>
    <button
      v-if="!scopeUncertain && uncertain && !moving"
      :disabled="locked"
      @click="reconcile"
    >
      刷新核对
    </button>
    <div
      v-if="scopeUncertain || (issue && !moving)"
      ref="alertBox"
      tabindex="-1"
      class="danger"
      role="alert"
    >
      {{
        scopeUncertain
          ? '其他窗口已切换目录，无法保存。请复制草稿后取消修改。'
          : issue
      }}
    </div>
    <div
      v-if="error && !scopeUncertain"
      ref="readError"
      tabindex="-1"
      class="danger"
    >
      {{ error }}
      <button :disabled="locked" @click="uncertain ? reconcile() : refresh()">
        重试
      </button>
    </div>
    <Editor
      ref="editor"
      :costumes="costumes"
      :choice="choice?.index"
      v-model:preview="preview"
      @open="openCostume"
      @leave="leaveCostume(true)"
      :asset="current"
      :ready="!!data && !scopeUncertain"
      :pictures="items"
      @upload="(files, bind) => upload(files, 'waiting', bind)"
      :locked="scopeUncertain ? writing : locked || (uncertain && !!data)"
      @save="save"
      v-slot="{ editing, managing }"
    >
      <div
        v-if="!scopeUncertain"
        v-show="!managing"
        :class="{ drop: dragging, 'edit-previews': editing }"
        @dragover.prevent="
          dragging =
            !!$event.dataTransfer?.types.includes('Files') &&
            !active &&
            !outfit &&
            !locked &&
            !uncertain
        "
        @dragleave="
          !($event.currentTarget as HTMLElement).contains(
            $event.relatedTarget as Node | null,
          ) && (dragging = false)
        "
        @drop.prevent="
          !active &&
          !outfit &&
          $event.dataTransfer?.types.includes('Files') &&
          upload($event.dataTransfer.files)
        "
      >
        <button
          ref="slot"
          class="hero"
          :data-grab="
            canDrag && shown ? '点击看大图 · 拖到服装封面' : undefined
          "
          @pointerdown="down($event, shown, choice?.index ?? null)"
          :data-pending-hero="pendingCover ? true : undefined"
          :disabled="
            locked ||
            uncertain ||
            !data ||
            ((!!outfit || !!items.length) && !shown)
          "
          :title="shown ? '查看大图' : !outfit && data ? '添加预览' : undefined"
          @click="shown ? (stopZoom(), (viewer = true)) : file?.click()"
        >
          <span v-if="editing && shown">查看大图 · {{ shown.filename }}</span>
          <img
            v-if="shown"
            :key="shown.url"
            ref="hero"
            draggable="false"
            :src="photo(shown.url, id)"
            :alt="shown.filename"
            @error="imageFailed"
            @load="waitingForHero = false"
          />
          <template v-else-if="outfit">{{
            outfit.previews.length
              ? '预览缺失 · 请在管理服装中解绑'
              : '未绑定预览'
          }}</template>
          <template v-else-if="items.length">已全部归类</template>
          <template v-else>
            {{
              loading
                ? '正在读取预览'
                : error
                  ? '预览未读取，请重试'
                  : '暂无预览 · 点击添加'
            }}
          </template>
          <canvas v-if="pendingCover" v-pending-cover aria-hidden="true" />
        </button>
        <div v-show="!outfit">
          <div class="row" v-if="picture" v-show="!editing">
            <button
              title="上一张"
              :disabled="locked || uncertain"
              @click="step(-1)"
            >
              <ChevronLeft />
            </button>
            <div ref="strip" class="strip thumbnails">
              <TransitionGroup :key="Number(all)" :css="false" name="swap">
                <button
                  v-for="{ p, key, full } in thumbnails"
                  :key="key"
                  :aria-pressed="index === full"
                  :disabled="locked || uncertain"
                  :class="{ on: index === full }"
                  :title="p.filename"
                  :data-preview-key="
                    JSON.stringify([null, p.filename, p.image_id])
                  "
                  @click="index = full"
                  :data-grab="
                    canDrag
                      ? p.filename + ' · 点击切图 · 拖到服装封面'
                      : undefined
                  "
                  @pointerdown="down($event, p, null)"
                >
                  <img
                    :src="photo(p.url, id)"
                    :alt="p.filename"
                    loading="lazy"
                    draggable="false"
                  />
                  <small v-if="!full">主图</small
                  ><span
                    v-if="index === full"
                    class="thumbnail-ring"
                    aria-hidden="true"
                  /></button
              ></TransitionGroup>
            </div>
            <button
              title="下一张"
              :disabled="locked || uncertain"
              @click="step(1)"
            >
              <ChevronRight />
            </button>
          </div>
          <div
            v-if="costumes?.length && items.length && !editing"
            class="row preview-range"
          >
            <button
              :disabled="locked"
              :aria-pressed="!all"
              @click="range(false)"
            >
              未归类
            </button>
            <button :disabled="locked" :aria-pressed="all" @click="range(true)">
              全部
            </button>
            <span v-if="picture">{{ ordinal + 1 }} / {{ visible.length }}</span>
            <small v-if="all && owners" :title="owners">{{ owners }}</small>
            <div v-if="active?.source === null" class="transfer-hint">
              {{ hint }}
            </div>
          </div>
          <div class="row wrap">
            <button
              ref="addPreview"
              :disabled="locked || uncertain"
              @click="file?.click()"
            >
              <ImagePlus />
              添加预览
            </button>
            <input
              type="file"
              ref="file"
              multiple
              hidden
              accept="image/png,image/webp"
              @change="upload(file?.files)"
            />
            <template v-if="picture">
              <span
                v-if="!costumes?.length || editing"
                :style="{
                  minWidth: String(items.length).length * 2 + 3 + 'ch',
                }"
                >{{ ordinal + 1 }} / {{ visible.length }}</span
              >
              <span class="main-action">
                <button
                  v-if="index"
                  :disabled="locked || uncertain || managing"
                  @click="swap"
                >
                  设为主图
                </button>
                <small v-else>主图</small>
              </span>
              <button
                title="删除预览"
                :disabled="locked || uncertain || managing"
                @click="deletion = { ...picture }"
              >
                <Trash2 />
              </button>
            </template>
          </div>
          <small v-if="dragging">拖入 PNG / WebP · {{ model.base_name }}</small>
        </div>
      </div>
      <div v-show="!outfit">
        <p
          v-for="item in queue"
          :key="item.key"
          class="upload-slot"
          :data-phase="item.phase"
        >
          {{ item.file.name }} ·
          <span role="status"
            ><Check
              v-if="item.phase === 'done'"
              aria-hidden="true"
              class="confirmed"
            />{{ item.status }}</span
          >
        </p>
        <button
          v-if="
            !uncertain && !locked && queue.some((i) => i.phase === 'waiting')
          "
          @click="upload()"
        >
          继续上传剩余文件
        </button>
        <button
          v-if="queue.some((i) => i.phase === 'failed')"
          :disabled="locked || uncertain"
          @click="upload(null, 'failed')"
        >
          重试失败文件
        </button>
      </div>
    </Editor>
    <button
      v-show="!outfit && !scopeUncertain"
      :disabled="!data || locked || uncertain"
      @click="
        guard(() => {
          issue = ''
          moving = true
        })
      "
    >
      <FolderInput />
      移动到
    </button>
    <details ref="details" v-show="!outfit && !scopeUncertain">
      <summary @click.prevent="toggleTraining" :aria-expanded="training">
        训练详情
      </summary>
      <Transition
        name="reveal"
        @before-leave="(el) => ((el as HTMLElement).inert = true)"
        @after-leave="finishCollapse"
        ><div v-if="training">
          <p>大小 · {{ model.file_size }} B</p>
          <p>修改 · {{ new Date(model.mtime_ns / 1e6).toLocaleString() }}</p>
          <p v-for="(value, k) in current.metadata" :key="k">
            {{ k }} · {{ value ?? '未提供' }}
          </p>
        </div></Transition
      >
    </details>
    <div ref="tooltip" class="grab-tip" aria-hidden="true" />
    <img
      ref="ghost"
      class="preview-ghost"
      :src="active ? photo(active.picture.url, id) : undefined"
      alt=""
      draggable="false"
    />
    <div v-if="active && active.source !== null" class="transfer-hint">
      {{ hint }}
    </div>
    <TransferReceipt
      v-else-if="!active && notice && !scopeUncertain"
      :notice="notice"
      @dismiss="dismissNotice"
    />
    <Layer v-if="deletion" label="确认删除" @close="deletion = undefined">
      <h2>删除这张本地预览图？</h2>
      <img class="sample" :src="photo(deletion.url, id)" alt="待删除" />
      <p>{{ index === 0 ? '主图' : '预览' }} · {{ deletion.filename }}</p>
      <p>不会删除 LoRA 模型。删除后无法撤销。</p>
      <button autofocus @click="deletion = undefined">取消</button>
      <button class="danger" @click="remove">确认删除</button>
    </Layer>
    <Layer v-if="confirm" label="未保存" @close="keepEditing">
      <h2>有未保存的修改</h2>
      <button autofocus @click="keepEditing">继续编辑</button>
      <button
        :disabled="scopeUncertain || !data || locked || uncertain"
        @click="proceed(true)"
      >
        保存并继续
      </button>
      <button @click="proceed()">放弃修改</button>
    </Layer>
    <Layer v-if="moving" label="移动到" @close="!locked && (moving = false)">
      <h2>移动到</h2>
      <p>
        来源 · {{ model.rel_path }}<br />随模型移动 ·
        {{ items.length }} 张预览{{ current.has_config ? ' · JSON 侧车' : '' }}
      </p>
      <select
        v-model="destination"
        aria-label="目标目录"
        :disabled="locked || uncertain"
      >
        <option v-for="p in folders" :value="p" :key="p">{{ p || '/' }}</option>
      </select>
      <p>目标 · {{ destination || '/' }} · 同名文件不会覆盖</p>
      <p role="alert" class="danger">{{ issue }}</p>
      <button :disabled="locked" @click="moving = false">取消</button>
      <button
        class="primary"
        :disabled="uncertain || locked || destination === target.path"
        @click="move"
      >
        移动到此处
      </button>
    </Layer>
    <Inspector
      v-if="viewer && selectedPicture"
      :picture="selectedPicture"
      :origin="hero || null"
      :flight-key="(!outfit && coverUrl) || hero?.src || selectedPicture.url"
      :index="outfit ? available.indexOf(preview) : ordinal"
      :total="outfit ? available.length : visible.length"
      @lookup="lookup"
      @step="step"
      @pointerdown.capture="protectRetry"
      @close="returnFromViewer"
    />
  </div>
</template>
