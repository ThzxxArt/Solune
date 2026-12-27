<script setup lang="ts">
import { onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { NAlert, NButton, NForm, NFormItem, NInput, NSpin } from 'naive-ui'
import { api, errorText } from '@/lib/api'
import { locale, setLocale, t } from '@/lib/i18n'
import { APP_VERSION, withBase } from '@/lib/runtime'
import { useAuthStore } from '@/stores/auth'
import logoMark from '@/assets/logo-mark.svg'

const auth = useAuthStore()
const router = useRouter()

const checking = ref(true)
const setupRequired = ref(false)
const statusFailed = ref(false)
const version = ref(APP_VERSION)
const submitting = ref(false)
const error = ref('')
const form = reactive({ username: '', displayName: '', password: '', confirm: '' })

function onSessionRestored() {
  if (auth.user?.role === 'admin') void router.push('/')
}

async function checkStatus() {
  statusFailed.value = false
  try {
    const status = await api('/auth/status', { auth: false })
    setupRequired.value = !!status.setupRequired
    if (status.version) version.value = String(status.version)
    error.value = ''
  } catch (e) {
    statusFailed.value = true
    error.value = errorText(e)
  } finally {
    checking.value = false
  }
}

onMounted(() => {
  window.addEventListener('solune:admin-session-restored', onSessionRestored)
  void checkStatus()
})
onBeforeUnmount(() => window.removeEventListener('solune:admin-session-restored', onSessionRestored))

function switchLanguage() {
  setLocale(locale.value === 'en' ? 'zh-CN' : 'en')
}

async function submit() {
  if (submitting.value) return
  error.value = ''
  const username = form.username.trim()
  if (!username || !form.password) {
    error.value = t('请填写用户名与密码')
    return
  }
  if (setupRequired.value) {
    if (form.password.length < 8) {
      error.value = t('密码至少 8 位')
      return
    }
    if (form.password !== form.confirm) {
      error.value = t('两次输入的密码不一致')
      return
    }
  }
  submitting.value = true
  try {
    let user
    if (setupRequired.value) user = await auth.setup(username, form.password, form.displayName.trim() || username)
    else user = await auth.login(username, form.password)
    if (user.role !== 'admin') {
      await auth.logout()
      error.value = t('该账号不是管理员，无法进入管理后台')
      return
    }
    await router.push('/')
  } catch (e) {
    error.value = errorText(e)
    if (setupRequired.value && (e as any)?.code === 'already_initialized') {
      // Another tab initialized the server first: refresh status so the normal login form appears.
      await checkStatus()
      error.value = errorText(e)
    }
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <div class="login-card">
      <div class="login-brand">
        <img :src="logoMark" alt="Solune" />
        <div>
          <strong>Solune <em>{{ t('拾光') }}</em></strong>
          <span>{{ t('管理后台 · Admin Console') }}</span>
        </div>
      </div>

      <div v-if="checking" class="login-checking"><n-spin size="small" /> {{ t('正在连接服务…') }}</div>

      <template v-else>
        <h1>{{ setupRequired ? t('初始化管理员') : t('登录管理后台') }}</h1>
        <p class="login-sub">
          {{ setupRequired ? t('首次使用，先创建管理员账号。') : t('使用管理员账号登录。普通用户请前往用户侧。') }}
        </p>
        <n-alert v-if="error" type="error" :show-icon="false" style="margin-bottom: 14px">
          <div class="login-alert">
            <span>{{ error }}</span>
            <n-button v-if="statusFailed" size="tiny" secondary @click="checkStatus">{{ t('重试') }}</n-button>
          </div>
        </n-alert>
        <n-form label-placement="top" @submit.prevent="submit">
          <n-form-item v-if="setupRequired" :label="t('昵称')">
            <n-input v-model:value="form.displayName" :placeholder="t('可选')" />
          </n-form-item>
          <n-form-item :label="t('用户名')">
            <n-input v-model:value="form.username" :placeholder="t('管理员用户名')" autocomplete="username" />
          </n-form-item>
          <n-form-item :label="t('密码')">
            <n-input
              v-model:value="form.password"
              type="password"
              show-password-on="click"
              :placeholder="setupRequired ? t('至少 8 位') : t('密码')"
              :autocomplete="setupRequired ? 'new-password' : 'current-password'"
              @keyup.enter="submit"
            />
          </n-form-item>
          <n-form-item v-if="setupRequired" :label="t('确认密码')">
            <n-input
              v-model:value="form.confirm"
              type="password"
              show-password-on="click"
              :placeholder="t('再输入一次')"
              autocomplete="new-password"
              @keyup.enter="submit"
            />
          </n-form-item>
          <n-button type="primary" size="large" block :loading="submitting" style="margin-top: 6px" @click="submit">
            {{ setupRequired ? t('创建管理员并登录') : t('登录') }}
          </n-button>
        </n-form>
        <p class="login-foot">
          <a :href="withBase('/')">{{ t('← 返回用户侧') }}</a>
          <span class="login-foot__meta">
            <button type="button" class="login-lang" :aria-label="t('切换语言')" @click="switchLanguage">
              {{ locale === 'en' ? '中文' : 'EN' }}
            </button>
            <span>v{{ version }} · MIT</span>
          </span>
        </p>
      </template>
    </div>
  </div>
</template>

<style scoped>
.login-page {
  min-height: 100dvh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.login-card {
  width: min(420px, 100%);
  padding: 32px 30px 24px;
  border-radius: 26px;
  background: linear-gradient(180deg, rgba(22, 26, 48, 0.9), rgba(11, 13, 25, 0.92));
  border: 1px solid rgba(255, 255, 255, 0.12);
  box-shadow: 0 44px 100px -40px rgba(0, 0, 0, 0.95);
}
.login-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 26px;
}
.login-brand img {
  width: 46px;
  height: 46px;
  border-radius: 14px;
}
.login-brand strong {
  display: block;
  font-family: var(--sol-font-display);
  font-size: 18px;
  font-weight: 800;
  letter-spacing: 0.01em;
  background: linear-gradient(135deg, #fff, #ffe3b0 65%, #f6b64b);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.login-brand em {
  font-style: normal;
  color: var(--sol-gold);
  font-weight: 700;
}
.login-brand span {
  font-size: 11.5px;
  letter-spacing: 0.12em;
  color: var(--sol-text-3);
}
.login-checking {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 20px 0;
  color: var(--sol-text-2);
}
.login-alert {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
h1 {
  font-size: 22px;
  font-weight: 800;
}
.login-sub {
  margin: 6px 0 18px;
  font-size: 13px;
  color: var(--sol-text-2);
}
.login-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 18px;
  padding-top: 14px;
  border-top: 1px solid var(--sol-border);
  font-size: 12px;
  color: var(--sol-text-3);
}
.login-foot a:hover {
  color: var(--sol-gold);
}
.login-foot__meta {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.login-lang {
  height: 24px;
  padding: 0 8px;
  border-radius: 7px;
  border: 1px solid var(--sol-border);
  background: rgba(255, 255, 255, 0.04);
  color: var(--sol-text-2);
  font-size: 11px;
  cursor: pointer;
}
.login-lang:hover {
  color: var(--sol-gold-soft);
  border-color: rgba(246, 182, 75, 0.4);
}
</style>
