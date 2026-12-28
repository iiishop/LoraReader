export type Density = '舒展' | '标准' | '紧凑'
export const densities: Record<Density, number> = {
  舒展: 1.35,
  标准: 1,
  紧凑: 0.8,
}

export function layout(
  ratios: number[], // height / width, including estimated frames
  width: number,
  minimum: number,
  gap: number,
  caption: number,
) {
  const columns = Math.max(1, Math.floor((width + gap) / (minimum + gap)))
  const size = (width + gap) / columns - gap
  const ends = Array<number>(columns).fill(0)
  const items = ratios.map((ratio, i) => {
    const y = Math.min(...ends)
    const col = ends.indexOf(y)
    const cover = size * ratio
    const bottom = y + cover + caption
    ends[col] = bottom + gap
    return { i, col, x: col * (size + gap), y, cover, bottom }
  })
  return { items, size, height: Math.max(...ends), columns }
}

export type Tile = ReturnType<typeof layout>['items'][number]

export function intersects(tile: Tile, top: number, bottom: number) {
  return tile.bottom > top && tile.y < bottom
}

// A tall tile may start several screens above the first visible short tile.
export function windowTiles(
  items: Tile[],
  top: number,
  bottom: number,
  buffer: number,
) {
  const visible = []
  for (const tile of items) {
    if (tile.y >= bottom + buffer) break
    if (tile.bottom > top - buffer) visible.push(tile)
  }
  return visible
}

export function neighbor(items: Tile[], i: number, key: string) {
  if (key === 'ArrowLeft') return i - 1
  if (key === 'ArrowRight') return i + 1
  if (key !== 'ArrowDown' && key !== 'ArrowUp') return
  const step = key === 'ArrowDown' ? 1 : -1
  for (let j = i + step; items[j]; j += step)
    if (items[j].col === items[i].col) return j
  return i
}
