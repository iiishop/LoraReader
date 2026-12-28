import { expect, it } from 'vitest'
import type { Asset } from '../api'
import { build, member, resolve, valid, compatibility } from './recipe'

function asset(
  name: string,
  family: string,
  activation_text: string | string[],
) {
  return {
    name: name + '.safetensors',
    rel_path: name + '.safetensors',
    relative_path: '',
    base_name: name,
    metadata: { base_model: family },
    config: { activation_text },
  } as Asset
}
const a = asset('Mist Temple', 'SDXL', 'mist, cinematic'),
  b = asset('Night Street', 'SDXL', [' cinematic ', 'lanterns'])
it('matches both previews and recalculates shared words in order', () => {
  const m = member(a),
    n = member(b)
  n.value = '0.60'
  expect(build([m, n], 'blue hour', 'blur', false)).toEqual({
    web: '<lora:Mist Temple:0.8> <lora:Night Street:0.6>, mist, cinematic, lanterns, blue hour',
    list: 'Mist Temple × 0.8\nNight Street × 0.6\n正向　mist, cinematic, lanterns, blue hour\n负向　blur',
    tokens: 'mist, cinematic, lanterns',
  })
  expect(build([n], '', '', false).tokens).toBe('cinematic, lanterns')
  expect(build([m, n], 'mist, original', '', true).web).toBe(
    '<lora:Mist Temple:0.8> <lora:Night Street:0.6>, mist, original',
  )
  expect(compatibility([m, n])).toBe('SDXL · 同系列')
  expect(compatibility([m, member(asset('Other', 'Flux', ''))])).toContain(
    'SDXL 与 Flux 可能不兼容',
  )
})
it('preserves groups, case, and escaped commas', () => {
  expect(
    build(
      [member(asset('A', 'Flux', String.raw`(a,b), x\,y, A, a, A`))],
      '',
      '',
      false,
    ).tokens,
  ).toBe(String.raw`(a,b), x\,y, A, a`)
})
it('never invents a legacy weight or resolves ambiguous names', () => {
  const catalog = new Map(
    [a, { ...a, rel_path: 'B/' + a.name, relative_path: 'B' }].map((m) => [
      m.rel_path,
      m,
    ]),
  )
  const ambiguous = resolve({ name: a.name, weight: 1 }, catalog)
  expect(ambiguous.asset).toBeUndefined()
  const exact = resolve({ name: a.name, rel_path: 'B/' + a.name }, catalog)
  expect(exact.asset).toBe(catalog.get('B/' + a.name))
  expect(exact.value).toBe('')
  expect(build([exact], '', '', false).web).toBe('')
  expect(
    resolve({ rel_path: 'gone/' + a.name, name: a.name }, catalog).asset,
  ).toBeUndefined()
})
it('blocks off-step, missing, non-decimal and out of range values', () => {
  for (const v of ['.1', '0.15', '1.50']) expect(valid(v)).toBe(true)
  for (const v of [
    '',
    '1.',
    '0.123',
    '0.05',
    '1.55',
    '1e0',
    '-1',
    '0x1',
    'Infinity',
  ])
    expect(valid(v)).toBe(false)
})
it('accepts a shared Illustrious target without masking unrelated risks', () => {
  const marked = asset('Sky', 'SDXL-AnimalPony', '')
  marked.config.works_in_illustrious = true
  const pair = [member(marked), member(asset('Lake', 'Illustrious', ''))]
  expect(compatibility(pair)).toBe('可用于 Illustrious')
  expect(compatibility([...pair, member(a)])).toContain('可能不兼容')
  expect(compatibility([...pair, { value: '' }])).toContain('待核对')
  marked.config.works_in_illustrious = false
  expect(compatibility(pair)).toContain('可能不兼容')
})
