import { gsap } from 'gsap'
import {
  nextTick,
  type ObjectDirective,
  getCurrentScope,
  onScopeDispose,
  type EffectScope,
} from 'vue'

const reduced = matchMedia('(prefers-reduced-motion: reduce)')
const active = new Set<gsap.core.Tween>()
const owners = new WeakMap<Element, gsap.core.Tween>()
function interrupt() {
  for (const tween of [...active]) tween.kill()
}
export function canAnimate() {
  return (
    !reduced.matches && !document.documentElement.hasAttribute('data-keyboard')
  )
}
window.addEventListener(
  'keydown',
  () => {
    document.documentElement.setAttribute('data-keyboard', '')
    interrupt()
  },
  true,
)
window.addEventListener(
  'pointerdown',
  () => {
    document.documentElement.removeAttribute('data-keyboard')
  },
  true,
)
reduced.addEventListener('change', () => {
  if (reduced.matches) interrupt()
})

// One disposer per Vue scope, even if a watcher creates many short tweens.
const scopes = new WeakMap<EffectScope, Set<gsap.core.Tween>>()
function scopedTweens() {
  const scope = getCurrentScope()
  if (!scope) return
  const existing = scopes.get(scope)
  if (existing) return existing
  const tweens = new Set<gsap.core.Tween>()
  scopes.set(scope, tweens)
  onScopeDispose(() => {
    for (const tween of tweens) tween.kill()
    scopes.delete(scope)
  })
  return tweens
}

type Hooks = { onCleanup?: () => void; onComplete?: () => void }
// Register before playing. Cancellation always releases presentation resources,
// but must never commit the caller's business action.
function play(el: Element, tween: gsap.core.Tween, hooks: Hooks) {
  const finish = (completed: boolean) => {
    if (!active.delete(tween)) return
    if (owners.get(el) === tween) owners.delete(el)
    hooks.onCleanup?.()
    if (completed) hooks.onComplete?.()
  }
  owners.set(el, tween)
  active.add(tween)
  tween.eventCallback('onInterrupt', () => finish(false))
  tween.eventCallback('onComplete', () => finish(true))
  return tween.play()
}
function clear(el: Element) {
  gsap.set(el, { clearProps: 'transform,opacity,clipPath' })
}
export function motion(
  el: Element,
  from: gsap.TweenVars,
  duration: number,
  hooks: Hooks = {},
) {
  owners.get(el)?.kill()
  if (!canAnimate() || duration <= 0) {
    hooks.onCleanup?.()
    return
  }
  const tweens = scopedTweens()
  const tween = gsap.from(el, {
    ease: 'power3.out',
    ...from,
    duration,
    paused: true,
  })
  tweens?.add(tween)
  return play(el, tween, {
    ...hooks,
    onCleanup: () => {
      tweens?.delete(tween)
      clear(el)
      hooks.onCleanup?.()
    },
  })
}

// Vue owns removal. Settle its pending leave even on a policy change, but
// never run a superseded leave callback against a re-entered surface.
export function leave(element: Element, done: () => void) {
  const el = element as HTMLElement
  owners.get(el)?.kill()
  el.inert = true
  const drawer = el.classList.contains('drawer')
  const panel = el.classList.contains('info')
  if (drawer)
    Object.assign(el.style, {
      display: 'block',
      zIndex: '4',
      pointerEvents: 'none',
    })
  if (panel) el.classList.add('leaving')
  if (!canAnimate()) return done()
  play(
    el,
    gsap.to(el, {
      opacity: 0,
      x: drawer ? 24 : panel ? 12 : 0,
      y: drawer || panel ? 0 : 8,
      duration: drawer ? 0.2 : 0.16,
      ease: 'power3.out',
      paused: true,
    }),
    {
      onCleanup: () => {
        clear(el)
        if (el.inert) done()
      },
    },
  )
}

