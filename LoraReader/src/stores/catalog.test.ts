import { describe, expect, it, vi, afterEach } from 'vitest'
import { effectScope, ref } from 'vue'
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
import {
  scan,
  refreshCatalog,
  latestMutationSeq,
  assets,
  busy,
  problem,
  page,
  revision,
  catalogRevision,
  scanned,
  scanState,
  patchAsset,
  scopeUncertain,
  protectedDraft,
  useDraftProtection,
  notices,
  notify,
  applyExternalLibrarySwitch,
} from './library'
import { request, type Asset } from '../api'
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
    const first = scan(true)
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2))
    await scan()
    slow.resolve(
      Response.json({
        library_id: 'one',
        lora_files: [{ ...a, name: 'stale' }],
      }),
    )
    await first
    expect(notices.value).toEqual([])
    expect(assets.value).toEqual([a])
    expect(problem.value).toBe('')
    expect(busy.value).toBe('')
  })

  it('invalidates an in-flight scan immediately on a same-origin switch broadcast and ignores a late completed 200', async () => {
    const original = { library_id: 'first-window' }
    const job = { ...original, job_id: 'held', snapshot_version: 1 }
    const held = deferred<Response>()
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json(original))
      .mockResolvedValueOnce(Response.json({ ...job, status: 'running' }))
      .mockReturnValueOnce(held.promise)
    vi.stubGlobal('fetch', fetch)
    const running = scan(true)
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(3))
    expect(
      applyExternalLibrarySwitch({
        sender: 'other-tab',
        token: 'other-tab:1',
        libraryId: 'other-window',
      }),
    ).toBe(true)
    expect(scopeUncertain.value).toBe(true)
    expect(problem.value).toContain('其他窗口')
    expect(notices.value).toEqual([])
    held.resolve(
      Response.json({ ...job, status: 'completed', lora_files: [a] }),
    )
    await running
    expect(notices.value).toEqual([])
    expect(scopeUncertain.value).toBe(true)
    expect(assets.value).toEqual([])
    expect(busy.value).toBe('')
  })

  it('rejects a late config 200 or completed 200 via synchronous shared storage even before async events fire', async () => {
    const storage = new Map<string, string>()
    const localStorage = {
      getItem: (key: string) => storage.get(key) ?? null,
      setItem: (key: string, value: string) => {
        storage.set(key, value)
      },
    }
    vi.stubGlobal('window', { localStorage })
    // Pre-existing stale record from an earlier session must not invalidate a fresh scan.
    localStorage.setItem(
      'lorareader.library_switch',
      JSON.stringify({
        sender: 'yesterday',
        token: 'yesterday:1',
        libraryId: 'stale-old-session',
      }),
    )
    const heldConfig = deferred<Response>()
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ library_id: 'sync-first' }))
      .mockResolvedValueOnce(
        Response.json({
          library_id: 'sync-first',
          directories: ['A'],
          lora_files: [a],
        }),
      )
      .mockReturnValueOnce(heldConfig.promise)
    vi.stubGlobal('fetch', fetch)
    await scan(true)
    expect(notices.value.map((n) => n.text)).toEqual(['扫描完成 · 1 枚'])

    const second = scan(true)
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(3))
    // Sibling tab commits a switch (even same path gets a new library_id) into shared storage.
    localStorage.setItem(
      'lorareader.library_switch',
      JSON.stringify({
        sender: 'tab-b',
        token: 'tab-b:2',
        libraryId: 'sync-second',
      }),
    )
    heldConfig.resolve(Response.json({ library_id: 'sync-first' }))
    await second
    expect(notices.value).toEqual([])
    expect(scopeUncertain.value).toBe(true)
    expect(assets.value).toEqual([])
    expect(problem.value).toContain('其他窗口')
    expect(busy.value).toBe('')
  })

  it('publishes same-origin switch notices on POST /config commit and preserves drafts on external invalidation', async () => {
    const storage = new Map<string, string>()
    const posted: unknown[] = []
    class FakeBroadcastChannel {
      constructor(public name: string) {}
      postMessage(data: unknown) {
        posted.push(data)
      }
      close() {}
    }
    vi.stubGlobal('BroadcastChannel', FakeBroadcastChannel)
    vi.stubGlobal('window', {
      localStorage: {
        getItem: (key: string) => storage.get(key) ?? null,
        setItem: (key: string, value: string) => {
          storage.set(key, value)
        },
      },
    })
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ library_id: 'committed-id' }))
      .mockResolvedValueOnce(
        Response.json({ library_id: 'committed-id', lora_path: '/lib/a' }),
      )
      .mockResolvedValueOnce(
        Response.json({
          library_id: 'committed-id',
          directories: ['A'],
          lora_files: [a],
        }),
      )
    vi.stubGlobal('fetch', fetch)
    await scan(false, '/lib/a')
    expect(posted).toHaveLength(1)
    expect(posted[0]).toMatchObject({ libraryId: 'committed-id' })
    expect(
      JSON.parse(storage.get('lorareader.library_switch') || '{}'),
    ).toMatchObject({ libraryId: 'committed-id' })

    // Protected draft stays intact when another window switches libraries.
    const dirty = ref(true)
    const scope = effectScope()
    scope.run(() => useDraftProtection(() => dirty.value))
    expect(protectedDraft.value).toBe(true)
    expect(
      applyExternalLibrarySwitch({
        sender: 'tab-c',
        token: 'tab-c:3',
        libraryId: 'committed-id-2',
      }),
    ).toBe(true)
    expect(scopeUncertain.value).toBe(true)
    expect(assets.value).toEqual([a])
    expect(notices.value).toEqual([])
    // A scoped tombstone for an older library must not affect a window already on a newer library.
    expect(
      applyExternalLibrarySwitch({
        sender: 'tab-d',
        token: 'tab-d:4',
        invalidatedLibraryId: 'unrelated-old-id',
        uncertain: true,
      }),
    ).toBe(false)
    // Remote invalidations must not echo back into BroadcastChannel.
    expect(posted).toHaveLength(1)
    dirty.value = false
    scope.stop()
    expect(assets.value).toEqual([])

    // A server-confirmed 409 broadcasts a scoped tombstone to sibling windows.
    const conflictFetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ library_id: 'server-409-lib' }))
      .mockResolvedValueOnce(
        Response.json({ error: 'Library changed' }, { status: 409 }),
      )
    vi.stubGlobal('fetch', conflictFetch)
    await scan(true)
    expect(scopeUncertain.value).toBe(true)
    expect(posted).toHaveLength(2)
    expect(posted[1]).toMatchObject({
      invalidatedLibraryId: 'server-409-lib',
      uncertain: true,
    })
  })

  it('never broadcasts a superseded POST /config 200 or overwrites a newer sibling window', async () => {
    const storage = new Map<string, string>()
    const posted: unknown[] = []
    class FakeBroadcastChannel {
      constructor(public name: string) {}
      postMessage(data: unknown) {
        posted.push(data)
      }
      close() {}
    }
    vi.stubGlobal('BroadcastChannel', FakeBroadcastChannel)
    vi.stubGlobal('window', {
      localStorage: {
        getItem: (key: string) => storage.get(key) ?? null,
        setItem: (key: string, value: string) => {
          storage.set(key, value)
        },
      },
    })
    const heldPost = deferred<Response>()
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ library_id: 'initial-160' }))
      .mockResolvedValueOnce(
        Response.json({
          library_id: 'initial-160',
          directories: ['A'],
          lora_files: [a],
        }),
      )
      .mockReturnValueOnce(heldPost.promise)
      .mockResolvedValueOnce(
        Response.json({ library_id: 'winner-12', lora_path: '/lib/c' }),
      )
    vi.stubGlobal('fetch', fetch)
    await scan()

    const staleSwitch = scan(false, '/lib/b')
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(3))
    // Sibling window B commits a newer switch while A's earlier POST 200 is still held.
    const newerNotice = {
      sender: 'window-b',
      token: 'window-b:1',
      libraryId: 'winner-12',
    }
    storage.set('lorareader.library_switch', JSON.stringify(newerNotice))
    applyExternalLibrarySwitch(newerNotice)

    heldPost.resolve(Response.json({ library_id: 'older-8' }))
    await staleSwitch
    expect(posted).toEqual([])
    expect(
      JSON.parse(storage.get('lorareader.library_switch') || '{}'),
    ).toEqual(newerNotice)
    expect(notices.value).toEqual([])
    expect(scopeUncertain.value).toBe(true)
    expect(problem.value).toContain('其他窗口')
    expect(assets.value).toEqual([])
  })

  it('publishes a winning POST /config 200 after GET /config confirms it superseded an earlier sibling switch', async () => {
    const storage = new Map<string, string>()
    const posted: unknown[] = []
    class FakeBroadcastChannel {
      constructor(public name: string) {}
      postMessage(data: unknown) {
        posted.push(data)
      }
      close() {}
    }
    vi.stubGlobal('BroadcastChannel', FakeBroadcastChannel)
    vi.stubGlobal('window', {
      localStorage: {
        getItem: (key: string) => storage.get(key) ?? null,
        setItem: (key: string, value: string) => {
          storage.set(key, value)
        },
      },
    })
    const heldPost = deferred<Response>()
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ library_id: 'start-win' }))
      .mockResolvedValueOnce(
        Response.json({
          library_id: 'start-win',
          directories: ['A'],
          lora_files: [a],
        }),
      )
      .mockReturnValueOnce(heldPost.promise)
      .mockResolvedValueOnce(
        Response.json({ library_id: 'server-winner', lora_path: '/lib/b' }),
      )
      .mockResolvedValueOnce(
        Response.json({
          library_id: 'server-winner',
          directories: ['A'],
          lora_files: [b],
        }),
      )
    vi.stubGlobal('fetch', fetch)
    await scan()

    const winningSwitch = scan(false, '/lib/b')
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(3))
    // Sibling window committed earlier on server and published first.
    const earlierNotice = {
      sender: 'window-b',
      token: 'window-b:2',
      libraryId: 'earlier-loser',
    }
    storage.set('lorareader.library_switch', JSON.stringify(earlierNotice))
    applyExternalLibrarySwitch(earlierNotice)

    heldPost.resolve(Response.json({ library_id: 'server-winner' }))
    await winningSwitch
    expect(posted).toHaveLength(1)
    expect(posted[0]).toMatchObject({ libraryId: 'server-winner' })
    expect(notices.value.map((n) => n.text)).toEqual(['扫描完成 · 1 枚'])
    expect(assets.value).toEqual([b])
    expect(scopeUncertain.value).toBe(false)
  })

  it('broadcasts immediately on POST /config commit before GET /config resolves and ignores lower library_seq', async () => {
    const storage = new Map<string, string>()
    const posted: unknown[] = []
    class FakeBroadcastChannel {
      constructor(public name: string) {}
      postMessage(data: unknown) {
        posted.push(data)
      }
      close() {}
    }
    vi.stubGlobal('BroadcastChannel', FakeBroadcastChannel)
    vi.stubGlobal('window', {
      localStorage: {
        getItem: (key: string) => storage.get(key) ?? null,
        setItem: (key: string, value: string) => {
          storage.set(key, value)
        },
      },
    })
    const heldGet = deferred<Response>()
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(
        Response.json({
          library_id: 'seq-1',
          library_seq: 1,
          state_id: 'state-mono',
        }),
      )
      .mockResolvedValueOnce(
        Response.json({
          library_id: 'seq-1',
          directories: ['A'],
          lora_files: [a],
        }),
      )
      .mockResolvedValueOnce(
        Response.json({
          library_id: 'seq-3',
          library_seq: 3,
          state_id: 'state-mono',
        }),
      )
      .mockReturnValueOnce(heldGet.promise)
      .mockResolvedValueOnce(
        Response.json({
          library_id: 'seq-3',
          directories: ['A'],
          lora_files: [b],
        }),
      )
    vi.stubGlobal('fetch', fetch)
    await scan()

    const switching = scan(false, '/lib/c')
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(4))
    // Broadcast happens immediately upon POST /config 200 while GET /config is still pending.
    expect(posted).toHaveLength(1)
    expect(posted[0]).toMatchObject({
      libraryId: 'seq-3',
      librarySeq: 3,
      stateId: 'state-mono',
    })
    // An out-of-order older POST commit (seq=2 < seq=3) must NOT invalidate this newer window.
    expect(
      applyExternalLibrarySwitch({
        sender: 'older-tab',
        token: 'older-tab:1',
        libraryId: 'seq-2',
        librarySeq: 2,
        stateId: 'state-mono',
      }),
    ).toBe(false)
    expect(scopeUncertain.value).toBe(false)
    expect(
      JSON.parse(storage.get('lorareader.library_switch') || '{}'),
    ).toMatchObject({
      libraryId: 'seq-3',
      librarySeq: 3,
      stateId: 'state-mono',
    })

    heldGet.resolve(
      Response.json({
        library_id: 'seq-3',
        library_seq: 3,
        state_id: 'state-mono',
        lora_path: '/lib/c',
      }),
    )
    await switching
    expect(assets.value).toEqual([b])
    expect(notices.value.map((n) => n.text)).toEqual(['扫描完成 · 1 枚'])
    expect(scopeUncertain.value).toBe(false)

    // Conversely, an older POST 200 (seq=2) arriving when shared storage already has seq=3
    // is rejected immediately without calling GET /config or overwriting shared storage.
    const olderPost = deferred<Response>()
    const staleFetch = vi.fn().mockReturnValueOnce(olderPost.promise)
    vi.stubGlobal('fetch', staleFetch)
    const staleRun = scan(false, '/lib/b')
    await vi.waitFor(() => expect(staleFetch).toHaveBeenCalledTimes(1))
    // Pretend sibling window advanced to seq=4 while this POST (seq=3) was in flight.
    const seq4 = {
      sender: 'newer-tab',
      token: 'newer-tab:2',
      libraryId: 'seq-4',
      librarySeq: 4,
      stateId: 'state-mono',
    }
    storage.set('lorareader.library_switch', JSON.stringify(seq4))
    applyExternalLibrarySwitch(seq4)
    olderPost.resolve(
      Response.json({
        library_id: 'seq-3-late',
        library_seq: 3,
        state_id: 'state-mono',
      }),
    )
    await staleRun
    expect(staleFetch).toHaveBeenCalledTimes(1)
    expect(posted).toHaveLength(1)
    expect(
      JSON.parse(storage.get('lorareader.library_switch') || '{}'),
    ).toEqual(seq4)
    expect(scopeUncertain.value).toBe(true)
    expect(notices.value).toEqual([])
  })

  it('publishes same-seq invalidation tombstones over alive records while protecting higher library_seq windows', async () => {
    const storage = new Map<string, string>()
    const posted: unknown[] = []
    class FakeBroadcastChannel {
      constructor(public name: string) {}
      postMessage(data: unknown) {
        posted.push(data)
      }
      close() {}
    }
    vi.stubGlobal('BroadcastChannel', FakeBroadcastChannel)
    vi.stubGlobal('window', {
      localStorage: {
        getItem: (key: string) => storage.get(key) ?? null,
        setItem: (key: string, value: string) => {
          storage.set(key, value)
        },
      },
    })
    // Seed shared storage with an alive record at seq=2 (as after a prior UI switch).
    storage.set(
      'lorareader.library_switch',
      JSON.stringify({
        sender: 'seed-tab',
        token: 'seed-tab:1',
        libraryId: 'lib-seq-2',
        librarySeq: 2,
        stateId: 'state-tomb',
      }),
    )
    // Load seq=2, then observe a real server 409 on seq=2 -> must publish (seq=2, uncertain) tombstone!
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(
        Response.json({
          library_id: 'lib-seq-2',
          library_seq: 2,
          state_id: 'state-tomb',
        }),
      )
      .mockResolvedValueOnce(
        Response.json({
          library_id: 'lib-seq-2',
          directories: ['A'],
          lora_files: [a],
        }),
      )
      .mockResolvedValueOnce(
        Response.json({
          library_id: 'lib-seq-2',
          library_seq: 2,
          state_id: 'state-tomb',
        }),
      )
      .mockResolvedValueOnce(
        Response.json({ error: 'Library changed' }, { status: 409 }),
      )
      // Subsequent retry GET /config observes strictly newer seq=3 -> must advance shared storage to seq=3!
      .mockResolvedValueOnce(
        Response.json({
          library_id: 'lib-seq-3',
          library_seq: 3,
          state_id: 'state-tomb',
        }),
      )
      .mockResolvedValueOnce(
        Response.json({
          library_id: 'lib-seq-3',
          directories: ['A'],
          lora_files: [b],
        }),
      )
    vi.stubGlobal('fetch', fetch)
    await scan()
    await scan(true)
    expect(scopeUncertain.value).toBe(true)
    expect(posted).toHaveLength(1)
    expect(posted[0]).toMatchObject({
      invalidatedLibraryId: 'lib-seq-2',
      librarySeq: 2,
      stateId: 'state-tomb',
      uncertain: true,
    })
    expect(
      JSON.parse(storage.get('lorareader.library_switch') || '{}'),
    ).toMatchObject({
      invalidatedLibraryId: 'lib-seq-2',
      librarySeq: 2,
      stateId: 'state-tomb',
      uncertain: true,
    })

    // Retrying adopts seq=3 and upgrades shared storage from (seq=2, tombstone) to (seq=3, alive).
    await scan(false, undefined, undefined, 'retry')
    expect(scopeUncertain.value).toBe(false)
    expect(assets.value).toEqual([b])
    expect(posted).toHaveLength(2)
    expect(posted[1]).toMatchObject({
      libraryId: 'lib-seq-3',
      librarySeq: 3,
      stateId: 'state-tomb',
    })

    // A late tombstone for seq=2 must NOT invalidate this window already on seq=3.
    expect(
      applyExternalLibrarySwitch({
        sender: 'slow-tab',
        token: 'slow-tab:1',
        invalidatedLibraryId: 'lib-seq-2',
        librarySeq: 2,
        stateId: 'state-tomb',
        uncertain: true,
      }),
    ).toBe(false)
    expect(scopeUncertain.value).toBe(false)
    // A same-seq tombstone for seq=3 DOES invalidate this window on seq=3.
    expect(
      applyExternalLibrarySwitch({
        sender: 'other-tab',
        token: 'other-tab:2',
        invalidatedLibraryId: 'lib-seq-3',
        librarySeq: 3,
        stateId: 'state-tomb',
        uncertain: true,
      }),
    ).toBe(true)
    expect(scopeUncertain.value).toBe(true)
  })

  it.each(['completed', 'failed', 'cancelled'])(
    'retires only the previous completion before a second scan ends as %s',
    async (status) => {
      const config = { library_id: 'repeat-' + status }
      const first = { ...config, directories: ['A'], lora_files: [a] }
      const fetch = vi
        .fn()
        .mockResolvedValueOnce(Response.json(config))
        .mockResolvedValueOnce(Response.json(first))
        .mockResolvedValueOnce(Response.json(config))
        .mockResolvedValueOnce(
          Response.json({
            ...first,
            job_id: 'second',
            status,
            snapshot_version: 1,
            lora_files: [a, b],
          }),
        )
        .mockResolvedValueOnce(Response.json(config))
      vi.stubGlobal('fetch', fetch)
      await scan(true)
      expect(notices.value.map((n) => n.text)).toEqual(['扫描完成 · 1 枚'])
      notify('已复制')
      const copy = notices.value[1]
      const second = scan(true)
      expect(notices.value).toEqual([copy])
      await second
      expect(notices.value.map((n) => n.text)).toEqual(
        status === 'completed' ? ['已复制', '扫描完成 · 2 枚'] : ['已复制'],
      )
    },
  )

  it('streams progressive scan tasks without hijacking active page or bumping revision', async () => {
    const poll = deferred<Response>()
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ library_id: 'prog' }))
      .mockResolvedValueOnce(
        Response.json({
          job_id: 'job-1',
          library_id: 'prog',
          status: 'running',
          phase: 'indexing',
          force: true,
          discovered: 2,
          processed: 1,
          total: 2,
          ready_count: 1,
          snapshot_version: 1,
          has_cached: false,
          partial: true,
          error: '',
          lora_files: [a],
          directories: ['A'],
        }),
      )
      .mockReturnValueOnce(poll.promise)
    vi.stubGlobal('fetch', fetch)
    page.value = '设置'
    const run = scan(true)
    await vi.waitFor(() => expect(scanState.jobId).toBe('job-1'))
    expect(assets.value).toEqual([a])
    expect(scanState.active).toBe(true)
    expect(scanState.partial).toBe(true)
    expect(scanned.value).toBe(false)
    const revBefore = revision.value
    const catBefore = catalogRevision.value
    // User actively navigates to 组合配方 while force scan is still running.
    page.value = '组合配方'
    poll.resolve(
      Response.json({
        job_id: 'job-1',
        library_id: 'prog',
        status: 'completed',
        phase: 'done',
        force: true,
        discovered: 2,
        processed: 2,
        total: 2,
        ready_count: 2,
        snapshot_version: 2,
        has_cached: false,
        partial: false,
        error: '',
        lora_files: [a, b],
        directories: ['A', 'A/B'],
      }),
    )
    await run
    expect(page.value).toBe('组合配方')
    expect(assets.value).toEqual([a, b])
    expect(scanned.value).toBe(true)
    expect(revision.value).toBe(revBefore)
    expect(catalogRevision.value).toBe(catBefore + 1)
    expect(scanState.lastCompletedJobId).toBe('job-1')
    expect(busy.value).toBe('')
  })

  it('deduplicates identical in-flight scans on the same library and patches edited asset', async () => {
    const poll = deferred<Response>()
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ library_id: 'same-lib' }))
      .mockResolvedValueOnce(
        Response.json({
          job_id: 'job-dup',
          library_id: 'same-lib',
          status: 'running',
          phase: 'indexing',
          force: true,
          discovered: 1,
          processed: 0,
          total: 1,
          ready_count: 1,
          snapshot_version: 1,
          has_cached: true,
          partial: false,
          error: '',
          lora_files: [a],
          directories: ['A'],
        }),
      )
      .mockReturnValueOnce(poll.promise)
      .mockResolvedValueOnce(Response.json({ library_id: 'same-lib' }))
    vi.stubGlobal('fetch', fetch)

    const first = scan(true)
    await vi.waitFor(() => expect(scanState.jobId).toBe('job-dup'))
    // Second scan on same library checks /config and attaches without starting a new task.
    const second = scan(true)
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(4))
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(
      patchAsset(a.rel_path, (x) => ({ ...x, config: { notes: 'patched' } })),
    ).toBe(true)
    expect(assets.value[0].config.notes).toBe('patched')

    poll.resolve(
      Response.json({
        job_id: 'job-dup',
        library_id: 'same-lib',
        status: 'completed',
        phase: 'done',
        force: true,
        discovered: 1,
        processed: 1,
        total: 1,
        ready_count: 1,
        snapshot_version: 2,
        has_cached: true,
        partial: false,
        error: '',
        lora_files: [{ ...a, config: { notes: 'patched' } }],
        directories: ['A'],
      }),
    )
    await Promise.all([first, second])
    expect(fetch).toHaveBeenCalledTimes(4)
    expect(assets.value[0].config.notes).toBe('patched')
  })

  it('keeps cached results on failed task and clears busy cleanly', async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ library_id: 'fail-lib' }))
      .mockResolvedValueOnce(
        Response.json({
          job_id: 'job-fail',
          library_id: 'fail-lib',
          status: 'running',
          phase: 'indexing',
          force: true,
          discovered: 1,
          processed: 0,
          total: 1,
          ready_count: 1,
          snapshot_version: 1,
          has_cached: true,
          partial: false,
          error: '',
          lora_files: [a],
          directories: ['A'],
        }),
      )
      .mockResolvedValueOnce(
        Response.json({
          job_id: 'job-fail',
          library_id: 'fail-lib',
          status: 'failed',
          phase: 'error',
          force: true,
          discovered: 1,
          processed: 0,
          total: 1,
          ready_count: 1,
          snapshot_version: 1,
          has_cached: true,
          partial: false,
          error: 'File operation failed',
        }),
      )
    vi.stubGlobal('fetch', fetch)
    await scan(true)
    expect(assets.value).toEqual([a])
    expect(problem.value).toContain('仍显示上次扫描结果')
    expect(busy.value).toBe('')
    expect(scanState.active).toBe(false)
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

