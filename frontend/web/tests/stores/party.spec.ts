import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import { usePartyStore } from '@/stores/party'
import { freshPinia } from '../helpers'

vi.mock('@/lib/api', () => ({
  api: vi.fn(),
}))

const mockedApi = vi.mocked(api)
let pinia: ReturnType<typeof freshPinia>

class FakeWebSocket {
  static CONNECTING = 0
  static OPEN = 1
  static CLOSING = 2
  static CLOSED = 3
  static autoOpen = true
  static instances: FakeWebSocket[] = []
  static throwOnClose = false

  url: string
  readyState = 0
  onopen: (() => void) | null = null
  onmessage: ((event: any) => void) | null = null
  onclose: (() => void) | null = null
  onerror: (() => void) | null = null
  sent: string[] = []
  send = vi.fn((data: string) => {
    this.sent.push(data)
  })
  close = vi.fn(() => {
    if (FakeWebSocket.throwOnClose) throw new Error('close failed')
    this.readyState = FakeWebSocket.CLOSED
  })

  constructor(url: string) {
    this.url = url
    FakeWebSocket.instances.push(this)
    if (FakeWebSocket.autoOpen) {
      queueMicrotask(() => this.open())
    }
  }

  open() {
    this.readyState = FakeWebSocket.OPEN
    this.onopen?.()
  }

  serverMessage(payload: any) {
    this.onmessage?.({ data: typeof payload === 'string' ? payload : JSON.stringify(payload) })
  }

  fail() {
    this.onerror?.()
  }

  serverClose(code = 0) {
    this.readyState = FakeWebSocket.CLOSED
    this.onclose?.({ code } as any)
  }
}

