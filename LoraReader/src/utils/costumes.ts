import type { Config } from '../api'
import { words } from '../stores/catalog'

export type Costume = {
  name: string
  prompt: string
  previews: string[]
  main_preview_index: number
  [field: string]: unknown
}

function filename(ref: unknown) {
  if (typeof ref !== 'string') return ''
  let name = ref
  if (ref.startsWith('/preview?')) {
    const query = ref.slice(9)
    const files = new URLSearchParams(query).getAll('file')
    if (query.split('&').length > 8 || files.length !== 1) return ''
    name = files[0]
  }
  return /[/\\:\0]/.test(name) ? '' : name
}

// Keep invalid slots until explicitly detached, so cover positions stay stable.
export function readCostumes(raw: unknown): Costume[] | null {
  if (raw == null) return []
  if (!Array.isArray(raw)) return null
  const rows: Costume[] = []
  for (const row of raw) {
    if (
      typeof row?.name !== 'string' ||
      typeof row.prompt !== 'string' ||
      (row.previews !== undefined && !Array.isArray(row.previews))
    )
      return null
    const previews = (row.previews ?? []).map(filename)
    const cover = row.main_preview_index
    rows.push({
      ...row,
      previews,
      main_preview_index:
        Number.isInteger(cover) && cover >= 0 && cover < previews.length
          ? cover
          : 0,
    })
  }
  return rows
}

export function detach(row: Costume, i: number) {
  row.previews.splice(i, 1)
  if (i < row.main_preview_index) row.main_preview_index--
  row.main_preview_index = Math.max(
    0,
    Math.min(row.main_preview_index, row.previews.length - 1),
  )
}

export function mergePrompt(
  trigger: Config['activation_text'],
  prompt: string,
) {
  return [...new Set([...words(trigger), ...words(prompt)])].join(', ')
}

export function costume(name = '', prompt = '', source = 'manual'): Costume {
  return { name, prompt, source, previews: [], main_preview_index: 0 }
}

export function fromNotes(notes: string) {
  const rows: Costume[] = []
  for (const block of notes.trim().split(/\r?\n\s*\r?\n/)) {
    const lines = block
      .split('\n')
      .map((s) => s.trim())
      .filter(Boolean)
    const heading = /^([^:：()[\]{}<>]{1,50})[:：]\s*(.+)$/
    if (
      lines.length > 1 &&
      lines[0].length <= 20 &&
      !/[,，(：:]/.test(lines[0]) &&
      !lines.some((s) => heading.test(s))
    ) {
      rows.push(costume(lines[0], lines.slice(1).join(', '), 'notes_paragraph'))
      continue
    }
    for (const line of lines) {
      const match = line.match(heading)
      rows.push(
        match
          ? costume(match[1].trim(), match[2], 'notes_colon')
          : costume('服装' + (rows.length + 1), line, 'notes_single_line'),
      )
    }
  }
  return rows
}
