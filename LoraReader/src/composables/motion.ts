import { gsap } from 'gsap'
import { CustomEase } from 'gsap/CustomEase'
import {
  nextTick,
  type ObjectDirective,
  getCurrentScope,
  onScopeDispose,
  type EffectScope,
} from 'vue'

gsap.registerPlugin(CustomEase)
export const detailEase = CustomEase.create('galleryDetail', '0.25,0.1,0.25,1')
const reduced = matchMedia('(prefers-reduced-motion: reduce)')
const active = new Set<gsap.core.Tween>()
const owners = new WeakMap<Element, gsap.core.Tween>()
function interrupt() {
  for (const tween of [...active]) tween.kill()
}
export function canAnimate(returning = false) {
  return (
    !reduced.matches &&
    (returning || !document.documentElement.hasAttribute('data-keyboard'))
  )
}
window.addEventListener(
  'keydown',
  (event) => {
    document.documentElement.setAttribute('data-keyboard', '')
    // Escape reverses a live entrance. Native dialog focus returns to
    // the source before the exit finishes, so auto-repeat can land there.
    if (event.key === 'Escape' && surface) {
      const { el, card } = surface
      if (el.open && (event.target as Element)?.closest?.('dialog') === el)
        return
      if (!el.open && event.target === card) return
    }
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

type Hooks = {
  returning?: boolean
  onCleanup?: () => void
  onComplete?: () => void
}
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
  if (!canAnimate(hooks.returning) || duration <= 0) {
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
  // A keyboard-focused path can wrap without resizing the scroll container.
  // Keep watching it through blur: its collapse can also move a selection below it.
  let watchedFolder: HTMLElement | undefined
  function watchFolder(event: FocusEvent) {
    const folder = event.target
    if (!(folder instanceof HTMLElement) || !folder.matches('.folder')) return
    if (watchedFolder === folder) return
    if (watchedFolder) observer.unobserve(watchedFolder)
    watchedFolder = folder
    observer.observe(folder)
  }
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
      observer = new ResizeObserver((entries) => {
        const folderChanged = entries.some(
          ({ target }) => target === watchedFolder,
        )
        if (
          !folderChanged &&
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
          (!folderChanged && !root.matches('aside')) ||
          plate?.offsetWidth !== previous?.offsetWidth ||
          plate?.offsetHeight !== previous?.offsetHeight ||
          plate?.offsetTop !== previous?.offsetTop
        )
          place(root, true)
      })
      observer.observe(root)
      if (root.matches('.tree')) root.addEventListener('focusin', watchFolder)
      if (root.matches('aside'))
        for (const button of root.querySelectorAll(':scope > button'))
          observer.observe(button)
    },
    updated(root, binding) {
      if (binding.value !== binding.oldValue) place(root)
    },
    unmounted(root) {
      root.removeEventListener('focusin', watchFolder)
      watchedFolder = undefined
      previous = undefined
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
  angle?: number
  bitmapAngle?: number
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
  img: HTMLImageElement | HTMLCanvasElement,
  a: Box,
  b: Box,
  start: number,
  end: number,
  t: number,
  natural: HTMLImageElement,
) {
  const sx = mix(a.width / b.width, 1, t),
    sy = mix(a.height / b.height, 1, t)
  const width = b.width * sx,
    height = b.height * sy
  const left = mix(a.left, b.left, t),
    top = mix(a.top, b.top, t)
  const angle = mix(a.angle ?? 0, b.angle ?? 0, t)
  if (a.angle !== undefined || b.angle !== undefined) {
    // Individual translate precedes rotate and scale, so the center follows
    // the same screen-space path even when the crop changes aspect ratio.
    frame.style.transformOrigin = 'center'
    frame.style.translate = `${left - b.left + (width - b.width) / 2}px ${top - b.top + (height - b.height) / 2}px`
    frame.style.rotate = angle + 'deg'
    frame.style.transform = `scale(${sx},${sy})`
  } else {
    frame.style.transform = `translate(${left - b.left}px,${top - b.top}px) scale(${sx},${sy})`
  }
  // object-fit: cover would discard pixels before the transform. Restore
  // natural proportions inside the moving crop, even at a clipped scroll edge.
  const scale = mix(start, end, t)
  const x = mix(a.dx ?? 0, b.dx ?? 0, t) / sx,
    y = mix(a.dy ?? 0, b.dy ?? 0, t) / sy
  const w = (natural.naturalWidth * scale) / (b.width * sx),
    h = (natural.naturalHeight * scale) / (b.height * sy)
  // A partially scrolled hero has an axis-aligned viewport cut. Rotate
  // inside that cut in screen units, cancelling the nonuniform crop scale.
  const bitmapAngle = mix(a.bitmapAngle ?? 0, b.bitmapAngle ?? 0, t)
  const rotation = bitmapAngle
    ? `scale(${1 / sx},${1 / sy}) rotate(${bitmapAngle}deg) scale(${sx},${sy})`
    : ''
  img.style.transform = `translate(${x}px,${y}px) ${rotation} scale(${w},${h})`
  return {
    box: {
      left,
      top,
      width,
      height,
      angle,
      bitmapAngle,
      dx: x * sx,
      dy: y * sy,
    },
    scale,
  }
}
function animate(
  el: HTMLElement,
  duration: number,
  ease: string | gsap.EaseFunction,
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
      image: HTMLImageElement | HTMLCanvasElement
      detail: boolean
      shot: Shot
      tween: gsap.core.Tween
      returning?: Shot
      reused?: boolean
    }
  | undefined
export function stopFlight() {
  flying?.tween.kill()
}
window.addEventListener('resize', stopFlight)
// A new destination can mount before its own image finishes loading.
export function currentFlight(key: string): Shot | undefined {
  if (!reduced.matches && flying?.shot.key === key) return { ...flying.shot }
}

// A rotated bounding rect includes four empty corners. Keep its center,
// measuring the actual layout box before rotation for contain/cover.
function heroBox(el: HTMLElement): Box {
  const r = el.getBoundingClientRect()
  const width = el.clientWidth,
    height = el.clientHeight
  return {
    left: r.left + (r.width - width) / 2,
    top: r.top + (r.height - height) / 2,
    width,
    height,
    angle: parseFloat(getComputedStyle(el.closest('.hero')!).rotate) || 0,
  }
}
export function capturePendingHero(
  slot: HTMLElement,
  image: HTMLImageElement,
  key: string,
): Shot | undefined {
  if (reduced.matches || !slot.isConnected || !slot.clientWidth) return
  const bitmap = slot.getBoundingClientRect()
  const visible = clipped(slot, bitmap)
  if (!visible.width || !visible.height) return
  const hero = heroBox(slot)
  const box =
    visible.height === bitmap.height
      ? hero
      : { ...visible, bitmapAngle: hero.angle }
  return { image, key, box, scale: fit(hero, image, 'contain') }
}
export function capture(
  image: HTMLImageElement | null | undefined,
  key: string,
  fromFit: Fit = 'contain',
  returning = false,
): Shot | undefined {
  if (!canAnimate(returning) || !image?.isConnected) return
  const bitmap = image.getBoundingClientRect()
  const moving =
    image.style.objectFit === 'fill' ? image.closest('.cover') : null
  // The hovered grid bitmap grows inside a fixed crop. Use that crop for
  // the flight frame and the painted bitmap for the initial zoom.
  const crop = moving ?? image.closest('.grid:not(.masonry) .cover')
  const box = crop ? crop.getBoundingClientRect() : bitmap
  const visible = clipped(image, box)
  if (!visible.width || !visible.height) return
  const current = currentFlight(key)
  if (current) return current
  if (!image.complete || !image.naturalWidth || image.currentSrc !== image.src)
    return
  const scale = moving
    ? bitmap.width / image.naturalWidth
    : fit(bitmap, image, fromFit)
  // A contain box can intersect the scrollport only in its letterbox.
  if (
    Math.abs(visible.dy ?? 0) * 2 >=
      visible.height + image.naturalHeight * scale ||
    Math.abs(visible.dx ?? 0) * 2 >= visible.width + image.naturalWidth * scale
  )
    return
  if (image.closest('.model-detail .hero')) {
    const hero = heroBox(image)
    const box =
      Math.abs(visible.height - bitmap.height) < 0.01
        ? hero
        : { ...visible, bitmapAngle: hero.angle }
    return { image, key, box, scale: fit(hero, image, fromFit) }
  }
  return { image, key, box: visible, scale }
}
// A new <img> can be blank for several paints even with an identical URL.
// Snapshot only the decoded detail cover, once, bounded independently of
// file resolution. The inspector continues to use its full-size image.
export function drawCover(canvas: HTMLCanvasElement, source: HTMLImageElement) {
  const w = source.naturalWidth,
    h = source.naturalHeight
  if (!w || !h) return false
  const scale = Math.min(1, 2048 / Math.max(w, h))
  canvas.width = Math.max(1, Math.round(w * scale))
  canvas.height = Math.max(1, Math.round(h * scale))
  const ctx = canvas.getContext('2d')
  if (!ctx) return false
  ctx.drawImage(source, 0, 0, canvas.width, canvas.height)
  return true
}
function flightImage(source: HTMLImageElement, detail: boolean) {
  if (detail) {
    const canvas = document.createElement('canvas')
    if (drawCover(canvas, source)) return canvas
  }
  const image = new Image()
  image.src = source.src
  return image
}
// Keep the decoded popover alive across Detail disposal and Gallery.restore.
// The exact captured box identifies this flight even across same-name imports.
// If restore is superseded or cannot verify a target, release the paused tween.
export function holdReturn(shot?: Shot) {
  const active = flying
  if (
    !shot ||
    !active?.detail ||
    active.shot.box !== shot.box ||
    active.frame.parentElement !== document.body
  )
    return
  active.returning = shot
  active.tween.pause()
  return () => {
    if (flying === active) active.tween.kill()
  }
}
export function useFlight() {
  let own: gsap.core.Tween | undefined
  const stop = () => {
    if (own && !(flying?.tween === own && flying.returning)) own.kill()
  }
  onScopeDispose(stop)
  function fly(
    shot: Shot | undefined,
    to: HTMLElement | null | undefined,
    duration: number,
    toFit: Fit = 'contain',
    returning = false,
  ) {
    if (!shot || !to?.isConnected || !canAnimate(returning)) return stopFlight()
    const hero = to.closest('.model-detail .hero')
    const full = hero ? heroBox(to) : to.getBoundingClientRect()
    const b = full instanceof DOMRect ? clipped(to, full) : full
    if (!b.width || !b.height || b.top + b.height <= 0 || b.top >= innerHeight)
      return stopFlight()
    const previous = flying?.returning === shot ? flying : undefined
    if (previous) previous.reused = true
    stopFlight()
    const frame = previous?.frame ?? document.createElement('div')
    const detail = to.classList.contains('hero') || !!to.closest('.grid')
    const image = previous?.image ?? flightImage(shot.image, detail)
    Object.assign(frame.style, {
      width: b.width + 'px',
      height: b.height + 'px',
      left: b.left + 'px',
      top: b.top + 'px',
    })
    if (!previous) {
      image.setAttribute('aria-hidden', 'true')
      image.style.pointerEvents = 'none'
      image.style.objectFit = 'fill'
      frame.className = 'image-flight'
      frame.setAttribute('aria-hidden', 'true')
      frame.append(image)
      if (typeof frame.showPopover === 'function') {
        frame.popover = 'manual'
        document.body.append(frame)
        frame.showPopover()
      } else (to.closest('dialog') ?? document.body).append(frame)
    }
    to.classList.add('flight-target')
    const end = fit(full, shot.image, toFit)
    const scroll = to.closest('.scroll,.drawer')
    const startTop = scroll?.scrollTop
    const onScroll = () => {
      if (scroll?.scrollTop !== startTop) stop()
    }
    scroll?.addEventListener('scroll', onScroll)
    const moving = { ...shot }
    own = animate(
      frame,
      duration,
      hero || shot.box.angle !== undefined || shot.box.bitmapAngle !== undefined
        ? detailEase
        : 'power3.out',
      (t) =>
        Object.assign(
          moving,
          morph(frame, image, shot.box, b, shot.scale, end, t, shot.image),
        ),
      () => {
        scroll?.removeEventListener('scroll', onScroll)
        if (flying?.frame !== frame || !flying.reused) frame.remove()
        to.classList.remove('flight-target')
        if (flying?.frame === frame) flying = undefined
      },
    )
    flying = {
      frame,
      image,
      detail,
      shot: moving,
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
      : fit(size, img, mode)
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
          morph(frame, img, local, b, start, scale, t, img)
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

// The dialog remains an untransformed viewport for fixed descendants.
// Read resting centers once, then follow the live crop without layout reads.
function fanPath(root: HTMLElement) {
  // Disable the slots' wheel transitions before reading their final centers.
  // The first layout can flip the fan from the default side.
  root.classList.add('spreading')
  const hero = root.closest('dialog')!.querySelector<HTMLElement>('.hero')!
  const home = heroBox(hero)
  const cards = Array.from(
    root.querySelectorAll<HTMLElement>('.fan-slot:not([inert])'),
    (slot) => {
      const r = slot.getBoundingClientRect()
      return { slot, x: r.left + r.width / 2, y: r.top + r.height / 2 }
    },
  )
  const nav = root.querySelector<HTMLElement>('.fan-nav')
  let progress = 0
  function draw(t: number, panel?: Box) {
    progress = t
    const box = flying?.detail ? flying.shot.box : (panel ?? home)
    const x = box.left + box.width / 2,
      y = box.top + box.height / 2
    for (const [i, card] of cards.entries()) {
      const delay = i * 0.1
      const u = Math.min(1, Math.max(0, (t - delay) / (1 - delay)))
      const arc = 4 * u * (1 - u)
      const dx = (x - card.x) * (1 - u) ** 1.5
      const dy = (y - card.y) * (1 - u) - arc * (54 + i * 12)
      card.slot.style.setProperty('--offset', `${dx}px ${dy}px`)
      card.slot.style.setProperty('--fan-scale', String(0.55 + 0.45 * u))
    }
    if (nav) nav.style.opacity = String(Math.max(0, t * 4 - 3))
  }
  function clear() {
    root.classList.remove('spreading')
    for (const { slot } of cards) {
      slot.style.removeProperty('--offset')
      slot.style.removeProperty('--fan-scale')
    }
    nav?.style.removeProperty('opacity')
  }
  return {
    draw,
    clear,
    get progress() {
      return progress
    },
  }
}
export function spreadFan(root: HTMLElement) {
  const s = surface
  if (
    !s?.el.open ||
    !s.el.contains(root) ||
    !canAnimate() ||
    root.classList.contains('inline')
  )
    return
  const path = fanPath(root)
  const start = s.resumeFan ?? 0
  s.resumeFan = undefined
  s.fan = path
  animate(
    root,
    detailDuration,
    detailEase,
    (t) => path.draw(mix(start, 1, t)),
    () => {
      path.clear()
      if (s.fan === path) s.fan = undefined
    },
  )
}
export function settleFan(root: HTMLElement) {
  owners.get(root)?.kill()
}

type Surface = {
  el: HTMLDialogElement
  shade: HTMLElement
  card?: HTMLElement | null
  box: Box
  progress: number
  planes: HTMLElement[]
  fan?: ReturnType<typeof fanPath>
  resumeFan?: number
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
  for (const plane of s.planes) {
    plane.style.translate = `${left - base.left + (width - base.width) / 2}px ${top - base.top + (height - base.height) / 2}px`
    plane.style.transform = `scale(${sx},${sy})`
    plane.style.setProperty('--tilt', String(progress))
  }
  // Text stays in its resting coordinates. Only reveal it once all four
  // moving edges are within half the 24px padding, leaving room for tilt.
  const inset = Math.max(
    left - base.left,
    top - base.top,
    base.left + base.width - left - width,
    base.top + base.height - top - height,
  )
  const reveal = Math.max(0, Math.min(progress * 3 - 2, 1 - inset / 12))
  s.el.style.setProperty('--reveal', String(reveal))
  s.el.toggleAttribute('data-content-hidden', reveal === 0)
}
function resetSurface(s: Surface, base: Box) {
  s.box = base
  s.progress = 1
  for (const plane of s.planes) plane.removeAttribute('style')
  s.el.style.removeProperty('--reveal')
  s.el.removeAttribute('data-content-hidden')
  s.shade.style.removeProperty('opacity')
}
export const detailDuration = 0.5
export function detailReturnDuration() {
  return detailDuration * Math.max(0.2, surface?.progress ?? 1)
}
export function mountDetail(el: HTMLDialogElement, origin?: CardOrigin | null) {
  const card = origin?.card
  const old = surface
  if (old && old.card !== card) stopFlight()
  const same = old && old.card === card && card
  const start = same ? old.box : origin?.box
  const progress = same ? old.progress : 0
  const resumeFan = same ? old.fan?.progress : undefined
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
  const planes = Array.from(
    el.querySelectorAll<HTMLElement>('.detail-plate, .detail-rail-plane'),
  )
  const s: Surface = {
    el,
    shade,
    card,
    box: base,
    progress: 1,
    planes,
    resumeFan,
  }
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
      detailDuration,
      detailEase,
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
  const duration = detailReturnDuration()
  if (card && card !== s.card) {
    s.card?.classList.remove('detail-source')
    s.card = card
    card.classList.add('detail-source')
  }
  const root = el.querySelector<HTMLElement>(
    '.costume-fan:not(.inline):not([inert])',
  )
  const entrance = s.fan
  const fanProgress = entrance?.progress ?? 1
  if (root) settleFan(root)
  owners.get(el)?.kill()
  const cleanup = () => {
    window.removeEventListener('resize', cancel)
    s.shade.remove()
    s.card?.classList.remove('detail-source')
    if (surface === s) surface = undefined
    done()
  }
  const cancel = () => owners.get(el)?.kill()
  if (reduced.matches) return cleanup()
  window.addEventListener('resize', cancel)
  el.inert = true
  Object.assign(el.style, {
    display: 'block',
    pointerEvents: 'none',
    zIndex: '5',
  })
  const base = el.getBoundingClientRect()
  const end = anchorBox(card)
  const fan = root ? (entrance ?? fanPath(root)) : undefined
  if (fan) root!.classList.add('spreading')
  s.fan = fan
  // With no flying bitmap, carry the visible text into the card. Keep
  // the original scroll offset and clip before scaling, so lines above
  // and below the viewport never enter the crop. A transformed ancestor
  // would pull the fixed fan into this clip, so leave it in dialog space.
  const content =
    end && !flying?.detail && progress === 1
      ? el.querySelector<HTMLElement>('.detail-content')
      : null
  if (content) {
    if (root) el.append(root)
    const r = content.getBoundingClientRect()
    content.style.clipPath = `inset(${base.top - r.top}px 0 ${r.bottom - base.bottom}px 0)`
    content.style.transformOrigin = `${base.left + base.width / 2 - r.left}px ${base.top + base.height / 2 - r.top}px`
  }
  animate(
    el,
    duration,
    detailEase,
    (t) => {
      paint(s, base, box, end ?? box, t, progress * (1 - t))
      fan?.draw(fanProgress * (1 - t), s.box)
      if (content) {
        content.style.translate = s.planes[0].style.translate
        content.style.transform = s.planes[0].style.transform
        content.style.setProperty('--reveal', '1')
        if (t > 0.65) {
          card?.classList.remove('detail-source')
          el.style.opacity = String((1 - t) / 0.35)
        }
      }
      if (!end) el.style.opacity = String(1 - t)
    },
    cleanup,
  )
}
