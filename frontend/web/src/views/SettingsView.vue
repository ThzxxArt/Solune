<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import {
  Check,
  Copy,
  KeyRound,
  Languages,
  Moon,
  Palette,
  PlayCircle,
  Save,
  ShieldAlert,
  ShieldCheck,
  Smartphone,
  Sparkles,
  Sun,
  Trash2,
  UserRound,
} from 'lucide-vue-next'
import { api, errorMessage, tokenStore } from '@/lib/api'
import { copyText } from '@/lib/clipboard'
import { locale, localizedDate, setLocale, t } from '@/lib/i18n'
import { BASE_PATH } from '@/lib/runtime'
import { isNativeShell, nativeClientInfo, openServerSettings } from '@/lib/native'
import { isTvMode, setTvMode } from '@/lib/tv'
import type { ThemeName } from '@/stores/ui'
import { useAuthStore } from '@/stores/auth'
import { useLibraryStore } from '@/stores/library'
import { useUiStore } from '@/stores/ui'

const auth = useAuthStore()
const libraryStore = useLibraryStore()
const ui = useUiStore()
const nativeShell = isNativeShell()
const nativeInfo = nativeClientInfo()
const connectionAddress = `${window.location.origin}${BASE_PATH}`

function switchNativeServer() {
  openServerSettings()
}

const nameDraft = ref(auth.user?.displayName || '')
const savingName = ref(false)
const autoplayNext = ref(auth.user?.preferences?.autoplayNext !== false)
const tvMode = ref(isTvMode())
const savingAutoplay = ref(false)
const savingTheme = ref(false)
const savingLocale = ref(false)
const savingTvMode = ref(false)
const parentalMaxAge = ref(Math.max(0, Number(auth.user?.preferences?.parentalMaxAge || 0)))
const savingParental = ref(false)

const PARENTAL_OPTIONS = computed(() => [
  { value: 0, label: t('不限制'), desc: t('显示全部内容') },
  { value: 6, label: t('6 岁及以上'), desc: t('仅显示适合儿童的条目') },
  { value: 12, label: t('12 岁及以上'), desc: t('过滤 16+ 与 18+ 内容') },
  { value: 16, label: t('16 岁及以上'), desc: t('过滤 18+ 内容') },
  { value: 18, label: t('18 岁及以上'), desc: t('仅过滤更高分级') },
])

const password = reactive({ current: '', next: '', confirm: '' })
const savingPassword = ref(false)

const apiKeys = ref<any[]>([])
const keysLoading = ref(false)
const keysError = ref('')
const newKeyName = ref('')
const createdKey = ref('')
const creatingKey = ref(false)
const deletingKey = ref('')
const copied = ref(false)

const THEMES = computed<{ id: ThemeName; label: string; desc: string; icon: typeof Moon }[]>(() => [
  { id: 'dark', label: t('墨夜'), desc: t('默认主题 · 暗夜流光影院感'), icon: Moon },
  { id: 'light', label: t('宣纸白'), desc: t('温暖纸色 · 白天与明亮环境更舒适'), icon: Sun },
])

onMounted(() => {
  nameDraft.value = auth.user?.displayName || ''
  void loadKeys()
})

async function savePreferences(patch: Record<string, any>, message = t('偏好已保存')) {
  try {
    await auth.updateProfile({ preferences: patch })
    ui.toast(message, 'success', 1800)
    return true
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
    return false
  }
}

async function chooseTheme(theme: ThemeName) {
  if (savingTheme.value || ui.theme === theme) return
  const previous = ui.theme
  savingTheme.value = true
  ui.setTheme(theme)
  try {
    const ok = await savePreferences({ theme }, theme === 'light' ? t('已切换到宣纸白主题') : t('已切换到墨夜主题'))
    if (!ok) ui.setTheme(previous)
  } finally {
    savingTheme.value = false
  }
}

function toggleAutoplay() {
  if (savingAutoplay.value) return
  autoplayNext.value = !autoplayNext.value
  void saveAutoplay()
}

