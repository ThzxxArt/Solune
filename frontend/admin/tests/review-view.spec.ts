import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

vi.mock('naive-ui', () => import('./helpers/naive-mock'))
vi.mock('@/lib/api', () => import('./helpers/api-mock'))
vi.mock('@/ui', () => import('./helpers/ui-mock'))

import { api } from '@/lib/api'
import { message } from '@/ui'
import ReviewView from '@/views/ReviewView.vue'

const mockApi = vi.mocked(api)

function mountView() {
  return mount(ReviewView)
}

function buttonWithText(root: { findAll: (selector: string) => any[] }, text: string) {
  const button = root.findAll('button').find((b) => b.text().includes(text))
  if (!button) throw new Error(`button not found: ${text}`)
  return button
}

const entries = [
  {
    item: {
      id: 'i1',
      title: '待定电影',
      kind: 'movie',
      year: 2020,
      originalTitle: 'Original Movie',
      overview: '原始简介',
      genres: ['动作', '剧情'],
    },
    files: [{ id: 'f1', relPath: 'movies/a.mkv', size: 100 }],
    candidates: [
      {
        id: 'c1',
        provider: 'tmdb',
        externalId: '1',
        score: 0.8,
        title: '候选A',
        originalTitle: '候选A',
        year: 2020,
        overview: '简介A',
        posterUrl: 'https://example.com/poster.jpg',
        status: 'pending',
      },
      {
        id: 'c2',
        provider: 'unknown-provider',
        externalId: '2',
        score: 0.5,
        title: '',
        originalTitle: 'Other',
        year: null,
        overview: '',
        posterUrl: null,
        status: 'applied',
      },
      {
        id: 'c3',
        provider: 'nfo',
        externalId: '3',
        score: 0.2,
        title: '候选C',
        originalTitle: '',
        year: null,
        overview: '',
        posterUrl: null,
        status: 'pending',
      },
    ],
  },
  {
    item: { id: 'i2', title: '无候选剧集', kind: 'series', year: null },
    files: [],
    candidates: [],
  },
]

