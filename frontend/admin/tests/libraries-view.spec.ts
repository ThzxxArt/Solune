import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

vi.mock('naive-ui', () => import('./helpers/naive-mock'))
vi.mock('@/lib/api', () => import('./helpers/api-mock'))
vi.mock('@/ui', () => import('./helpers/ui-mock'))

import { api } from '@/lib/api'
import { message } from '@/ui'
import LibrariesView from '@/views/LibrariesView.vue'

const mockApi = vi.mocked(api)
const mountedWrappers: ReturnType<typeof mount>[] = []

function mountView() {
  const wrapper = mount(LibrariesView)
  mountedWrappers.push(wrapper)
  return wrapper
}

function buttonWithText(root: ReturnType<typeof mount>, text: string) {
  const button = root.findAll('button').find((b) => b.text().includes(text))
  if (!button) throw new Error(`button not found: ${text}`)
  return button
}

const kinds = [
  { kind: 'series', label: '剧集', description: '连续剧' },
  { kind: 'movie', label: '电影', description: '' },
]

const libraries = [
  {
    id: 'l1',
    name: '电影',
    kind: 'movie',
    kindInfo: { label: '电影', accent: '#123456' },
    itemCount: 3,
    fileCount: 4,
    paths: [{ id: 'p1', rootPath: '/media/movies' }],
    scanJob: { message: '正在扫描', progress: 0.42 },
  },
  {
    id: 'l2',
    name: '剧集',
    kind: 'series',
    kindInfo: null,
    itemCount: 0,
    paths: undefined,
  },
  {
    id: 'l3',
    name: '待扫',
    kind: 'series',
    itemCount: 1,
    scanJob: { progress: 1.2 },
  },
]