async function saveAutoplay() {
  if (savingAutoplay.value) return
  const previous = !autoplayNext.value
  savingAutoplay.value = true
  try {
    const ok = await savePreferences(
      { autoplayNext: autoplayNext.value },
      autoplayNext.value ? t('已开启自动连播下一集') : t('已关闭自动连播下一集'),
    )
    if (!ok) autoplayNext.value = previous
  } finally {
    savingAutoplay.value = false
  }
}

async function toggleTvMode() {
  if (savingTvMode.value) return
  const next = !tvMode.value
  const previous = tvMode.value
  savingTvMode.value = true
  tvMode.value = next
  setTvMode(next)
  try {
    const ok = await savePreferences(
      { tvMode: next },
      next ? t('已开启 TV 焦点模式') : t('已关闭 TV 焦点模式'),
    )
    if (!ok) {
      tvMode.value = previous
      setTvMode(previous)
    }
  } finally {
    savingTvMode.value = false
  }
}

async function chooseParental(next: number) {
  if (next === parentalMaxAge.value || savingParental.value) return
  const previous = parentalMaxAge.value
  parentalMaxAge.value = next
  savingParental.value = true
  try {
    const ok = await savePreferences(
      { parentalMaxAge: next },
      next === 0 ? t('已关闭家长控制') : t('家长控制已设置为 {age} 岁', { age: next }),
    )
    if (!ok) {
      parentalMaxAge.value = previous
      return
    }
    try {
      await libraryStore.reload()
    } catch (e) {
      ui.toast(t('加载媒体库失败：{error}', { error: errorMessage(e) }), 'error')
    }
  } finally {
    savingParental.value = false
  }
}

async function chooseLocale(next: 'zh-CN' | 'en') {
  if (savingLocale.value || locale.value === next) return
  const previous = locale.value
  savingLocale.value = true
  setLocale(next)
  try {
    const ok = await savePreferences(
      { language: next },
      next === 'en' ? t('界面语言已切换为 English') : t('界面语言已切换为简体中文'),
    )
    if (!ok) setLocale(previous)
  } finally {
    savingLocale.value = false
  }
}

async function saveName() {
  if (savingName.value) return
  const value = nameDraft.value.trim()
  if (!value) {
    ui.toast(t('昵称不能为空'), 'info')
    return
  }
  savingName.value = true
  try {
    await auth.updateProfile({ displayName: value })
    ui.toast(t('昵称已更新'), 'success')
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    savingName.value = false
  }
}

async function changePassword() {
  if (savingPassword.value) return
  if (!password.current || !password.next) {
    ui.toast(t('请填写当前密码与新密码'), 'info')
    return
  }
  if (password.next.length < 8) {
    ui.toast(t('新密码至少需要 8 位'), 'info')
    return
  }
  if (password.next !== password.confirm) {
    ui.toast(t('两次输入的新密码不一致'), 'info')
    return
  }
  savingPassword.value = true
  try {
    const res = await api('/auth/me/password', {
      method: 'POST',
      body: { currentPassword: password.current, newPassword: password.next },
    })
    if (res.accessToken) tokenStore.set(res.accessToken)
    password.current = ''
    password.next = ''
    password.confirm = ''
    // Changing the password revokes every personal API key on the server; clear stale rows and
    // ignore any key-list response that was already in flight before the password changed.
    keysSeq += 1
    apiKeys.value = []
    createdKey.value = ''
    deletingKey.value = ''
    keysError.value = ''
    keysLoading.value = false
    ui.toast(t('密码已更新，其他设备上的登录已全部退出'), 'success', 3200)
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    savingPassword.value = false
  }
}

let keysSeq = 0

async function loadKeys() {
  const seq = ++keysSeq
  keysLoading.value = true
  keysError.value = ''
  try {
    const res = await api('/auth/me/api-keys')
    if (seq !== keysSeq) return
    apiKeys.value = res.items || []
  } catch (e) {
    if (seq === keysSeq) keysError.value = errorMessage(e)
  } finally {
    if (seq === keysSeq) keysLoading.value = false
  }
}

