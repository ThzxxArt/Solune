<script setup lang="ts">
import { computed, h, onMounted, reactive, ref } from 'vue'
import {
  NButton,
  NDataTable,
  NForm,
  NFormItem,
  NInput,
  NModal,
  NPopconfirm,
  NSelect,
  NSwitch,
  NTag,
  type DataTableColumns,
} from 'naive-ui'
import { Copy, Plus, RefreshCw } from 'lucide-vue-next'
import { api, errorText } from '@/lib/api'
import { localizedDate, t } from '@/lib/i18n'
import { useAuthStore } from '@/stores/auth'
import { message } from '@/ui'

const auth = useAuthStore()
const items = ref<any[]>([])
const loading = ref(true)
const modalOpen = ref(false)
const editing = ref<any>(null)
const saving = ref(false)
const form = reactive({ username: '', displayName: '', password: '', role: 'user', disabled: false })

const roleOptions = computed(() => [
  { label: t('普通用户'), value: 'user' },
  { label: t('管理员'), value: 'admin' },
])

function fmt(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return localizedDate(date) || '—'
}

async function load() {
  loading.value = true
  try {
    items.value = (await api('/admin/users')).items
  } catch (e) {
    message.error(errorText(e))
  } finally {
    loading.value = false
  }
}
onMounted(load)

function openCreate() {
  editing.value = null
  Object.assign(form, { username: '', displayName: '', password: '', role: 'user', disabled: false })
  modalOpen.value = true
}
function openEdit(user: any) {
  editing.value = user
  Object.assign(form, { username: user.username, displayName: user.displayName, password: '', role: user.role, disabled: !!user.disabled })
  modalOpen.value = true
}

async function save() {
  if (!editing.value) {
    if (!form.username.trim() || !form.password) {
      message.warning(t('请填写用户名和初始密码'))
      return
    }
    if (form.password.length < 8) {
      message.warning(t('密码至少需要 8 位'))
      return
    }
  } else if (form.password && form.password.length < 8) {
    message.warning(t('新密码至少需要 8 位'))
    return
  }
  saving.value = true
  try {
    if (editing.value) {
      const body: any = { displayName: form.displayName.trim() || form.username, role: form.role, disabled: form.disabled }
      if (form.password) body.password = form.password
      await api(`/admin/users/${editing.value.id}`, { method: 'PATCH', body })
      message.success(t('用户已更新'))
    } else {
      await api('/admin/users', {
        method: 'POST',
        body: { username: form.username.trim(), displayName: form.displayName.trim() || undefined, password: form.password, role: form.role },
      })
      message.success(t('用户已创建'))
    }
    modalOpen.value = false
    await load()
  } catch (e) {
    message.error(errorText(e))
  } finally {
    saving.value = false
  }
}

async function remove(user: any) {
  try {
    await api(`/admin/users/${user.id}`, { method: 'DELETE' })
    message.success(t('用户已删除'))
    await load()
  } catch (e) {
    message.error(errorText(e))
  }
}

async function copyUserId(id: string) {
  try {
    await navigator.clipboard.writeText(id)
    message.success(t('已复制用户 ID'))
  } catch {
    message.warning(t('复制失败，请手动复制用户 ID'))
  }
}