describe('LibrariesView.vue', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    mockApi.mockReset()
    vi.mocked(message.success).mockClear()
    vi.mocked(message.error).mockClear()
    vi.mocked(message.warning).mockClear()
  })

  afterEach(() => {
    for (const wrapper of mountedWrappers.splice(0)) wrapper.unmount()
    vi.useRealTimers()
  })

  it('skips overlapping scan polling while a refresh is in flight', async () => {
    mockApi.mockResolvedValueOnce({ items: libraries, kinds })
    const wrapper = mountView()
    await flushPromises()
    let resolvePoll!: (value: any) => void
    mockApi.mockImplementationOnce(() => new Promise((resolve) => (resolvePoll = resolve)))
    await vi.advanceTimersByTimeAsync(2500)
    await Promise.resolve()
    expect(mockApi).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(2500)
    await vi.advanceTimersByTimeAsync(2500)
    expect(mockApi).toHaveBeenCalledTimes(2)
    resolvePoll({ items: libraries, kinds })
    await flushPromises()
    mockApi.mockResolvedValueOnce({ items: libraries, kinds })
    await vi.advanceTimersByTimeAsync(2500)
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(3)
    expect(wrapper.findAll('.lib-card')).toHaveLength(3)
  })

  it('uses English kind labels and descriptions when the admin interface is in English', async () => {
    const { setLocale } = await import('@/lib/i18n')
    setLocale('en')
    try {
      mockApi.mockResolvedValueOnce({
        items: [
          {
            id: 'l1',
            name: 'Movies',
            kind: 'movie',
            kindInfo: { label: '电影', labelEn: 'Movie' },
            itemCount: 1,
          },
        ],
        kinds: [
          {
            kind: 'movie',
            label: '电影',
            labelEn: 'Movie',
            description: '收藏每一部值得反复回味的电影。',
          },
        ],
        storages: [],
      })
      const wrapper = mountView()
      await flushPromises()
      expect(wrapper.findAll('.lib-card')[0].find('.lib-card__tags').text()).toContain('Movie')
      await buttonWithText(wrapper, 'New Library').trigger('click')
      await flushPromises()
      expect(wrapper.find('select').text()).toContain('Every film worth rewatching.')
    } finally {
      setLocale('zh-CN')
    }
  })

  it('renders loading state, loads libraries and shows scan progress', async () => {
    let resolveLoad!: (value: any) => void
    mockApi.mockImplementationOnce(() => new Promise((resolve) => (resolveLoad = resolve)))
    const wrapper = mountView()
    expect(wrapper.find('.page-head__actions button').attributes('data-loading')).toBe('true')
    resolveLoad({ items: libraries, kinds })
    await flushPromises()

    expect(wrapper.text()).toContain('共 2 种可用')
    expect(wrapper.findAll('.lib-card')).toHaveLength(3)
    expect(wrapper.findAll('.lib-card')[0].find('.lib-card__tags').text()).toContain('电影')
    expect(wrapper.findAll('.lib-card')[1].find('.lib-card__tags').text()).toContain('series')
    expect(wrapper.text()).toContain('/media/movies')
    expect(wrapper.text()).toContain('3 部作品 · 4 个文件')
    expect(wrapper.text()).toContain('正在扫描')
    expect(wrapper.text()).toContain('42%')
    expect(wrapper.text()).toContain('准备中…')
    expect(wrapper.text()).toContain('100%')
    expect(wrapper.text()).toContain('0 部作品 · 0 个文件')
    expect(wrapper.findAll('.lib-card')[0].text()).toContain('扫描中…')
    expect(wrapper.findAll('.lib-card')[0].findAll('button')[0].attributes('disabled')).toBeDefined()
  })

  it('shows empty state and opens create modal with defaults', async () => {
    mockApi.mockResolvedValueOnce({ items: [], kinds: [] })
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.text()).toContain('还没有媒体库')
    expect(wrapper.text()).toContain('共 0 种可用')

    await buttonWithText(wrapper, '创建第一个媒体库').trigger('click')
    expect(wrapper.find('.n-modal-title').text()).toBe('新建媒体库')
    expect(wrapper.find('.n-select').attributes('disabled')).toBeUndefined()
    expect(wrapper.find('.path-editor__row').exists()).toBe(true)
    expect(wrapper.find('.path-editor__row button').attributes('disabled')).toBeDefined()
  })

  it('shows load error and retries successfully', async () => {
    mockApi.mockRejectedValueOnce(new Error('数据库不可用')).mockResolvedValueOnce({ items: [], kinds })
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.text()).toContain('数据库不可用')
    await buttonWithText(wrapper, '重试').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('还没有媒体库')
  })

  it('creates a library, reloads and starts a scan', async () => {
    const calls: string[] = []
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      calls.push(`${options.method || 'GET'} ${path}`)
      if (path === '/admin/libraries' && (!options.method || options.method === 'GET')) {
        return { items: [], kinds }
      }
      if (path === '/admin/libraries' && options.method === 'POST') {
        return { library: { id: 'new-lib' } }
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    await buttonWithText(wrapper, '新建媒体库').trigger('click')
    await wrapper.find('.n-modal input').setValue('  新库  ')
    await wrapper.find('.path-editor input').setValue('  /media/new  ')
    await buttonWithText(wrapper, '添加目录').trigger('click')
    expect(wrapper.findAll('.path-editor__row')).toHaveLength(2)
    await wrapper.findAll('.path-editor__row')[1].find('input').setValue('/media/second')
    await wrapper.findAll('.path-editor__row')[1].find('button').trigger('click')
    expect(wrapper.findAll('.path-editor__row')).toHaveLength(1)

    await buttonWithText(wrapper, '创建并扫描').trigger('click')
    await flushPromises()

    expect(mockApi).toHaveBeenCalledWith('/admin/libraries', {
      method: 'POST',
      body: {
        name: '新库',
        kind: 'series',
        paths: [{ rootPath: '/media/new' }],
        visibility: 'public',
        allowedUserIds: [],
      },
    })
    expect(mockApi).toHaveBeenCalledWith('/admin/libraries/new-lib/scan', { method: 'POST', body: { full: false } })
    expect(message.success).toHaveBeenCalledWith('媒体库已创建，正在开始首次扫描')
    expect(message.success).toHaveBeenCalledWith('已提交扫描任务')
    expect(wrapper.find('.n-modal').exists()).toBe(false)
    expect(calls.filter((c) => c.startsWith('GET /admin/libraries')).length).toBe(3)
  })

  it('validates create form before submitting', async () => {
    mockApi.mockResolvedValueOnce({ items: [], kinds })
    const wrapper = mountView()
    await flushPromises()
    await buttonWithText(wrapper, '新建媒体库').trigger('click')

    await buttonWithText(wrapper, '创建并扫描').trigger('click')
    expect(message.warning).toHaveBeenCalledWith('请填写媒体库名称')

    await wrapper.find('.n-modal input').setValue('电影库')
    await wrapper.find('.path-editor input').setValue('   ')
    await buttonWithText(wrapper, '创建并扫描').trigger('click')
    expect(message.warning).toHaveBeenCalledWith('至少填写一个媒体目录（服务器上的绝对路径或远程存储路径）')
    expect(mockApi).toHaveBeenCalledTimes(1)
  })

  it('handles create failure and closes modal with cancel', async () => {
    mockApi
      .mockResolvedValueOnce({ items: [], kinds })
      .mockRejectedValueOnce(new Error('创建失败'))
    const wrapper = mountView()
    await flushPromises()
    await buttonWithText(wrapper, '新建媒体库').trigger('click')
    await wrapper.find('.n-modal input').setValue('电影库')
    await wrapper.find('.path-editor input').setValue('/media/movies')
    await buttonWithText(wrapper, '创建并扫描').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('创建失败')
    expect(wrapper.find('.n-modal').exists()).toBe(true)

    await wrapper.find('.n-modal-footer').findAll('button')[0].trigger('click')
    expect(wrapper.find('.n-modal').exists()).toBe(false)
  })

  it('edits a library and handles path editing', async () => {
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/libraries' && (!options.method || options.method === 'GET')) {
        return { items: libraries, kinds }
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    const firstCard = wrapper.findAll('.lib-card')[0]
    await buttonWithText(firstCard, '编辑').trigger('click')
    expect(wrapper.find('.n-modal-title').text()).toBe('编辑媒体库')
    expect(wrapper.find('.n-select').attributes('disabled')).toBeDefined()
    expect((wrapper.find('.n-modal input').element as HTMLInputElement).value).toBe('电影')
    expect((wrapper.find('.path-editor input').element as HTMLInputElement).value).toBe('/media/movies')

    await buttonWithText(wrapper, '添加目录').trigger('click')
    expect(wrapper.findAll('.path-editor__row')).toHaveLength(2)
    await wrapper.findAll('.path-editor__row')[1].find('button').trigger('click')
    expect(wrapper.findAll('.path-editor__row')).toHaveLength(1)

    await wrapper.find('.path-editor input').setValue('/media/films')
    await wrapper.findAll('.n-modal input')[0].setValue(' 新电影 ')
    await buttonWithText(wrapper, '保存修改').trigger('click')
    await flushPromises()

    expect(mockApi).toHaveBeenCalledWith('/admin/libraries/l1', {
      method: 'PATCH',
      body: {
        name: '新电影',
        paths: [{ rootPath: '/media/films', exclude: [] }],
        visibility: 'public',
        allowedUserIds: [],
      },
    })
    expect(message.success).toHaveBeenCalledWith('媒体库已更新')
    expect(wrapper.find('.n-modal').exists()).toBe(false)
  })

  it('defaults edit paths to a single empty row and reports edit errors', async () => {
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/libraries' && (!options.method || options.method === 'GET')) {
        return { items: libraries, kinds }
      }
      if (options.method === 'PATCH') throw new Error('保存失败')
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    await buttonWithText(wrapper.findAll('.lib-card')[1], '编辑').trigger('click')
    expect(wrapper.findAll('.path-editor__row')).toHaveLength(1)
    await wrapper.find('.path-editor input').setValue('/tmp/series')
    await buttonWithText(wrapper, '保存修改').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('保存失败')
  })

  it('scans and deletes libraries with success and error feedback', async () => {
    let failScan = false
    let failDelete = false
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/libraries' && (!options.method || options.method === 'GET')) {
        return { items: libraries, kinds }
      }
      if (path.endsWith('/scan') && options.method === 'POST') {
        if (failScan) throw new Error('扫描失败')
        return {}
      }
      if (options.method === 'DELETE') {
        if (failDelete) throw new Error('删除失败')
        return {}
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    const secondCard = wrapper.findAll('.lib-card')[1]
    await buttonWithText(secondCard, '扫描').trigger('click')
    await flushPromises()
    expect(message.success).toHaveBeenCalledWith('已提交扫描任务')

    failScan = true
    await buttonWithText(wrapper.findAll('.lib-card')[1], '扫描').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('扫描失败')

    await wrapper.findAll('.lib-card')[1].find('.popconfirm-confirm').trigger('click')
    await flushPromises()
    expect(message.success).toHaveBeenCalledWith('已删除媒体库「剧集」')

    failDelete = true
    await wrapper.findAll('.lib-card')[1].find('.popconfirm-confirm').trigger('click')
    await flushPromises()
    expect(message.error).toHaveBeenCalledWith('删除失败')
  })

  it('polls only when a library has an active scan job', async () => {
    mockApi.mockImplementation(async () => ({ items: libraries, kinds }))
    const wrapper = mountView()
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(2500)
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(2)

    for (const w of mountedWrappers.splice(0)) w.unmount()
    mockApi.mockClear()
    mockApi.mockImplementation(async () => ({ items: [libraries[1]], kinds }))
    mountView()
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(2500)
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(1)
  })

  it('refreshes manually from the toolbar button', async () => {
    mockApi.mockResolvedValue({ items: [], kinds })
    const wrapper = mountView()
    await flushPromises()
    await wrapper.find('.page-head__actions').findAll('button')[0].trigger('click')
    await flushPromises()
    expect(mockApi).toHaveBeenCalledTimes(2)
  })

  it('creates a restricted library with selected allowed users', async () => {
    let postBody: any
    const userList = [
      { id: 'u3', username: 'alice', displayName: 'Alice' },
      { id: 'u4', username: 'bob', displayName: 'Bob' },
    ]
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/libraries' && (!options.method || options.method === 'GET')) {
        return { items: [], kinds }
      }
      if (path === '/admin/users') return { items: userList }
      if (path === '/admin/libraries' && options.method === 'POST') {
        postBody = options.body
        return { library: { id: 'new-restricted' } }
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    await buttonWithText(wrapper, '新建媒体库').trigger('click')
    expect(wrapper.find('.n-modal select[multiple]').exists()).toBe(false)
    const visibilitySelect = wrapper.findAll('.n-modal .n-select')[1]
    expect((visibilitySelect.element as HTMLSelectElement).value).toBe('public')

    await visibilitySelect.setValue('restricted')
    await flushPromises()
    const allowedSelect = wrapper.find('.n-modal select[multiple]')
    expect(allowedSelect.exists()).toBe(true)
    expect(allowedSelect.text()).toContain('Alice (@alice)')
    await wrapper.find('.n-modal input[placeholder^="例如"]').setValue('受限库')
    await wrapper.find('.path-editor input').setValue('/media/private')
    await allowedSelect.setValue(['u3', 'u4'])
    await buttonWithText(wrapper, '创建并扫描').trigger('click')
    await flushPromises()

    expect(mockApi).toHaveBeenCalledWith('/admin/users')
    expect(postBody).toEqual({
      name: '受限库',
      kind: 'series',
      paths: [{ rootPath: '/media/private' }],
      visibility: 'restricted',
      allowedUserIds: ['u3', 'u4'],
    })
  })

  it('creates a remote-path library using the selected storage backend', async () => {
    let postBody: any
    const storages = [
      { id: 'local', pluginId: 'local', name: '本地存储', enabled: true },
      { id: 's1', pluginId: 'storage.webdav', name: '家庭 NAS', enabled: true },
    ]
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/libraries' && (!options.method || options.method === 'GET')) {
        return { items: [], kinds, storages }
      }
      if (path === '/admin/libraries' && options.method === 'POST') {
        postBody = options.body
        return { library: { id: 'remote-lib' } }
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    await buttonWithText(wrapper, '新建媒体库').trigger('click')
    expect(wrapper.find('.path-editor__row .n-select').exists()).toBe(true)
    await wrapper.find('.n-modal input[placeholder="例如：我的电影、国产剧、演唱会"]').setValue('远程库')
    await wrapper.find('.path-editor__row .n-select').setValue('s1')
    await wrapper.find('.path-editor input').setValue('/Movies')
    await buttonWithText(wrapper, '创建并扫描').trigger('click')
    await flushPromises()

    expect(postBody.paths).toEqual([{ rootPath: '/Movies', storageId: 's1' }])
    expect(postBody.name).toBe('远程库')
  })

  it('loads and edits restricted visibility and allowed users', async () => {
    let patchBody: any
    const restricted = { ...libraries[0], visibility: 'restricted', allowedUserIds: ['u1', 'u2'] }
    const userList = [
      { id: 'u1', username: 'alice', displayName: 'Alice' },
      { id: 'u2', username: 'bob', displayName: 'Bob' },
      { id: 'u7', username: 'carol', displayName: 'Carol' },
      { id: 'u8', username: 'dave', displayName: 'Dave' },
    ]
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/libraries' && (!options.method || options.method === 'GET')) {
        return { items: [restricted], kinds }
      }
      if (path === '/admin/users') return { items: userList }
      if (options.method === 'PATCH') {
        patchBody = options.body
        return {}
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    await buttonWithText(wrapper.findAll('.lib-card')[0], '编辑').trigger('click')
    await flushPromises()
    const visibilitySelect = wrapper.findAll('.n-modal .n-select')[1]
    expect((visibilitySelect.element as HTMLSelectElement).value).toBe('restricted')
    let allowedSelect = wrapper.find('.n-modal select[multiple]')
    expect(Array.from((allowedSelect.element as HTMLSelectElement).selectedOptions).map((o) => o.value)).toEqual(['u1', 'u2'])

    await visibilitySelect.setValue('public')
    expect(wrapper.find('.n-modal select[multiple]').exists()).toBe(false)
    await visibilitySelect.setValue('restricted')
    await flushPromises()
    allowedSelect = wrapper.find('.n-modal select[multiple]')
    await allowedSelect.setValue(['u7', 'u8'])
    await buttonWithText(wrapper, '保存修改').trigger('click')
    await flushPromises()

    expect(patchBody).toEqual({
      name: '电影',
      paths: [{ rootPath: '/media/movies', exclude: [] }],
      visibility: 'restricted',
      allowedUserIds: ['u7', 'u8'],
    })
  })

  it('edits exclude patterns and clears them explicitly on save', async () => {
    const bodies: any[] = []
    const withExclude = {
      ...libraries[0],
      paths: [{ id: 'p1', rootPath: '/media/movies', exclude: ['*.tmp', '.cache'] }],
    }
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/libraries' && (!options.method || options.method === 'GET')) {
        return { items: [withExclude], kinds }
      }
      if (options.method === 'PATCH') {
        bodies.push(options.body)
        return { library: withExclude }
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()
    await buttonWithText(wrapper.findAll('.lib-card')[0], '编辑').trigger('click')
    const excludeInput = wrapper.find('.path-editor__exclude')
    expect((excludeInput.element as HTMLInputElement).value).toBe('*.tmp, .cache')
    await excludeInput.setValue('')
    await buttonWithText(wrapper, '保存修改').trigger('click')
    await flushPromises()
    expect(bodies[0].paths).toEqual([{ rootPath: '/media/movies', exclude: [] }])

    await buttonWithText(wrapper.findAll('.lib-card')[0], '编辑').trigger('click')
    await wrapper.find('.path-editor__exclude').setValue('*.tmp， @eaDir')
    await buttonWithText(wrapper, '保存修改').trigger('click')
    await flushPromises()
    expect(bodies[1].paths).toEqual([{ rootPath: '/media/movies', exclude: ['*.tmp', '@eaDir'] }])
  })

  it('marks disabled storages in the options and refreshes users when reopening restricted libraries', async () => {
    const restricted = { ...libraries[0], visibility: 'restricted', allowedUserIds: ['u1'] }
    const storages = [
      { id: 'local', pluginId: 'local', name: '本地存储', enabled: true },
      { id: 's1', pluginId: 'storage.webdav', name: '家庭 NAS', enabled: false },
      { id: 's2', pluginId: 'storage.smb', name: '备份 SMB', enabled: true },
    ]
    let userCalls = 0
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/libraries' && (!options.method || options.method === 'GET')) {
        return { items: [restricted], kinds, storages }
      }
      if (path === '/admin/users') {
        userCalls += 1
        return { items: [{ id: 'u1', username: 'alice', displayName: 'Alice' }] }
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()
    await buttonWithText(wrapper.findAll('.lib-card')[0], '编辑').trigger('click')
    await flushPromises()
    const options = wrapper.find('.path-editor__row .n-select').text()
    expect(options).toContain('本地存储（本地）')
    expect(options).toContain('家庭 NAS · storage.webdav（已停用）')
    expect(userCalls).toBe(1)
    await wrapper.find('.n-modal-footer button').trigger('click')
    await flushPromises()
    await buttonWithText(wrapper.findAll('.lib-card')[0], '编辑').trigger('click')
    await flushPromises()
    expect(userCalls).toBe(2)
  })

  it('preserves existing path exclude patterns when editing a library', async () => {
    let patchBody: any
    const withExclude = {
      ...libraries[0],
      paths: [{ id: 'p1', rootPath: '/media/movies', exclude: ['*.tmp', '.cache'] }],
    }
    mockApi.mockImplementation(async (path: string, options: any = {}) => {
      if (path === '/admin/libraries' && (!options.method || options.method === 'GET')) {
        return { items: [withExclude], kinds }
      }
      if (options.method === 'PATCH') {
        patchBody = options.body
        return { library: withExclude }
      }
      return {}
    })
    const wrapper = mountView()
    await flushPromises()

    await buttonWithText(wrapper.findAll('.lib-card')[0], '编辑').trigger('click')
    await buttonWithText(wrapper, '保存修改').trigger('click')
    await flushPromises()
    expect(patchBody.paths).toEqual([{ rootPath: '/media/movies', exclude: ['*.tmp', '.cache'] }])
  })
})
