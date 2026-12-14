<script setup>
// One doc of a project or a platform, rendered: edit it, download it as .md, delete it (from the
// form). Claude reads and writes the same text through the connector (get_project_doc, set_project_doc).
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import Container from '@/mini/components/Container.vue'
import Boxes from '@/mini/components/Boxes.vue'
import Box from '@/mini/components/Box.vue'
import Button from '@/mini/components/Button.vue'
import LoadingBox from '@/mini/components/LoadingBox.vue'
import MarkdownText from '@/mini/components/MarkdownText.vue'
import DocForm from '@/components/forms/DocForm.vue'
import { api } from '@/api'
import { useCatalogStore } from '@/stores/catalog'
import { downloadMarkdown } from '@/utils/docs'
import { formatDate } from '@/utils/format'

const props = defineProps({
  owner: { type: String, default: 'project' },    // 'project' | 'platform': from the route
  slug: { type: String, required: true },        // the owner's
  doc: { type: String, required: true },
})

const router = useRouter()
const catalog = useCatalogStore()
catalog.load()
const ownerName = computed(() => {
  const list = props.owner === 'platform' ? catalog.platforms : catalog.projects
  return list.find(o => o.slug === props.slug)?.name || props.slug
})
const ownerRoute = computed(() => ({ name: props.owner, params: { slug: props.slug } }))

const current = ref(null)
const loading = ref(true)
const error = ref('')

async function load() {
  loading.value = true
  try {
    const [found] = await api(`docs/?${props.owner}=${encodeURIComponent(props.slug)}&slug=${encodeURIComponent(props.doc)}`)
    current.value = found || null
    error.value = found ? '' : 'This doc doesn’t exist.'
  } catch (e) {
    error.value = e.message || 'Could not load the doc.'
  } finally {
    loading.value = false
  }
}
watch(() => [props.owner, props.slug, props.doc], () => {
  current.value = null                  // another doc (from the search): never show the last one meanwhile
  load()
}, { immediate: true })

const editing = ref(false)
function onSaved(saved) {
  editing.value = false
  current.value = saved                 // a rename keeps the address
}
function onDeleted() {
  editing.value = false
  router.push(ownerRoute.value)
}
</script>

<template>
  <Container>
    <Boxes>
      <Box :size="100">
        <RouterLink :to="ownerRoute"><span :class="`${owner}-text`">← {{ ownerName }}</span></RouterLink>
      </Box>
      <Box :size="100" v-if="loading && !current"><LoadingBox dark/></Box>
      <Box :size="100" v-else-if="error"><p class="danger-box">{{ error }}</p></Box>
      <Box :size="100" v-else class="wrap-anywhere">
        <div class="flex flex-wrap justify-content-between align-items-start gap-05">
          <h1 class="m-0">{{ current.title }}</h1>
          <p class="m-0 flex gap-05">
            <Button size="S" invert class="m-0" @click="downloadMarkdown(current)">Download .md</Button>
            <Button size="S" color="warning" class="m-0" @click="editing = true" hard>Edit</Button>
          </p>
        </div>
        <p class="XS grey-text mt-025 mb-1">A doc of {{ ownerName }} · updated {{ formatDate(current.updated_at) }}</p>
        <div class="fw-bg b-rad-5 p-2" :class="$style['doc-page']">
          <MarkdownText v-if="current.body" :text="current.body" :markdown="true"/>
          <p v-else class="muted-text m-0">Empty.</p>
        </div>
      </Box>
    </Boxes>

    <DocForm v-if="current" :visible="editing" :doc="current"
             @close="editing = false" @saved="onSaved" @deleted="onDeleted"/>
  </Container>
</template>

<!-- A module, not scoped: its rules reach inside MarkdownText. The template binds the class
     through $style, which holds its generated name. -->
<style lang="scss" module>
  .doc-page {
    color: var(--false-black);            // what inherits: tables, blockquotes, bold…
    h1, h2, h3, h4, h5, h6, p, ul li, ol li {
      color: var(--false-black);          // main.scss makes these white everywhere
    }
    pre, code {
      color: var(--white);                // on mini's dark code background
    }
  }
</style>