import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { BASE_PATH } from '@/lib/runtime'
import { useAuthStore } from '@/stores/auth'

const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/LoginView.vue'),
    meta: { bare: true, public: true },
  },
  {
    path: '/play/:itemId',
    name: 'play',
    component: () => import('@/views/PlayerView.vue'),
    meta: { bare: true },
  },
  { path: '/', name: 'home', component: () => import('@/views/HomeView.vue') },
  { path: '/browse/:libraryId', name: 'browse', component: () => import('@/views/BrowseView.vue') },
  { path: '/item/:id', name: 'detail', component: () => import('@/views/DetailView.vue') },
  { path: '/search', name: 'search', component: () => import('@/views/SearchView.vue') },
  { path: '/music', name: 'music', component: () => import('@/views/MusicView.vue') },
  { path: '/photos', name: 'photos', component: () => import('@/views/PhotosView.vue') },
  {
    path: '/photos/:id',
    redirect: (to) => `/item/${to.params.id}`,
  },
  { path: '/shorts', name: 'shorts', component: () => import('@/views/ShortsView.vue') },
  { path: '/collections', name: 'collections', component: () => import('@/views/CollectionsView.vue') },
  { path: '/collections/:id', name: 'collection', component: () => import('@/views/CollectionDetailView.vue') },
  { path: '/settings', name: 'settings', component: () => import('@/views/SettingsView.vue') },
  {
    path: '/shared/collections/:token',
    name: 'shared-collection',
    component: () => import('@/views/SharedCollectionView.vue'),
    meta: { bare: true, public: true },
  },
  { path: '/me', name: 'me', component: () => import('@/views/MyView.vue') },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]

const router = createRouter({
  history: createWebHistory(BASE_PATH ? `${BASE_PATH}/` : '/'),
  routes,
  scrollBehavior(to, from, savedPosition) {
    if (savedPosition) return savedPosition
    if (to.hash) return { el: to.hash, behavior: 'smooth' }
    return { top: 0 }
  },
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  await auth.bootstrap()
  if (!to.meta.public && !auth.user) {
    return { path: '/login', query: to.fullPath && to.fullPath !== '/' ? { redirect: to.fullPath } : undefined }
  }
  if (to.name === 'login' && auth.user) return { path: '/' }
  return true
})

export default router
