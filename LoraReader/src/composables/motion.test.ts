import { afterAll, expect, it, vi } from 'vitest'
import { effectScope } from 'vue'

const media = new EventTarget() as EventTarget & { matches: boolean }
const windowEvents = new EventTarget()
const keyboard = new Set<string>()
vi.stubGlobal('matchMedia', () => media)
vi.stubGlobal('document', {
  documentElement: {
    hasAttribute: (name: string) => keyboard.has(name),
    setAttribute: (name: string) => keyboard.add(name),
    removeAttribute: (name: string) => keyboard.delete(name),
  },
})
vi.stubGlobal('window', windowEvents)
const { motion, rollDigits, usePlate, flipVisible, leave } =
  await import('./motion')
afterAll(() => vi.unstubAllGlobals())

it('shares the 500ms display curve on entry and return', async () => {
  const { detailDuration, detailReturnDuration, detailEase } =
    await import('./motion')
  expect(detailDuration).toBe(0.5)
  expect(detailReturnDuration()).toBe(detailDuration)
  // At parameter t=.5 the cubic curve crosses x=.3125, y=.5375.
  expect(detailEase(0.3125)).toBeCloseTo(0.5375, 2)
})
it('separates natural completion, kill, supersession and policy changes', () => {
  const el = { opacity: 1, clearProps: '' } as unknown as HTMLElement
  const onComplete = vi.fn(),
    onCleanup = vi.fn()
  const start = () => motion(el, { opacity: 0 }, 1, { onComplete, onCleanup })!
  start().progress(1)
  expect(onComplete).toHaveBeenCalledTimes(1)
  start().kill()
  start()
  start()
  windowEvents.dispatchEvent(new Event('keydown'))
  expect(start()).toBeUndefined()
  windowEvents.dispatchEvent(new Event('pointerdown'))
  start()
  media.matches = true
  media.dispatchEvent(new Event('change'))
  media.matches = false
  expect(onCleanup).toHaveBeenCalledTimes(6)
  expect(onComplete).toHaveBeenCalledTimes(1)
})
it('rolls only changed digits and cancels on direct manipulation', () => {
  const digits = [
    { yPercent: 0, clearProps: '' },
    { yPercent: 0, clearProps: '' },
  ]
  const nodes = digits as unknown as HTMLElement[]
  const stop = rollDigits(nodes, '12', '13')
  expect(digits.map((d) => d.yPercent)).toEqual([0, 100])
  rollDigits(nodes, '13', '14', true)
  stop()
})
it('places the plate synchronously and skips offscreen cards', () => {
  const scope = effectScope()
  const move = scope.run(usePlate)!
  const plate = {
    style: {},
    getBoundingClientRect: () => ({ width: 0 }),
  } as HTMLElement
  move(plate, {
    offsetWidth: 12,
    offsetHeight: 20,
    offsetLeft: 4,
    offsetTop: 0,
  } as HTMLElement)
  expect(plate.style.left).toBe('4px')
  const grid = {
    isConnected: true,
    querySelectorAll: () => [],
  } as unknown as HTMLElement
  expect(flipVisible(grid, grid, 0.24)()).toBeUndefined()
  scope.stop()
})
it('settles Vue removal exactly once when interrupted by keyboard', () => {
  const el = {
    classList: { contains: () => false },
    x: 0,
    y: 0,
    opacity: 1,
    clearProps: '',
  } as unknown as HTMLElement
  const done = vi.fn()
  leave(el, done)
  windowEvents.dispatchEvent(new Event('keydown'))
  windowEvents.dispatchEvent(new Event('keydown'))
  windowEvents.dispatchEvent(new Event('pointerdown'))
  expect(done).toHaveBeenCalledTimes(1)
})

it('unmount cleans up without committing completion', () => {
  const scope = effectScope()
  const onCleanup = vi.fn(),
    onComplete = vi.fn()
  const el = { opacity: 1, clearProps: '' } as unknown as HTMLElement
  scope.run(() => motion(el, { opacity: 0 }, 1, { onCleanup, onComplete }))
  scope.stop()
  expect(onCleanup).toHaveBeenCalledOnce()
  expect(onComplete).not.toHaveBeenCalled()
})

it('centers on the visible card and clamps only overflowing axes', async () => {
  const { detailPosition } = await import('./motion')
  const card = { left: 460, top: 340, width: 200, height: 250 }
  expect(detailPosition(card, 1440, 900, 440, 720)).toEqual({
    left: 340,
    top: 105,
  })
  expect(detailPosition({ ...card, left: 1200 }, 1440, 900, 440, 720)).toEqual({
    left: 976,
    top: 105,
  })
  expect(detailPosition({ ...card, top: 0 }, 1440, 900, 440, 720)).toEqual({
    left: 340,
    top: 24,
  })
  expect(detailPosition(card, 390, 480, 366, 456)).toEqual({
    left: 12,
    top: 12,
  })
})

it('places a resized rail immediately and rolls decreasing counts down', () => {
  const scope = effectScope()
  const move = scope.run(usePlate)!
  const plate = {
    style: {},
    getBoundingClientRect: () => ({ width: 190, x: 8, y: 10 }),
  } as HTMLElement
  move(
    plate,
    {
      offsetWidth: 48,
      offsetHeight: 40,
      offsetLeft: 8,
      offsetTop: 10,
    } as HTMLElement,
    true,
  )
  expect(plate.style.width).toBe('48px')
  const digits = [{ yPercent: 0, clearProps: '' }]
  const stop = rollDigits(digits as unknown as HTMLElement[], '10', '9')
  expect(digits[0].yPercent).toBe(-100)
  stop()
  scope.stop()
})
