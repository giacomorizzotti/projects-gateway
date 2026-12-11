<script setup>
// Ctrl+K (⌘K on a Mac): one search over everything the gateway knows (utils/search.js), in
// mini's CommandPalette. App.vue mounts it once, and its header button opens it too.
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import CommandPalette from '@/mini/components/CommandPalette.vue'
import { shortcutLabel, useShortcut } from '@/mini/composables/useShortcut'
import { useAuthStore } from '@/mini/stores/auth'
import { api } from '@/api'
import { useDashboardFilters } from '@/composables/useDashboardFilters'
import { useCatalogStore } from '@/stores/catalog'
import { useStatusStore } from '@/stores/status'
import { buildEntries, search, startingGroups } from '@/utils/search'

const auth = useAuthStore()
const router = useRouter()
const catalog = useCatalogStore()
const status = useStatusStore()
const filters = useDashboardFilters()

const visible = ref(false)
const query = ref('')

// The standards, the backup jobs and the docs aren't in the catalog store: read when the palette
// opens, at most once a minute. If one can't be read, the search goes on without it.
const EXTRAS_MAX_AGE = 60_000
const standards = ref([])
const backups = ref([])
const docs = ref([])
let extrasAt = 0
async function loadExtras() {
  if (Date.now() - extrasAt < EXTRAS_MAX_AGE) return
  extrasAt = Date.now()
  const [s, b, d] = await Promise.allSettled([api('standards/'), api('backups/'), api('project-docs/')])
  if (s.status === 'fulfilled') standards.value = s.value
  if (b.status === 'fulfilled') backups.value = b.value.jobs
  if (d.status === 'fulfilled') docs.value = d.value
}

const entries = computed(() => buildEntries({
  catalog, attention: status.attention, standards: standards.value, backups: backups.value, docs: docs.value,
}))
const groups = computed(() => (query.value.trim() ? search(entries.value, query.value) : startingGroups(entries.value)))

function open() {
  if (!auth.isAuthenticated) return
  query.value = ''
  visible.value = true
  catalog.load()
  status.load()
  loadExtras()
}

function close() {
  visible.value = false
}

useShortcut('k', () => (visible.value ? close() : open()))

function select(item) {
  close()
  // A technology or a client: the dashboard, searching for it.
  if (item.filter) {
    filters.search.value = item.filter
    filters.platform.value = ''
  }
  router.push(item.to)
}

const footer = `↑ ↓ move · Enter opens · Esc closes · ${shortcutLabel('k')} from any page`

defineExpose({ open })
</script>

<template>
  <CommandPalette :visible="visible" v-model="query" :groups="groups"
                  placeholder="Search projects, URLs, paths, platforms, services, standards, docs…"
                  empty-text="Nothing matches." :footer="footer"
                  @select="select" @close="close"/>
</template>
