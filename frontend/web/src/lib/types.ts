export interface User {
  id: string
  username: string
  displayName: string
  role: 'admin' | 'user' | string
  avatar?: string | null
  preferences?: Record<string, any>
  disabled?: boolean
  createdAt?: string | null
  lastLoginAt?: string | null
}

export interface KindInfo {
  kind: string
  libraryKind: string
  label: string
  labelEn?: string
  icon: string
  structure: 'single' | 'series' | 'album' | 'photo_album' | string
  extensions: string[]
  accent: string
  description: string
  sortDefault?: string
  navigation?: boolean
  episodeLabel?: string
}

export interface Progress {
  positionMs: number
  durationMs: number
  percent: number
  finished: boolean
  playCount?: number
  updatedAt?: string | null
  lastPlayedAt?: string | null
}

export interface FileInfo {
  id: string
  container: string
  size: number
  durationMs: number
  width: number
  height: number
  videoCodec: string
  audioCodec: string
  bitrate: number
  missing: boolean
  addedAt?: string
}

export interface CastMember {
  id: string
  name: string
  role: string
  character: string
  avatar?: string | null
}

export interface Item {
  id: string
  kind: string
  title: string
  originalTitle?: string | null
  year?: number | null
  poster?: string | null
  backdrop?: string | null
  rating?: number | null
  ratings?: Record<string, number>
  genres?: string[]
  tags?: string[]
  overview?: string
  durationMs?: number | null
  libraryId?: string | null
  seriesId?: string | null
  parentId?: string | null
  seasonNumber?: number | null
  episodeNumber?: number | null
  airDate?: string | null
  premiereDate?: string | null
  status?: string
  extra?: Record<string, any>
  createdAt?: string
  updatedAt?: string
  progress?: Progress | null
  favorite?: boolean
  playable?: boolean
  files?: FileInfo[]
  cast?: CastMember[]
  externalIds?: Record<string, string>
  children?: Item[]
  childrenTotal?: number
  library?: { id: string; name: string; kind: string; kindInfo?: KindInfo | null }
  series?: Item
  season?: Item
}

export interface LibraryFilters {
  genres: string[]
  yearMin?: number | null
  yearMax?: number | null
}

export interface Library {
  id: string
  name: string
  kind: string
  icon?: string | null
  kindInfo?: KindInfo | null
  itemCount: number
  cover?: string | null
  options?: Record<string, any>
  sortOrder?: number
  updatedAt?: string
  createdAt?: string
  filters?: LibraryFilters
  paths?: { id: string; storageId: string; rootPath: string; exclude: string[] }[]
  scanJob?: JobInfo | null
  fileCount?: number
}

export interface ContinueEntry {
  item: Item
  progress: Progress
  series?: Item
  seasonNumber?: number
}

export interface HomeData {
  hero: Item[]
  continueWatching: ContinueEntry[]
  recentlyAdded: Item[]
  libraries: Library[]
  favorites: Item[]
}

export interface SubtitleInfo {
  id: string
  index: number
  external: boolean
  language: string
  codec: string
  title: string
  format: string
  ass?: boolean
  assUrl?: string
  default: boolean
  url: string
}

export interface Reason {
  code: string
  detail: string
}

export interface PlaybackDecision {
  itemId: string
  fileId: string
  mode: 'direct' | 'remux' | 'transcode'
  reasons: Reason[]
  container: string
  videoCodec: string
  audioCodec: string
  hasVideo: boolean
  profile?: { id: string; label: string; maxHeight: number; maxrateKbps: number } | null
  url: string
  playbackId: string | null
  token: string | null
  subtitles: SubtitleInfo[]
  progress: Progress | null
  next: Item | null
  source: { width: number; height: number; durationMs: number; container: string; videoCodec: string; audioCodec: string }
}

export interface PlaybackProfile {
  id: string
  label: string
  description: string
  maxHeight: number
  maxrateKbps: number
}

export interface UiPluginInfo {
  id: string
  name: string
  version: string
  entry: string
  styles: string[]
  slots: { slot: string; label: string; order: number }[]
}

export interface ThemeInfo {
  id: string
  pluginId: string
  label: string
  description: string
  tokens: Record<string, string>
}

export interface PluginUiManifest {
  plugins: UiPluginInfo[]
  themes: ThemeInfo[]
}

export interface JobInfo {
  id: string
  type: string
  queue: string
  priority: number
  status: 'pending' | 'running' | 'succeeded' | 'failed' | 'cancelled' | string
  payload: Record<string, any>
  progress: number
  message: string
  result: Record<string, any>
  attempts: number
  maxAttempts: number
  runAfter?: string
  startedAt?: string | null
  finishedAt?: string | null
  error?: string | null
  createdBy?: string | null
  createdAt?: string
}

export interface Paged<T> {
  items: T[]
  total: number
  page: number
  pageSize: number
}

export interface SkipMark {
  startMs: number
  endMs: number
}

export interface SkipMarkSuggestion extends SkipMark {
  count: number
  source: string
}

export interface SkipMarks {
  targetId: string
  intro: SkipMark | null
  outro: SkipMark | null
  suggested?: { intro: SkipMarkSuggestion | null; outro: SkipMarkSuggestion | null }
  auto?: { intro: SkipMarkSuggestion | null; outro: SkipMarkSuggestion | null }
  detection?: { intro?: SkipMarkSuggestion | null; outro?: SkipMarkSuggestion | null; episodes?: number; notes?: string[] }
}

export interface CollectionCollaborator {
  id: string
  username: string
  displayName: string
}

export interface Collection {
  id: string
  name: string
  description: string
  isPublic: boolean
  shared?: boolean
  role?: 'owner' | 'editor'
  shareToken?: string | null
  sharePath?: string
  itemCount: number
  cover?: string | null
  items: Item[]
  createdAt?: string | null
  contains?: boolean
  owner?: { id: string; username: string; displayName: string }
  collaborators?: CollectionCollaborator[]
}

export interface SubscriptionEntry {
  id: string
  seriesId: string
  series: Item
  createdAt?: string | null
}

export interface PartyMemberInfo {
  userId: string
  name: string
  isHost: boolean
}

export interface PartyChat {
  type?: string
  userId: string
  name: string
  text: string
  at: number
}

export interface PartyRoomSnapshot {
  roomId: string
  itemId: string
  hostId: string
  positionMs: number
  paused: boolean
  at: number
  members: PartyMemberInfo[]
  chats: PartyChat[]
}

export interface PartySync {
  type?: string
  roomId?: string
  itemId?: string
  positionMs: number
  paused: boolean
  at: number
  hostId?: string
  by?: string
}
