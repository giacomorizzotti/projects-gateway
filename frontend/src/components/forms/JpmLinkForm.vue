<script setup>
// Which place in jpm a project shows the open tasks of: a project, chapter or task list there,
// picked from those the signed-in user can see (GET jpm/places/, read when the form opens).
import { computed, ref, watch } from 'vue'
import Autocomplete from '@/mini/components/Autocomplete.vue'
import Button from '@/mini/components/Button.vue'
import Field from '@/mini/components/Field.vue'
import FormModal from '@/components/forms/FormModal.vue'
import { api } from '@/api'
import { useForm } from '@/composables/useForm'

const props = defineProps({
  visible: Boolean,
  project: { type: Object, required: true },
})
const emit = defineEmits(['close', 'saved'])

const KIND = { project: 'project', chapter: 'chapter', task_list: 'task list' }
const key = (kind, id) => `${kind}:${id}`

const form = useForm(['jpm_kind', 'jpm_id', 'jpm_label'])
const places = ref([])
const reading = ref(false)
const chosen = ref(null)

watch(() => props.visible, async (visible) => {
  if (!visible) return
  form.reset()
  chosen.value = props.project.jpm_kind ? key(props.project.jpm_kind, props.project.jpm_id) : null
  reading.value = true
  await form.run(async () => { places.value = await api('jpm/places/') })
  reading.value = false
}, { immediate: true })

const options = computed(() => places.value.map(p => ({ id: key(p.kind, p.id), label: `${p.label} · ${KIND[p.kind]}` })))

async function save() {
  const place = places.value.find(p => key(p.kind, p.id) === chosen.value)
  if (!place) {
    form.errors.value = { jpm_id: 'Pick the place in jpm.' }
    return
  }
  const body = { jpm_kind: place.kind, jpm_id: place.id, jpm_label: place.label }
  if (await form.run(() => api(`projects/${props.project.slug}/`, { method: 'PATCH', body }))) emit('saved')
}

async function unlink() {
  const body = { jpm_kind: '' }
  if (await form.run(() => api(`projects/${props.project.slug}/`, { method: 'PATCH', body }))) emit('saved')
}
</script>

<template>
  <FormModal :visible="visible" :title="`${project.name} in jpm`"
             :saving="form.saving.value" :error="form.formError.value" @save="save" @close="emit('close')">
    <Field label="Project, chapter or task list" :error="form.errors.value.jpm_id"
           help="Its open tasks show on this project’s page, as you see them in jpm.">
      <p v-if="reading" class="muted-text S m-0">Reading jpm…</p>
      <Autocomplete v-else v-model="chosen" :options="options" placeholder="Search jpm…" aria-label="Place in jpm"/>
    </Field>
    <Button v-if="project.jpm_kind" size="S" danger invert class="m-0" :disabled="form.saving.value" @click="unlink">
      Unlink from jpm
    </Button>
  </FormModal>
</template>
