import { describe, expect, it, vi, afterEach } from 'vitest'
import { effectScope } from 'vue'
import { useLatest } from '../composables/latest'
import {
  familyOf,
  defaults,
  indexAssets,
  select,
  tag,
  words,
  source,
} from './catalog'
import { scan, assets, busy, problem } from './library'
import type { Asset } from '../api'
function model(folder: string, family: string, dim: string, notes: string) {
  return {
    name: 'night.1.safetensors',
    base_name: 'night.1',
    rel_path: folder + '/night.1.safetensors',
    relative_path: folder,
    metadata: {
      base_model: family,
      ss_network_dim: dim,
      ss_network_alpha: '4',
    },
    config: { notes },
    covers: [],
  } as unknown as Asset
}
const a = model('A', 'Flux', '8', 'pine'),
  b = model('A/B', 'MOSS', '16', 'lotus'),
  c = model('AB', 'SDXL', '8', 'pine')
const index = indexAssets([c, b, a])
it('combines directory boundaries, groups, and token search', () => {
  const f = {
    ...defaults(),
    folder: 'A',
    基模型: ['MOSS', 'Flux'],
    Alpha: ['4'],
    missing: true,
  }
  expect(select(index, f)).toEqual([b, a])
  expect(select(index, { ...f, Dim: ['8'] })).toEqual([a])
  expect(select(index, { ...f, q: 'LOTUS night' })).toEqual([b])
  expect(select(index, { ...f, q: 'pine MOSS' })).toEqual([])
})
it('preserves internal dots, zero and nested trigger syntax', () => {
  expect(tag(a)).toBe('<lora:night.1:0.8>')
  expect(tag({ ...a, config: { preferred_weight: 0 } })).toBe(
    '<lora:night.1:0>',
  )
  expect(words('mist, (red, blue:1.2), a\\,b\n夜')).toEqual([
    'mist',
    '(red, blue:1.2)',
    'a\\,b',
    '夜',
  ])
})
it('drops empty trigger tokens without splitting structured entries', () => {
  expect(words(' , ， , ')).toEqual([])
  expect(words([' ', '', ' red, blue '])).toEqual(['red, blue'])
})
it('only opens HTTPS Civitai links', () => {
  expect(source('https://civitai.com/models/1')).toBeTruthy()
  for (const url of [
    'http://civitai.com',
    'https://civitai.com.example.org',
    'https://example.org@civitai.com',
  ])
    expect(source(url)).toBeUndefined()
})
function deferred<T>() {
  let resolve!: (v: T) => void, reject!: (e: Error) => void
  const promise = new Promise<T>((ok, fail) => {
    resolve = ok
    reject = fail
  })
  return { resolve, reject, promise }
}
describe('latest request owns data, errors and loading', () => {
  afterEach(() => vi.unstubAllGlobals())
  for (const status of [200, 404, 500])
    for (const pending of [true, false]) {
      it('late ' + status + ' while newer pending=' + pending, async () => {
        const scope = effectScope(),
          state = scope.run(() => useLatest<string>())!
        const first = deferred<string>(),
          second = deferred<string>()
        const old = state.load(() => first.promise),
          latest = state.load(() => second.promise)
        if (!pending) {
          second.resolve('B')
          await latest
        }
        if (status === 200) first.resolve('A')
        else first.reject(new Error(String(status)))
        await old
        expect(state.error.value).toBe('')
        expect(state.loading.value).toBe(pending)
        expect(state.data.value).toBe(pending ? undefined : 'B')
        scope.stop()
        if (pending) {
          second.resolve('B')
          await latest
          expect(state.data.value).toBeUndefined()
        }
      })
    }
  it('ignores the previous scan after a same-path library switch', async () => {
    const slow = deferred<Response>()
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ library_id: 'one' }))
      .mockReturnValueOnce(slow.promise)
      .mockResolvedValueOnce(Response.json({ library_id: 'two' }))
      .mockResolvedValueOnce(
        Response.json({
          library_id: 'two',
          directories: ['A'],
          lora_files: [a],
        }),
      )
    vi.stubGlobal('fetch', fetch)
    const first = scan()
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2))
    await scan()
    slow.resolve(
      Response.json({
        library_id: 'one',
        lora_files: [{ ...a, name: 'stale' }],
      }),
    )
    await first
    expect(assets.value).toEqual([a])
    expect(problem.value).toBe('')
    expect(busy.value).toBe('')
  })
})
it('limits direct matches to the selected directory, including root', () => {
  const root = model('', 'Flux', '8', '')
  const all = indexAssets([a, b, c, root])
  const f = { ...defaults(), recursive: false }
  expect(select(all, f)).toEqual([root])
  expect(select(all, { ...f, folder: 'A' })).toEqual([a])
})
it('unions explicit compatibility with family choices while respecting Dim', () => {
  const marked = { ...a, config: { works_in_illustrious: true } }
  const all = indexAssets([marked, b, c])
  const f = { ...defaults(), 基模型: ['Illustrious', 'MOSS'] }
  expect(select(all, f)).toEqual([b, marked])
  expect(select(all, { ...f, Dim: ['16'] })).toEqual([b])
  expect(select(all, { ...f, 基模型: ['Flux'] })).toEqual([marked])
})
it.each([
  ['SDXL-Illustrious', 'Illustrious'],
  ['SDXL-AnimalPony', 'Pony'],
  ['SDXL-Base', 'SDXL'],
  ['SD1.5-Anything', 'SD1.5'],
  ['Custom', 'Custom'],
])('maps %s without rewriting the raw name', (raw, family) => {
  expect(familyOf(raw)).toBe(family)
})
it('requires a boolean compatibility flag even on legacy sidecars', () => {
  const invalid = model('A', 'Flux', '8', '')
  Object.assign(invalid.config, { works_in_illustrious: 'false' })
  const legacy = model('B', 'SDXL-Illustrious', '8', '')
  expect(
    select(indexAssets([invalid, legacy]), {
      ...defaults(),
      基模型: ['Illustrious'],
    }),
  ).toEqual([legacy])
})
