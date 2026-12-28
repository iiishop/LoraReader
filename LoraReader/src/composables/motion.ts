import { gsap } from 'gsap'
import { getCurrentScope, onScopeDispose, type EffectScope } from 'vue'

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
  return (plate: HTMLElement, button: HTMLElement) => {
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
    if (a.width && b.width)
      tween = motion(
        plate,
        {
          x: a.x - b.x,
          y: a.y - b.y,
          scaleX: a.width / b.width,
          ease: 'power2.inOut',
        },
        0.16,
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
type Box = { left: number; top: number; width: number; height: number }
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
  const k = mix(start / end, 1, t)
  img.style.transform = 'scale(' + k / sx + ',' + k / sy + ')'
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
      end: number
      width: number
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
  const { frame, image, source, end, width } = flying
  return {
    image: source,
    key,
    box: frame.getBoundingClientRect(),
    scale: (end * image.getBoundingClientRect().width) / width,
  }
}
export function capture(
  image: HTMLImageElement | null | undefined,
  key: string,
  fromFit: Fit = 'contain',
): Shot | undefined {
  if (!canAnimate() || !image?.isConnected) return
  const box = image.getBoundingClientRect()
  if (
    !box.width ||
    !box.height ||
    box.bottom <= 0 ||
    box.top >= innerHeight ||
    box.right <= 0 ||
    box.left >= innerWidth
  )
    return
  const current = currentFlight(key)
  if (current) return current
  if (!image.complete || !image.naturalWidth || image.currentSrc !== image.src)
    return
  return { image, key, box, scale: fit(box, image, fromFit) }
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
    const b = to.getBoundingClientRect()
    // The drawer and the photo enter concurrently. Aim at its resting slot.
    const drawer = to.closest('.drawer')
    if (drawer) b.x -= Number(gsap.getProperty(drawer, 'x'))
    if (!b.width || !b.height || b.bottom <= 0 || b.top >= innerHeight) return
    const frame = document.createElement('div')
    const image = new Image()
    image.setAttribute('aria-hidden', 'true')
    image.style.pointerEvents = 'none'
    image.src = shot.image.src
    image.style.objectFit = toFit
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
    const end = fit(b, shot.image, toFit)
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
      (t) => morph(frame, image, shot.box, b, shot.scale, end, t),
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
      end,
      width: b.width,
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
      ? (fit(img, img, mode) * size.width) / img.width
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
          for (const el of [next.card, next.frame, next.img, ...next.caption])
            el.style.removeProperty('transform')
        }
      },
    )
    scroll.addEventListener('scroll', cancel)
    return tween
  }
}
