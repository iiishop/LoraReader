import { expect, it } from 'vitest'
import { findLoras, webuiTag } from './usedLoras'

it('prefers all exact names to path aliases and ignores partial matches', () => {
  const rows = ['MIST', 'mist', 'misty', 'alternate'].map((base_name, i) => ({
    base_name,
    rel_path: i + '/Mist.safetensors',
  }))
  expect(findLoras(rows, 'Mist')).toEqual(rows.slice(0, 2))
  expect(findLoras(rows, 'mis')).toEqual([])
})
it('matches Windows and POSIX stems including dots', () => {
  const rows = ['A\\Sky.v2.PT', 'B/sky.v2.ckpt', 'C/SKY.v2.safetensors'].map(
    (rel_path) => ({ base_name: 'alias', rel_path }),
  )
  expect(findLoras(rows, 'sky.v2')).toEqual(rows)
})
it('preserves zero and uses unit strength only when unspecified', () => {
  const item = {
    name: 'Sky',
    weight: 0,
    clip_weight: 0.5,
    hash: null,
    source: 'comfyui',
  } as const
  expect(webuiTag(item)).toBe('<lora:Sky:0>')
  expect(webuiTag({ ...item, weight: null })).toBe('<lora:Sky:1>')
})
