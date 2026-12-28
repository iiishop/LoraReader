import type { Asset, Config } from '../api'
export const families = [
  'Flux',
  'KREA2',
  'SDXL',
  'SD3',
  'Pony',
  'Illustrious',
  'NoobAI',
  'SD1.5',
  'MOSS',
  'Qwen',
  'Anima',
  'Wan',
  'Chroma',
  'Unknown',
]
// Resolve legacy display names without changing the sidecar or its exact facet.
export function familyOf(name: string) {
  if (families.includes(name)) return name
  if (/^sdxl[-_ ]/i.test(name)) {
    if (/illustrious/i.test(name)) return 'Illustrious'
    if (/pony/i.test(name)) return 'Pony'
    if (/noobai/i.test(name)) return 'NoobAI'
  }
  const prefix = name.split(/[-_ ]/)[0].toLowerCase()
  return families.find((f) => f.toLowerCase() === prefix) ?? name
}
export function supportsIllustrious(a: Asset) {
  return (
    a.config.works_in_illustrious === true ||
    familyOf(a.metadata.base_model) === 'Illustrious'
  )
}
export function words(value: Config['activation_text']) {
  if (Array.isArray(value))
    return value
      .filter((v) => typeof v === 'string')
      .map((v) => v.trim())
      .filter(Boolean)
  const list: string[] = []
  let depth = 0,
    escaped = false,
    token = ''
  for (const char of String(value ?? '')) {
    if (!escaped) {
      if ('([{'.includes(char)) depth++
      if (')]}'.includes(char) && depth) depth--
      if (!depth && ',，\n'.includes(char)) {
        if (token.trim()) list.push(token.trim())
        token = ''
        continue
      }
    }
    token += char
    escaped = !escaped && char === '\\'
  }
  if (token.trim()) list.push(token.trim())
  return list
}
export function tag(a: Asset) {
  const w = a.config.preferred_weight
  return (
    '<lora:' +
    a.base_name +
    ':' +
    (w !== '' && w != null && Number.isFinite(+w) ? Number(w) : 0.8) +
    '>'
  )
}
export function source(value: string | undefined) {
  try {
    const u = new URL(value || '')
    if (
      u.protocol === 'https:' &&
      ['civitai.com', 'www.civitai.com'].includes(u.hostname) &&
      !u.username &&
      !u.password &&
      !u.port
    )
      return u.href
  } catch {}
}
export const facets = ['基模型', 'Dim', 'Alpha'] as const
export type Facet = (typeof facets)[number]
export function facet(a: Asset, key: Facet) {
  const v =
    key === '基模型'
      ? a.metadata.base_model
      : a.metadata[key === 'Dim' ? 'ss_network_dim' : 'ss_network_alpha']
  return v == null || v === '' ? '未知' : String(v)
}
export const empty = () => ({
  基模型: [] as string[],
  Dim: [] as string[],
  Alpha: [] as string[],
  missing: false,
})
export const defaults = () => ({
  ...empty(),
  folder: '',
  recursive: true,
  q: '',
  sort: 'mtime_ns' as 'name' | 'file_size' | 'mtime_ns' | 'global_clicks',
  asc: false,
})
export function indexAssets(items: Asset[]) {
  return items.map((a) => ({
    a,
    body: [
      a.rel_path,
      a.metadata.base_model,
      a.metadata.ss_training_comment,
      ...Object.entries(a.config).flatMap(([key, value]) => {
        if (key === 'costumes' && Array.isArray(value))
          return value.flatMap((c) =>
            [c?.name, c?.prompt].filter((v) => typeof v === 'string'),
          )
        return (Array.isArray(value) ? value : [value]).filter(
          (v) => typeof v !== 'object',
        )
      }),
    ]
      .join(' ')
      .toLowerCase(),
  }))
}
const collator = new Intl.Collator('zh-CN', { numeric: true })
export function select(
  index: ReturnType<typeof indexAssets>,
  f: ReturnType<typeof defaults>,
) {
  const terms = f.q.toLowerCase().trim().split(/\s+/)
  return index
    .filter(
      ({ a, body }) =>
        (f.recursive
          ? !f.folder || a.rel_path.startsWith(f.folder + '/')
          : a.relative_path === f.folder) &&
        (!f.missing || !a.covers.length) &&
        facets.every(
          (k) =>
            !f[k].length ||
            f[k].includes(facet(a, k)) ||
            (k === '基模型' &&
              f[k].includes('Illustrious') &&
              supportsIllustrious(a)),
        ) &&
        terms.every((t) => body.includes(t)),
    )
    .map((x) => x.a)
    .sort((a, b) => {
      const diff =
        f.sort === 'name'
          ? collator.compare(a.name, b.name)
          : a[f.sort] - b[f.sort]
      return diff * (f.asc ? 1 : -1) || a.rel_path.localeCompare(b.rel_path)
    })
}