export function usePlate() {
  let tween: gsap.core.Tween | undefined
  onScopeDispose(() => tween?.kill())
  return (
    plate: HTMLElement,
    button: HTMLElement,
    direct = false,
    duration = 0.16,
  ) => {
    const a = plate.getBoundingClientRect()
    tween?.kill()
    const {
      offsetWidth: w,
      offsetHeight: h,
      offsetLeft: x,
      offsetTop: y,
    } = button
    Object.assign(plate.style, {
      width: w + 'px',
      height: h + 'px',
      left: x + 'px',
      top: y + 'px',
    })
    const b = plate.getBoundingClientRect()
    if (
      !direct &&
      a.width &&
      b.width &&
      (a.x !== b.x || a.y !== b.y || a.width !== b.width)
    )
      tween = motion(
        plate,
        {
          x: a.x - b.x,
          y: a.y - b.y,
          scaleX: a.width / b.width,
          ease: 'power2.inOut',
        },
        duration,
      )
  }
}

// The plate is a sibling, so only its background stretches. Resize changes
// (including wrapped controls) are layout corrections, not selections.
export function useSelection(
  selector: string,
): ObjectDirective<HTMLElement, unknown> {
  const move = usePlate()
  let previous: HTMLElement | undefined
  let observer: ResizeObserver
  function place(root: HTMLElement, direct = false) {
    const plate = root.querySelector<HTMLElement>(':scope > .plate')!
    const target = root.querySelector<HTMLElement>(selector)
    plate.hidden = !target
    if (target) {
      const same = target === previous
      const far =
        previous && Math.abs(previous.offsetTop - target.offsetTop) > 144
      move(
        plate,
        target,
        direct ||
          root.matches('[data-snap]') ||
          !previous ||
          !!far ||
          previous.matches('.settings') !== target.matches('.settings'),
        same && root.matches('aside')
          ? root.matches('.open')
            ? 0.22
            : 0.18
          : 0.16,
      )
    }
    previous = target ?? undefined
  }
  return {
    mounted(root) {
      place(root, true)
      let width = root.clientWidth,
        height = root.clientHeight
      observer = new ResizeObserver(() => {
        if (
          !root.matches('aside') &&
          width === root.clientWidth &&
          height === root.clientHeight
        )
          return
        height = root.clientHeight
        width = root.clientWidth
        // A user collapse is already animating to this width. A breakpoint
        // changes the button dimensions independently of Vue.
        const plate = root.querySelector<HTMLElement>(':scope > .plate')
        if (
          !root.matches('aside') ||
          plate?.offsetWidth !== previous?.offsetWidth ||
          plate?.offsetHeight !== previous?.offsetHeight ||
          plate?.offsetTop !== previous?.offsetTop
        )
          place(root, true)
      })
      observer.observe(root)
      if (root.matches('aside'))
        for (const button of root.querySelectorAll(':scope > button'))
          observer.observe(button)
    },
    updated(root, binding) {
      if (binding.value !== binding.oldValue) place(root)
    },
    unmounted() {
      observer.disconnect()
    },
  }
}

