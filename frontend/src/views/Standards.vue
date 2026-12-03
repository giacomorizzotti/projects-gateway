<script setup>
// The coding standards: how code is written, secured, tested, documented and deployed in the
// projects. Claude sessions read them through the connector (get_standards): the sections for
// every project, plus those whose links match the project. They're only edited here.
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { NavArrowDown, NavArrowUp } from '@iconoir/vue'
import Container from '@/mini/components/Container.vue'
import Boxes from '@/mini/components/Boxes.vue'
import Box from '@/mini/components/Box.vue'
import Button from '@/mini/components/Button.vue'
import LoadingBox from '@/mini/components/LoadingBox.vue'
import MarkdownText from '@/mini/components/MarkdownText.vue'
import EditButton from '@/components/EditButton.vue'
import StandardForm from '@/components/forms/StandardForm.vue'
import { api } from '@/api'
import { useCatalogStore } from '@/stores/catalog'
import { formatDate } from '@/utils/format'

const catalog = useCatalogStore()
const route = useRoute()

const sections = ref([])
const loading = ref(true)
const error = ref('')

async function load() {
  try {
    sections.value = await api('standards/')
    error.value = ''
  } catch (e) {
    error.value = e.message || 'Could not load the standards.'
  } finally {
    loading.value = false
  }
}

// A link from a project page (/standards#security) opens at that section, once it's there.
const anchorId = slug => `standard-${slug}`
async function scrollToHash() {
  const slug = route.hash.slice(1)
  if (!slug) return
  await nextTick()
  const section = document.getElementById(anchorId(slug))
  if (section) section.scrollIntoView({ block: 'start' })
  else window.scrollTo({ top: 0 })
}
watch(() => route.hash, scrollToHash)

onMounted(async () => {
  catalog.load()
  await load()
  scrollToHash()
})

// What each section links, by name, with the page to go to where there is one.
const LINKS = [
  { key: 'technologies', word: 'technology', words: 'technologies', cls: 'technology-box' },
  { key: 'platforms', word: 'platform', words: 'platforms', cls: 'platform-box', to: o => ({ name: 'platform', params: { slug: o.slug } }) },
  { key: 'services', word: 'service', words: 'services', cls: 'service-box', to: () => ({ name: 'services' }) },
  { key: 'clients', word: 'client', words: 'clients', cls: 'text-box' },
  { key: 'projects', word: 'project', words: 'projects', cls: 'project-box', to: o => ({ name: 'project', params: { slug: o.slug } }) },
]
const byId = computed(() => {
  const index = list => Object.fromEntries(list.map(o => [o.id, o]))
  return {
    technologies: index(catalog.technologies), platforms: index(catalog.platforms), services: index(catalog.services),
    clients: index(catalog.clients), projects: index(catalog.projects),
  }
})
function linksOf(s) {
  return LINKS.flatMap(l => (s[l.key] || []).map(id => byId.value[l.key][id]).filter(Boolean)
    .map(o => ({ key: `${l.key}-${o.id}`, name: o.name, cls: l.cls, to: l.to?.(o), title: l.word })))
}
const hasLinks = s => LINKS.some(l => s[l.key]?.length)

// Moving a section changes where Claude reads it, not its text.
const moving = ref(false)
async function move(index, delta) {
  const ids = sections.value.map(s => s.id)
  ;[ids[index], ids[index + delta]] = [ids[index + delta], ids[index]]
  moving.value = true
  try {
    sections.value = await api('standards/reorder/', { method: 'POST', body: { ids } })
  } catch (e) {
    error.value = e.message
  } finally {
    moving.value = false
  }
}

// The whole text, as Claude reads it: to paste into a chat without the connector, or to check.
const copied = ref('')
async function copyAll() {
  try {
    const { text } = await api('standards/text/')
    await navigator.clipboard.writeText(text)
    copied.value = 'Copied.'
  } catch (e) {
    copied.value = e.message || 'Could not copy.'
  }
  setTimeout(() => { copied.value = '' }, 3000)
}

// null = closed; { standard } to edit, {} for a new one.
const editing = ref(null)
async function onSaved() {
  editing.value = null
  await load()
}
</script>

