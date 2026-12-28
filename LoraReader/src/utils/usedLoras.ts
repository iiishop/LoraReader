import type { Asset, UsedLora } from '../api'

export function webuiTag(item: UsedLora) {
  return `<lora:${item.name}:${item.weight ?? 1}>`
}

export function findLoras<T extends Pick<Asset, 'base_name' | 'rel_path'>>(
  assets: T[],
  name: string,
) {
  const key = name.toLowerCase()
  const exact = assets.filter((a) => a.base_name.toLowerCase() === key)
  if (exact.length) return exact
  return assets.filter(
    (a) =>
      a.rel_path
        .split(/[\\/]/)
        .pop()!
        .replace(/\.(safetensors|pt|ckpt)$/i, '')
        .toLowerCase() === key,
  )
}
