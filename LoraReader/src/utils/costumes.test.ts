import { expect, it } from 'vitest'
import type { Asset } from '../api'
import { indexAssets } from '../stores/catalog'
import { readCostumes, fromNotes, mergePrompt, detach } from './costumes'

it('preserves case, escaping, groups and distinct weights', () => {
  expect(
    mergePrompt(
      'Cape, tag, (a,b:1.2)',
      String.raw`tag, (tag:1.3), cape, red\,blue, (a,b:1.2)`,
    ),
  ).toBe(String.raw`Cape, tag, (a,b:1.2), (tag:1.3), cape, red\,blue`)
})
it('appends mixed notes without collapsing names or consuming weight colons', () => {
  expect(
    fromNotes('秋: coat\n秋：cape\n\n冬\r\nfur, boots\n\n(coat:1.3)').map(
      (r) => [r.name, r.prompt],
    ),
  ).toEqual([
    ['秋', 'coat'],
    ['秋', 'cape'],
    ['冬', 'fur, boots'],
    ['服装4', '(coat:1.3)'],
  ])
})
it('retains invalid slots, unknown fields and raw optimistic baseline', () => {
  const raw = [
    {
      name: 'a',
      prompt: 'b',
      custom: 1,
      main_preview_index: 3,
      previews: [
        '/preview?file=..%2Fx.png',
        '/preview?file=x&file=y',
        'https://example.org/a',
        '/preview?path=old&file=A+B.png',
      ],
    },
  ]
  const [row] = readCostumes(raw)!
  expect(row.previews).toEqual(['', '', '', 'A B.png'])
  detach(row, 0)
  expect(row.main_preview_index).toBe(2)
  expect(row.custom).toBe(1)
  expect(raw[0].previews).toHaveLength(4)
  expect(readCostumes([null])).toBeNull()
})
it('indexes names and prompts without leaking preview URLs', () => {
  const [entry] = indexAssets([
    {
      metadata: {},
      config: {
        costumes: [{ name: '秋', prompt: 'Cape', previews: ['hidden'] }],
      },
    } as unknown as Asset,
  ])
  expect(entry.body).toContain('秋 cape')
  expect(entry.body).not.toMatch(/hidden|object/)
})