async function createKey() {
  if (creatingKey.value) return
  const name = newKeyName.value.trim()
  if (!name) {
    ui.toast(t('请为密钥起一个名字'), 'info')
    return
  }
  creatingKey.value = true
  try {
    const res = await api('/auth/me/api-keys', { method: 'POST', body: { name } })
    createdKey.value = res.key
    copied.value = false
    newKeyName.value = ''
    await loadKeys()
    ui.toast(t('API 密钥已创建，请立即复制保存'), 'success')
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    creatingKey.value = false
  }
}

async function copyKey() {
  if (await copyText(createdKey.value)) {
    copied.value = true
    window.setTimeout(() => (copied.value = false), 1600)
  } else {
    ui.toast(t('复制失败，请手动选择密钥文本复制'), 'error')
  }
}

async function deleteKey(key: any) {
  if (deletingKey.value) return
  if (!window.confirm(t('确定删除 API 密钥「{name}」吗？删除后使用它的脚本会立即失效。', { name: key.name }))) return
  deletingKey.value = key.id
  try {
    await api(`/auth/me/api-keys/${key.id}`, { method: 'DELETE' })
    ui.toast(t('API 密钥已删除'), 'success')
    await loadKeys()
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  } finally {
    deletingKey.value = ''
  }
}

function fmtLastUsed(value?: string | null): string {
  if (!value) return t('从未使用')
  return localizedDate(value) || '—'
}

function fmtCreated(value?: string | null): string {
  if (!value) return '—'
  return localizedDate(value) || '—'
}

async function restartOnboarding() {
  try {
    await auth.updateProfile({
      preferences: { ...(auth.user?.preferences || {}), onboardingDone: false },
    })
    window.dispatchEvent(new Event('solune:onboarding'))
    ui.toast(t('已重新开启新手引导'), 'success', 1800)
  } catch (e) {
    ui.toast(errorMessage(e), 'error')
  }
}
</script>

