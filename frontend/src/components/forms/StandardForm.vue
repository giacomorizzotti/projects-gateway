<script setup>
// Create (standard = null) or edit one section of the coding standards. Its links say what it's
// about; unless it's for every project, they also say which projects get it (get_standards).
import { computed, reactive, ref, watch } from 'vue'
import Boxes from '@/mini/components/Boxes.vue'
import Box from '@/mini/components/Box.vue'
import MarkdownEditor from '@/mini/components/MarkdownEditor.vue'
import MultiAutocomplete from '@/mini/components/MultiAutocomplete.vue'
import FormModal from '@/components/forms/FormModal.vue'
import Field from '@/components/forms/Field.vue'
import { api } from '@/api'
import { useForm } from '@/composables/useForm'
import { useCatalogStore } from '@/stores/catalog'

const props = defineProps({
  visible: Boolean,
  standard: { type: Object, default: null },
})
const emit = defineEmits(['close', 'saved'])

const LINKS = [
  { key: 'technologies', label: 'Technologies', placeholder: 'Link a technology…', size: 50 },
  { key: 'platforms', label: 'Platforms', placeholder: 'Link a platform…', size: 50 },
  { key: 'services', label: 'Services', placeholder: 'Link a service…', size: 50 },
  { key: 'clients', label: 'Clients', placeholder: 'Link a client…', size: 50 },
  { key: 'projects', label: 'Projects', placeholder: 'Link a project…', size: 100 },
]

const catalog = useCatalogStore()
const form = useForm(['title', 'summary', 'body', 'for_every_project', ...LINKS.map(l => l.key)])
const data = reactive({})
// The body is always Markdown: the editor's Plain switch only hides its toolbar here.
const toolbar = ref(true)

watch(() => props.visible, (visible) => {
  if (!visible) return
  form.reset()
  toolbar.value = true
  const s = props.standard
  Object.assign(data, {
    title: s?.title ?? '',
    summary: s?.summary ?? '',
    body: s?.body ?? '',
    for_every_project: s?.for_every_project ?? true,
    ...Object.fromEntries(LINKS.map(l => [l.key, [...(s?.[l.key] ?? [])]])),
  })
}, { immediate: true })

const options = computed(() => {
  const named = list => [...list].sort((a, b) => a.name.localeCompare(b.name)).map(o => ({ id: o.id, label: o.name }))
  return {
    technologies: named(catalog.technologies),
    platforms: named(catalog.platforms),
    services: named(catalog.services),
    clients: named(catalog.clients),
    projects: named(catalog.projects),
  }
})

const linksHelp = computed(() => data.for_every_project
  ? 'What it’s about. Every project gets it anyway.'
  : 'Only these projects get it: those using one of the technologies or services, with an environment on one of the platforms, of one of the clients, or linked themselves.')

async function save() {
  const ok = await form.run(() => props.standard
    ? api(`standards/${props.standard.id}/`, { method: 'PATCH', body: data })
    : api('standards/', { method: 'POST', body: data }))
  if (ok) emit('saved')
}

async function remove() {
  const ok = await form.run(() => api(`standards/${props.standard.id}/`, { method: 'DELETE' }))
  if (ok) emit('saved')
}

const deleteMessage = computed(() => props.standard
  ? `Delete the section ${props.standard.title}? Claude sessions stop reading it.` : '')
</script>

<template>
  <FormModal :visible="visible" :title="standard ? `Edit ${standard.title}` : 'New section'"
             :saving="form.saving.value" :error="form.formError.value" :deleteMessage="deleteMessage"
             @save="save" @close="emit('close')" @delete="remove">
    <Boxes gap="0">
      <Box :size="66" class="py-0">
        <Field label="Title" id="stf-title" :error="form.errors.value.title">
          <input id="stf-title" v-model.trim="data.title" class="w-100" maxlength="100" required>
        </Field>
      </Box>
      <Box :size="33" class="py-0">
        <Field :error="form.errors.value.for_every_project" help="Off: only the projects its links match.">
          <label class="S chip"><input type="checkbox" v-model="data.for_every_project"> For every project</label>
        </Field>
      </Box>
      <Box :size="100" class="py-0">
        <Field label="Summary" id="stf-summary" :error="form.errors.value.summary"
               help="One line: what it covers. Claude picks sections by it.">
          <input id="stf-summary" v-model.trim="data.summary" class="w-100" maxlength="255" required>
        </Field>
      </Box>
      <Box v-for="l in LINKS" :key="l.key" :size="l.size" class="py-0">
        <Field :label="l.label" :error="form.errors.value[l.key]" :help="l.key === 'projects' ? linksHelp : ''">
          <MultiAutocomplete v-model="data[l.key]" :options="options[l.key]" :placeholder="l.placeholder" :aria-label="l.label"/>
        </Field>
      </Box>
      <Box :size="100" class="py-0">
        <Field label="Text" id="stf-body" :error="form.errors.value.body"
               help="Markdown, headings from ### down (the title is the heading above them). Short rules, each with its reason. No secrets: say where they live.">
          <MarkdownEditor id="stf-body" v-model="data.body" v-model:markdown="toolbar" class="w-100" min-height="320px"/>
        </Field>
      </Box>
    </Boxes>
  </FormModal>
</template>