// Save keyed nodes before Vue patches a list. Absolute exits no longer
// participate in layout, including in a bottom-anchored notification stack.
const positions = new WeakMap<HTMLElement, DOMRect>()
export const vReflow: ObjectDirective<HTMLElement, unknown> = {
  beforeUpdate(root, binding) {
    if (binding.value === binding.oldValue || !canAnimate()) return
    for (const el of root.querySelectorAll<HTMLElement>(
      ':scope > [data-shift]:not([inert])',
    ))
      positions.set(el, el.getBoundingClientRect())
  },
  updated(root, binding) {
    if (binding.value === binding.oldValue) return
    const moves: [HTMLElement, number][] = []
    for (const el of root.querySelectorAll<HTMLElement>(
      ':scope > [data-shift]:not([inert])',
    )) {
      const before = positions.get(el)
      positions.delete(el)
      if (!before) continue
      owners.get(el)?.kill()
      const after = el.getBoundingClientRect()
      if (
        after.height &&
        after.top !== before.top &&
        after.bottom > 0 &&
        after.top < innerHeight
      )
        moves.push([el, before.top - after.top])
    }
    for (const [el, y] of moves) motion(el, { y, ease: 'power2.inOut' }, 0.16)
  },
}
export function exitAt(y: number, duration: number, scale = 1) {
  return (element: Element, done: () => void) => {
    const el = element as HTMLElement
    el.inert = true
    const box = positions.get(el)
    // A quick dismissal starts at the currently rendered entrance frame.
    const style =
      !box && owners.has(el)
        ? { transform: el.style.transform, opacity: el.style.opacity }
        : undefined
    owners.get(el)?.kill()
    if (style) Object.assign(el.style, style)
    if (!canAnimate()) return done()
    if (box && (!box.height || box.bottom < 0 || box.top > innerHeight))
      return done()
    if (box)
      Object.assign(el.style, {
        position: 'fixed',
        left: box.left + 'px',
        top: box.top + 'px',
        width: box.width + 'px',
      })
    play(
      el,
      gsap.to(el, {
        y,
        scale,
        opacity: 0,
        duration,
        ease: 'power3.out',
        paused: true,
      }),
      { onCleanup: done },
    )
  }
}

// Pass the rendered digit spans in display order, after committing the value.
export function rollDigits(
  digits: Iterable<HTMLElement>,
  previous: string,
  next: string,
  direct = false,
) {
  const old = previous.padStart(next.length).slice(-next.length)
  const yPercent = Number(next) > Number(previous) ? 100 : -100
  const tweens: gsap.core.Tween[] = []
  Array.from(digits).forEach((el, i) => {
    owners.get(el)?.kill()
    if (direct || old[i] === next[i] || !/\d/.test(next[i] ?? '')) return
    const tween = motion(el, { yPercent }, 0.14)
    if (tween) tweens.push(tween)
  })
  return () => tweens.forEach((t) => t.kill())
}

type Fit = 'cover' | 'contain'
type Box = {
  left: number
  top: number
  width: number
  height: number
  dx?: number
  dy?: number
}
function clipped(el: Element, box: DOMRect): Box {
  // A nested viewer is a separate top-layer dialog. Only its own canvas
  // clips the zoomed image, never the model detail underneath it.
  const dialog = el.closest('dialog')
  const scroll = dialog?.matches('.model-detail')
    ? dialog
    : (el.closest<HTMLElement>('.canvas') ??
      el.closest<HTMLElement>('.grid')?.closest<HTMLElement>('.scroll'))
  if (!scroll) return box
  const view = bounds(scroll)
  const left = Math.max(view.left, box.left),
    top = Math.max(view.top, box.top)
  const width = Math.max(0, Math.min(view.right, box.right) - left)
  const height = Math.max(0, Math.min(view.bottom, box.bottom) - top)
  return {
    left,
    top,
    width,
    height,
    dx: box.left - left + (box.width - width) / 2,
    dy: box.top - top + (box.height - height) / 2,
  }
}
function fit(
  box: Pick<Box, 'width' | 'height'>,
  img: HTMLImageElement,
  mode: Fit,
) {
  return (mode === 'cover' ? Math.max : Math.min)(
    box.width / img.naturalWidth,
    box.height / img.naturalHeight,
  )
}
function mix(a: number, b: number, t: number) {
  return a + (b - a) * t
}
// Scale an overflow window and counter-scale its image. Their product stays
// uniform, including during a cover/contain change, without painting clip-path.
function morph(
  frame: HTMLElement,
  img: HTMLImageElement,
  a: Box,
  b: Box,
  start: number,
  end: number,
  t: number,
  natural = img,
) {
  const sx = mix(a.width / b.width, 1, t),
    sy = mix(a.height / b.height, 1, t)
  frame.style.transform =
    'translate(' +
    (a.left - b.left) * (1 - t) +
    'px,' +
    (a.top - b.top) * (1 - t) +
    'px) scale(' +
    sx +
    ',' +
    sy +
    ')'
  // object-fit: cover would discard pixels before the transform. Restore
  // natural proportions inside the moving crop, even at a clipped scroll edge.
  const scale = mix(start, end, t)
  const x = mix(a.dx ?? 0, b.dx ?? 0, t) / sx,
    y = mix(a.dy ?? 0, b.dy ?? 0, t) / sy
  const w = (natural.naturalWidth * scale) / (b.width * sx),
    h = (natural.naturalHeight * scale) / (b.height * sy)
  img.style.transform =
    'translate(' + x + 'px,' + y + 'px) scale(' + w + ',' + h + ')'
}
function animate(
  el: HTMLElement,
  duration: number,
  ease: string,
  draw: (t: number) => void,
  cleanup: () => void,
) {
  const state = { t: 0 }
  draw(0)
  return play(
    el,
    gsap.to(state, {
      t: 1,
      duration,
      ease,
      paused: true,
      onUpdate: () => draw(state.t),
    }),
    { onCleanup: cleanup },
  )
}