<template>
  <div class="container settings">
    <header class="settings-head">
      <p class="settings-head__eyebrow"><Palette :size="14" /> {{ t('设置') }}</p>
      <h1>{{ t('把拾光，调成') }}<span class="text-gradient">{{ t('你喜欢的样子') }}</span></h1>
      <p class="settings-head__desc">{{ t('主题与播放偏好会跟随你的账号同步到每一台设备；账户安全设置仅对当前账号生效。') }}</p>
    </header>

    <!-- Language -->
    <section class="set-card glass">
      <div class="set-card__head">
        <span class="set-card__icon"><Languages :size="19" /></span>
        <div>
          <h2>{{ t('界面语言') }}</h2>
          <p>{{ t('切换后立即生效，并保存为你的语言偏好；管理后台与用户侧共用同一语言设置。') }}</p>
        </div>
      </div>
      <div class="lang-options">
        <button class="lang-option" :class="{ active: locale === 'zh-CN' }" type="button" :disabled="savingLocale" @click="chooseLocale('zh-CN')">
          <strong>{{ t('简体中文') }}</strong>
          <small>Chinese (Simplified)</small>
          <Check v-if="locale === 'zh-CN'" :size="15" :stroke-width="3" />
        </button>
        <button class="lang-option" :class="{ active: locale === 'en' }" type="button" :disabled="savingLocale" @click="chooseLocale('en')">
          <strong>English</strong>
          <small>English (US)</small>
          <Check v-if="locale === 'en'" :size="15" :stroke-width="3" />
        </button>
      </div>
    </section>

    <!-- Appearance -->
    <section class="set-card glass">
      <div class="set-card__head">
        <span class="set-card__icon"><Palette :size="19" /></span>
        <div>
          <h2>{{ t('外观主题') }}</h2>
          <p>{{ t('切换后会立即生效，并保存到你的账号偏好中。') }}</p>
        </div>
      </div>
      <div class="theme-options">
        <button
          v-for="themeOption in THEMES"
          :key="themeOption.id"
          class="theme-option"
          :class="{ active: ui.theme === themeOption.id }"
          type="button"
          :aria-pressed="ui.theme === themeOption.id"
          :disabled="savingTheme"
          @click="chooseTheme(themeOption.id)"
        >
          <span class="theme-option__swatch" :class="`swatch--${themeOption.id}`">
            <i></i><i></i><i></i>
          </span>
          <span class="theme-option__text">
            <strong><component :is="themeOption.icon" :size="15" /> {{ themeOption.label }}</strong>
            <small>{{ themeOption.desc }}</small>
          </span>
          <span class="theme-option__check"><Check v-if="ui.theme === themeOption.id" :size="14" :stroke-width="3" /></span>
        </button>
      </div>
    </section>

    <!-- Playback -->
    <section class="set-card glass">
      <div class="set-card__head">
        <span class="set-card__icon"><PlayCircle :size="19" /></span>
        <div>
          <h2>{{ t('播放偏好') }}</h2>
          <p>{{ t('控制剧集、综艺与短剧的连播行为。') }}</p>
        </div>
      </div>
      <div class="set-row">
        <div>
          <strong>{{ t('自动连播下一集') }}</strong>
          <small>{{ t('当前一集播放结束后，自动进入下一集（可在播放器里随时手动切换）。') }}</small>
        </div>
        <button
          class="switch"
          :class="{ on: autoplayNext }"
          type="button"
          role="switch"
          :aria-label="t('自动连播下一集')"
          :aria-checked="autoplayNext"
          :disabled="savingAutoplay"
          @click="toggleAutoplay"
        >
          <span></span>
        </button>
      </div>
      <div class="set-row">
        <div>
          <strong>{{ t('TV 焦点模式') }}</strong>
          <small>{{ t('为大屏与遥控器优化：方向键在按钮和卡片间移动、焦点高亮更明显、字号更大；也可在地址后加') }} <code>?tv=1</code> {{ t('临时开启。') }}</small>
        </div>
        <button
          class="switch"
          :class="{ on: tvMode }"
          type="button"
          role="switch"
          :aria-label="t('TV 焦点模式')"
          :aria-checked="tvMode"
          :disabled="savingTvMode"
          @click="toggleTvMode"
        >
          <span></span>
        </button>
      </div>
    </section>

    <!-- Parental controls -->
    <section class="set-card glass">
      <div class="set-card__head">
        <span class="set-card__icon"><ShieldAlert :size="19" /></span>
        <div>
          <h2>{{ t('家长控制') }}</h2>
          <p>{{ t('设置当前账号可浏览的最高年龄分级；超出的条目、播放流、一起看与片单内容会被隐藏。管理员账号不受限制。') }}</p>
        </div>
      </div>
      <div class="parental-options" role="group" :aria-label="t('最高可浏览年龄分级')">
        <button
          v-for="option in PARENTAL_OPTIONS"
          :key="option.value"
          class="parental-option"
          :class="{ active: parentalMaxAge === option.value }"
          type="button"
          :aria-pressed="parentalMaxAge === option.value"
          :disabled="savingParental"
          @click="chooseParental(option.value)"
        >
          <strong>{{ option.label }}</strong>
          <small>{{ option.desc }}</small>
          <Check v-if="parentalMaxAge === option.value" :size="14" :stroke-width="3" />
        </button>
      </div>
      <p class="set-note">{{ t('分级由管理员在「内容管理」或「待确认」中为每个条目设置；不限制表示显示全部内容。') }}</p>
    </section>

    <!-- Account -->
    <section class="set-card glass">
      <div class="set-card__head">
        <span class="set-card__icon"><UserRound :size="19" /></span>
        <div>
          <h2>{{ t('账户资料') }}</h2>
          <p>{{ t('昵称会显示在侧边栏、首页问候语与一起看放映厅中。') }}</p>
        </div>
      </div>
      <form class="inline-form" @submit.prevent="saveName">
        <label class="field-input">
          <span>{{ t('昵称') }}</span>
          <input v-model="nameDraft" type="text" maxlength="64" :placeholder="t('你的昵称')" />
        </label>
        <button class="btn btn-primary" type="submit" :disabled="savingName"><Save :size="16" /> {{ t('保存昵称') }}</button>
      </form>
      <p class="set-note">{{ t('登录用户名：') }}<code>@{{ auth.user?.username }}</code> · {{ t('角色：') }}{{ auth.isAdmin ? t('管理员') : t('成员') }}</p>
    </section>

    <!-- Security -->
    <section class="set-card glass">
      <div class="set-card__head">
        <span class="set-card__icon"><ShieldCheck :size="19" /></span>
        <div>
          <h2>{{ t('修改密码') }}</h2>
          <p>{{ t('修改后，其他设备上的登录会话与个人 API 密钥会全部失效，仅当前设备保持登录。') }}</p>
        </div>
      </div>
      <form class="password-form" @submit.prevent="changePassword">
        <label class="field-input">
          <span>{{ t('当前密码') }}</span>
          <input v-model="password.current" type="password" autocomplete="current-password" :placeholder="t('输入当前密码')" />
        </label>
        <label class="field-input">
          <span>{{ t('新密码') }}</span>
          <input v-model="password.next" type="password" autocomplete="new-password" :placeholder="t('至少 8 位')" />
        </label>
        <label class="field-input">
          <span>{{ t('确认新密码') }}</span>
          <input v-model="password.confirm" type="password" autocomplete="new-password" :placeholder="t('再输入一次新密码')" />
        </label>
        <button class="btn btn-primary" type="submit" :disabled="savingPassword"><ShieldCheck :size="16" /> {{ t('更新密码') }}</button>
      </form>
    </section>

    <!-- API keys -->
    <section class="set-card glass">
      <div class="set-card__head">
        <span class="set-card__icon"><KeyRound :size="19" /></span>
        <div>
          <h2>{{ t('个人 API 密钥') }}</h2>
          <p>{{ t('用于脚本或第三方播放器访问拾光 API（作为') }} <code>Authorization: Bearer sl_…</code> {{ t('使用）。密钥只会完整显示一次。') }}</p>
        </div>
      </div>

      <transition name="fade">
        <div v-if="createdKey" class="created-key">
          <div class="created-key__text">
            <small>{{ t('请立即复制保存，关闭后将无法再次查看：') }}</small>
            <code class="created-key__value">{{ createdKey }}</code>
          </div>
          <button class="btn btn-ghost btn-sm" type="button" @click="copyKey">
            <Check v-if="copied" :size="15" />
            <Copy v-else :size="15" />
            {{ copied ? t('已复制') : t('复制密钥') }}
          </button>
        </div>
      </transition>

      <form class="inline-form" @submit.prevent="createKey">
        <label class="field-input">
          <span>{{ t('新密钥名称') }}</span>
          <input v-model="newKeyName" type="text" maxlength="120" :placeholder="t('例如：客厅电视、自动化脚本')" />
        </label>
        <button class="btn btn-ghost" type="submit" :disabled="creatingKey"><KeyRound :size="16" /> {{ t('创建密钥') }}</button>
      </form>

      <p v-if="keysError" class="keys-error" role="alert">
        <span>{{ t('密钥加载失败：{error}', { error: keysError }) }}</span>
        <button class="btn btn-ghost btn-sm" type="button" :disabled="keysLoading" @click="loadKeys">
          {{ keysLoading ? t('加载中…') : t('重试') }}
        </button>
      </p>
      <ul v-else-if="apiKeys.length" class="key-list">
        <li v-for="key in apiKeys" :key="key.id" class="key-item">
          <span class="key-item__icon"><KeyRound :size="16" /></span>
          <div class="key-item__text">
            <strong class="clamp-1">{{ key.name }}</strong>
            <small><code>{{ key.prefix }}…</code> · {{ t('创建于 {date}', { date: fmtCreated(key.createdAt) }) }} · {{ t('最近使用：{date}', { date: fmtLastUsed(key.lastUsedAt) }) }}</small>
          </div>
          <button
            class="btn-icon key-item__delete"
            type="button"
            :disabled="deletingKey === key.id"
            :aria-label="t('删除密钥 {name}', { name: key.name })"
            :title="t('删除密钥')"
            @click="deleteKey(key)"
          >
            <Trash2 :size="15" />
          </button>
        </li>
      </ul>
      <p v-else class="set-note">{{ t('还没有创建任何 API 密钥。') }}</p>
    </section>

    <!-- Onboarding -->
    <section class="set-card glass">
      <div class="set-card__head">
        <span class="set-card__icon"><Sparkles :size="19" /></span>
        <div>
          <h2>{{ t('新手引导') }}</h2>
          <p>{{ t('重新查看搜索、媒体分类、片单与个性化设置的分步介绍。') }}</p>
        </div>
      </div>
      <div class="set-row">
        <div>
          <strong>{{ t('交互式功能导览') }}</strong>
          <small>{{ t('首次登录时会自动展示；你也可以随时重新打开并再次体验。') }}</small>
        </div>
        <button class="btn btn-ghost btn-sm" type="button" @click="restartOnboarding">
          <Sparkles :size="15" /> {{ t('重新查看新手引导') }}
        </button>
      </div>
    </section>

    <!-- Native shell server configuration -->
    <section v-if="nativeShell" class="set-card glass" data-testid="native-server-card">
      <div class="set-card__head">
        <span class="set-card__icon"><Smartphone :size="19" /></span>
        <div>
          <h2>{{ t('客户端服务器') }}</h2>
          <p>{{ t('当前正在原生桌面或移动客户端中运行；切换服务器会回到连接设置页并重新检查服务地址。') }}</p>
        </div>
      </div>
      <div class="set-row">
        <div>
          <strong>{{ t('切换 Solune 服务器') }}</strong>
          <small>{{ t('重新填写服务器地址并连接另一台自托管 Solune 服务。') }}</small>
        </div>
        <button class="btn btn-ghost btn-sm" type="button" @click="switchNativeServer">
          <Smartphone :size="15" /> {{ t('切换服务器') }}
        </button>
      </div>
      <dl class="client-info" data-testid="native-client-info">
        <div>
          <dt>{{ t('运行平台') }}</dt>
          <dd>{{ t(nativeInfo.platformLabel) }}</dd>
        </div>
        <div>
          <dt>{{ t('客户端版本') }}</dt>
          <dd>v{{ nativeInfo.version }}</dd>
        </div>
        <div>
          <dt>{{ t('连接地址') }}</dt>
          <dd class="clamp-1" :title="connectionAddress">{{ connectionAddress }}</dd>
        </div>
      </dl>
    </section>
  </div>
