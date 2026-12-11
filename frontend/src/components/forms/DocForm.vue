<script setup>
// Create (doc = null) or edit a project's or a platform's doc: a title and a Markdown text.
// "Replace with a .md file" loads a file into the editor; nothing is saved before Save.
import { computed, reactive, ref, watch } from 'vue'
import Boxes from '@/mini/components/Boxes.vue'
import Box from '@/mini/components/Box.vue'
import Button from '@/mini/components/Button.vue'
import MarkdownEditor from '@/mini/components/MarkdownEditor.vue'
import FormModal from '@/components/forms/FormModal.vue'
import Field from '@/components/forms/Field.vue'
import { api } from '@/api'
import { useForm } from '@/composables/useForm'
import { docFromFile } from '@/utils/docs'

const props = defineProps({
  visible: Boolean,
  owner: { type: Object, default: null },        // a new doc's: { project: id } or { platform: id }
  doc: { type: Object, default: null },
})
const emit = defineEmits(['close', 'saved', 'deleted'])

const form = useForm(['title', 'body'])
const data = reactive({ title: '', body: '' })
// The text is always Markdown: the editor's Plain switch only hides its toolbar here.
const toolbar = ref(true)
const fileInput = ref(null)
const fileError = ref('')

watch(() => props.visible, (visible) => {
  if (!visible) return
  form.reset()
  toolbar.value = true
  fileError.value = ''
  Object.assign(data, { title: props.doc?.title ?? '', body: props.doc?.body ?? '' })
}, { immediate: true })

async function loadFile(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  if (!file) return
  try {
    const loaded = await docFromFile(file)
    data.body = loaded.body
    if (!data.title.trim()) data.title = loaded.title
    fileError.value = ''
  } catch (e) {
    fileError.value = `${file.name}: ${e.message}`
  }
}

async function save() {
  let saved = null
  const ok = await form.run(async () => {
    saved = props.doc
      ? await api(`docs/${props.doc.id}/`, { method: 'PATCH', body: { title: data.title, body: data.body } })
      : await api('docs/', { method: 'POST', body: { ...props.owner, ...data } })
  })
  if (ok) emit('saved', saved)
}

async function remove() {
  const ok = await form.run(() => api(`docs/${props.doc.id}/`, { method: 'DELETE' }))
  if (ok) emit('deleted')
}

const deleteMessage = computed(() => (props.doc ? `Delete the doc “${props.doc.title}”? Its text goes for good.` : ''))
</script>

<template>
  <FormModal :visible="visible" :title="doc ? `Edit ${doc.title}` : 'New doc'"
             :saving="form.saving.value" :error="form.formError.value" :deleteMessage="deleteMessage"
             @save="save" @close="emit('close')" @delete="remove">
    <Boxes gap="0">
      <Box :size="100" class="py-0">
        <Field label="Title" id="pdf-title" :error="form.errors.value.title">
          <input id="pdf-title" v-model="data.title" class="w-100" maxlength="120" required placeholder="Deploy runbook">
        </Field>
      </Box>
      <Box :size="100" class="py-0">
        <Field label="Text" id="pdf-body" :error="form.errors.value.body"
               help="Markdown. No secrets: say where they live.">
          <MarkdownEditor id="pdf-body" v-model="data.body" v-model:markdown="toolbar" class="w-100" min-height="420px"/>
        </Field>
      </Box>
      <Box :size="100" class="py-0">
        <p class="m-0 flex flex-wrap align-items-center gap-05">
          <Button size="S" invert class="m-0" type="button" @click="fileInput?.click()">Replace with a .md file</Button>
          <input ref="fileInput" type="file" accept=".md,.markdown,text/markdown,text/plain" style="display: none" @change="loadFile">
          <span v-if="fileError" class="S danger-text" role="alert">{{ fileError }}</span>
        </p>
      </Box>
    </Boxes>
  </FormModal>
</template>