type Shot = { image: HTMLImageElement; box: Box; scale: number; key: string }
let flying:
  | {
      frame: HTMLElement
      image: HTMLImageElement
      key: string
      naturalWidth: number
      source: HTMLImageElement
      tween: gsap.core.Tween
    }
  | undefined
export function stopFlight() {
  flying?.tween.kill()
}
window.addEventListener('resize', stopFlight)
// A new destination can mount before its own image finishes loading.
export function currentFlight(key: string): Shot | undefined {
  if (!canAnimate() || flying?.key !== key) return
  const { frame, image, source, naturalWidth } = flying
  const box = frame.getBoundingClientRect(),
    img = image.getBoundingClientRect()
  return {
    image: source,
    key,
    box: {
      left: box.left,
      top: box.top,
      width: box.width,
      height: box.height,
      dx: img.left - box.left + (img.width - box.width) / 2,
      dy: img.top - box.top + (img.height - box.height) / 2,
    },
    scale: img.width / naturalWidth,
  }
}
export function capture(
  image: HTMLImageElement | null | undefined,
  key: string,
  fromFit: Fit = 'contain',
): Shot | undefined {
  if (!canAnimate() || !image?.isConnected) return
  const bitmap = image.getBoundingClientRect()
  const moving =
    image.style.objectFit === 'fill' ? image.closest('.cover') : null
  const box = moving ? moving.getBoundingClientRect() : bitmap
  const visible = clipped(image, box)
  if (!visible.width || !visible.height) return
  const current = currentFlight(key)
  if (current) return current
  if (!image.complete || !image.naturalWidth || image.currentSrc !== image.src)
    return
  const scale = moving
    ? bitmap.width / image.naturalWidth
    : fit(box, image, fromFit)
  // A contain box can intersect the scrollport only in its letterbox.
  if (
    Math.abs(visible.dy ?? 0) * 2 >=
      visible.height + image.naturalHeight * scale ||
    Math.abs(visible.dx ?? 0) * 2 >= visible.width + image.naturalWidth * scale
  )
    return
  return { image, key, box: visible, scale }
}
export function useFlight() {
  let own: gsap.core.Tween | undefined
  const stop = () => own?.kill()
  onScopeDispose(stop)
  function fly(
    shot: Shot | undefined,
    to: HTMLElement | null | undefined,
    duration: number,
    toFit: Fit = 'contain',
  ) {
    stopFlight()
    if (!shot || !to?.isConnected || !canAnimate()) return
    const full = to.getBoundingClientRect()
    if (to.classList.contains('hero')) {
      full.x += to.clientLeft
      full.y += to.clientTop
      full.width = to.clientWidth
      full.height = to.clientHeight
    }
    const b = clipped(to, full)
    if (!b.width || !b.height || b.top + b.height <= 0 || b.top >= innerHeight)
      return
    const frame = document.createElement('div')
    const image = new Image()
    image.setAttribute('aria-hidden', 'true')
    image.style.pointerEvents = 'none'
    image.src = shot.image.src
    image.style.objectFit = 'fill'
    frame.className = 'image-flight'
    frame.setAttribute('aria-hidden', 'true')
    Object.assign(frame.style, {
      width: b.width + 'px',
      height: b.height + 'px',
      left: b.left + 'px',
      top: b.top + 'px',
    })
    frame.append(image)
    if (typeof frame.showPopover === 'function') {
      frame.popover = 'manual'
      document.body.append(frame)
      frame.showPopover()
    } else (to.closest('dialog') ?? document.body).append(frame)
    to.classList.add('flight-target')
    const end = fit(full, shot.image, toFit)
    const scroll = to.closest('.scroll,.drawer')
    const startTop = scroll?.scrollTop
    const onScroll = () => {
      if (scroll?.scrollTop !== startTop) stop()
    }
    scroll?.addEventListener('scroll', onScroll)
    own = animate(
      frame,
      duration,
      'power3.out',
      (t) => morph(frame, image, shot.box, b, shot.scale, end, t, shot.image),
      () => {
        scroll?.removeEventListener('scroll', onScroll)
        frame.remove()
        to.classList.remove('flight-target')
        if (flying?.frame === frame) flying = undefined
      },
    )
    flying = {
      frame,
      image,
      key: shot.key,
      naturalWidth: shot.image.naturalWidth,
      source: shot.image,
      tween: own,
    }
  }
  return { fly, stop }
}