describe('ReviewView.vue', () => {
  beforeEach(() => {
    mockApi.mockReset()
    vi.mocked(message.success).mockClear()
    vi.mocked(message.error).mockClear()
    vi.mocked(message.warning).mockClear()
  })

  it('loads review queue and renders entries, candidates and empty candidate hint', async () => {
    let resolveLoad!: (value: any) => void
    mockApi.mockImplementationOnce(() => new Promise((resolve) => (resolveLoad = resolve)))
    const wrapper = mountView()
    expect(buttonWithText(wrapper.find('.page-head'), '刷新').attributes('data-loading')).toBe('true')
    resolveLoad({ items: entries, total: 2 })
    await flushPromises()

    expect(mockApi).toHaveBeenCalledWith('/admin/review', { query: { limit: 50 } })
    expect(wrapper.findAll('.review-card')).toHaveLength(2)
    expect(wrapper.text()).toContain('待定电影')
    expect(wrapper.text()).toContain('movies/a.mkv')
    expect(wrapper.text()).toContain('2020')
    expect(wrapper.text()).toContain('没有找到候选')
    expect(wrapper.findAll('.cand')).toHaveLength(3)
    expect(wrapper.text()).toContain('候选A')
    expect(wrapper.text()).toContain('TMDB')
    expect(wrapper.text()).toContain('unknown-provider')
    expect(wrapper.text()).toContain('本地 NFO')
    expect(wrapper.text()).toContain('未命名候选')
    expect(wrapper.text()).toContain('Other')
    expect(wrapper.text()).toContain('（没有简介）')
    expect(wrapper.text()).toContain('80%')
    expect(wrapper.text()).toContain('50%')
    expect(wrapper.text()).toContain('20%')
    expect(wrapper.findAll('.cand')[0].find('img').attributes('src')).toBe('https://example.com/poster.jpg')
    expect(wrapper.findAll('.cand')[1].classes()).toContain('applied')
    expect(wrapper.findAll('.cand')[0].classes()).not.toContain('applied')
    expect(wrapper.findAll('.cand')[2].find('.cand__glyph').text()).toBe('候选')
    expect(wrapper.findAll('.cand')[1].find('.cand__glyph').text()).toBe('?')
    const tags = wrapper.findAll('.cand__top .n-tag')
    expect(tags[0].attributes('data-type')).toBe('success')
    expect(tags[1].attributes('data-type')).toBe('warning')
    expect(tags[2].attributes('data-type')).toBe('error')
  })

  it('loads additional review entries with offset', async () => {
    const third = {
      item: { id: 'i3', title: '第三部待定', kind: 'movie', year: 2021 },
      files: [],
      candidates: [],
    }
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/review' && options?.query?.offset === 2) {
        return { items: [third], total: 3 }
      }
      if (path === '/admin/review') return { items: entries, total: 3 }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.findAll('.review-card')).toHaveLength(2)
    expect(wrapper.find('.review-more button').text()).toContain('2 / 3')
    await wrapper.find('.review-more button').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/admin/review', { query: { limit: 50, offset: 2 } })
    expect(wrapper.findAll('.review-card')).toHaveLength(3)
    expect(wrapper.find('.review-more').exists()).toBe(false)
  })

  it('advances past duplicate review pages without hiding load more prematurely', async () => {
    const third = {
      item: { id: 'i3', title: '第三部待定', kind: 'movie', year: 2021 },
      files: [],
      candidates: [],
    }
    const offsets: number[] = []
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path !== '/admin/review') return {}
      const offset = Number(options?.query?.offset || 0)
      offsets.push(offset)
      if (offset === 0) return { items: entries, total: 4 }
      if (offset === 2) return { items: [entries[0]], total: 4 }
      if (offset === 3) return { items: [third], total: 4 }
      return { items: [], total: 4 }
    })
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.find('.review-more button').text()).toContain('2 / 4')
    await wrapper.find('.review-more button').trigger('click')
    await flushPromises()
    expect(offsets).toEqual([0, 2, 3])
    expect(wrapper.findAll('.review-card')).toHaveLength(3)
    expect(wrapper.find('.review-more button').text()).toContain('3 / 4')
  })

  it('hides poster on image error', async () => {
    mockApi.mockResolvedValue({ items: entries, total: 2 })
    const wrapper = mountView()
    await flushPromises()
    const img = wrapper.findAll('.cand')[0].find('img')
    await img.trigger('error')
    expect((img.element as HTMLImageElement).style.display).toBe('none')
  })

  it('shows empty state when there are no pending entries', async () => {
    mockApi.mockResolvedValue({ items: [], total: 0 })
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.find('.empty-review').exists()).toBe(true)
    expect(wrapper.text()).toContain('太棒了，没有等待确认的条目')
  })

  it('reports load failures and refreshes manually', async () => {
    mockApi.mockRejectedValueOnce(new Error('队列加载失败')).mockResolvedValueOnce({ items: [], total: 0 })
    const wrapper = mountView()
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('队列加载失败')
    expect(wrapper.text()).toContain('队列加载失败')
    expect(wrapper.find('.empty-review').exists()).toBe(false)
    await buttonWithText(wrapper.find('.page-head'), '刷新').trigger('click')
    await flushPromises()
    expect(wrapper.find('.empty-review').exists()).toBe(true)
    expect(mockApi).toHaveBeenCalledTimes(2)
  })

  it('retries from the error panel and shows a loading state before entries arrive', async () => {
    let resolveRetry!: (v: any) => void
    mockApi.mockRejectedValueOnce(new Error('暂时不可用')).mockImplementationOnce(() => new Promise((r) => (resolveRetry = r)))
    const wrapper = mountView()
    await flushPromises()
    await buttonWithText(wrapper.find('.panel'), '重试').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('正在加载…')
    resolveRetry({ items: entries, total: 2 })
    await flushPromises()
    expect(wrapper.findAll('.review-card')).toHaveLength(2)
  })

  it('keeps existing entries when a later refresh fails', async () => {
    mockApi
      .mockResolvedValueOnce({ items: entries, total: 2 })
      .mockRejectedValueOnce(new Error('刷新失败'))
    const wrapper = mountView()
    await flushPromises()
    await buttonWithText(wrapper.find('.page-head'), '刷新').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('刷新失败')
    expect(wrapper.findAll('.review-card')).toHaveLength(2)
  })

  it('applies candidates, shows busy state and handles outcomes and errors', async () => {
    let resolveMatch!: (value: any) => void
    let matchOutcome: any = null
    let rejectMatch = false
    let pendingResolve: ((value: any) => void) | null = null
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/review') return { items: entries, total: 2 }
      if (path.endsWith('/match') && options.method === 'POST') {
        if (rejectMatch) throw new Error('应用失败')
        if (matchOutcome === null) return new Promise((resolve) => (resolveMatch = resolve))
        return { outcome: matchOutcome }
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    const candidateButtons = () => wrapper.findAll('.cand').map((c) => c.find('button'))
    await candidateButtons()[0].trigger('click')
    await flushPromises()
    expect(candidateButtons()[0].attributes('data-loading')).toBe('true')
    expect(candidateButtons()[1].attributes('disabled')).toBeDefined()
    expect(candidateButtons()[2].attributes('disabled')).toBeDefined()
    resolveMatch({ outcome: 'applied' })
    await flushPromises()
    expect(message.success).toHaveBeenCalledWith('已应用候选元数据')
    expect(mockApi).toHaveBeenCalledWith('/admin/items/i1/match', {
      method: 'POST',
      body: { candidateId: 'c1' },
    })

    matchOutcome = 'partial'
    await candidateButtons()[2].trigger('click')
    await flushPromises()
    expect(message.success).toHaveBeenCalledWith('应用完成（partial）')

    rejectMatch = true
    await candidateButtons()[2].trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('应用失败')
    expect(pendingResolve).toBeNull()
    // Already-applied candidates are disabled instead of re-submitting duplicate requests.
    expect(candidateButtons()[1].attributes('disabled')).toBeDefined()
  })

  it('ignores entries with success and error handling', async () => {
    let failIgnore = false
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/review') return { items: entries, total: 2 }
      if (path.endsWith('/ignore') && options.method === 'POST') {
        if (failIgnore) throw new Error('忽略失败')
        return {}
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    let card = wrapper.findAll('.review-card')[0]
    await card.find('.popconfirm-confirm').trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledWith('/admin/items/i1/ignore', { method: 'POST' })
    expect(message.success).toHaveBeenCalledWith('已忽略，条目将使用文件名信息')

    failIgnore = true
    card = wrapper.findAll('.review-card')[0]
    await card.find('.popconfirm-confirm').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('忽略失败')
  })

  it('re-enriches entries with all outcome messages and error handling', async () => {
    const outcomes = ['applied', 'needs_review', 'nothing_new', 'no_provider']
    let failEnrich = false
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/review') return { items: entries, total: 2 }
      if (path.endsWith('/enrich') && options.method === 'POST') {
        if (failEnrich) throw new Error('重新刮削失败')
        return { outcome: outcomes.shift() }
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    const clickEnrich = async () => {
      const card = wrapper.findAll('.review-card')[0]
      await buttonWithText(card.find('.review-card__actions'), '重新刮削').trigger('click')
      await flushPromises()
    }

    await clickEnrich()
    expect(message.success).toHaveBeenLastCalledWith('已重新刮削并自动应用')
    await clickEnrich()
    expect(message.success).toHaveBeenLastCalledWith('重新刮削完成，仍需你确认')
    await clickEnrich()
    expect(message.success).toHaveBeenLastCalledWith('没有找到新的候选')
    await clickEnrich()
    expect(message.success).toHaveBeenLastCalledWith('当前没有可用的刮削源')

    failEnrich = true
    await clickEnrich()
    expect(message.error).toHaveBeenCalledWith('重新刮削失败')
    expect(mockApi).toHaveBeenCalledWith('/admin/items/i1/enrich', { method: 'POST' })
  })

  it('validates and saves manual edits, then opens defaults for minimal items', async () => {
    let patchBody: any
    let patchPath = ''
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/review') return { items: entries, total: 2 }
      if (options.method === 'PATCH') {
        patchPath = path
        patchBody = options.body
        return {}
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    const firstCard = wrapper.findAll('.review-card')[0]
    await buttonWithText(firstCard.find('.review-card__actions'), '手动编辑').trigger('click')
    expect(wrapper.find('.n-modal-title').text()).toBe('手动编辑条目')
    const textInputs = wrapper.findAll('.n-modal input[type="text"]')
    expect((textInputs[0].element as HTMLInputElement).value).toBe('待定电影')
    expect((textInputs[1].element as HTMLInputElement).value).toBe('Original Movie')
    expect((textInputs[2].element as HTMLInputElement).value).toBe('动作，剧情')
    expect((wrapper.find('.n-modal input[type="number"]').element as HTMLInputElement).value).toBe('2020')
    expect((wrapper.find('.n-modal textarea').element as HTMLTextAreaElement).value).toBe('原始简介')

    await textInputs[0].setValue('   ')
    await buttonWithText(wrapper.find('.n-modal-footer'), '保存').trigger('click')
    expect(message.warning).toHaveBeenCalledWith('标题不能为空')
    expect(patchBody).toBeUndefined()

    await textInputs[0].setValue(' 新标题 ')
    await textInputs[1].setValue(' 新原名 ')
    await textInputs[2].setValue('动作， 喜剧, ,悬疑')
    await wrapper.find('.n-modal input[type="number"]').setValue('2021')
    await wrapper.find('.n-modal textarea').setValue('新简介')
    await buttonWithText(wrapper.find('.n-modal-footer'), '保存').trigger('click')
    await flushPromises()

    expect(patchPath).toBe('/admin/items/i1')
    expect(patchBody).toEqual({
      title: '新标题',
      originalTitle: '新原名',
      year: 2021,
      overview: '新简介',
      genres: ['动作', '喜剧', '悬疑'],
      tags: [],
      ageRating: 0,
      locked: [],
    })
    expect(message.success).toHaveBeenCalledWith('条目信息已更新')
    expect(wrapper.find('.n-modal').exists()).toBe(false)

    const secondCard = wrapper.findAll('.review-card')[1]
    await buttonWithText(secondCard.find('.review-card__actions'), '手动编辑').trigger('click')
    const defaults = wrapper.findAll('.n-modal input[type="text"]')
    expect((defaults[0].element as HTMLInputElement).value).toBe('无候选剧集')
    expect((defaults[1].element as HTMLInputElement).value).toBe('')
    expect((defaults[2].element as HTMLInputElement).value).toBe('')
    expect((wrapper.find('.n-modal input[type="number"]').element as HTMLInputElement).value).toBe('')
    await wrapper.find('.n-modal-footer').findAll('button')[0].trigger('click')
    expect(wrapper.find('.n-modal').exists()).toBe(false)
  })

  it('reports manual edit failures', async () => {
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/review') return { items: entries, total: 2 }
      if (options.method === 'PATCH') throw new Error('保存条目失败')
      return {}
    })
    const wrapper = mountView()
    await flushPromises()
    await buttonWithText(wrapper.findAll('.review-card')[0].find('.review-card__actions'), '手动编辑').trigger('click')
    await buttonWithText(wrapper.find('.n-modal-footer'), '保存').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('保存条目失败')
    expect(wrapper.find('.n-modal').exists()).toBe(true)
  })

  it('clears loading when an action refresh supersedes a pending header load', async () => {
    let reviewCalls = 0
    let resolveRefresh!: (v: any) => void
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/review') {
        const query = options.query || {}
        if (!query.offset && query.limit === 50) {
          reviewCalls += 1
          if (reviewCalls === 2) return new Promise((r) => (resolveRefresh = r))
          return { items: entries, total: 2 }
        }
        return { items: entries, total: 2 }
      }
      if (path.endsWith('/match') && options.method === 'POST') return { outcome: 'applied' }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()
    await buttonWithText(wrapper.find('.page-head'), '刷新').trigger('click')
    await flushPromises()
    expect(buttonWithText(wrapper.find('.page-head'), '刷新').attributes('data-loading')).toBe('true')

    const candidate = wrapper.findAll('.cand')[0]
    await buttonWithText(candidate, '应用此候选').trigger('click')
    await flushPromises()
    expect(buttonWithText(wrapper.find('.page-head'), '刷新').attributes('data-loading')).toBeUndefined()
    expect(wrapper.findAll('.review-card')).toHaveLength(2)

    resolveRefresh({ items: [], total: 0 })
    await flushPromises()
    expect(wrapper.findAll('.review-card')).toHaveLength(2)
  })

  it('keeps a newer loading-more state when superseded pagination settles later', async () => {
    let resolveOldMore: ((v: any) => void) | null = null
    let resolveNewMore: ((v: any) => void) | null = null
    const third = {
      item: { id: 'i3', title: '第三部待定', kind: 'movie', year: 2021 },
      files: [],
      candidates: [],
    }
    const fourth = {
      item: { id: 'i4', title: '第四部待定', kind: 'movie', year: 2022 },
      files: [],
      candidates: [],
    }
    let refreshCalls = 0
    let moreCalls = 0
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path !== '/admin/review') return {}
      if (options.query?.offset === 2) {
        moreCalls += 1
        const capture = moreCalls === 1 ? (resolve: (v: any) => void) => (resolveOldMore = resolve) : (resolve: (v: any) => void) => (resolveNewMore = resolve)
        return new Promise(capture)
      }
      refreshCalls += 1
      return { items: entries, total: 4 }
    })
    const wrapper = mountView()
    await flushPromises()
    await wrapper.find('.review-more button').trigger('click')
    expect(wrapper.find('.review-more button').attributes('data-loading')).toBe('true')

    await buttonWithText(wrapper.find('.page-head'), '刷新').trigger('click')
    await flushPromises()
    expect(refreshCalls).toBeGreaterThanOrEqual(2)
    await wrapper.find('.review-more button').trigger('click')
    expect(wrapper.find('.review-more button').attributes('data-loading')).toBe('true')
    expect(resolveOldMore).not.toBeNull()
    expect(resolveNewMore).not.toBeNull()

    resolveOldMore!({ items: [third], total: 4 })
    await flushPromises()
    expect(wrapper.find('.review-more button').attributes('data-loading')).toBe('true')

    resolveNewMore!({ items: [fourth], total: 4 })
    await flushPromises()
    expect(wrapper.findAll('.review-card')).toHaveLength(3)
    expect(wrapper.text()).toContain('第四部待定')
    expect(wrapper.text()).not.toContain('第三部待定')
  })

  it('resets loading-more even when pagination is superseded by a refresh', async () => {
    let resolveMore!: (v: any) => void
    const third = {
      item: { id: 'i3', title: '第三部待定', kind: 'movie', year: 2021 },
      files: [],
      candidates: [],
    }
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path !== '/admin/review') return {}
      if (options.query?.offset === 2) return new Promise((r) => (resolveMore = r))
      return { items: entries, total: 3 }
    })
    const wrapper = mountView()
    await flushPromises()
    await wrapper.find('.review-more button').trigger('click')
    await flushPromises()
    expect(wrapper.find('.review-more button').attributes('data-loading')).toBe('true')

    await buttonWithText(wrapper.find('.page-head'), '刷新').trigger('click')
    await flushPromises()
    expect(buttonWithText(wrapper.find('.page-head'), '刷新').attributes('data-loading')).toBeUndefined()

    resolveMore({ items: [third], total: 3 })
    await flushPromises()
    const more = wrapper.find('.review-more button')
    expect(more.exists()).toBe(true)
    expect(more.attributes('data-loading')).toBeUndefined()

    await more.trigger('click')
    await flushPromises()
    expect(mockApi.mock.calls.filter(([p, o]) => p === '/admin/review' && o?.query?.offset === 2)).toHaveLength(2)
  })
})
