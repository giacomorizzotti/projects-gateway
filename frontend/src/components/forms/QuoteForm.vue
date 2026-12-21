<script setup>
// Create (quote = null) or edit a quotation's own fields. A new one gets its number, the client's
// billing details, the settings' validity, payment terms and tax note, and the always-included
// blocks; pick the rest on its page.
import { computed, reactive, ref, watch } from 'vue'
import Boxes from '@/mini/components/Boxes.vue'
import Box from '@/mini/components/Box.vue'
import MarkdownEditor from '@/mini/components/MarkdownEditor.vue'
import FormModal from '@/components/forms/FormModal.vue'
import Field from '@/mini/components/Field.vue'
import { api } from '@/api'
import { useForm } from '@/composables/useForm'
import { useCatalogStore } from '@/stores/catalog'
import { QUOTE_STATUSES } from '@/utils/quotes'

const props = defineProps({
  visible: Boolean,
  quote: { type: Object, default: null },
})
const emit = defineEmits(['close', 'saved', 'deleted'])

const FIELDS = ['number', 'client', 'title', 'date', 'status', 'billing', 'issuer', 'intro', 'validity_days', 'payment_terms', 'tax_note']
const catalog = useCatalogStore()
const form = useForm(FIELDS)
const data = reactive({})
const toolbar = ref(true)
const today = () => new Date().toISOString().slice(0, 10)

watch(() => props.visible, (visible) => {
  if (!visible) return
  form.reset()
  toolbar.value = true
  const q = props.quote
  Object.assign(data, {
    number: q?.number ?? '',
    client: q?.client ?? null,
    title: q?.title ?? '',
    date: q?.date ?? today(),
    status: q?.status ?? 'draft',
    billing: q?.billing ?? '',
    issuer: q?.issuer ?? '',
    intro: q?.intro ?? '',
    validity_days: q?.validity_days ?? null,
    payment_terms: q?.payment_terms ?? '',
    tax_note: q?.tax_note ?? '',
  })
}, { immediate: true })

const clients = computed(() => [...catalog.clients].sort((a, b) => a.name.localeCompare(b.name)))

async function save() {
  let saved = null
  // A new one: only what's typed, so the rest comes from the client and the settings.
  // A new one gets the next number by itself: the field is only there when editing.
  const body = props.quote ? { ...data } : { client: data.client, title: data.title, date: data.date, issuer: data.issuer, intro: data.intro }
  const ok = await form.run(async () => {
    saved = props.quote
      ? await api(`quotes/${props.quote.number}/`, { method: 'PATCH', body })
      : await api('quotes/', { method: 'POST', body })
  })
  if (ok) emit('saved', saved)
}

async function remove() {
  const ok = await form.run(() => api(`quotes/${props.quote.number}/`, { method: 'DELETE' }))
  if (ok) emit('deleted')
}

const deleteMessage = computed(() => props.quote
  ? `Delete ${props.quote.number}? Its number is never given again.` : '')
</script>

<template>
  <FormModal :visible="visible" :title="quote ? `Edit ${quote.number}` : 'New quotation'"
             :saving="form.saving.value" :error="form.formError.value" :deleteMessage="deleteMessage"
             :saveText="quote ? 'Save' : 'Create'" @save="save" @close="emit('close')" @delete="remove">
    <Boxes gap="0">
      <Box :size="66" class="py-0">
        <Field label="Title" id="qf-title" :error="form.errors.value.title" help="The project, as the document’s heading.">
          <input id="qf-title" v-model.trim="data.title" class="w-100" maxlength="150" required>
        </Field>
      </Box>
      <Box v-if="quote" :size="33" class="py-0">
        <Field label="Number" id="qf-number" :error="form.errors.value.number" help="Q-2026-001: never one another quotation has.">
          <input id="qf-number" v-model.trim="data.number" class="w-100" maxlength="20" required pattern="Q-\d{4}-\d{3,}">
        </Field>
      </Box>
      <Box :size="33" class="py-0">
        <Field label="Date" id="qf-date" :error="form.errors.value.date" :help="quote ? 'The number keeps its year.' : 'Its year starts the number.'">
          <input id="qf-date" v-model="data.date" type="date" class="w-100" required>
        </Field>
      </Box>
      <Box :size="quote ? 33 : 100" class="py-0">
        <Field label="Client" id="qf-client" :error="form.errors.value.client"
               :help="quote ? '' : 'Its billing details (Settings → Clients) are copied in.'">
          <select id="qf-client" v-model="data.client" class="w-100">
            <option :value="null">None</option>
            <option v-for="c in clients" :key="c.id" :value="c.id">{{ c.name }}</option>
          </select>
        </Field>
      </Box>
      <Box v-if="quote" :size="33" class="py-0">
        <Field label="Status" id="qf-status" :error="form.errors.value.status">
          <select id="qf-status" v-model="data.status" class="w-100">
            <option v-for="s in QUOTE_STATUSES" :key="s.value" :value="s.value">{{ s.label }}</option>
          </select>
        </Field>
      </Box>
      <Box v-if="quote" :size="50" class="py-0">
        <Field label="Client’s billing details" id="qf-billing" :error="form.errors.value.billing" help="Markdown: name, address, VAT number, tax code.">
          <textarea id="qf-billing" v-model="data.billing" class="w-100" rows="4" maxlength="2000"></textarea>
        </Field>
      </Box>
      <Box :size="quote ? 50 : 100" class="py-0">
        <Field label="Issuer" id="qf-issuer" :error="form.errors.value.issuer" help="Markdown: who issues it, under the date at the end.">
          <textarea id="qf-issuer" v-model="data.issuer" class="w-100" rows="4" maxlength="2000"></textarea>
        </Field>
      </Box>
      <Box :size="100" class="py-0">
        <Field label="Introduction" id="qf-intro" :error="form.errors.value.intro"
               help="Markdown, before the blocks: the project, in brief and in detail, the reference sites.">
          <MarkdownEditor id="qf-intro" v-model="data.intro" v-model:markdown="toolbar" class="w-100" min-height="160px"/>
        </Field>
      </Box>
      <template v-if="quote">
        <Box :size="25" class="py-0">
          <Field label="Valid for (days)" id="qf-validity" :error="form.errors.value.validity_days">
            <input id="qf-validity" v-model.number="data.validity_days" type="number" min="1" class="w-100">
          </Field>
        </Box>
        <Box :size="75" class="py-0">
          <Field label="Payment terms" id="qf-payment" :error="form.errors.value.payment_terms">
            <textarea id="qf-payment" v-model="data.payment_terms" class="w-100" rows="2" maxlength="2000"></textarea>
          </Field>
        </Box>
        <Box :size="100" class="py-0">
          <Field label="Tax note" id="qf-tax" :error="form.errors.value.tax_note" help="Under the total.">
            <textarea id="qf-tax" v-model="data.tax_note" class="w-100" rows="3" maxlength="2000"></textarea>
          </Field>
        </Box>
      </template>
    </Boxes>
  </FormModal>
</template>