</template>

<style scoped>
.settings {
  padding-top: 22px;
  padding-bottom: 44px;
  max-width: 980px;
}
.settings-head__eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.16em;
  color: var(--sol-gold);
  text-transform: uppercase;
}
.settings-head h1 {
  margin-top: 10px;
  font-size: clamp(26px, 3.2vw, 40px);
  font-weight: 800;
  line-height: 1.2;
}
.settings-head__desc {
  margin-top: 10px;
  max-width: 640px;
  font-size: 13.5px;
  line-height: 1.8;
  color: var(--sol-text-2);
}
.set-card {
  margin-top: 18px;
  padding: clamp(18px, 2.2vw, 26px);
  border-radius: 22px;
}
.set-card__head {
  display: flex;
  align-items: flex-start;
  gap: 13px;
}
.set-card__icon {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: 13px;
  color: var(--sol-gold-soft);
  background: rgba(246, 182, 75, 0.1);
  border: 1px solid rgba(246, 182, 75, 0.22);
}
.lang-options {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 14px;
}
.lang-option {
  position: relative;
  display: grid;
  gap: 3px;
  min-width: 170px;
  padding: 11px 16px;
  border-radius: 14px;
  border: 1px solid var(--sol-border);
  background: rgba(255, 255, 255, 0.035);
  color: var(--sol-text);
  text-align: left;
  cursor: pointer;
  transition: border-color 0.2s, background 0.2s;
}
.lang-option strong {
  font-size: 13.5px;
}
.lang-option small {
  font-size: 11.5px;
  color: var(--sol-text-3);
}
.lang-option.active {
  border-color: rgba(246, 182, 75, 0.55);
  background: rgba(246, 182, 75, 0.1);
}
.lang-option svg {
  position: absolute;
  top: 12px;
  right: 12px;
  color: var(--sol-gold);
}
.parental-options {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px;
  margin-top: 16px;
}
.parental-option {
  position: relative;
  display: grid;
  gap: 3px;
  padding: 11px 14px;
  border-radius: 14px;
  border: 1px solid var(--sol-border);
  background: rgba(255, 255, 255, 0.035);
  color: var(--sol-text);
  text-align: left;
  transition: border-color 0.2s, background 0.2s;
}
.parental-option strong {
  font-size: 13.5px;
}
.parental-option small {
  font-size: 11.5px;
  color: var(--sol-text-3);
  line-height: 1.5;
}
.parental-option:hover:not(:disabled) {
  border-color: var(--sol-border-strong);
}
.parental-option.active {
  border-color: rgba(246, 182, 75, 0.55);
  background: rgba(246, 182, 75, 0.1);
}
.parental-option:disabled {
  opacity: 0.6;
  cursor: wait;
}
.parental-option svg {
  position: absolute;
  top: 11px;
  right: 11px;
  color: var(--sol-gold);
}
.set-card__head h2 {
  font-size: 17px;
  font-weight: 700;
}
.set-card__head p {
  margin-top: 3px;
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--sol-text-3);
}
.set-card__head code,
.set-note code {
  color: var(--sol-gold-soft);
  background: rgba(246, 182, 75, 0.1);
}
.set-note {
  margin-top: 14px;
  font-size: 12.5px;
  color: var(--sol-text-3);
}

