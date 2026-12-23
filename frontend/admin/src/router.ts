import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { ADMIN_PATH } from '@/lib/runtime'
import { useAuthStore } from '@/stores/auth'

const routes: RouteRecordRaw[] = [
  { path: '/login', name: 'login', component: () => import('@/views/LoginView.vue'), meta: { public: true, bare: true } },
  {
    path: '/',
    component: () => import('@/views/LayoutView.vue'),
    children: [
      { path: '', name: 'dashboard', component: () => import('@/views/DashboardView.vue'), meta: { title: '总览', subtitle: '媒体库运行状态一览' } },
      { path: 'libraries', name: 'libraries', component: () => import('@/views/LibrariesView.vue'), meta: { title: '媒体库', subtitle: '管理扫描目录、媒体类型与扫描任务' } },
      { path: 'storages', name: 'storages', component: () => import('@/views/StoragesView.vue'), meta: { title: '存储', subtitle: '本地磁盘与 WebDAV / SMB / 云盘存储后端' } },
      { path: 'items', name: 'items', component: () => import('@/views/ItemsView.vue'), meta: { title: '内容管理', subtitle: '检索、编辑条目元数据与重新刮削' } },
      { path: 'market', name: 'market', component: () => import('@/views/MarketView.vue'), meta: { title: '插件市场', subtitle: '签名索引、镜像与一键安装更新插件' } },
      { path: 'review', name: 'review', component: () => import('@/views/ReviewView.vue'), meta: { title: '待确认', subtitle: '低置信度识别结果，由你拍板' } },
      { path: 'users', name: 'users', component: () => import('@/views/UsersView.vue'), meta: { title: '用户', subtitle: '账号、角色与访问控制' } },
      { path: 'plugins', name: 'plugins', component: () => import('@/views/PluginsView.vue'), meta: { title: '插件中心', subtitle: '一切皆插件：启用、配置与扩展点' } },
      { path: 'jobs', name: 'jobs', component: () => import('@/views/JobsView.vue'), meta: { title: '任务中心', subtitle: '扫描、刮削与后台任务' } },
      { path: 'system', name: 'system', component: () => import('@/views/SystemView.vue'), meta: { title: '系统', subtitle: '运行环境、扩展能力与审计日志' } },
    ],
  },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]

const router = createRouter({
  history: createWebHistory(ADMIN_PATH),
  routes,
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  await auth.bootstrap()
  if (!to.meta.public && (!auth.user || !auth.isAdmin)) return { path: '/login' }
  if (to.name === 'login' && auth.user && auth.isAdmin) return { path: '/' }
  return true
})

export default router
