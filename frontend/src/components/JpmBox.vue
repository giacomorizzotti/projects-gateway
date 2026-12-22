<script setup>
// A project's place in jpm and its open tasks there, read live as the signed-in user
// (GET projects/<slug>/jpm-tasks/, which forwards their own token: backend catalog/jpm.py).
import { computed, ref, watch } from 'vue'
import Button from '@/mini/components/Button.vue'
import LoadingBox from '@/mini/components/LoadingBox.vue'
import EditButton from '@/components/EditButton.vue'
import JpmLinkForm from '@/components/forms/JpmLinkForm.vue'
import { api } from '@/api'
import { formatDate } from '@/utils/format'

const props = defineProps({
  project: { type: Object, required: true },
})
const emit = defineEmits(['changed'])

const data = ref(null)
const error = ref('')
const loading = ref(false)
const editing = ref(false)

async function load() {
  data.value = null
  error.value = ''
  if (!props.project.jpm_kind) return
  loading.value = true
  try {
    data.value = await api(`projects/${props.project.slug}/jpm-tasks/`)
  } catch (e) {
    error.value = e.message || 'Could not read jpm.'
  } finally {
    loading.value = false
  }
}
watch(() => [props.project.slug, props.project.jpm_kind, props.project.jpm_id], load, { immediate: true })

const more = computed(() => (data.value ? data.value.count - data.value.tasks.length : 0))

function saved() {
  editing.value = false
  emit('changed')
}
</script>

<template>
  <div>
    <h3 class="flex flex-wrap align-items-center">
      jpm
      <Button v-if="!project.jpm_kind" size="S" invert class="ms-05" @click="editing = true">Connect to jpm</Button>
      <EditButton v-else :label="`Change ${project.name}’s place in jpm`" class="ms-05" @click="editing = true"/>
    </h3>
    <p v-if="!project.jpm_kind" class="muted-text">Not linked: pick a project, chapter or task list in jpm to see its open tasks here.</p>
    <template v-else>
      <p class="light-grey-text mt-0">
        {{ data?.place.label || project.jpm_label }}<span v-if="data" class="S"> · {{ data.count }} open</span>
      </p>
      <LoadingBox v-if="loading" dark :height="60"/>
      <p v-else-if="error" class="warning-text S">{{ error }}</p>
      <template v-else-if="data">
        <p v-if="!data.tasks.length" class="muted-text">No open tasks.</p>
        <table v-else class="data-table S">
          <thead>
            <tr>
              <th class="grey-text dark-grey-border">Task</th>
              <th class="grey-text dark-grey-border">Status</th>
              <th class="grey-text dark-grey-border">Assignee</th>
              <th class="right grey-text dark-grey-border">Due</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="t in data.tasks" :key="t.id">
              <td class="white-text dark-grey-border">
                {{ t.title }}<span v-if="t.priority" class="XS light-grey-text"> · {{ t.priority }}</span>
              </td>
              <td class="nowrap light-grey-text dark-grey-border">{{ t.status || '–' }}</td>
              <td class="light-grey-text dark-grey-border">{{ t.assignee || '–' }}</td>
              <td class="right nowrap dark-grey-border" :class="t.late ? 'warning-text' : 'light-grey-text'">
                {{ t.due_date ? formatDate(t.due_date) : '–' }}
              </td>
            </tr>
          </tbody>
        </table>
        <p v-if="data.app_url" class="S mt-05">
          <a :href="`${data.app_url}tasks`" target="_blank" rel="noopener noreferrer" class="underline">
            {{ more > 0 ? `${more} more in jpm` : 'Open jpm' }}
          </a>
        </p>
      </template>
    </template>
    <JpmLinkForm :visible="editing" :project="project" @close="editing = false" @saved="saved"/>
  </div>
</template>

<style scoped>
.nowrap {
  white-space: nowrap;
}
</style>