const columns = computed<DataTableColumns<any>>(() => [
  {
    title: t('用户'),
    key: 'username',
    render: (row) =>
      h('div', { style: 'display:flex;align-items:center;gap:10px' }, [
        h(
          'span',
          {
            style:
              'display:inline-flex;align-items:center;justify-content:center;width:34px;height:34px;border-radius:50%;font-weight:800;color:#1a1206;background:linear-gradient(135deg,#ffd27a,#f6b64b 55%,#8b6cff)',
          },
          (row.displayName || row.username).slice(0, 1),
        ),
        h('div', [h('strong', row.displayName || row.username), h('div', { style: 'font-size:12px;color:rgba(244,245,248,.45)' }, `@${row.username}`)]),
      ]),
  },
  {
    title: t('用户 ID'),
    key: 'id',
    width: 140,
    render: (row) =>
      h('div', { style: 'display:flex;align-items:center;gap:4px' }, [
        h('code', { title: row.id, style: 'font-size:11px' }, `${String(row.id || '').slice(0, 8)}…`),
        h(
          NButton,
          {
            size: 'tiny',
            quaternary: true,
            'aria-label': t('复制用户 ID'),
            title: t('复制用户 ID'),
            onClick: () => copyUserId(row.id),
          },
          { icon: () => h(Copy, { size: 12 }) },
        ),
      ]),
  },
  {
    title: t('角色'),
    key: 'role',
    width: 110,
    render: (row) =>
      h(NTag, { size: 'small', bordered: false, type: row.role === 'admin' ? 'warning' : 'default' }, { default: () => (row.role === 'admin' ? t('管理员') : t('普通用户')) }),
  },
  {
    title: t('状态'),
    key: 'disabled',
    width: 100,
    render: (row) => h(NTag, { size: 'small', bordered: false, type: row.disabled ? 'error' : 'success' }, { default: () => (row.disabled ? t('已禁用') : t('正常')) }),
  },
  { title: t('最近登录'), key: 'lastLoginAt', width: 170, render: (row) => fmt(row.lastLoginAt) },
  { title: t('创建时间'), key: 'createdAt', width: 170, render: (row) => fmt(row.createdAt) },
  {
    title: t('操作'),
    key: 'actions',
    width: 150,
    render: (row) =>
      h('div', { style: 'display:flex;gap:6px' }, [
        h(NButton, { size: 'small', secondary: true, onClick: () => openEdit(row) }, { default: () => t('编辑') }),
        h(
          NPopconfirm,
          { onPositiveClick: () => remove(row) },
          {
            trigger: () =>
              h(NButton, { size: 'small', quaternary: true, type: 'error', disabled: row.id === auth.user?.id }, { default: () => t('删除') }),
            default: () => t('确定删除用户「{name}」及其播放记录吗？', { name: row.displayName || row.username }),
          },
        ),
      ]),
  },
])
</script>

<template>
  <div class="admin-page">
    <div class="page-head">
      <div>
        <h1>{{ t('用户管理') }}</h1>
        <p>{{ t('创建家庭成员账号、分配管理员角色或禁用账号。至少保留一名可用管理员。') }}</p>
      </div>
      <div class="page-head__actions">
        <n-button secondary :loading="loading" @click="load"><template #icon><RefreshCw :size="15" /></template>{{ t('刷新') }}</n-button>
        <n-button type="primary" @click="openCreate"><template #icon><Plus :size="16" /></template>{{ t('新建用户') }}</n-button>
      </div>
    </div>

    <div class="panel" style="padding: 8px 6px">
      <n-data-table :columns="columns" :data="items" :loading="loading" :bordered="false" :row-key="(row: any) => row.id" />
    </div>

    <n-modal v-model:show="modalOpen" preset="card" :title="editing ? t('编辑用户') : t('新建用户')" style="width: min(480px, 94vw)" :bordered="false">
      <n-form label-placement="top">
        <n-form-item :label="t('用户名')">
          <n-input
            v-model:value="form.username"
            :disabled="!!editing"
            :placeholder="t('3–32 位字母、数字、下划线')"
            :input-props="{ 'aria-label': t('用户名') }"
            maxlength="32"
          />
        </n-form-item>
        <n-form-item :label="t('昵称')">
          <n-input
            v-model:value="form.displayName"
            :placeholder="t('可选')"
            :input-props="{ 'aria-label': t('昵称') }"
            maxlength="64"
          />
        </n-form-item>
        <n-form-item :label="editing ? t('重置密码（留空则不修改）') : t('初始密码')">
          <n-input
            v-model:value="form.password"
            type="password"
            show-password-on="click"
            :placeholder="t('至少 8 位')"
            :input-props="{ 'aria-label': editing ? t('重置密码（留空则不修改）') : t('初始密码') }"
            maxlength="128"
          />
        </n-form-item>
        <n-form-item :label="t('角色')">
          <n-select v-model:value="form.role" :options="roleOptions" :input-props="{ 'aria-label': t('角色') }" />
        </n-form-item>
        <n-form-item v-if="editing" :label="t('禁用账号')">
          <n-switch
            v-model:value="form.disabled"
            :disabled="editing.id === auth.user?.id"
            :aria-label="t('禁用账号')"
          />
          <span class="muted" style="margin-left: 10px; font-size: 12.5px">{{ t('禁用后该用户无法登录，已签发的令牌立即失效') }}</span>
        </n-form-item>
      </n-form>
      <template #footer>
        <div style="display: flex; justify-content: flex-end; gap: 8px">
          <n-button @click="modalOpen = false">{{ t('取消') }}</n-button>
          <n-button type="primary" :loading="saving" @click="save">{{ editing ? t('保存修改') : t('创建用户') }}</n-button>
        </div>
      </template>
    </n-modal>
  </div>
</template>
