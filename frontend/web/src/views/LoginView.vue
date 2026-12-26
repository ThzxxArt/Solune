<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowRight, Clapperboard, Eye, EyeOff, Globe2, Loader2, Puzzle, Sparkles, Zap } from 'lucide-vue-next'
import AuroraBg from '@/components/AuroraBg.vue'
import { api, errorMessage } from '@/lib/api'
import { locale, setLocale, t } from '@/lib/i18n'
import { APP_VERSION, withBase } from '@/lib/runtime'
import { useAuthStore } from '@/stores/auth'
import { useLibraryStore } from '@/stores/library'
import { useUiStore } from '@/stores/ui'

const auth = useAuthStore()
const libraryStore = useLibraryStore()
const ui = useUiStore()
const route = useRoute()
const router = useRouter()

const checking = ref(true)
const statusFailed = ref(false)
const setupRequired = ref(false)
const allowRegistration = ref(false)
const registerMode = ref(false)
const version = ref(APP_VERSION)
const siteName = ref('拾光')
const submitting = ref(false)
const error = ref('')
const showPassword = ref(false)
const USERNAME_RE = /^[A-Za-z0-9_.-]{3,32}$/

const form = reactive({ username: '', displayName: '', password: '', confirm: '' })

const FEATURES = computed(() => [
  {
    icon: Puzzle,
    title: t('一切皆插件'),
    text: t('媒体类型、刮削源、转码档位与首页模块，全部可以插拔扩展。'),
  },
  {
    icon: Globe2,
    title: t('为中文而生'),
    text: t('豆瓣与 TMDB 中文元数据、拼音首字母搜索、繁简互通、ASS 字幕。'),
  },
  {
    icon: Zap,
    title: t('可解释的播放'),
    text: t('直链优先，必要时自动重封装或实时转码，并告诉你每一步的原因。'),
  },
  {
    icon: Clapperboard,
    title: t('七种媒体，一个家'),
    text: t('电影、剧集、综艺、短剧、短视频、音乐与图片，统一收藏与续播。'),
  },
])

function redirectTarget(): string {
  const redirectQuery = typeof route.query.redirect === 'string' ? route.query.redirect : ''
  return redirectQuery.startsWith('/') && !redirectQuery.startsWith('//') ? redirectQuery : '/'
}

function onSessionRestored() {
  if (!auth.user) return
  void router.replace(redirectTarget())
}

async function checkStatus() {
  checking.value = true
  statusFailed.value = false
  try {
    const status = await api('/auth/status', { auth: false })
    setupRequired.value = !!status.setupRequired
    allowRegistration.value = !setupRequired.value && !!status.allowRegistration
    version.value = status.version || APP_VERSION
    siteName.value = status.siteName || '拾光'
    error.value = ''
  } catch (e) {
    statusFailed.value = true
    error.value = errorMessage(e)
  } finally {
    checking.value = false
  }
}

onMounted(() => {
  window.addEventListener('solune:session-restored', onSessionRestored)
  void checkStatus()
})
onBeforeUnmount(() => window.removeEventListener('solune:session-restored', onSessionRestored))

function switchLanguage() {
  setLocale(locale.value === 'en' ? 'zh-CN' : 'en')
}

function toggleRegistration() {
  if (setupRequired.value || !allowRegistration.value) return
  registerMode.value = !registerMode.value
  error.value = ''
  form.password = ''
  form.confirm = ''
}

const heading = computed(() => {
  if (setupRequired.value) return t('欢迎回家，先创建一个管理员')
  if (registerMode.value) return t('创建一个新账号')
  return t('欢迎回来')
})