function bounds(scroll: HTMLElement) {
  const s = scroll.getBoundingClientRect()
  const top = Math.max(
    0,
    s.top,
    scroll.querySelector('header')?.getBoundingClientRect().bottom ?? 0,
  )
  return {
    top,
    bottom: Math.min(s.bottom, innerHeight),
    left: Math.max(s.left, 0),
    right: Math.min(s.right, innerWidth),
  }
}
export function inView(
  el: Element,
  scroll: HTMLElement,
  view = bounds(scroll),
) {
  const r = el.getBoundingClientRect()
  return (
    el.isConnected &&
    r.width > 0 &&
    r.height > 0 &&
    r.bottom > view.top &&
    r.top < view.bottom &&
    r.right > view.left &&
    r.left < view.right
  )
}
type VisibleFrame = {
  card: HTMLElement
  frame: HTMLElement
  img: HTMLImageElement
  box: DOMRect
  scale: number
  caption: HTMLElement[]
}
function visibleFrames(grid: HTMLElement, scroll: HTMLElement) {
  const frames = new Map<string, VisibleFrame>()
  const cards = grid.querySelectorAll<HTMLElement>('article')
  if (!cards.length) return frames
  const view = bounds(scroll)
  for (const card of cards) {
    if (!inView(card, scroll, view)) continue
    const img = card.querySelector('img')
    if (!img?.naturalWidth || !img.complete || img.currentSrc !== img.src)
      continue
    const frame = img.parentElement!
    const box = frame.getBoundingClientRect()
    const size = img.getBoundingClientRect()
    if (!img.width || !size.width) continue
    const mode = grid.classList.contains('masonry') ? 'contain' : 'cover'
    const scale = img.style.transform
      ? size.width / img.naturalWidth
      : fit(box, img, mode)
    frames.set(JSON.stringify([card.dataset.path, img.src]), {
      card,
      frame,
      img,
      box,
      scale,
      caption: [
        ...card.querySelectorAll<HTMLElement>('.card > strong,.card > .row'),
      ],
    })
  }
  return frames
}
// Call before committing layout, then run the returned function after anchoring.
export function flipVisible(
  grid: HTMLElement,
  scroll: HTMLElement,
  duration: number,
) {
  const before = canAnimate() ? visibleFrames(grid, scroll) : undefined
  owners.get(grid)?.kill()
  return () => {
    if (!before || !grid.isConnected || !canAnimate()) return
    const moves: {
      a: Box
      b: Box
      local: Box
      next: VisibleFrame
      start: number
    }[] = []
    for (const [key, next] of visibleFrames(grid, scroll)) {
      const old = before.get(key)
      if (!old || old.img !== next.img) continue
      const a = old.box,
        b = next.box
      if (a.width && b.width && a.height && b.height)
        moves.push({
          a,
          b,
          next,
          start: old.scale,
          local: { left: b.left, top: b.top, width: a.width, height: a.height },
        })
    }
    if (!moves.length) return
    for (const { next } of moves) next.img.style.objectFit = 'fill'
    const top = scroll.scrollTop
    const cancel = () => {
      if (scroll.scrollTop !== top) tween.kill()
    }
    const tween = animate(
      grid,
      duration,
      'power2.inOut',
      (t) => {
        for (const { a, b, next, start, local } of moves) {
          const { card, frame, img, caption, scale } = next
          const dx = (a.left - b.left) * (1 - t),
            dy = (a.top - b.top) * (1 - t)
          card.style.transform = 'translate(' + dx + 'px,' + dy + 'px)'
          morph(frame, img, local, b, start, scale, t)
          for (const el of caption)
            el.style.transform =
              'translateY(' + (a.height - b.height) * (1 - t) + 'px)'
        }
      },
      () => {
        scroll.removeEventListener('scroll', cancel)
        for (const { next } of moves) {
          next.img.style.removeProperty('object-fit')
          for (const el of [next.card, next.frame, next.img, ...next.caption])
            el.style.removeProperty('transform')
        }
      },
    )
    scroll.addEventListener('scroll', cancel)
    return tween
  }
}

