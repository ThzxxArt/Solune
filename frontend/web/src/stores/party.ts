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
  let pendingOpen: { resolve: (ok: boolean) => void; timer: number } | null = null

  function settlePending(ok: boolean) {
    const pending = pendingOpen
    pendingOpen = null
    if (pending) {
      window.clearTimeout(pending.timer)
      pending.resolve(ok)
    }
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

  function closeSocket() {
    settlePending(false)
    if (ws) {
      ws.onopen = null
      ws.onmessage = null
      ws.onclose = null
      ws.onerror = null
      try {
        ws.close()
      } catch {
        /* ignore */
      }
      ws = null
    }
    connected.value = false
  }

  async function connect(): Promise<boolean> {
    closeSocket()
    const ticket = await api('/ws/ticket', { method: 'POST' })
    const socket = new WebSocket(wsUrl(`/party/${roomId.value}/ws?ticket=${encodeURIComponent(ticket.ticket)}`))
    ws = socket
    socket.onmessage = (event) => {
      try {
        handleMessage(JSON.parse(event.data))
      } catch {
        /* ignore malformed frames */
      }
    }
    socket.onclose = () => {
      if (ws === socket) connected.value = false
      settlePending(false)
    }
    socket.onerror = () => {
      settlePending(false)
    }
    const opened = await new Promise<boolean>((resolve) => {
      const timer = window.setTimeout(() => {
        if (pendingOpen?.resolve === resolve) settlePending(false)
      }, 5000)
      pendingOpen = { resolve, timer }
      socket.onopen = () => {
        connected.value = true
        settlePending(true)
      }
    })
    if (!opened) lastError.value = t('无法连接放映厅')
    return opened
  }

  /** Create a new room for an item; the caller becomes host. */
  async function create(targetItemId: string, userId: string): Promise<string> {
    lastError.value = ''
    selfId.value = userId
    const res = await api('/party', { method: 'POST', body: { itemId: targetItemId } })
    const room = res.room as PartyRoomSnapshot
    roomId.value = room.roomId
    itemId.value = room.itemId
    hostId.value = room.hostId
    members.value = room.members || []
    chats.value = room.chats || []
    active.value = true
    isHost.value = hostId.value === selfId.value
    const ok = await connect()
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
    lastError.value = ''
    selfId.value = userId
    roomId.value = code.trim().toUpperCase()
    const ok = await connect()
    if (ok) {
      active.value = true
      socketSend({ type: 'sync_request' })
    }
    return ok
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
    closeSocket()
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
  }
})
