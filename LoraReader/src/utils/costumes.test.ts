import { expect, it } from 'vitest'
import {
  detailAsset,
  Failure,
  message,
  type Asset,
  type Snapshot,
} from '../api'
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
  const [row] = readCostumes(raw, [{ filename: 'A B.png' }])!
  expect(row.previews).toEqual(['', '', '', 'A B.png'])
  detach(row, 0)
  expect(row.main_preview_index).toBe(2)
  expect(row.custom).toBe(1)
  expect(raw[0].previews).toHaveLength(4)
  expect(readCostumes([null], [])).toBeNull()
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

it('uses only the locked detail sidecar before and after late catalog updates', () => {
  const stale = {
    config: { costumes: [{ name: 'old' }] },
    has_config: true,
  } as Asset
  const snapshot = {
    config: { activation_text: 'fresh' },
    has_config: false,
    items: [],
    library_id: 'L',
    rel_path: 'X',
  } satisfies Snapshot
  expect(detailAsset(stale).config).toEqual({})
  expect(detailAsset(stale, snapshot).config).toBe(snapshot.config)
  expect(detailAsset(stale, snapshot).has_config).toBe(false)
  expect(
    detailAsset({ ...stale, config: { notes: 'late' } }, snapshot).config,
  ).toEqual({ activation_text: 'fresh' })
})
it('distinguishes a missing reference from a file already on disk', () => {
  expect(message(new Failure(409, 'Costume preview name conflict'))).toContain(
    '解绑缺图',
  )
  expect(message(new Failure(409, 'Destination exists'))).toContain(
    '已有同名文件',
  )
})

it('resolves raw and encoded plus only against an unambiguous owned filename', () => {
  const read = (file: string, ...names: string[]) =>
    readCostumes(
      [
        {
          name: 'A',
          prompt: 'silk',
          previews: ['/preview?path=A&file=' + file],
        },
      ],
      names.map((filename) => ({ filename })),
    )![0].previews[0]
  const plus = 'Mist+Temple.png',
    space = 'Mist Temple.png'
  expect(read(plus, plus)).toBe(plus)
  expect(read(plus, space)).toBe(space)
  expect(read(plus, space, plus)).toBe('')
  expect(read('Mist%2BTemple.png', space, plus)).toBe(plus)
  expect(read('Mist%2BTemple.png', space)).toBe('')
  expect(read('Mist+Temple.png&file=Mist%2BTemple.png', plus)).toBe('')
  expect(read('..%2FMist+Temple.png', plus)).toBe('')
  expect(read('A%2BB+C.png', 'A+B C.png')).toBe('A+B C.png')
})

it('distinguishes a broken explicit cover from the legacy first-slot default', () => {
  const pictures = [{ filename: 'a.png' }]
  const row = { name: 'A', prompt: '', previews: ['a.png'] }
  expect(readCostumes([row], pictures, true)![0].main_preview_index).toBe(0)
  const invalid = { ...row, main_preview_index: 9 }
  expect(readCostumes([invalid], pictures, true)![0].main_preview_index).toBe(
    -1,
  )
  expect(readCostumes([invalid], pictures)![0].main_preview_index).toBe(0)
})
