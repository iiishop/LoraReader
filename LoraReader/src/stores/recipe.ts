import type { Asset } from '../api'
import { words, supportsIllustrious, familyOf } from './catalog'

export type Reference = {
  name?: string
  rel_path?: string
  relative_path?: string
  source_index?: number
  weight?: number | string | null
  missing?: boolean
}
export type Recipe = {
  id: string
  name: string
  loras: Reference[]
  positive_prompt?: string
  negative_prompt?: string
  note?: string
  prompt_mode?: string
  preview_path?: string
  revision: string
  client_id?: string
}
export type Member = { asset?: Asset; value: string; source?: Reference }
export function valid(value: string) {
  return (
    /^\d*\.\d+$|^\d+$/.test(value) &&
    Number(value) >= 0.1 &&
    Number(value) <= 1.5 &&
    Number.isInteger(Number(value) * 20)
  )
}
export function member(a: Asset): Member {
  const w = String(a.config.preferred_weight ?? '')
  return { asset: a, value: valid(w) ? Number(w).toFixed(2) : '0.80' }
}
export function resolve(source: Reference, assets: Map<string, Asset>): Member {
  const path = (
    source.rel_path ||
    (source.relative_path != null
      ? [source.relative_path, source.name].filter(Boolean).join('/')
      : '')
  ).replaceAll('\\', '/')

  const w = String(source.weight ?? '')
  return {
    asset: !source.missing && path ? assets.get(path) : undefined,
    value: valid(w) ? Number(w).toFixed(2) : w,
    source,
  }
}
export function title(m: Member) {
  return (
    m.asset?.base_name || m.source?.rel_path || m.source?.name || '未知成员'
  )
}
export function compatibility(rows: Member[]) {
  if (!rows.length) return '尚无成员'
  const families = new Set<string>(),
    unknown: string[] = []
  for (const m of rows) {
    const f = m.asset?.metadata.base_model
    if (!f || f === 'Unknown') unknown.push(title(m))
    else families.add(familyOf(f))
  }
  if (
    !unknown.length &&
    families.size > 1 &&
    rows.every((m) => m.asset && supportsIllustrious(m.asset))
  )
    return '可用于 Illustrious'
  const risk =
    families.size > 1
      ? [...families].join(' 与 ') + ' 可能不兼容，请核对目标模型'
      : ''
  return (
    [risk, unknown.length ? unknown.join('、') + ' 待核对' : '']
      .filter(Boolean)
      .join(' · ') ||
    (rows.length === 1 ? '单模型' : [...families][0] + ' · 同系列')
  )
}
export function build(
  rows: Member[],
  scene: string,
  negative: string,
  original: boolean,
) {
  const tokens = [
    ...new Set(
      rows
        .flatMap((m) => words(m.asset?.config.activation_text))
        .map((w) => w.trim())
        .filter(Boolean),
    ),
  ].join(', ')
  if (
    !rows.length ||
    rows.some((m) => !m.asset || !valid(m.value)) ||
    new Set(rows.map((m) => m.asset?.rel_path)).size !== rows.length
  )
    return { tokens, web: '', list: '' }
  const positive = [original ? '' : tokens, scene].filter(Boolean).join(', ')
  const tags = rows
    .map((m) => '<lora:' + title(m) + ':' + Number(m.value) + '>')
    .join(' ')
  return {
    tokens,
    web: [tags, positive].filter(Boolean).join(', '),
    list: [
      ...rows.map((m) => title(m) + ' × ' + Number(m.value)),
      positive && '正向　' + positive,
      negative && '负向　' + negative,
    ]
      .filter(Boolean)
      .join('\n'),
  }
}
export function preview(path: string, scope: string, version: string) {
  return (
    '/api' +
    path +
    '?library_id=' +
    encodeURIComponent(scope) +
    '&revision=' +
    encodeURIComponent(version)
  )
}
