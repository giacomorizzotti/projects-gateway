<script setup>
// A project's or a platform's docs: Markdown texts longer than the notes (runbooks, architecture,
// a server's setup…), each on its own page. "+ New" opens the form; "Upload .md" makes the file
// a doc at once, titled by its first heading (or its name).
import { ref, watch } from 'vue'
import Button from '@/mini/components/Button.vue'
import DocForm from '@/components/forms/DocForm.vue'
import { api } from '@/api'
import { docFromFile, errorText } from '@/utils/docs'
import { formatDate } from '@/utils/format'

const props = defineProps({
  owner: { type: String, required: true },       // 'project' | 'platform'
  ownerId: { type: Number, required: true },
  ownerSlug: { type: String, required: true },
})

const docs = ref([])
const error = ref('')
const adding = ref(false)

async function fetchDocs() {
  try {
    docs.value = await api(`docs/?${props.owner}=${encodeURIComponent(props.ownerSlug)}`)
  } catch {
    docs.value = []
  }
}
watch(() => [props.owner, props.ownerSlug], () => {
  docs.value = []
  error.value = ''
  fetchDocs()
}, { immediate: true })

const fileInput = ref(null)
const uploading = ref(false)
async function upload(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  if (!file) return
  uploading.value = true
  error.value = ''
  try {
    const { title, body } = await docFromFile(file)
    await api('docs/', { method: 'POST', body: { [props.owner]: props.ownerId, title, body } })
    await fetchDocs()
  } catch (e) {
    error.value = `${file.name}: ${errorText(e)}`
  } finally {
    uploading.value = false
  }
}

function onSaved() {
  adding.value = false
  error.value = ''
  fetchDocs()
}
</script>

<template>
  <div>
    <h3 class="flex flex-wrap align-items-center">
      Docs
      <Button size="S" invert class="m-0 ms-1" @click="adding = true">+ New</Button>
      <Button size="S" invert class="m-0 ms-05" :disabled="uploading" @click="fileInput?.click()">Upload .md</Button>
      <input ref="fileInput" type="file" accept=".md,.markdown,text/markdown,text/plain" style="display: none" @change="upload">
    </h3>
    <p v-if="error" class="S danger-text" role="alert">{{ error }}</p>
    <p v-if="!docs.length" class="muted-text">None yet.</p>
    <ul v-else class="env-list">
      <li v-for="d in docs" :key="d.id">
        <RouterLink :to="{ name: `${owner}-doc`, params: { slug: ownerSlug, doc: d.slug } }">{{ d.title }}</RouterLink>
        <span class="muted-text XS">&nbsp;&nbsp;·&nbsp;&nbsp;{{ formatDate(d.updated_at) }}</span>
      </li>
    </ul>
    <p class="XS grey-text">Longer texts than the notes. Claude reads and writes them too.</p>

    <DocForm :visible="adding" :owner="{ [owner]: ownerId }" @close="adding = false" @saved="onSaved"/>
  </div>
</template>