// Only clamp the axis that runs out of room. The card may be partly hidden
// behind the sticky toolbar or extend past the bottom of a masonry viewport.
export function detailPosition(
  anchor: Box | undefined,
  w: number,
  h: number,
  width: number,
  height: number,
) {
  const gap = w < 960 || h <= 480 ? 12 : 24
  const cx = anchor ? anchor.left + anchor.width / 2 : w / 2
  const cy = anchor ? anchor.top + anchor.height / 2 : h / 2
  return {
    left: Math.max(gap, Math.min(cx - width / 2, w - gap - width)),
    top: Math.max(gap, Math.min(cy - height / 2, h - gap - height)),
  }
}
function anchorBox(card?: HTMLElement | null) {
  if (!card?.isConnected) return
  const box = clipped(card, card.getBoundingClientRect())
  if (box.width && box.height) return box
}
// Read both the moving crop and the unscaled caption before killing FLIP.
// The button itself already has its destination dimensions at click time.
export function cardOrigin(card: HTMLElement, key: string) {
  const cover = card.querySelector<HTMLElement>('.cover')!
  const image = cover.querySelector('img')
  const rect = card.getBoundingClientRect()
  if (cover.style.transform) {
    const crop = cover.getBoundingClientRect()
    rect.width = crop.width
    rect.height += crop.height - parseFloat(getComputedStyle(cover).height)
  }
  const box = clipped(card, rect)
  const shot = capture(
    image,
    key,
    card.closest('.masonry') ? 'contain' : 'cover',
  )
  return { card, image, box: box.width && box.height ? box : undefined, shot }
}
export type CardOrigin = ReturnType<typeof cardOrigin>

