<script setup>
// One of a project's docs, rendered: edit it, download it as .md, delete it (from the form).
// Claude reads and writes the same text through the connector (get_project_doc, set_project_doc).
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import Container from '@/mini/components/Container.vue'
import Boxes from '@/mini/components/Boxes.vue'
import Box from '@/mini/components/Box.vue'
import Button from '@/mini/components/Button.vue'
import LoadingBox from '@/mini/components/LoadingBox.vue'
import MarkdownText from '@/mini/components/MarkdownText.vue'
import ProjectDocForm from '@/components/forms/ProjectDocForm.vue'
import { api } from '@/api'
import { useCatalogStore } from '@/stores/catalog'
import { downloadMarkdown } from '@/utils/docs'
import { formatDate } from '@/utils/format'

const props = defineProps({
  slug: { type: String, required: true },
  doc: { type: String, required: true },
})

const router = useRouter()
const catalog = useCatalogStore()
catalog.load()
const projectName = computed(() => catalog.projects.find(p => p.slug === props.slug)?.name || props.slug)

const current = ref(null)
const loading = ref(true)
const error = ref('')

async function load() {
  loading.value = true
  try {
    const [found] = await api(`project-docs/?project=${encodeURIComponent(props.slug)}&slug=${encodeURIComponent(props.doc)}`)
    current.value = found || null
    error.value = found ? '' : 'This doc doesn’t exist.'
  } catch (e) {
    error.value = e.message || 'Could not load the doc.'
  } finally {
    loading.value = false
  }
}
watch(() => [props.slug, props.doc], () => {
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
  router.push({ name: 'project', params: { slug: props.slug } })
}
</script>

<template>
  <Container>
    <Boxes>
      <Box :size="100">
        <RouterLink :to="{ name: 'project', params: { slug } }"><span class="project-text">← {{ projectName }}</span></RouterLink>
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
        <p class="XS grey-text mt-025 mb-1">A doc of {{ projectName }} · updated {{ formatDate(current.updated_at) }}</p>
        <div class="fb-bg p-2">
          <MarkdownText v-if="current.body" :text="current.body" :markdown="true"/>
          <p v-else class="muted-text m-0">Empty.</p>
        </div>
      </Box>
    </Boxes>

    <ProjectDocForm v-if="current" :visible="editing" :project-id="current.project" :doc="current"
                    @close="editing = false" @saved="onSaved" @deleted="onDeleted"/>
  </Container>
</template>
