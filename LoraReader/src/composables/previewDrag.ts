import {
  computed,
  nextTick,
  onScopeDispose,
  provide,
  ref,
  shallowRef,
  watch,
  type InjectionKey,
} from 'vue'
import type { Picture } from '../api'
import type { Costume } from '../utils/costumes'
import { settleFan, stopFlight } from './motion'

export type Transfer = { picture: Picture; source: number | null }
export const previewDrag: InjectionKey<ReturnType<typeof usePreviewDrag>> =
  Symbol()

export function usePreviewDrag(
  rows: () => Costume[],
  enabled: () => boolean,
  center: () => number,
  hasSavedCover: (i: number) => boolean,
  drop: (item: Transfer, target: number) => void,
) {
  const active = shallowRef<Transfer>()
  const ghost = ref<HTMLImageElement>()
  const tooltip = ref<HTMLElement>()
  let delay = 0
  function hideTip() {
    clearTimeout(delay)
    tooltip.value?.removeAttribute('popover')
  }
  function reveal(e: Event) {
    if (active.value || !(e.target instanceof Element)) return
    const el = e.target.closest<HTMLElement>('[data-grab]')
    if (!el || !tooltip.value?.closest('dialog')?.contains(el)) return
    if (e.type === 'focusin' && !el.matches(':focus-visible')) return
    hideTip()
    const show = () => {
      const tip = tooltip.value
      if (
        !tip ||
        !el.dataset.grab ||
        !canDrag.value ||
        active.value ||
        !el.isConnected
      )
        return
      tip.textContent = el.dataset.grab
      tip.popover = 'manual'
      tip.showPopover()
      const box = el.getBoundingClientRect()
      tip.style.left =
        Math.max(
          8,
          Math.min(
            innerWidth - tip.offsetWidth - 8,
            box.left + (box.width - tip.offsetWidth) / 2,
          ),
        ) + 'px'
      const rail = el.closest('.thumbnails')?.getBoundingClientRect()
      const top = rail
        ? rail.top - tip.offsetHeight - 8
        : box.bottom - tip.offsetHeight - 6
      tip.style.top =
        Math.max(
          8,
          Math.min(
            innerHeight - tip.offsetHeight - 8,
            rail && top < 8 ? rail.bottom + 8 : top,
          ),
        ) + 'px'
    }
    if (e.type === 'focusin') show()
    else delay = window.setTimeout(show, 360)
  }
  const hit = ref<number>()
  const position = ref(0)
  const canDrag = computed(enabled)
  let press:
    | {
        id: number
        x: number
        y: number
        dialog: HTMLDialogElement
        item: Transfer
        focus: HTMLElement | null
      }
    | undefined
  let x = 0,
    y = 0,
    delta = 0,
    last = 0,
    timer = 0
  let arrow: HTMLElement | null = null
  let suppress: number | undefined

  function label(i: number) {
    return i + 1 + ' · ' + (rows()[i].name || '未命名')
  }
  function badge(i: number) {
    const item = active.value
    if (!item || !rows()[i].previews.includes(item.picture.filename)) return ''
    return item.source === null || item.source === i ? '已包含' : '已共享'
  }
  const hint = computed(() => {
    const i = hit.value,
      item = active.value
    if (!item || i === undefined) return '拖到服装封面 · 滚轮换套 · Esc 取消'
    const name = label(i)
    if (badge(i) === '已包含') return name + ' 已包含 · 归属不变'
    if (badge(i)) return name + ' 已有此图 · 仅移出 ' + label(item.source!)
    const action =
      item.source !== null
        ? '从 ' + label(item.source) + ' 移到 '
        : rows().some((r) => r.previews.includes(item.picture.filename))
          ? '保留原归属 · 同时加入 '
          : '松开归入 '
    return action + name + (hasSavedCover(i) ? '' : ' · 设为封面')
  })

  function scroll(n: number) {
    position.value = Math.max(
      0,
      Math.min(rows().length - 1, position.value + n),
    )
    nextTick(locate)
  }
  function hover() {
    if (!arrow) return
    scroll(Number(arrow.dataset.step))
    timer = window.setTimeout(hover, 350)
  }
  function locate() {
    if (!active.value || !press) return
    // Never search through an occluding element for a card underneath.
    const top = document.elementsFromPoint(x, y)[0]
    const inside = top && press.dialog.contains(top) && !top.closest('[inert]')
    const card = inside ? top.closest<HTMLElement>('.fan-card') : null
    hit.value = card ? Number(card.dataset.index) : undefined
    const nav = inside ? top.closest<HTMLElement>('.fan-nav button') : null
    if (nav !== arrow) {
      arrow = nav
      clearTimeout(timer)
      if (nav) timer = window.setTimeout(hover, 420)
    }
    const box = card?.getBoundingClientRect()
    const left = box
      ? box.left > innerWidth - box.right
        ? box.left - 72
        : box.right + 16
      : x > press.x
        ? x - 72
        : x + 16
    const el = ghost.value!
    el.style.transform =
      'translate(' +
      Math.max(0, Math.min(innerWidth - 56, left)) +
      'px,' +
      Math.max(0, Math.min(innerHeight - 68, y - 34)) +
      'px)'
  }
  function wheel(e: WheelEvent) {
    if (!active.value) return
    if (e.ctrlKey) {
      e.stopPropagation()
      return
    }
    e.stopPropagation()
    e.preventDefault()
    const amount = e.deltaY * (e.deltaMode ? 40 : 1)
    if (e.timeStamp - last > 160 || amount * delta < 0) delta = 0
    last = e.timeStamp
    delta += amount
    const steps = Math.trunc(delta / 32)
    delta -= steps * 32
    if (steps) scroll(steps)
  }
  function down(
    e: PointerEvent,
    picture: Picture | undefined,
    source: number | null,
  ) {
    if (
      !picture?.image_id ||
      !canDrag.value ||
      press ||
      e.button !== 0 ||
      !e.isPrimary
    )
      return
    const dialog = (e.currentTarget as HTMLElement).closest('dialog')!
    press = {
      dialog,
      id: e.pointerId,
      x: e.clientX,
      y: e.clientY,
      item: { picture, source },
      focus: document.activeElement as HTMLElement | null,
    }
  }
  function track(e: PointerEvent) {
    const p = press
    if (!p || e.pointerId !== p.id) return
    x = e.clientX
    y = e.clientY
    if (!active.value) {
      if (Math.hypot(x - p.x, y - p.y) <= 6) return
      hideTip()
      suppress = p.id
      if (!p.dialog.open || p.dialog.inert || !e.buttons) return cancel()
      stopFlight()
      const fan = p.dialog.querySelector<HTMLElement>('.costume-fan')
      if (!fan) return cancel()
      settleFan(fan)
      p.dialog.setPointerCapture(p.id)
      position.value = center()
      active.value = p.item
      delta = 0
      ghost.value!.popover = 'manual'
      ghost.value!.showPopover()
      nextTick(locate)
    }
    locate()
  }
  function cancel() {
    const p = press
    press = undefined
    if (p) suppress = p.id
    if (!p || !active.value) return
    active.value = undefined
    hit.value = undefined
    clearTimeout(timer)
    arrow = null
    ghost.value?.removeAttribute('popover')
    if (p.dialog.hasPointerCapture(p.id)) p.dialog.releasePointerCapture(p.id)
    if (p.focus?.isConnected) p.focus.focus({ preventScroll: true })
    else if (p.focus?.matches('.fan-card'))
      nextTick(() =>
        p.dialog
          .querySelector<HTMLElement>('.fan-card[aria-current=true]')
          ?.focus({ preventScroll: true }),
      )
  }
  function interrupted(e: PointerEvent) {
    if (
      e.pointerId === press?.id &&
      (e.type !== 'lostpointercapture' || e.target === press.dialog)
    )
      cancel()
  }
  function up(e: PointerEvent) {
    if (e.pointerId !== press?.id) return
    x = e.clientX
    y = e.clientY
    locate()
    const item = active.value,
      i = hit.value
    if (!item) {
      press = undefined
      return
    }
    cancel()
    if (i !== undefined && canDrag.value) drop(item, i)
  }
  function key(e: KeyboardEvent) {
    if (!press || e.isComposing) return
    if (e.key === 'Escape' || active.value) {
      e.preventDefault()
      e.stopPropagation()
    }
    if (e.key === 'Escape') {
      suppress = press.id
      cancel()
    }
  }
  const controller = new AbortController()
  const capture = { capture: true, signal: controller.signal }
  window.addEventListener('pointerover', reveal, capture)
  window.addEventListener('focusin', reveal, capture)
  for (const name of [
    'pointerout',
    'focusout',
    'scroll',
    'pointerdown',
    'blur',
  ])
    window.addEventListener(name, hideTip, capture)
  window.addEventListener(
    'pointerdown',
    () => {
      suppress = undefined
    },
    capture,
  )
  window.addEventListener('pointermove', track, capture)
  window.addEventListener('pointerup', up, capture)
  window.addEventListener('pointercancel', interrupted, capture)
  window.addEventListener('lostpointercapture', interrupted, capture)
  window.addEventListener(
    'click',
    (e) => {
      if (
        e.detail &&
        suppress !== undefined &&
        (e as PointerEvent).pointerId === suppress
      ) {
        suppress = undefined
        e.stopPropagation()
        e.preventDefault()
      }
    },
    capture,
  )
  window.addEventListener('keydown', key, capture)
  window.addEventListener('blur', cancel, { signal: controller.signal })
  window.addEventListener('resize', cancel, capture)
  window.addEventListener('wheel', wheel, { ...capture, passive: false })
  watch([canDrag, rows], () => {
    hideTip()
    cancel()
  })
  onScopeDispose(() => {
    hideTip()
    cancel()
    controller.abort()
  })
  const context = {
    active,
    position,
    hit,
    down,
    badge,
    hint,
    tooltip,
    ghost,
    canDrag,
    label,
    cancel,
  }
  provide(previewDrag, context)
  return context
}