<template>
  <Container>
    <Boxes>
      <Box :size="100">
        <h1 class="mb-0">Standards</h1>
        <p class="light-grey-text mt-0">
          How code is written, secured, tested, documented and deployed in the projects. Claude sessions read them through the connector
          (<code>get_standards</code>): the sections for every project, and those whose links match the project they’re working on.
          Only this page changes them. Never secrets: say where they live.
        </p>
        <p class="m-0 flex flex-wrap align-items-center gap-05">
          <Button size="S" class="m-0" :disabled="loading" @click="editing = {}" hard>+ New section</Button>
          <Button size="S" invert class="m-0" :disabled="!sections.length" @click="copyAll">Copy as Markdown</Button>
          <span v-if="copied" class="S light-grey-text" role="status">{{ copied }}</span>
        </p>
      </Box>

      <Box :size="100" v-if="loading"><LoadingBox dark/></Box>
      <Box :size="100" v-else-if="error"><p class="danger-box">{{ error }}</p></Box>
      <Box :size="100" v-else-if="!sections.length"><p class="muted-text m-0">No section yet.</p></Box>

      <Box :size="100" v-else class="wrap-anywhere">
        <h3 class="S light grey-text mt-0 mb-05">Contents</h3>
        <table class="data-table S">
          <tbody>
            <tr v-for="(s, i) in sections" :key="s.id">
              <td style="white-space: nowrap;">
                <Button size="XS" invert :disabled="moving || i === 0" @click="move(i, -1)" :aria-label="`Move ${s.title} up`" class="m-0 me-025">
                  <NavArrowUp width="14" height="14" aria-hidden="true"/>
                </Button>
                <Button size="XS" invert :disabled="moving || i === sections.length - 1" @click="move(i, 1)" :aria-label="`Move ${s.title} down`" class="m-0">
                  <NavArrowDown width="14" height="14" aria-hidden="true"/>
                </Button>
              </td>
              <td>
                <RouterLink :to="{ hash: `#${s.slug}` }" class="white-text underline bold">{{ s.title }}</RouterLink>
                <span class="light-grey-text"> · {{ s.summary }}</span>
              </td>
              <td>
                <span v-if="s.for_every_project" class="muted-text">every project</span>
                <span v-else-if="hasLinks(s)" class="light-grey-text">linked projects</span>
                <span v-else class="warning-text">no project</span>
              </td>
            </tr>
          </tbody>
        </table>
      </Box>

      <Box v-for="s in (loading || error ? [] : sections)" :key="s.id" :size="100" class="wrap-anywhere">
        <div :id="anchorId(s.slug)" class="fb-bg p-2" style="scroll-margin-top: 100px;">
          <div class="flex justify-content-between align-items-start">
            <h2 class="m-0">{{ s.title }}</h2>
            <EditButton :label="`Edit ${s.title}`" class="ms-05" @click="editing = { standard: s }"/>
          </div>
          <p class="S light-grey-text mt-025 mb-05">{{ s.summary }}</p>
          <p class="XS m-0 mb-1 flex flex-wrap align-items-center gap-05">
            <span v-if="s.for_every_project" class="muted-text">For every project{{ hasLinks(s) ? ', about' : '' }}</span>
            <span v-else-if="hasLinks(s)" class="muted-text">Only for projects with</span>
            <span v-else class="warning-text">For no project: it links nothing</span>
            <template v-for="l in linksOf(s)" :key="l.key">
              <RouterLink v-if="l.to" :to="l.to" :class="[l.cls, 'XS m-0']" :title="l.title">{{ l.name }}</RouterLink>
              <span v-else :class="[l.cls, 'XS m-0']" :title="l.title">{{ l.name }}</span>
            </template>
            <span class="grey-text">· updated {{ formatDate(s.updated_at) }}</span>
          </p>
          <MarkdownText :text="s.body" :markdown="true"/>
        </div>
      </Box>
    </Boxes>

    <StandardForm :visible="!!editing" :standard="editing?.standard || null" @close="editing = null" @saved="onSaved"/>
  </Container>
</template>