.theme-options {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  margin-top: 18px;
}
.theme-option {
  position: relative;
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 12px 14px;
  border-radius: 16px;
  text-align: left;
  background: var(--sol-surface);
  border: 1px solid var(--sol-border);
  transition:
    border-color 0.2s,
    transform 0.2s var(--sol-ease-out),
    box-shadow 0.2s;
}
.theme-option:hover {
  transform: translateY(-2px);
  border-color: var(--sol-border-strong);
}
.theme-option.active {
  border-color: rgba(246, 182, 75, 0.6);
  box-shadow: 0 0 0 3px rgba(246, 182, 75, 0.12);
}
.theme-option__swatch {
  position: relative;
  flex-shrink: 0;
  width: 74px;
  height: 52px;
  border-radius: 11px;
  overflow: hidden;
  border: 1px solid rgba(255, 255, 255, 0.14);
  display: block;
}
.theme-option__swatch i {
  position: absolute;
  border-radius: 4px;
}
.swatch--dark {
  background: linear-gradient(135deg, #10142a, #070810);
}
.swatch--dark i:nth-child(1) {
  left: 8px;
  top: 8px;
  width: 20px;
  height: 36px;
  background: rgba(255, 255, 255, 0.1);
}
.swatch--dark i:nth-child(2) {
  left: 34px;
  top: 10px;
  width: 30px;
  height: 14px;
  background: linear-gradient(90deg, #f6b64b, #8b6cff);
}
.swatch--dark i:nth-child(3) {
  left: 34px;
  top: 29px;
  width: 30px;
  height: 14px;
  background: rgba(255, 255, 255, 0.14);
}
.swatch--light {
  background: linear-gradient(135deg, #fbf6ee, #efe6d7);
}
.swatch--light i:nth-child(1) {
  left: 8px;
  top: 8px;
  width: 20px;
  height: 36px;
  background: rgba(120, 84, 40, 0.12);
}
.swatch--light i:nth-child(2) {
  left: 34px;
  top: 10px;
  width: 30px;
  height: 14px;
  background: linear-gradient(90deg, #c07614, #6b4fd8);
}
.swatch--light i:nth-child(3) {
  left: 34px;
  top: 29px;
  width: 30px;
  height: 14px;
  background: rgba(120, 84, 40, 0.14);
}
.theme-option__text {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 3px;
}
.theme-option__text strong {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 14.5px;
  font-weight: 700;
}
.theme-option__text small {
  font-size: 12px;
  line-height: 1.5;
  color: var(--sol-text-3);
}
.theme-option__check {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  color: #1a1206;
  background: var(--sol-gold-grad);
  opacity: 0;
  transform: scale(0.6);
  transition:
    opacity 0.2s,
    transform 0.25s var(--sol-ease-spring);
}
.theme-option.active .theme-option__check {
  opacity: 1;
  transform: scale(1);
}

.set-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  margin-top: 18px;
  padding: 14px 16px;
  border-radius: 14px;
  background: var(--sol-surface);
  border: 1px solid var(--sol-border);
}
.set-row strong {
  display: block;
  font-size: 14px;
  font-weight: 600;
}
.set-row small {
  display: block;
  margin-top: 2px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--sol-text-3);
}
.client-info {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
  margin: 12px 0 0;
}
.client-info div {
  min-width: 0;
  padding: 10px 12px;
  border-radius: 12px;
  background: var(--sol-surface);
  border: 1px solid var(--sol-border);
}
.client-info dt {
  font-size: 11px;
  letter-spacing: 0.04em;
  color: var(--sol-text-3);
}
.client-info dd {
  margin: 3px 0 0;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--sol-text);
}
.switch {
  flex-shrink: 0;
  position: relative;
  width: 48px;
  height: 28px;
  border-radius: 999px;
  background: var(--sol-surface-3);
  border: 1px solid var(--sol-border-strong);
  transition: background 0.25s;
}
.switch span {
  position: absolute;
  top: 3px;
  left: 3px;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: var(--sol-text-3);
  transition:
    transform 0.3s var(--sol-ease-spring),
    background 0.25s;
}
.switch.on {
  background: var(--sol-gold-grad);
  border-color: transparent;
}
.switch.on span {
  transform: translateX(20px);
  background: #fff;
}

.inline-form {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 12px;
  margin-top: 18px;
}
.inline-form .field-input {
  flex: 1;
  min-width: 220px;
}
.field-input {
  display: grid;
  gap: 6px;
  font-size: 12.5px;
  color: var(--sol-text-2);
}
.field-input input {
  height: 42px;
  padding: 0 14px;
  border-radius: 12px;
  font-size: 14px;
  color: var(--sol-text);
  background: var(--sol-surface);
  border: 1px solid var(--sol-border);
  outline: none;
  transition:
    border-color 0.2s,
    box-shadow 0.2s;
}
.field-input input:focus {
  border-color: rgba(246, 182, 75, 0.65);
  box-shadow: 0 0 0 4px rgba(246, 182, 75, 0.12);
}
.field-input input::placeholder {
  color: var(--sol-text-3);
}
.password-form {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  align-items: end;
  margin-top: 18px;
}
.password-form .btn {
  grid-column: 1 / -1;
  justify-self: start;
}

.created-key {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 18px;
  padding: 14px 16px;
  border-radius: 14px;
  background: rgba(246, 182, 75, 0.1);
  border: 1px solid rgba(246, 182, 75, 0.3);
}
.created-key__text {
  flex: 1;
  min-width: 220px;
  display: grid;
  gap: 4px;
}
.created-key__text small {
  font-size: 12px;
  color: var(--sol-text-2);
}
.created-key__value {
  font-size: 12.5px;
  word-break: break-all;
  background: rgba(0, 0, 0, 0.24);
  color: var(--sol-gold-soft);
  padding: 6px 9px;
  border-radius: 8px;
  user-select: all;
}
.key-list {
  display: grid;
  gap: 8px;
  margin-top: 16px;
}
.keys-error {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-top: 14px;
  padding: 10px 12px;
  border-radius: 12px;
  font-size: 12.5px;
  color: #ffb3b3;
  background: rgba(242, 109, 109, 0.1);
  border: 1px solid rgba(242, 109, 109, 0.28);
}
.key-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 11px 12px;
  border-radius: 13px;
  background: var(--sol-surface);
  border: 1px solid var(--sol-border);
}
.key-item__icon {
  flex-shrink: 0;
  display: inline-flex;
  color: var(--sol-gold-soft);
}
.key-item__text {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 2px;
}
.key-item__text strong {
  font-size: 13.5px;
  font-weight: 600;
}
.key-item__text small {
  font-size: 11.5px;
  color: var(--sol-text-3);
}
.key-item__text code {
  background: var(--sol-surface-2);
  color: var(--sol-text-2);
}
.key-item__delete {
  width: 34px;
  height: 34px;
  flex-shrink: 0;
}
.key-item__delete:hover {
  color: var(--sol-danger);
  border-color: rgba(242, 109, 109, 0.4);
}
@media (max-width: 720px) {
  .theme-options {
    grid-template-columns: 1fr;
  }
  .password-form {
    grid-template-columns: 1fr;
  }
  .client-info {
    grid-template-columns: 1fr;
  }
}
</style>