describe('library-scoped request invalidation', () => {
  afterEach(() => vi.unstubAllGlobals())

  const conflict = (error = 'Library changed') =>
    Response.json({ error }, { status: 409 })
  async function catalog(id: string) {
    const library_id = id
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ library_id }))
      .mockResolvedValueOnce(
        Response.json({ library_id, directories: ['A'], lora_files: [a] }),
      )
    vi.stubGlobal('fetch', fetch)
    await scan()
    return fetch
  }

  it('clears the current scope and presents a single global retry', async () => {
    const fetch = await catalog('current')
    notices.value = [{ id: 1, text: 'old' }]
    fetch.mockResolvedValueOnce(conflict())
    const scope = effectScope()
    const state = scope.run(() => useLatest())!
    await state.load(() => request('previews', 'current'))
    expect(state.error.value).toBe('')
    expect(problem.value).toContain('其他窗口')
    expect(scopeUncertain.value).toBe(true)
    expect(assets.value).toEqual([])
    expect(notices.value).toEqual([])
    scope.stop()
  })

  it.each(['same', 'different'])(
    'ignores late 409 after scanning %s ID',
    async (id) => {
      const fetch = await catalog('same')
      const slow = deferred<Response>()
      fetch.mockReturnValueOnce(slow.promise)
      const old = request('health', 'same')
      await catalog(id)
      slow.resolve(conflict())
      await expect(old).rejects.toThrow('Library changed')
      expect(assets.value).toEqual([a])
      expect(scopeUncertain.value).toBe(false)
      expect(problem.value).toBe('')
    },
  )

  it('retains drafts through writes and clears on last release', async () => {
    const fetch = await catalog('draft')
    const scope = effectScope()
    const writing = ref(true)
    scope.run(() => {
      useDraftProtection(() => true)
      useDraftProtection(() => writing.value)
    })
    fetch.mockResolvedValueOnce(conflict())
    await expect(request('update-config', 'draft', {})).rejects.toThrow(
      'Library changed',
    )
    writing.value = false
    expect(scopeUncertain.value).toBe(true)
    expect(protectedDraft.value).toBe(true)
    expect(assets.value).toEqual([a])
    scope.stop()
    expect(protectedDraft.value).toBe(false)
    expect(assets.value).toEqual([])
  })

  it.each([
    ['current', 'Config field changed'],
    ['current', 'Preview changed'],
    ['current', 'Costume preview changed'],
    ['current', 'Recipe changed'],
    ['current', 'Library busy'],
    ['current', 'Restore previous library first'],
    ['other', 'Library changed'],
    ['', 'Library changed'],
  ])('does not clear on %s / %s', async (id, error) => {
    const fetch = await catalog('current')
    fetch.mockResolvedValueOnce(conflict(error))
    await expect(
      request(id ? 'update-config' : 'config', id, {}),
    ).rejects.toThrow(error)
    expect(scopeUncertain.value).toBe(false)
    expect(assets.value).toEqual([a])
    expect(problem.value).toBe('')
  })

  it('preserves confirmed edits across older scan batches and completions', async () => {
    const batch = deferred<Response>()
    const done = deferred<Response>()
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ library_id: 'edit-race' }))
      .mockResolvedValueOnce(
        Response.json({
          job_id: 'job-race',
          library_id: 'edit-race',
          status: 'running',
          phase: 'indexing',
          force: true,
          discovered: 2,
          processed: 0,
          total: 2,
          ready_count: 1,
          snapshot_version: 1,
          mutation_seq: 0,
          has_cached: true,
          partial: false,
          error: '',
          lora_files: [a],
          directories: ['A'],
        }),
      )
      .mockReturnValueOnce(batch.promise)
      .mockReturnValueOnce(done.promise)
    vi.stubGlobal('fetch', fetch)

    const running = scan(true)
    await vi.waitFor(() => expect(scanState.jobId).toBe('job-race'))

    // Confirmed edit arrives at mutation_seq=1 while scan snapshot is still at 0.
    patchAsset(
      a.rel_path,
      (x) => ({
        ...x,
        config: { ...x.config, activation_text: 'skylineQA' },
        covers: ['/preview?path=A&file=new.png'],
        cover_stamps: ['img-new'],
      }),
      1,
    )
    expect(assets.value[0].config.activation_text).toBe('skylineQA')

    // Stale progressive batch (mutation_seq=0) must NOT clobber the confirmed edit.
    batch.resolve(
      Response.json({
        job_id: 'job-race',
        library_id: 'edit-race',
        status: 'running',
        phase: 'indexing',
        force: true,
        discovered: 2,
        processed: 1,
        total: 2,
        ready_count: 2,
        snapshot_version: 2,
        mutation_seq: 0,
        has_cached: false,
        partial: true,
        error: '',
        lora_files: [a, b],
        directories: ['A', 'A/B'],
      }),
    )
    await vi.waitFor(() => expect(assets.value).toHaveLength(2))
    expect(assets.value[0].config.activation_text).toBe('skylineQA')
    expect(assets.value[0].cover_stamps).toEqual(['img-new'])

    // Stale completed response (mutation_seq=0) must STILL preserve the edit.
    done.resolve(
      Response.json({
        job_id: 'job-race',
        library_id: 'edit-race',
        status: 'completed',
        phase: 'done',
        force: true,
        discovered: 2,
        processed: 2,
        total: 2,
        ready_count: 2,
        snapshot_version: 3,
        mutation_seq: 0,
        has_cached: false,
        partial: false,
        error: '',
        lora_files: [a, b],
        directories: ['A', 'A/B'],
      }),
    )
    await running
    expect(assets.value[0].config.activation_text).toBe('skylineQA')
    expect(assets.value[0].cover_stamps).toEqual(['img-new'])
    expect(scanState.lastCompletedJobId).toBe('')
  })

  it('invalidates scope on library_changed cancellation while keeping active drafts', async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ library_id: 'win-a' }))
      .mockResolvedValueOnce(
        Response.json({
          job_id: 'job-win',
          library_id: 'win-a',
          status: 'running',
          phase: 'indexing',
          force: true,
          discovered: 1,
          processed: 0,
          total: 1,
          ready_count: 1,
          snapshot_version: 1,
          mutation_seq: 0,
          has_cached: true,
          partial: false,
          error: '',
          lora_files: [a],
          directories: ['A'],
        }),
      )
      .mockResolvedValueOnce(
        Response.json({
          job_id: 'job-win',
          library_id: 'win-a',
          status: 'cancelled',
          phase: 'cancelled',
          cancel_reason: 'library_changed',
          force: true,
          discovered: 1,
          processed: 0,
          total: 1,
          ready_count: 1,
          snapshot_version: 1,
          mutation_seq: 0,
          has_cached: true,
          partial: false,
          error: '',
        }),
      )
    vi.stubGlobal('fetch', fetch)
    const scope = effectScope()
    scope.run(() => useDraftProtection(() => true))
    await scan(true)
    expect(scopeUncertain.value).toBe(true)
    expect(problem.value).toContain('其他窗口')
    expect(notices.value).toEqual([])
    expect(assets.value).toEqual([a])
    scope.stop()
    expect(assets.value).toEqual([])
  })

  it('does not deduplicate refreshCatalog onto an in-flight scan and discards stale completed poll', async () => {
    const stalePoll = deferred<Response>()
    const moved: Asset = {
      ...a,
      rel_path: 'A/B/alpha.safetensors',
      relative_path: 'A/B',
    }
    const fetch = vi
      .fn()
      // Initial force scan: /config -> POST /scan-tasks -> held GET /scan-tasks/job-old
      .mockResolvedValueOnce(Response.json({ library_id: 'move-lib' }))
      .mockResolvedValueOnce(
        Response.json({
          job_id: 'job-old',
          library_id: 'move-lib',
          status: 'running',
          phase: 'indexing',
          force: true,
          discovered: 1,
          processed: 0,
          total: 1,
          ready_count: 1,
          snapshot_version: 1,
          mutation_seq: 0,
          has_cached: true,
          partial: false,
          error: '',
          lora_files: [a],
          directories: ['A', 'A/B'],
        }),
      )
      .mockReturnValueOnce(stalePoll.promise)
      // POST /move-lora returns X-Mutation-Seq: 2
      .mockResolvedValueOnce(
        Response.json(
          { status: 'success', moved_files: ['alpha.safetensors'] },
          { headers: { 'X-Mutation-Seq': '2' } },
        ),
      )
      // refreshCatalog starts a fresh scan: /config -> POST /scan-tasks (fresh) -> GET /scan-tasks/job-new
      .mockResolvedValueOnce(Response.json({ library_id: 'move-lib' }))
      .mockResolvedValueOnce(
        Response.json({
          job_id: 'job-new',
          library_id: 'move-lib',
          status: 'running',
          phase: 'discovering',
          force: false,
          discovered: 0,
          processed: 0,
          total: 0,
          ready_count: 0,
          snapshot_version: 0,
          mutation_seq: 2,
          has_cached: false,
          partial: false,
          error: '',
        }),
      )
      .mockResolvedValueOnce(
        Response.json({
          job_id: 'job-new',
          library_id: 'move-lib',
          status: 'completed',
          phase: 'done',
          force: false,
          discovered: 1,
          processed: 1,
          total: 1,
          ready_count: 1,
          snapshot_version: 1,
          mutation_seq: 2,
          has_cached: false,
          partial: false,
          error: '',
          lora_files: [moved],
          directories: ['A', 'A/B'],
        }),
      )
    vi.stubGlobal('fetch', fetch)

    const oldScan = scan(true)
    await vi.waitFor(() => expect(scanState.jobId).toBe('job-old'))

    // Confirmed move advances causal clock via X-Mutation-Seq header.
    await request('move-lora', 'move-lib', {
      sourcePath: 'A',
      targetPath: 'A/B',
      loraName: 'alpha',
    })
    expect(latestMutationSeq()).toBe(2)

    await refreshCatalog('move-lib', latestMutationSeq())
    expect(assets.value.map((x) => x.rel_path)).toEqual([
      'A/B/alpha.safetensors',
    ])
    // Verify POST /scan-tasks sent fresh=true and min_mutation_seq=2.
    const startInit = fetch.mock.calls[5][1] as RequestInit
    expect(JSON.parse(String(startInit.body))).toEqual({
      force: false,
      fresh: true,
      min_mutation_seq: 2,
    })

    // Releasing the delayed pre-move completed response must NOT resurrect old path.
    stalePoll.resolve(
      Response.json({
        job_id: 'job-old',
        library_id: 'move-lib',
        status: 'completed',
        phase: 'done',
        force: true,
        discovered: 1,
        processed: 1,
        total: 1,
        ready_count: 1,
        snapshot_version: 2,
        mutation_seq: 0,
        has_cached: true,
        partial: false,
        error: '',
        lora_files: [a],
        directories: ['A', 'A/B'],
      }),
    )
    await oldScan
    expect(notices.value).toEqual([])
    expect(assets.value.map((x) => x.rel_path)).toEqual([
      'A/B/alpha.safetensors',
    ])
  })

  it('refuses plain scan deduplication after a confirmed X-Mutation-Seq write', async () => {
    const stalePoll = deferred<Response>()
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ library_id: 'seq-dedup' }))
      .mockResolvedValueOnce(
        Response.json({
          job_id: 'job-s1',
          library_id: 'seq-dedup',
          status: 'running',
          phase: 'indexing',
          force: true,
          discovered: 1,
          processed: 0,
          total: 1,
          ready_count: 1,
          snapshot_version: 1,
          mutation_seq: 0,
          has_cached: true,
          partial: false,
          error: '',
          lora_files: [a],
          directories: ['A'],
        }),
      )
      .mockReturnValueOnce(stalePoll.promise)
      .mockResolvedValueOnce(
        Response.json(
          { status: 'success' },
          { headers: { 'X-Mutation-Seq': '1' } },
        ),
      )
      .mockResolvedValueOnce(Response.json({ library_id: 'seq-dedup' }))
      .mockResolvedValueOnce(
        Response.json({
          job_id: 'job-s2',
          library_id: 'seq-dedup',
          status: 'completed',
          phase: 'done',
          force: false,
          discovered: 1,
          processed: 1,
          total: 1,
          ready_count: 1,
          snapshot_version: 1,
          mutation_seq: 1,
          has_cached: false,
          partial: false,
          error: '',
          lora_files: [{ ...a, config: { notes: 'after-write' } }],
          directories: ['A'],
        }),
      )
    vi.stubGlobal('fetch', fetch)

    const oldScan = scan(true)
    await vi.waitFor(() => expect(scanState.jobId).toBe('job-s1'))
    await request('update-config', 'seq-dedup', { path: 'A' })
    // Even plain scan(false) must not attach to pre-mutation job-s1.
    await scan(false, undefined, 'seq-dedup')
    expect(assets.value[0].config.notes).toBe('after-write')
    stalePoll.resolve(
      Response.json({
        job_id: 'job-s1',
        library_id: 'seq-dedup',
        status: 'completed',
        phase: 'done',
        force: true,
        discovered: 1,
        processed: 1,
        total: 1,
        ready_count: 1,
        snapshot_version: 2,
        mutation_seq: 0,
        has_cached: true,
        partial: false,
        error: '',
        lora_files: [a],
        directories: ['A'],
      }),
    )
    await oldScan
    expect(notices.value).toEqual([])
    expect(assets.value[0].config.notes).toBe('after-write')
  })
})
