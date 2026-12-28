import { describe, expect, it } from 'vitest'
import { layout, neighbor, windowTiles, densities } from './galleryLayout'

describe('gallery placement', () => {
  it('packs into the shortest column and navigates vertically in that column', () => {
    const { items } = layout([3, 1, 0.5, 1, 2], 210, 100, 10, 20)
    expect(items.map((t) => [t.col, t.y])).toEqual([
      [0, 0],
      [1, 0],
      [1, 130],
      [1, 210],
      [0, 330],
    ])
    expect(neighbor(items, 0, 'ArrowDown')).toBe(4)
    expect(neighbor(items, 4, 'ArrowUp')).toBe(0)
    expect(neighbor(items, 3, 'ArrowRight')).toBe(4)
  })
  it('includes a long cover spanning the window without mounting intervening cards', () => {
    const { items } = layout([20, ...Array(1199).fill(1)], 210, 100, 10, 20)
    expect(windowTiles(items, 1300, 1430, 0).map((t) => t.i)).toEqual([0, 11])
  })
  it('keeps grid rows aligned and fits all density levels', () => {
    const columns = Object.values(densities).map((scale) => {
      const plan = layout(Array(30).fill(1.25), 1168, 188 * scale, 16, 68)
      expect(plan.items[plan.columns].y).toBe(plan.size * 1.25 + 84)
      expect(plan.items[plan.columns - 1].x + plan.size).toBeCloseTo(1168)
      return plan.columns
    })
    expect(columns).toEqual([4, 5, 7])
  })
})
