<script setup>
// What every new quotation copies besides its blocks: validity, payment terms, the tax note.
// Changing them never rewrites a quotation already made. The issuer is typed in each one.
import { reactive, watch } from 'vue'
import FormModal from '@/components/forms/FormModal.vue'
import Field from '@/components/forms/Field.vue'
import { api } from '@/api'
import { useForm } from '@/composables/useForm'

const props = defineProps({
  visible: Boolean,
  settings: { type: Object, default: null },
})
const emit = defineEmits(['close', 'saved'])

const form = useForm(['validity_days', 'payment_terms', 'tax_note'])
const data = reactive({})

watch(() => props.visible, (visible) => {
  if (!visible) return
  form.reset()
  Object.assign(data, {
    validity_days: props.settings?.validity_days ?? 30,
    payment_terms: props.settings?.payment_terms ?? '',
    tax_note: props.settings?.tax_note ?? '',
  })
}, { immediate: true })

async function save() {
  let saved = null
  const ok = await form.run(async () => { saved = await api('quote-settings/', { method: 'PATCH', body: data }) })
  if (ok) emit('saved', saved)
}
</script>

<template>
  <FormModal :visible="visible" title="Quotation defaults" :saving="form.saving.value" :error="form.formError.value"
             @save="save" @close="emit('close')">
    <Field label="Valid for (days)" id="qsf-validity" :error="form.errors.value.validity_days">
      <input id="qsf-validity" v-model.number="data.validity_days" type="number" min="1" class="w-100">
    </Field>
    <Field label="Payment terms" id="qsf-payment" :error="form.errors.value.payment_terms" help="Markdown.">
      <textarea id="qsf-payment" v-model="data.payment_terms" class="w-100" rows="3" maxlength="2000"></textarea>
    </Field>
    <Field label="Tax note" id="qsf-tax" :error="form.errors.value.tax_note" help="Printed under the total.">
      <textarea id="qsf-tax" v-model="data.tax_note" class="w-100" rows="4" maxlength="2000"></textarea>
    </Field>
  </FormModal>
</template>
