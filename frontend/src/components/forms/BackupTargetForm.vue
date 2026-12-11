<script setup>
// Create (target = null) or edit a backup target: a folder its platform's agent writes backups to,
// or one the gateway stores, where any platform's agent uploads its runs, encrypted.
import { computed, reactive, watch } from 'vue'
import Boxes from '@/mini/components/Boxes.vue'
import Box from '@/mini/components/Box.vue'
import FormModal from '@/components/forms/FormModal.vue'
import Field from '@/components/forms/Field.vue'
import { api } from '@/api'
import { useForm } from '@/composables/useForm'
import { useCatalogStore } from '@/stores/catalog'

const props = defineProps({
  visible: Boolean,
  target: { type: Object, default: null },
  locations: { type: Array, default: () => [] },
  storedBy: { type: Array, default: () => [] },
})
const emit = defineEmits(['close', 'saved'])

const catalog = useCatalogStore()
const form = useForm(['platform', 'name', 'path', 'mount', 'location', 'stored_by', 'keep', 'keep_days', 'notes'])
const data = reactive({})

watch(() => props.visible, (visible) => {
  if (!visible) return
  form.reset()
  const t = props.target
  Object.assign(data, {
    platform: t?.platform ?? catalog.platforms.find(p => p.kind === 'home_server')?.id ?? null,
    name: t?.name ?? '',
    path: t?.path ?? '',
    mount: t?.mount ?? '',
    location: t?.location ?? 'same_machine',
    stored_by: t?.stored_by ?? 'agent',
    keep: t?.keep ?? 0,
    keep_days: t?.keep_days ?? 0,
    notes: t?.notes ?? '',
  })
}, { immediate: true })

const byGateway = computed(() => data.stored_by === 'gateway')

async function save() {
  // Each kind of target has its own way to stay safe: a mount for an agent's, age for the gateway's.
  const body = { ...data, mount: byGateway.value ? '' : data.mount, keep_days: byGateway.value ? data.keep_days : 0 }
  const ok = await form.run(() => props.target
    ? api(`backup-targets/${props.target.id}/`, { method: 'PATCH', body })
    : api('backup-targets/', { method: 'POST', body }))
  if (ok) emit('saved')
}

async function remove() {
  const ok = await form.run(() => api(`backup-targets/${props.target.id}/`, { method: 'DELETE' }))
  if (ok) emit('saved')
}

const deleteMessage = computed(() => (props.target
  ? `Delete the target “${props.target.name}”? Jobs stop writing there; the backups already in it aren’t touched.` : ''))
</script>

<template>
  <FormModal :visible="visible" :title="target ? `Edit ${target.name}` : 'New backup target'"
             :saving="form.saving.value" :error="form.formError.value" :deleteMessage="deleteMessage"
             @save="save" @close="emit('close')" @delete="remove">
    <Boxes gap="0">
      <Box :size="66" class="py-0">
        <Field label="Name" id="btf-name" :error="form.errors.value.name">
          <input id="btf-name" v-model="data.name" class="w-100" required placeholder="NAS">
        </Field>
      </Box>
      <Box :size="33" class="py-0">
        <Field label="Platform" id="btf-platform" :error="form.errors.value.platform"
               :help="byGateway ? 'Where the gateway runs.' : 'Its agent writes here.'">
          <select id="btf-platform" v-model="data.platform" class="w-100">
            <option v-for="p in catalog.platforms" :key="p.id" :value="p.id">{{ p.name }}</option>
          </select>
        </Field>
      </Box>
      <Box :size="100" class="py-0">
        <Field label="Stored by" id="btf-stored-by" :error="form.errors.value.stored_by"
               :help="byGateway ? 'Any platform’s agent uploads here, encrypted with keys the gateway never has.' : ''">
          <select id="btf-stored-by" v-model="data.stored_by" class="w-100">
            <option v-for="o in storedBy" :key="o.value" :value="o.value">{{ o.label }}</option>
          </select>
        </Field>
      </Box>
      <Box :size="50" class="py-0">
        <Field label="Folder" id="btf-path" :error="form.errors.value.path"
               :help="byGateway ? 'Absolute, inside the gateway’s upload folder (/uploads in Docker).'
                                : 'Absolute. It must also be inside the agent’s own target_roots.'">
          <input id="btf-path" v-model.trim="data.path" class="w-100" required
                 :placeholder="byGateway ? '/uploads/vps' : '/home/backups'">
        </Field>
      </Box>
      <Box :size="50" class="py-0" v-if="!byGateway">
        <Field label="Must be mounted" id="btf-mount" :error="form.errors.value.mount"
               help="For a share: nothing is written while it isn’t mounted.">
          <input id="btf-mount" v-model.trim="data.mount" class="w-100" placeholder="/mnt/nas">
        </Field>
      </Box>
      <Box :size="50" class="py-0">
        <Field label="Where it is" id="btf-location" :error="form.errors.value.location">
          <select id="btf-location" v-model="data.location" class="w-100">
            <option v-for="l in locations" :key="l.value" :value="l.value">{{ l.label }}</option>
          </select>
        </Field>
      </Box>
      <Box :size="50" class="py-0">
        <Field label="Keep" id="btf-keep" :error="form.errors.value.keep"
               :help="byGateway ? 'At least the newest N of each job, whatever their age.'
                                : 'The newest N backups of each job. 0 keeps everything (you delete by hand).'">
          <input id="btf-keep" v-model.number="data.keep" type="number" min="0" class="w-100">
        </Field>
      </Box>
      <Box :size="50" class="py-0" v-if="byGateway">
        <Field label="Then delete after (days)" id="btf-keep-days" :error="form.errors.value.keep_days"
               help="By age, so a flood of uploads can’t push the good copies out. 0 keeps everything.">
          <input id="btf-keep-days" v-model.number="data.keep_days" type="number" min="0" class="w-100">
        </Field>
      </Box>
      <Box :size="100" class="py-0">
        <Field label="Notes" id="btf-notes" :error="form.errors.value.notes">
          <textarea id="btf-notes" v-model="data.notes" class="w-100" rows="2"></textarea>
        </Field>
      </Box>
    </Boxes>
  </FormModal>
</template>