async function submit() {
  if (submitting.value || checking.value || statusFailed.value) return
  error.value = ''
  const username = form.username.trim()
  const creating = setupRequired.value || registerMode.value
  if (!username || !form.password) {
    error.value = t('请填写用户名和密码')
    return
  }
  if (creating) {
    if (!USERNAME_RE.test(username)) {
      error.value = t('用户名需为 3–32 位字母、数字、下划线、点或短横线')
      return
    }
    if (form.password.length < 8) {
      error.value = t('密码至少需要 8 位')
      return
    }
    if (form.password !== form.confirm) {
      error.value = t('两次输入的密码不一致')
      return
    }
  }
  submitting.value = true
  try {
    if (setupRequired.value) {
      await auth.setup(username, form.password, form.displayName.trim() || username)
      ui.toast(t('初始化完成，欢迎来到拾光'), 'success')
    } else if (registerMode.value) {
      await auth.register(username, form.password, form.displayName.trim() || undefined)
      ui.toast(t('注册成功，欢迎来到拾光'), 'success')
    } else {
      await auth.login(username, form.password)
      ui.toast(t('登录成功'), 'success')
    }
    libraryStore.reset()
    await router.push(redirectTarget())
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="login">
    <AuroraBg />
    <div class="login__glow login__glow--gold"></div>
    <div class="login__glow login__glow--blue"></div>
    <button class="login__lang" type="button" :aria-label="t('切换语言')" @click="switchLanguage">
      {{ locale === 'en' ? '中文' : 'EN' }}
    </button>

    <div class="login__wrap">
      <section class="showcase">
        <div class="showcase__brand">
          <img :src="withBase('/branding/logo-mark.svg')" alt="Solune" class="showcase__mark" />
          <span class="showcase__name">Solune</span>
          <span class="showcase__cn">拾光</span>
        </div>
        <h1 class="showcase__slogan">
          {{ t('把') }}<span class="text-gradient">{{ t('光影与旋律') }}</span>{{ t('，') }}<br />{{ t('收进一个家。') }}
        </h1>
        <p class="showcase__sub">{{ t('Sol + Lune · 拾取时光 · 面向中文用户的现代化自托管媒体中心') }}</p>

        <ul class="showcase__features">
          <li v-for="feature in FEATURES" :key="feature.title">
            <span class="showcase__ficon"><component :is="feature.icon" :size="18" /></span>
            <div>
              <strong>{{ feature.title }}</strong>
              <p>{{ feature.text }}</p>
            </div>
          </li>
        </ul>

        <div class="showcase__foot">
          <span>v{{ version }}</span>
          <span class="dot">·</span>
          <span>{{ t('MIT 开源') }}</span>
          <span class="dot">·</span>
          <span>github.com/ThzxxArt/Solune</span>
        </div>
      </section>

      <section class="panel glass">
        <div class="panel__head">
          <span class="panel__badge"><Sparkles :size="13" /> {{ setupRequired ? t('初次设置') : registerMode ? t('注册') : t('登录') }}</span>
          <h2>{{ heading }}</h2>
          <p v-if="setupRequired">{{ t('创建第一个管理员账号，之后可以在管理后台添加媒体库、用户与插件。') }}</p>
          <p v-else-if="registerMode">{{ t('注册一个普通成员账号，稍后可在设置中调整偏好。') }}</p>
          <p v-else>{{ t('登录你的 {site}，继续上次的故事。', { site: siteName }) }}</p>
        </div>

        <div v-if="checking" class="panel__checking">
          <Loader2 :size="20" class="spin" />
          <span>{{ t('正在连接 Solune 服务…') }}</span>
        </div>

        <form v-else class="form" @submit.prevent="submit">
          <label v-if="setupRequired || registerMode" class="field">
            <span>{{ t('昵称') }}</span>
            <input v-model="form.displayName" type="text" :placeholder="t('怎么称呼你（可选）')" maxlength="64" autocomplete="nickname" />
          </label>

          <label class="field">
            <span>{{ t('用户名') }}</span>
            <input
              v-model="form.username"
              type="text"
              :placeholder="t('3–32 位字母、数字、下划线')"
              maxlength="32"
              autocomplete="username"
              autocapitalize="off"
              spellcheck="false"
            />
          </label>

          <label class="field">
            <span>{{ t('密码') }}</span>
            <div class="field__password">
              <input
                v-model="form.password"
                :type="showPassword ? 'text' : 'password'"
                :placeholder="setupRequired || registerMode ? t('至少 8 位，请妥善保管') : t('输入密码')"
                maxlength="128"
                :autocomplete="setupRequired || registerMode ? 'new-password' : 'current-password'"
              />
              <button type="button" class="field__eye" :aria-label="showPassword ? t('隐藏密码') : t('显示密码')" @click="showPassword = !showPassword">
                <EyeOff v-if="showPassword" :size="17" />
                <Eye v-else :size="17" />
              </button>
            </div>
          </label>

          <label v-if="setupRequired || registerMode" class="field">
            <span>{{ t('确认密码') }}</span>
            <input v-model="form.confirm" :type="showPassword ? 'text' : 'password'" :placeholder="t('再输入一次密码')" maxlength="128" autocomplete="new-password" />
          </label>

          <div v-if="statusFailed && error" class="form__status" role="alert">
            <p class="form__error">{{ error }}</p>
            <button class="form__retry" type="button" :disabled="checking" @click="checkStatus">
              {{ t('重试') }}
            </button>
          </div>
          <transition v-else name="fade">
            <p v-if="error" class="form__error" role="alert">{{ error }}</p>
          </transition>

          <button class="btn btn-primary form__submit" type="submit" :disabled="submitting || checking || statusFailed">
            <Loader2 v-if="submitting" :size="18" class="spin" />
            <span>{{ setupRequired ? t('创建管理员并进入拾光') : registerMode ? t('注册并进入拾光') : t('进入拾光') }}</span>
            <ArrowRight v-if="!submitting" :size="18" />
          </button>

          <p v-if="!setupRequired && allowRegistration" class="auth-switch">
            <button type="button" class="auth-switch__btn" @click="toggleRegistration">
              {{ registerMode ? t('已有账号？去登录') : t('没有账号？立即注册') }}
            </button>
          </p>

          <p class="form__hint">
            <template v-if="setupRequired">{{ t('所有数据都保存在你自己的服务器上，不会上传到任何第三方。') }}</template>
            <template v-else-if="registerMode">{{ t('注册后可在设置页修改密码、语言与播放偏好。') }}</template>
            <template v-else>{{ t('忘记了密码？可在服务器上运行') }} <code>{{ t('solune create-admin --username 你的用户名') }}</code> {{ t('重置。') }}</template>
          </p>
        </form>
      </section>
    </div>
  </div>
</template>

<style scoped>
.login {
  position: relative;
  min-height: 100dvh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: max(clamp(20px, 4vw, 56px), env(safe-area-inset-top)) max(18px, env(safe-area-inset-right))
    max(clamp(20px, 4vw, 56px), env(safe-area-inset-bottom)) max(18px, env(safe-area-inset-left));
  overflow: hidden;
}
.login__glow {
  position: absolute;
  border-radius: 50%;
  filter: blur(120px);
  pointer-events: none;
  z-index: -1;
}
.login__glow--gold {
  width: 520px;
  height: 520px;
  left: -160px;
  top: -120px;
  background: rgba(246, 182, 75, 0.22);
}
.login__glow--blue {
  width: 560px;
  height: 560px;
  right: -180px;
  bottom: -200px;
  background: rgba(91, 140, 255, 0.24);
}
.login__lang {
  position: absolute;
  top: max(16px, env(safe-area-inset-top));
  right: 18px;
  z-index: 4;
  height: 32px;
  padding: 0 12px;
  border-radius: 10px;
  border: 1px solid var(--sol-border);
  background: rgba(255, 255, 255, 0.05);
  color: var(--sol-text-2);
  font-size: 12px;
  cursor: pointer;
  transition:
    color 0.2s,
    border-color 0.2s;
}
.login__lang:hover {
  color: var(--sol-gold-soft);
  border-color: rgba(246, 182, 75, 0.4);
}
.login__wrap {
  display: grid;
  grid-template-columns: minmax(0, 1.05fr) minmax(0, 440px);
  align-items: center;
  gap: clamp(32px, 5vw, 88px);
  width: 100%;
  max-width: 1180px;
}

/* Showcase */
.showcase__brand {
  display: flex;
  align-items: center;
  gap: 14px;
}
.showcase__mark {
  width: 64px;
  height: 64px;
  border-radius: 19px;
  box-shadow: 0 18px 44px -14px rgba(246, 182, 75, 0.65);
}
.showcase__name {
  font-family: var(--sol-font-display);
  font-size: clamp(34px, 3.6vw, 46px);
  font-weight: 800;
  letter-spacing: 0.005em;
  background: linear-gradient(135deg, #fff 8%, #ffe7b8 58%, #f6b64b 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.showcase__cn {
  margin-left: 2px;
  padding-top: 8px;
  font-size: 20px;
  font-weight: 700;
  letter-spacing: 0.2em;
  color: var(--sol-gold);
}
.showcase__slogan {
  margin-top: clamp(22px, 3vw, 40px);
  font-size: clamp(34px, 4.4vw, 60px);
  font-weight: 800;
  line-height: 1.16;
  letter-spacing: -0.005em;
  text-shadow: 0 16px 50px rgba(0, 0, 0, 0.4);
}
.showcase__sub {
  margin-top: 18px;
  font-size: clamp(13.5px, 1.1vw, 15.5px);
  letter-spacing: 0.06em;
  color: var(--sol-text-2);
}
.showcase__features {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px 22px;
  margin-top: clamp(24px, 3.4vw, 44px);
}
.showcase__features li {
  display: flex;
  gap: 12px;
  align-items: flex-start;
}
.showcase__ficon {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  border-radius: 12px;
  color: var(--sol-gold-soft);
  background: rgba(246, 182, 75, 0.1);
  border: 1px solid rgba(246, 182, 75, 0.2);
}
.showcase__features strong {
  display: block;
  font-size: 14px;
  font-weight: 600;
}
.showcase__features p {
  margin-top: 3px;
  font-size: 12.5px;
  line-height: 1.65;
  color: var(--sol-text-3);
}
.showcase__foot {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: clamp(24px, 3.4vw, 44px);
  font-size: 12px;
  color: var(--sol-text-3);
  letter-spacing: 0.03em;
}
.dot {
  opacity: 0.6;
}

/* Panel */
.panel {
  padding: clamp(24px, 3vw, 38px);
  border-radius: 28px;
  background: linear-gradient(180deg, rgba(22, 26, 46, 0.82), rgba(11, 13, 24, 0.86));
  border: 1px solid rgba(255, 255, 255, 0.12);
  box-shadow: 0 44px 100px -40px rgba(0, 0, 0, 0.95);
}
.panel__badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 28px;
  padding: 0 12px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--sol-gold-soft);
  background: rgba(246, 182, 75, 0.1);
  border: 1px solid rgba(246, 182, 75, 0.22);
}
.panel__head h2 {
  margin-top: 16px;
  font-size: clamp(22px, 2vw, 27px);
  font-weight: 700;
  letter-spacing: 0.01em;
}
.panel__head p {
  margin-top: 8px;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--sol-text-2);
}
.panel__checking {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 36px 0 20px;
  color: var(--sol-text-2);
  font-size: 13.5px;
}
.form {
  display: grid;
  gap: 16px;
  margin-top: 24px;
}
.field {
  display: grid;
  gap: 7px;
  font-size: 13px;
  color: var(--sol-text-2);
}
.field input {
  width: 100%;
  height: 46px;
  padding: 0 14px;
  border-radius: 13px;
  font-size: 14.5px;
  color: var(--sol-text);
  background: rgba(255, 255, 255, 0.045);
  border: 1px solid var(--sol-border);
  outline: none;
  transition:
    border-color 0.2s,
    box-shadow 0.2s,
    background 0.2s;
}
.field input::placeholder {
  color: var(--sol-text-3);
}
.field input:focus {
  border-color: rgba(246, 182, 75, 0.65);
  background: rgba(255, 255, 255, 0.06);
  box-shadow: 0 0 0 4px rgba(246, 182, 75, 0.12);
}
.field__password {
  position: relative;
}
.field__password input {
  padding-right: 46px;
}
.field__eye {
  position: absolute;
  right: 6px;
  top: 50%;
  transform: translateY(-50%);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  border-radius: 10px;
  color: var(--sol-text-3);
  transition:
    color 0.2s,
    background 0.2s;
}
.field__eye:hover {
  color: var(--sol-text);
  background: var(--sol-surface-2);
}
.auth-switch {
  text-align: center;
  font-size: 12.5px;
}
.auth-switch__btn {
  border: 0;
  background: none;
  padding: 0;
  color: var(--sol-gold-soft);
  font-size: 12.5px;
  cursor: pointer;
}
.auth-switch__btn:hover {
  text-decoration: underline;
}
.form__error {
  padding: 10px 14px;
  border-radius: 12px;
  font-size: 13px;
  color: #ffb3b3;
  background: rgba(242, 109, 109, 0.12);
  border: 1px solid rgba(242, 109, 109, 0.28);
}
.form__status {
  display: grid;
  gap: 8px;
}
.form__retry {
  justify-self: start;
  padding: 6px 12px;
  border-radius: 10px;
  border: 1px solid rgba(242, 109, 109, 0.28);
  background: rgba(255, 255, 255, 0.04);
  color: var(--sol-text);
  font-size: 12.5px;
  cursor: pointer;
}
.form__retry:hover {
  border-color: var(--sol-gold);
  color: var(--sol-gold-soft);
}
.form__submit {
  width: 100%;
  height: 46px;
  margin-top: 4px;
  font-size: 15px;
}
.form__hint {
  font-size: 12px;
  line-height: 1.7;
  color: var(--sol-text-3);
  text-align: center;
}
.form__hint code {
  font-family: var(--sol-font-mono);
  font-size: 11.5px;
  padding: 1px 6px;
  border-radius: 6px;
  background: var(--sol-surface);
  color: var(--sol-text-2);
}
.spin {
  animation: sol-spin 1s linear infinite;
}
.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.2s;
}
.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}

@media (max-width: 960px) {
  .login__wrap {
    grid-template-columns: 1fr;
    max-width: 480px;
    gap: 26px;
  }
  .showcase {
    text-align: center;
  }
  .showcase__brand {
    justify-content: center;
  }
  .showcase__mark {
    width: 52px;
    height: 52px;
    border-radius: 16px;
  }
  .showcase__name {
    font-size: 32px;
  }
  .showcase__cn {
    font-size: 16px;
    padding-top: 6px;
  }
  .showcase__slogan {
    margin-top: 18px;
    font-size: clamp(27px, 7.6vw, 38px);
  }
  .showcase__sub {
    margin-top: 12px;
    font-size: 12.5px;
  }
  .showcase__features,
  .showcase__foot {
    display: none;
  }
}
</style>