beforeEach(() => {
  pinia = freshPinia()
  mockedApi.mockReset()
  FakeWebSocket.instances = []
  FakeWebSocket.autoOpen = true
  FakeWebSocket.throwOnClose = false
  vi.stubGlobal('WebSocket', FakeWebSocket)
  mockedApi.mockImplementation(async (path: string, options?: any) => {
    if (path === '/ws/ticket') return { ticket: 'tick et' }
    if (path === '/party') {
      return {
        room: {
          roomId: 'ABC123',
          itemId: options?.body?.itemId || 'item-1',
          hostId: 'u1',
          positionMs: 0,
          paused: true,
          at: Date.now(),
          members: [{ userId: 'u1', name: 'Host', isHost: true }],
          chats: [],
        },
      }
    }
    return {}
  })
})

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('usePartyStore', () => {
  it('exposes initial state and invite path', () => {
    const party = usePartyStore(pinia)
    expect(party.roomId).toBe('')
    expect(party.itemId).toBe('')
    expect(party.active).toBe(false)
    expect(party.connected).toBe(false)
    expect(party.isHost).toBe(false)
    expect(party.invitePath).toBe('')
    party.roomId = 'ROOM'
    party.itemId = 'it1'
    expect(party.invitePath).toBe('/play/it1?party=ROOM')
  })

  it('handles incoming message types', () => {
    const party = usePartyStore(pinia)
    party.selfId = 'u1'
    const sync = vi.fn()
    party.setSyncHandler(sync)

    party.handleMessage(null)
    party.handleMessage('nope')
    party.handleMessage({ type: 'unknown' })
    party.handleMessage({ type: 'pong' })

    party.handleMessage({
      type: 'state',
      roomId: 'R1',
      itemId: 'i1',
      hostId: 'u1',
      members: [{ userId: 'u1', name: 'A', isHost: true }],
      chats: [{ userId: 'u1', name: 'A', text: 'hi', at: 1 }],
      positionMs: 1000,
      paused: false,
      at: 50,
    })
    expect(party.roomId).toBe('R1')
    expect(party.itemId).toBe('i1')
    expect(party.hostId).toBe('u1')
    expect(party.isHost).toBe(true)
    expect(party.members).toHaveLength(1)
    expect(party.chats).toHaveLength(1)
    expect(sync).toHaveBeenCalledWith({
      roomId: 'R1',
      itemId: 'i1',
      positionMs: 1000,
      paused: false,
      at: 50,
      hostId: 'u1',
    })

    party.handleMessage({ type: 'sync', positionMs: 500, paused: true, at: 60 })
    expect(sync).toHaveBeenLastCalledWith({
      roomId: undefined,
      itemId: undefined,
      positionMs: 500,
      paused: true,
      at: 60,
      hostId: undefined,
    })

    party.handleMessage({ type: 'members', members: [], hostId: 'u2' })
    expect(party.members).toEqual([])
    expect(party.hostId).toBe('u2')
    expect(party.isHost).toBe(false)

    party.handleMessage({ type: 'members' })
    expect(party.hostId).toBe('u2')

    party.handleMessage({ type: 'chat', userId: 'u2', name: 'B', text: 'yo', at: 2 })
    expect(party.chats).toHaveLength(2)
    for (let i = 0; i < 70; i++) {
      party.handleMessage({ type: 'chat', userId: 'u2', name: 'B', text: `m${i}`, at: i })
    }
    expect(party.chats).toHaveLength(60)
    expect(party.chats[59].text).toBe('m69')

    party.handleMessage({ type: 'error', message: '你被移出了' })
    expect(party.lastError).toBe('你被移出了')
    party.handleMessage({ type: 'error' })
    expect(party.lastError).toBe('放映厅出错了')
  })

  it('creates a room, connects the websocket and becomes host', async () => {
    const party = usePartyStore(pinia)
    const roomId = await party.create('item-1', 'u1')
    expect(roomId).toBe('ABC123')
    expect(mockedApi).toHaveBeenCalledWith('/party', { method: 'POST', body: { itemId: 'item-1' } })
    expect(mockedApi).toHaveBeenCalledWith('/ws/ticket', { method: 'POST' })
    expect(party.active).toBe(true)
    expect(party.roomId).toBe('ABC123')
    expect(party.itemId).toBe('item-1')
    expect(party.hostId).toBe('u1')
    expect(party.selfId).toBe('u1')
    expect(party.isHost).toBe(true)
    expect(party.members).toHaveLength(1)
    expect(party.connected).toBe(true)
    const socket = FakeWebSocket.instances[0]
    expect(socket.url).toContain('/api/v1/party/ABC123/ws?ticket=tick%20et')
  })

  it('handles default empty members/chats in room creation and connect failure', async () => {
    FakeWebSocket.autoOpen = false
    const party = usePartyStore(pinia)
    mockedApi.mockImplementation(async (path: string, options?: any) => {
      if (path === '/ws/ticket') return { ticket: 't' }
      if (path === '/party') {
        return { room: { roomId: 'R2', itemId: options.body.itemId, hostId: 'u1', positionMs: 0, paused: true, at: 1 } }
      }
      return {}
    })
    const pending = party.create('item-2', 'u1')
    await Promise.resolve()
    await Promise.resolve()
    const socket = FakeWebSocket.instances[0]
    socket.fail()
    await expect(pending).rejects.toThrow('无法连接放映厅')
    expect(party.members).toEqual([])
    expect(party.chats).toEqual([])
    expect(party.active).toBe(false)
    expect(party.roomId).toBe('')
    expect(party.connected).toBe(false)
    expect(party.lastError).toBe('无法连接放映厅')
  })

  it('handles incoming frames, server close and error after joining', async () => {
    FakeWebSocket.autoOpen = false
    const party = usePartyStore(pinia)
    const pending = party.join('room', 'u1')
    await Promise.resolve()
    await Promise.resolve()
    const socket = FakeWebSocket.instances[0]
    socket.serverMessage('not-json')
    socket.serverMessage({ type: 'error', message: 'bad' })
    expect(party.lastError).toBe('bad')
    socket.open()
    await expect(pending).resolves.toBe(true)
    expect(party.active).toBe(true)
    expect(party.connected).toBe(true)
    socket.serverClose()
    expect(party.connected).toBe(false)
    party.leave()
  })

  it('clears the room and stops reconnecting on terminal close codes', async () => {
    const party = usePartyStore(pinia)
    await expect(party.join('ROOM', 'u1')).resolves.toBe(true)
    const socket = FakeWebSocket.instances[0]
    socket.serverClose(4404)
    expect(party.active).toBe(false)
    expect(party.connected).toBe(false)
    expect(party.roomId).toBe('')
    expect(party.itemId).toBe('')
    expect(party.lastError).toBe('放映厅不存在或已结束')
    expect(party.members).toEqual([])
    expect(party.chats).toEqual([])

    await expect(party.join('ROOM', 'u1')).resolves.toBe(true)
    const second = FakeWebSocket.instances[1]
    second.serverClose(4401)
    expect(party.active).toBe(false)
    expect(party.roomId).toBe('')
    expect(party.lastError).toBe('无法连接放映厅')
  })

  it('resolves join false when socket errors or closes before opening', async () => {
    FakeWebSocket.autoOpen = false
    const party = usePartyStore(pinia)
    const p1 = party.join('ROOM', 'u1')
    await Promise.resolve()
    await Promise.resolve()
    FakeWebSocket.instances[0].fail()
    await expect(p1).resolves.toBe(false)
    expect(party.active).toBe(false)
    expect(party.lastError).toBe('无法连接放映厅')

    const p2 = party.join('ROOM', 'u1')
    await Promise.resolve()
    await Promise.resolve()
    FakeWebSocket.instances[1].serverClose()
    await expect(p2).resolves.toBe(false)
    expect(party.active).toBe(false)
  })

  it('cleans up room state when the ticket request fails while creating or joining', async () => {
    const party = usePartyStore(pinia)
    mockedApi.mockImplementation(async (path: string, options?: any) => {
      if (path === '/party') {
        return {
          room: {
            roomId: 'ABC123',
            itemId: options?.body?.itemId || 'item-1',
            hostId: 'u1',
            positionMs: 0,
            paused: true,
            at: Date.now(),
            members: [],
            chats: [],
          },
        }
      }
      if (path === '/ws/ticket') throw new Error('ticket boom')
      return {}
    })
    await expect(party.create('item-1', 'u1')).rejects.toThrow('ticket boom')
    expect(party.active).toBe(false)
    expect(party.roomId).toBe('')
    expect(party.itemId).toBe('')
    expect(party.connected).toBe(false)
    expect(party.lastError).toBe('ticket boom')
    expect(FakeWebSocket.instances).toHaveLength(0)

    await expect(party.join('abc', 'u1')).resolves.toBe(false)
    expect(party.active).toBe(false)
    expect(party.roomId).toBe('')
    expect(party.connected).toBe(false)
    expect(party.lastError).toBe('ticket boom')
  })

  it('times out after 5 seconds when the socket never opens', async () => {
    vi.useFakeTimers()
    FakeWebSocket.autoOpen = false
    const party = usePartyStore(pinia)
    const p = party.join('ROOM', 'u1')
    await Promise.resolve()
    await Promise.resolve()
    vi.advanceTimersByTime(5000)
    await expect(p).resolves.toBe(false)
    expect(party.lastError).toBe('无法连接放映厅')
    expect(party.connected).toBe(false)
    // The timed-out socket is closed and the half-joined room is cleared.
    expect(FakeWebSocket.instances[0].close).toHaveBeenCalled()
    expect(FakeWebSocket.instances[0].onmessage).toBeNull()
    expect(party.roomId).toBe('')
    expect(party.active).toBe(false)
  })

  it('joins a room with uppercase code, sends sync request and handles failure', async () => {
    const party = usePartyStore(pinia)
    const ok = await party.join('  abc123 ', 'u2')
    expect(ok).toBe(true)
    expect(party.roomId).toBe('ABC123')
    expect(party.selfId).toBe('u2')
    expect(party.active).toBe(true)
    const socket = FakeWebSocket.instances[0]
    expect(socket.sent).toEqual([JSON.stringify({ type: 'sync_request' })])

    FakeWebSocket.autoOpen = false
    const failing = party.join('xyz', 'u3')
    await Promise.resolve()
    await Promise.resolve()
    FakeWebSocket.instances[1].fail()
    await expect(failing).resolves.toBe(false)
    expect(party.lastError).toBe('无法连接放映厅')
  })

  it('sends control, sync requests and chats only when socket is open', () => {
    const party = usePartyStore(pinia)
    // no socket yet: no throw
    party.sendControl('play', 100)
    party.requestSync()
    party.sendChat('hello')

    party.roomId = 'R'
    return party.join('R', 'u1').then(() => {
      const socket = FakeWebSocket.instances[0]
      socket.sent.length = 0
      party.sendControl('seek', 1234.6)
      party.sendControl('pause', -50)
      party.requestSync()
      party.sendChat('  hello  ')
      party.sendChat('   ')
      expect(socket.sent).toEqual([
        JSON.stringify({ type: 'control', action: 'seek', positionMs: 1235 }),
        JSON.stringify({ type: 'control', action: 'pause', positionMs: 0 }),
        JSON.stringify({ type: 'sync_request' }),
        JSON.stringify({ type: 'chat', text: 'hello' }),
      ])
      socket.readyState = FakeWebSocket.CLOSED
      socket.sent.length = 0
      party.sendControl('play', 1)
      expect(socket.sent).toEqual([])
    })
  })

  it('leaves the room and cleans up state and socket handlers', async () => {
    const party = usePartyStore(pinia)
    await party.create('item-1', 'u1')
    const socket = FakeWebSocket.instances[0]
    party.lastError = 'err'
    party.setSyncHandler(vi.fn())
    party.leave()
    expect(socket.close).toHaveBeenCalled()
    expect(socket.onopen).toBeNull()
    expect(socket.onmessage).toBeNull()
    expect(socket.onclose).toBeNull()
    expect(socket.onerror).toBeNull()
    expect(party.active).toBe(false)
    expect(party.roomId).toBe('')
    expect(party.itemId).toBe('')
    expect(party.hostId).toBe('')
    expect(party.isHost).toBe(false)
    expect(party.members).toEqual([])
    expect(party.chats).toEqual([])
    expect(party.lastError).toBe('')
    expect(party.connected).toBe(false)
  })

  it('ignores close errors when leaving', async () => {
    const party = usePartyStore(pinia)
    await party.join('abc', 'u1')
    FakeWebSocket.throwOnClose = true
    expect(() => party.leave()).not.toThrow()
  })

  it('server close only disconnects when it is the current socket', async () => {
    const party = usePartyStore(pinia)
    await party.join('abc', 'u1')
    const socket = FakeWebSocket.instances[0]
    expect(party.connected).toBe(true)
    socket.serverClose()
    expect(party.connected).toBe(false)
    party.leave()
  })

  it('automatically reconnects after an unexpected close and requests a fresh sync', async () => {
    vi.useFakeTimers()
    const party = usePartyStore(pinia)
    const joined = party.join('abc', 'u1')
    await Promise.resolve()
    await Promise.resolve()
    const first = FakeWebSocket.instances[0]
    first.open()
    await expect(joined).resolves.toBe(true)
    first.sent.length = 0
    first.serverClose()
    expect(party.connected).toBe(false)
    expect(FakeWebSocket.instances).toHaveLength(1)
    await vi.advanceTimersByTimeAsync(1000)
    await Promise.resolve()
    await Promise.resolve()
    expect(FakeWebSocket.instances).toHaveLength(2)
    const second = FakeWebSocket.instances[1]
    expect(second.readyState).toBe(FakeWebSocket.OPEN)
    expect(party.connected).toBe(true)
    expect(second.sent).toContain(JSON.stringify({ type: 'sync_request' }))
    party.leave()
    expect(party.connected).toBe(false)
  })

  it('keeps exponential reconnect backoff until a connection stays healthy', async () => {
    vi.useFakeTimers()
    const party = usePartyStore(pinia)
    const joined = party.join('abc', 'u1')
    await Promise.resolve()
    await Promise.resolve()
    const first = FakeWebSocket.instances[0]
    first.open()
    await expect(joined).resolves.toBe(true)
    first.serverClose()
    await vi.advanceTimersByTimeAsync(1000)
    await Promise.resolve()
    await Promise.resolve()
    expect(FakeWebSocket.instances).toHaveLength(2)
    const second = FakeWebSocket.instances[1]
    // Accept-then-close before the stability window must keep backing off instead of resetting to 1s.
    second.serverClose()
    await vi.advanceTimersByTimeAsync(1999)
    expect(FakeWebSocket.instances).toHaveLength(2)
    await vi.advanceTimersByTimeAsync(1)
    await Promise.resolve()
    await Promise.resolve()
    expect(FakeWebSocket.instances).toHaveLength(3)
    const third = FakeWebSocket.instances[2]
    await vi.advanceTimersByTimeAsync(30000)
    third.serverClose()
    await vi.advanceTimersByTimeAsync(1000)
    await Promise.resolve()
    await Promise.resolve()
    expect(FakeWebSocket.instances).toHaveLength(4)
    party.leave()
  })

  it('does not connect a socket when leaving while the ticket request is still in flight', async () => {
    const party = usePartyStore(pinia)
    let resolveTicket!: (value: { ticket: string }) => void
    mockedApi.mockImplementation((path: string) => {
      if (path === '/ws/ticket') {
        return new Promise((resolve) => {
          resolveTicket = resolve
        })
      }
      return Promise.resolve({})
    })
    const pending = party.join('ROOM', 'u1')
    await Promise.resolve()
    await Promise.resolve()
    party.leave()
    resolveTicket({ ticket: 'late' })
    await expect(pending).resolves.toBe(false)
    expect(FakeWebSocket.instances).toHaveLength(0)
    expect(party.active).toBe(false)
    expect(party.connected).toBe(false)
  })

  it('ignores a stale ticket result when a newer join takes over the room', async () => {
    const party = usePartyStore(pinia)
    let resolveFirst!: (value: { ticket: string }) => void
    let ticketCalls = 0
    mockedApi.mockImplementation((path: string) => {
      if (path === '/ws/ticket') {
        ticketCalls += 1
        if (ticketCalls === 1) {
          return new Promise((resolve) => {
            resolveFirst = resolve
          })
        }
        return Promise.resolve({ ticket: 'second' })
      }
      return Promise.resolve({})
    })
    const first = party.join('ROOM', 'u1')
    await Promise.resolve()
    await Promise.resolve()
    const second = party.join('ROOM', 'u1')
    await expect(second).resolves.toBe(true)
    expect(FakeWebSocket.instances).toHaveLength(1)
    expect(party.connected).toBe(true)

    resolveFirst({ ticket: 'late' })
    await expect(first).resolves.toBe(false)
    expect(FakeWebSocket.instances).toHaveLength(1)
    expect(party.active).toBe(true)
    expect(party.connected).toBe(true)
    expect(party.roomId).toBe('ROOM')
    expect(party.lastError).toBe('')
    party.leave()
  })

  it('ignores a stale ticket error without clearing the newer room', async () => {
    const party = usePartyStore(pinia)
    let rejectFirst!: (error: Error) => void
    let ticketCalls = 0
    mockedApi.mockImplementation((path: string) => {
      if (path === '/ws/ticket') {
        ticketCalls += 1
        if (ticketCalls === 1) {
          return new Promise((_resolve, reject) => {
            rejectFirst = reject
          })
        }
        return Promise.resolve({ ticket: 'second' })
      }
      return Promise.resolve({})
    })
    const first = party.join('ROOM', 'u1')
    await Promise.resolve()
    await Promise.resolve()
    await expect(party.join('ROOM', 'u1')).resolves.toBe(true)
    expect(party.connected).toBe(true)
    expect(FakeWebSocket.instances).toHaveLength(1)

    rejectFirst(new Error('late ticket failure'))
    await expect(first).resolves.toBe(false)
    expect(party.active).toBe(true)
    expect(party.connected).toBe(true)
    expect(party.roomId).toBe('ROOM')
    expect(party.lastError).toBe('')
    party.leave()
  })

  it('does not reactivate a room when create resolves after leaving', async () => {
    const party = usePartyStore(pinia)
    let resolveParty!: (value: any) => void
    mockedApi.mockImplementation((path: string) => {
      if (path === '/party') {
        return new Promise((resolve) => {
          resolveParty = resolve
        })
      }
      return Promise.resolve({})
    })
    const pending = party.create('item-1', 'u1')
    await Promise.resolve()
    await Promise.resolve()
    party.leave()
    resolveParty({
      room: {
        roomId: 'STALE1',
        itemId: 'item-1',
        hostId: 'u1',
        positionMs: 0,
        paused: true,
        at: Date.now(),
        members: [],
        chats: [],
      },
    })
    await expect(pending).resolves.toBe('')
    expect(party.active).toBe(false)
    expect(party.roomId).toBe('')
    expect(FakeWebSocket.instances).toHaveLength(0)
  })

  it('stops reconnecting when a handshake is rejected with a terminal close code', async () => {
    vi.useFakeTimers()
    const party = usePartyStore(pinia)
    await party.join('ROOM', 'u1')
    const first = FakeWebSocket.instances[0]
    FakeWebSocket.autoOpen = false
    first.serverClose()
    await vi.advanceTimersByTimeAsync(1000)
    await Promise.resolve()
    await Promise.resolve()
    const second = FakeWebSocket.instances[1]
    expect(second).toBeTruthy()
    second.onclose?.({ code: 4403 } as CloseEvent)
    await Promise.resolve()
    await Promise.resolve()
    await vi.advanceTimersByTimeAsync(5000)
    expect(FakeWebSocket.instances).toHaveLength(2)
    expect(party.active).toBe(false)
    expect(party.connected).toBe(false)
    expect(party.lastError).toBeTruthy()
  })

  it('does not reconnect after an explicit leave or an expired room close code', async () => {
    vi.useFakeTimers()
    const party = usePartyStore(pinia)
    await party.join('abc', 'u1')
    const first = FakeWebSocket.instances[0]
    first.serverClose()
    party.leave()
    await vi.advanceTimersByTimeAsync(5000)
    expect(FakeWebSocket.instances).toHaveLength(1)

    await party.join('abc', 'u1')
    const second = FakeWebSocket.instances[1]
    second.onclose?.({ code: 4404 } as CloseEvent)
    await vi.advanceTimersByTimeAsync(5000)
    expect(FakeWebSocket.instances).toHaveLength(2)
    party.leave()
  })
})
