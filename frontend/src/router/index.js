import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '@/mini/stores/auth'

import { OAUTH_RESOURCE } from '@/config/auth'
import LoginView from '@/mini/views/LoginView.vue'
import Callback from '@/views/Callback.vue'
import Dashboard from '@/views/Dashboard.vue'
import ProjectDetail from '@/views/ProjectDetail.vue'
import DocPage from '@/views/DocPage.vue'
import Platforms from '@/views/Platforms.vue'
import PlatformDetail from '@/views/PlatformDetail.vue'
import Repositories from '@/views/Repositories.vue'
import Status from '@/views/Status.vue'
import Backups from '@/views/Backups.vue'
import Domains from '@/views/Domains.vue'
import Services from '@/views/Services.vue'
import Standards from '@/views/Standards.vue'
import Quotes from '@/views/Quotes.vue'
import QuoteLibrary from '@/views/QuoteLibrary.vue'
import QuotePage from '@/views/QuotePage.vue'
import Settings from '@/views/Settings.vue'
import NotFound from '@/views/NotFound.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'dashboard', component: Dashboard },
    { path: '/projects/:slug', name: 'project', component: ProjectDetail, props: true },
    { path: '/projects/:slug/docs/:doc', name: 'project-doc', component: DocPage, props: route => ({ owner: 'project', ...route.params }) },
    { path: '/platforms', name: 'platforms', component: Platforms },
    { path: '/platforms/:slug', name: 'platform', component: PlatformDetail, props: true },
    { path: '/platforms/:slug/docs/:doc', name: 'platform-doc', component: DocPage, props: route => ({ owner: 'platform', ...route.params }) },
    { path: '/repositories', name: 'repositories', component: Repositories },
    { path: '/status', name: 'status', component: Status },
    { path: '/backups', name: 'backups', component: Backups },
    { path: '/domains', name: 'domains', component: Domains },
    { path: '/services', name: 'services', component: Services },
    { path: '/standards', name: 'standards', component: Standards },
    { path: '/quotes', name: 'quotes', component: Quotes },
    { path: '/quotes/library', name: 'quote-library', component: QuoteLibrary },
    { path: '/quotes/:number(Q-\\d{4}-\\d+)', name: 'quote', component: QuotePage, props: true },
    // The document alone (App.vue shows no header): loaded on demand, so its print rules
    // (@page, white paper) aren't on the page until a quotation is printed.
    { path: '/quotes/:number(Q-\\d{4}-\\d+)/print', name: 'quote-print', component: () => import('@/views/QuotePrint.vue'), props: true, meta: { bare: true } },
    { path: '/settings', name: 'settings', component: Settings },
    { path: '/login', name: 'login', component: LoginView, props: () => ({ redirectRouteName: 'dashboard', resource: OAUTH_RESOURCE }), meta: { public: true } },
    { path: '/callback', name: 'callback', component: Callback, meta: { public: true } },
    { path: '/:pathMatch(.*)*', name: 'not-found', component: NotFound },
  ],
  scrollBehavior(to, from, saved) {
    if (saved) return saved
    // A section of a page (/standards#security): the page scrolls to it once it has loaded it.
    if (to.hash) return false
    return { top: 0 }
  },
})

// Everything but login/callback needs a valid token (refreshed only when close to expiry).
router.beforeEach(async (to) => {
  if (to.meta.public) return true
  const auth = useAuthStore()
  if (!auth.accessToken && !auth.refreshToken) return { name: 'login' }
  try {
    return (await auth.ensureValidToken()) ? true : { name: 'login' }
  } catch {
    return { name: 'login' }
  }
})

export default router