type Surface = {
  el: HTMLElement
  shade: HTMLElement
  card?: HTMLElement | null
  box: Box
  progress: number
}
let surface: Surface | undefined
function paint(
  s: Surface,
  base: Box,
  a: Box,
  b: Box,
  t: number,
  progress: number,
) {
  const width = mix(a.width, b.width, t),
    height = mix(a.height, b.height, t)
  const left = mix(a.left, b.left, t),
    top = mix(a.top, b.top, t)
  const sx = width / base.width,
    sy = height / base.height
  s.box = { width, height, left, top }
  s.progress = progress
  s.shade.style.opacity = String(progress)
  s.el.style.transform =
    'translate(' +
    (left - base.left) +
    'px,' +
    (top - base.top) +
    'px) scale(' +
    sx +
    ',' +
    sy +
    ')'
  const content = s.el.firstElementChild as HTMLElement
  content.style.transform = 'scale(' + 1 / sx + ',' + 1 / sy + ')'
  content.style.opacity = String(Math.max(0, progress * 2 - 1))
}
function resetSurface(s: Surface, base: Box) {
  s.box = base
  s.progress = 1
  s.el.style.removeProperty('transform')
  const content = s.el.firstElementChild as HTMLElement
  content.style.removeProperty('transform')
  content.style.removeProperty('opacity')
  s.shade.style.removeProperty('opacity')
}
export function mountDetail(el: HTMLDialogElement, origin?: CardOrigin | null) {
  const card = origin?.card
  const old = surface
  const same = old && old.card === card && card
  const start = same ? old.box : origin?.box
  const progress = same ? old.progress : 0
  if (old) {
    owners.get(old.el)?.kill()
    old.shade.remove()
    old.card?.classList.remove('detail-source')
  }
  card?.classList.add('detail-source')
  const shade = document.createElement('div')
  shade.className = 'detail-shade'
  shade.setAttribute('aria-hidden', 'true')
  document.body.append(shade)
  function position(anchor = anchorBox(card)) {
    owners.get(el)?.kill()
    const { left, top } = detailPosition(
      anchor ?? start,
      innerWidth,
      innerHeight,
      el.offsetWidth,
      el.offsetHeight,
    )
    el.style.left = left + 'px'
    el.style.top = top + 'px'
    return el.getBoundingClientRect()
  }
  const base = position(origin?.box)
  const s: Surface = { el, shade, card, box: base, progress: 1 }
  surface = s
  let frame = 0
  const resize = () => {
    s.box = position()
    cancelAnimationFrame(frame)
    frame = requestAnimationFrame(() => {
      if (el.open) s.box = position()
    })
  }
  window.addEventListener('resize', resize)
  // The child measures the resting hero in the same Vue flush.
  nextTick(() => {
    if (!el.open || !canAnimate() || !start || surface !== s) return
    animate(
      el,
      0.24,
      'power3.out',
      (t) => paint(s, base, start, base, t, mix(progress, 1, t)),
      () => resetSurface(s, base),
    )
  })
  return () => {
    window.removeEventListener('resize', resize)
    cancelAnimationFrame(frame)
  }
}
export function leaveDetail(
  el: HTMLElement,
  done: () => void,
  card?: HTMLElement,
) {
  const s = surface
  if (!s || s.el !== el) return done()
  const { box, progress } = s
  owners.get(el)?.kill()
  const cleanup = () => {
    window.removeEventListener('resize', cancel)
    s.shade.remove()
    s.card?.classList.remove('detail-source')
    if (surface === s) surface = undefined
    done()
  }
  const cancel = () => owners.get(el)?.kill()
  if (!canAnimate()) return cleanup()
  window.addEventListener('resize', cancel)
  el.inert = true
  Object.assign(el.style, {
    display: 'block',
    pointerEvents: 'none',
    zIndex: '5',
  })
  const base = el.getBoundingClientRect()
  const end = anchorBox(card)
  animate(
    el,
    0.2,
    'power3.out',
    (t) => {
      paint(s, base, box, end ?? box, t, progress * (1 - t))
      if (!end) el.style.opacity = String(1 - t)
    },
    cleanup,
  )
}
