import { gsap } from 'gsap'
import { onScopeDispose } from 'vue'
const reduced = matchMedia('(prefers-reduced-motion: reduce)')
const active = new Set<gsap.core.Tween>()
// Native dialog cancel and Vue leave hooks run after the initiating event.
function finishMotion() {
  for (const tween of [...active]) tween.progress(1)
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
    finishMotion()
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
  if (reduced.matches) finishMotion()
})
export function motion(
  el: Element,
  from: gsap.TweenVars,
  duration: number,
  done?: () => void,
) {
  if (!canAnimate()) {
    done?.()
    return
  }
  const finish = () => {
    active.delete(t)
    done?.()
  }
  const t = gsap.from(el, {
    ...from,
    ease: 'power3.out',
    overwrite: 'auto',
    duration,
    clearProps: 'transform,opacity,clipPath',
    onComplete: finish,
    onInterrupt: finish,
  })
  active.add(t)
  return t
}
export function useFlight() {
  let tween: gsap.core.Tween | undefined
  function stop() {
    tween?.kill()
    tween = undefined
  }
  onScopeDispose(stop)
  function fly(
    from: HTMLImageElement | null,
    to: HTMLElement | null,
    host: HTMLElement,
    duration: number,
    cover = false,
  ) {
    stop()
    if (!canAnimate() || !from?.naturalWidth || !to) return
    const a = from.getBoundingClientRect(),
      b = to.getBoundingClientRect(),
      base = host.getBoundingClientRect()
    if (a.bottom <= 0 || a.top >= innerHeight || !a.width || !b.width) return
    const w = from.naturalWidth,
      h = from.naturalHeight
    const start = (cover ? Math.max : Math.min)(a.width / w, a.height / h),
      end = Math.min(b.width / w, b.height / h)
    const clone = from.cloneNode() as HTMLImageElement
    clone.removeAttribute('class')
    clone.setAttribute('aria-hidden', 'true')
    const left = b.x + b.width / 2,
      top = b.y + b.height / 2
    Object.assign(clone.style, {
      position: 'absolute',
      pointerEvents: 'none',
      zIndex: '5',
      width: w * end + 'px',
      height: h * end + 'px',
      left: left - base.left - (w * end) / 2 + 'px',
      top: top - base.top - (h * end) / 2 + 'px',
      transform: 'none',
      clipPath: 'inset(0% 0%)',
    })
    // Native top layer avoids clipping a shared image at the drawer edge.
    if (typeof clone.showPopover === 'function') {
      clone.popover = 'manual'
      Object.assign(clone.style, {
        position: 'fixed',
        left: left - (w * end) / 2 + 'px',
        top: top - (h * end) / 2 + 'px',
        margin: '0',
        border: '0',
        padding: '0',
        background: 'transparent',
      })
      document.body.append(clone)
      clone.showPopover()
    } else host.append(clone)
    tween = motion(
      clone,
      {
        x: a.x + a.width / 2 - left,
        y: a.y + a.height / 2 - top,
        scale: start / end,
        clipPath:
          'inset(' +
          Math.max(0, 50 - (50 * a.height) / (h * start)) +
          '% ' +
          Math.max(0, 50 - (50 * a.width) / (w * start)) +
          '%)',
      },
      duration,
      () => clone.remove(),
    )
  }
  return { stop, fly }
}
// A single moving plate under the current filter, independent of text layout.
export function usePlate() {
  let tween: gsap.core.Tween | undefined
  onScopeDispose(() => tween?.kill())
  return (plate: HTMLElement, button: HTMLElement) => {
    const a = plate.getBoundingClientRect()
    tween?.kill()
    plate.style.width = button.offsetWidth + 'px'
    plate.style.left = button.offsetLeft + 'px'
    plate.style.top = button.offsetTop + 'px'
    plate.style.height = button.offsetHeight + 'px'
    const b = plate.getBoundingClientRect()
    if (a.width && canAnimate()) {
      const finish = () => active.delete(t)
      const t = gsap.fromTo(
        plate,
        { x: a.x - b.x, y: a.y - b.y, scaleX: a.width / b.width },
        {
          x: 0,
          y: 0,
          scaleX: 1,
          duration: 0.16,
          ease: 'power2.inOut',
          overwrite: 'auto',
          onComplete: finish,
          onInterrupt: finish,
        },
      )
      active.add(t)
      tween = t
    }
  }
}

export function leave(element: Element, done: () => void) {
  const el = element as HTMLElement
  el.inert = true
  const drawer = el.classList.contains('drawer')
  if (drawer) {
    // The native modal has relinquished focus. Keep only its inert surface
    // until Vue removes it, below any newly opened top-layer dialog.
    el.style.display = 'block'
    el.style.zIndex = '4'
    el.style.pointerEvents = 'none'
  }
  if (!canAnimate()) {
    done()
    return
  }
  const finish = () => {
    active.delete(t)
    done()
  }
  const t = gsap.to(el, {
    opacity: 0,
    x: drawer ? 24 : 0,
    y: drawer ? 0 : 8,
    duration: drawer ? 0.2 : 0.16,
    ease: 'power3.out',
    overwrite: 'auto',
    onComplete: finish,
    onInterrupt: finish,
  })
  active.add(t)
}
