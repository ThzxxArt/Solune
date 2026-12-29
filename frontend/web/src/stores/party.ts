import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { api } from '@/lib/api'
import { t } from '@/lib/i18n'
import { BASE_PATH } from '@/lib/runtime'
import type { PartyChat, PartyMemberInfo, PartyRoomSnapshot, PartySync } from '@/lib/types'

type SyncHandler = (sync: PartySync) => void

function wsUrl(path: string): string {
  const proto = window.location.protocol === 'https:' ? 'wss' : 'ws'
  return `${proto}://${window.location.host}${BASE_PATH}/api/v1${path}`
}

/** 一起看: client-side state machine for a watch-party room (host-controlled sync + chat). */
export const usePartyStore = defineStore('party', () => {
  const roomId = ref('')
  const itemId = ref('')
  const active = ref(false)
  const connected = ref(false)
  const isHost = ref(false)
  const hostId = ref('')
  const members = ref<PartyMemberInfo[]>([])
  const chats = ref<PartyChat[]>([])
  const lastError = ref('')
  const selfId = ref('')

  let ws: WebSocket | null = null
  let syncHandler: SyncHandler | null = null
  let pendingOpen: { resolve: (ok: boolean) => void; timer: number; seq: number } | null = null
  let reconnectTimer: number | undefined
  let stabilityTimer: number | undefined
  let reconnectAttempts = 0
  let terminalCode = 0
  let openSeq = 0
  let actionSeq = 0
  const RECONNECT_DELAYS = [1000, 2000, 4000, 8000, 15000]
  const TERMINAL_CLOSE_CODES = [4401, 4403, 4404]

  function clearReconnect(resetAttempts = true) {
    if (reconnectTimer !== undefined) {
      window.clearTimeout(reconnectTimer)
      reconnectTimer = undefined
    }
    if (resetAttempts) reconnectAttempts = 0
  }

  function scheduleReconnect() {
    if (reconnectTimer !== undefined || !active.value || !roomId.value || terminalCode) return
    const delay = RECONNECT_DELAYS[Math.min(reconnectAttempts, RECONNECT_DELAYS.length - 1)]
    reconnectAttempts += 1
    reconnectTimer = window.setTimeout(() => {
      reconnectTimer = undefined
      if (!active.value || !roomId.value || terminalCode) return
      void reconnect()
    }, delay)
  }

  function settlePending(ok: boolean, forSeq?: number) {
    const pending = pendingOpen
    if (!pending || (forSeq !== undefined && pending.seq !== forSeq)) return
    pendingOpen = null
    window.clearTimeout(pending.timer)
    pending.resolve(ok)
  }

  const invitePath = computed(() => (roomId.value && itemId.value ? `/play/${itemId.value}?party=${roomId.value}` : ''))

  function setSyncHandler(handler: SyncHandler | null) {
    syncHandler = handler
  }

  function applyState(snapshot: PartyRoomSnapshot | PartySync & { roomId?: string; members?: PartyMemberInfo[]; chats?: PartyChat[] }) {
    const snapshotData = snapshot as PartyRoomSnapshot
    if (snapshotData.hostId) hostId.value = snapshotData.hostId
    if (Array.isArray(snapshotData.members)) members.value = snapshotData.members
    if (Array.isArray(snapshotData.chats)) chats.value = snapshotData.chats
    if (snapshotData.roomId) roomId.value = snapshotData.roomId
    if (snapshotData.itemId) itemId.value = snapshotData.itemId
    isHost.value = hostId.value !== '' && hostId.value === selfId.value
    if (syncHandler) {
      syncHandler({
        roomId: snapshotData.roomId,
        itemId: snapshotData.itemId,
        positionMs: snapshotData.positionMs,
        paused: snapshotData.paused,
        at: snapshotData.at,
        hostId: snapshotData.hostId,
      })
    }
  }

  function handleMessage(message: any) {
    if (!message || typeof message !== 'object') return
    switch (message.type) {
      case 'state':
        applyState(message)
        break
      case 'sync':
        applyState(message)
        break
      case 'members':
        if (Array.isArray(message.members)) members.value = message.members
        if (message.hostId) hostId.value = message.hostId
        isHost.value = hostId.value === selfId.value
        break
      case 'chat':
        chats.value = [...chats.value, message as PartyChat].slice(-60)
        break
      case 'error':
        lastError.value = String(message.message || t('放映厅出错了'))
        break
      case 'pong':
        break
      default:
        break
    }
  }

  function discardSocket(socket: WebSocket | null) {
    if (!socket) return
    socket.onopen = null
    socket.onmessage = null
    socket.onclose = null
    socket.onerror = null
    try {
      socket.close()
    } catch {
      /* ignore */
    }
  }

  function clearStabilityTimer() {
    if (stabilityTimer !== undefined) {
      window.clearTimeout(stabilityTimer)
      stabilityTimer = undefined
    }
  }

  function closeSocket(resetBackoff = true) {
    openSeq += 1
    settlePending(false)
    clearStabilityTimer()
    if (resetBackoff) clearReconnect(true)
    if (ws) {
      discardSocket(ws)
      ws = null
    }
    connected.value = false
  }

  function terminalCloseMessage(code: number): string {
    return code === 4404 ? t('放映厅不存在或已结束') : t('无法连接放映厅')
  }

  async function openSocket(reconnecting = false): Promise<boolean> {
    const seq = ++openSeq
    // Any previous handshake / socket is superseded by this attempt.
    settlePending(false)
    clearStabilityTimer()
    if (ws) {
      discardSocket(ws)
      ws = null
      connected.value = false
    }
    let ticket: { ticket: string }
    try {
      ticket = await api('/ws/ticket', { method: 'POST' })
    } catch (e) {
      if (seq === openSeq) {
        lastError.value = String((e as any)?.message || '') || t('无法连接放映厅')
      }
      return false
    }
    if (seq !== openSeq || !active.value || !roomId.value) {
      // The room was left / changed or a newer connection attempt superseded this one.
      return false
    }
    let socket: WebSocket
    try {
      socket = new WebSocket(wsUrl(`/party/${roomId.value}/ws?ticket=${encodeURIComponent(ticket.ticket)}`))
    } catch (e) {
      if (seq === openSeq) {
        lastError.value = String((e as any)?.message || '') || t('无法连接放映厅')
      }
      return false
    }
    ws = socket
    let closeCode = 0
    socket.onmessage = (event) => {
      if (ws !== socket) return
      try {
        handleMessage(JSON.parse(event.data))
      } catch {
        /* ignore malformed frames */
      }
    }
    socket.onclose = (event) => {
      if (ws !== socket) return
      clearStabilityTimer()
      ws = null
      connected.value = false
      closeCode = Number((event as CloseEvent | undefined)?.code || 0)
      const terminal = TERMINAL_CLOSE_CODES.includes(closeCode)
      if (terminal) {
        terminalCode = closeCode
        clearReconnect(true)
      }
      settlePending(false, seq)
      if (terminal) {
        // Stop reconnect and clear the dead room so the panel cannot stay stuck "connecting".
        const reason = terminalCloseMessage(closeCode)
        leave()
        lastError.value = reason
      } else if (active.value && roomId.value) {
        scheduleReconnect()
      }
    }
    socket.onerror = () => {
      if (ws === socket) settlePending(false, seq)
    }
    const opened = await new Promise<boolean>((resolve) => {
      const timer = window.setTimeout(() => {
        if (pendingOpen?.seq === seq) settlePending(false)
      }, 5000)
      pendingOpen = { resolve, timer, seq }
      socket.onopen = () => {
        if (ws !== socket) {
          settlePending(false, seq)
          return
        }
        connected.value = true
        // Only a connection that stays healthy resets exponential backoff; an accept-then-close
        // loop otherwise falls back to a 1s reconnect storm forever.
        clearStabilityTimer()
        stabilityTimer = window.setTimeout(() => {
          stabilityTimer = undefined
          if (ws === socket && connected.value) reconnectAttempts = 0
        }, 30000)
        settlePending(true, seq)
        if (reconnecting) socket.send(JSON.stringify({ type: 'sync_request' }))
      }
    })
    if (!opened) {
      if (seq !== openSeq) {
        // A newer attempt owns global state; never let a stale failure clear it.
        discardSocket(socket)
        return false
      }
      // A timed-out/errored handshake must not leave a live socket that later starts applying sync.
      if (ws === socket) ws = null
      discardSocket(socket)
      connected.value = false
      if (TERMINAL_CLOSE_CODES.includes(closeCode)) {
        terminalCode = closeCode
        lastError.value = terminalCloseMessage(closeCode)
      } else if (active.value) {
        lastError.value = t('无法连接放映厅')
      }
      return false
    }
    return seq === openSeq
  }

  async function connect(): Promise<boolean> {
    terminalCode = 0
    closeSocket(true)
    return openSocket(false)
  }

  async function reconnect(): Promise<boolean> {
    if (!active.value || !roomId.value) return false
    const action = actionSeq
    terminalCode = 0
    closeSocket(false)
    const ok = await openSocket(true)
    if (action !== actionSeq) return false
    if (ok) {
      lastError.value = ''
      return true
    }
    if (action !== actionSeq) return false
    if (terminalCode) {
      // A rejected ticket / inaccessible room is not transient: do not retry forever.
      const reason = lastError.value || t('无法连接放映厅')
      leave()
      lastError.value = reason
      return false
    }
    if (active.value) scheduleReconnect()
    return false
  }

  /** Create a new room for an item; the caller becomes host. */
  async function create(targetItemId: string, userId: string): Promise<string> {
    const action = ++actionSeq
    lastError.value = ''
    selfId.value = userId
    let room: PartyRoomSnapshot
    try {
      const res = await api('/party', { method: 'POST', body: { itemId: targetItemId } })
      room = res.room as PartyRoomSnapshot
    } catch (e) {
      if (action === actionSeq) leave()
      throw e
    }
    if (action !== actionSeq) return ''
    roomId.value = room.roomId
    itemId.value = room.itemId
    hostId.value = room.hostId
    members.value = room.members || []
    chats.value = room.chats || []
    active.value = true
    isHost.value = hostId.value === selfId.value
    let ok = false
    try {
      ok = await connect()
    } catch {
      ok = false
    }
    if (action !== actionSeq) return ''
    if (!ok) {
      const reason = lastError.value || t('无法连接放映厅')
      leave()
      lastError.value = reason
      throw new Error(reason)
    }
    return roomId.value
  }

  /** Join an existing room via its code. */
  async function join(code: string, userId: string): Promise<boolean> {
    const action = ++actionSeq
    lastError.value = ''
    selfId.value = userId
    roomId.value = code.trim().toUpperCase()
    active.value = true
    const ok = await connect()
    if (action !== actionSeq) return false
    if (!ok) {
      const reason = lastError.value || t('无法加入放映厅')
      leave()
      lastError.value = reason
      return false
    }
    socketSend({ type: 'sync_request' })
    return true
  }

  function socketSend(message: Record<string, any>): boolean {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(message))
      return true
    }
    return false
  }

  function sendControl(action: 'play' | 'pause' | 'seek', positionMs: number) {
    socketSend({ type: 'control', action, positionMs: Math.max(0, Math.round(positionMs)) })
  }

  function requestSync() {
    socketSend({ type: 'sync_request' })
  }

  function sendChat(text: string): boolean {
    const cleaned = text.trim()
    if (!cleaned) return false
    return socketSend({ type: 'chat', text: cleaned })
  }

  function leave() {
    actionSeq += 1
    terminalCode = 0
    clearReconnect(true)
    closeSocket(true)
    active.value = false
    roomId.value = ''
    itemId.value = ''
    hostId.value = ''
    isHost.value = false
    members.value = []
    chats.value = []
    lastError.value = ''
    syncHandler = null
  }

  return {
    roomId,
    itemId,
    active,
    connected,
    isHost,
    hostId,
    members,
    chats,
    lastError,
    selfId,
    invitePath,
    setSyncHandler,
    create,
    join,
    leave,
    sendControl,
    requestSync,
    sendChat,
    handleMessage,
    reconnect,
  }
})
