<script setup>
// One block as this quotation has it: its own copy of the text, the "Dettagli:" lines and the
// price lines. "Copy again from the library" replaces them with the block's current ones.
import { computed, reactive, ref, watch } from 'vue'
import Boxes from '@/mini/components/Boxes.vue'
import Box from '@/mini/components/Box.vue'
import MarkdownEditor from '@/mini/components/MarkdownEditor.vue'
import Button from '@/mini/components/Button.vue'
import ConfirmDialog from '@/mini/components/ConfirmDialog.vue'
import FormModal from '@/components/forms/FormModal.vue'
import Field from '@/components/forms/Field.vue'
import QuoteLinesEditor from '@/components/QuoteLinesEditor.vue'
import { api } from '@/api'
import { useForm } from '@/composables/useForm'
import { cleanLines } from '@/utils/quotes'

const props = defineProps({
  visible: Boolean,
  item: { type: Object, default: null },
})
const emit = defineEmits(['close', 'saved'])

const form = useForm(['title', 'body', 'detail_included', 'detail_declined', 'price_heading', 'lines'])
const data = reactive({})
const toolbar = ref(true)
const confirmRef = ref(null)

watch(() => props.visible, (visible) => {
  if (!visible || !props.item) return
  form.reset()
  toolbar.value = true
  const i = props.item
  Object.assign(data, {
    title: i.title, body: i.body, detail_included: i.detail_included, detail_declined: i.detail_declined,
    price_heading: i.price_heading, lines: i.lines.map(l => ({ ...l })),
  })
}, { immediate: true })

async function save() {
  const ok = await form.run(() => api(`quote-items/${props.item.id}/`, {
    method: 'PATCH', body: { ...data, lines: cleanLines(data.lines) } }))
  if (ok) emit('saved')
}

async function refresh() {
  const yes = await confirmRef.value.show({
    title: 'Copy again?', message: `Replace this quotation’s text and lines for ${props.item.title} with the library’s?`,
    confirmText: 'Copy again', cancelText: 'Keep mine',
  })
  if (!yes) return
  const ok = await form.run(() => api(`quote-items/${props.item.id}/refresh/`, { method: 'POST' }))
  if (ok) emit('saved')
}

const canRefresh = computed(() => !!props.item?.block)
</script>

<template>
  <FormModal :visible="visible && !!item" :title="item ? `${item.title}, in this quotation` : ''"
             :saving="form.saving.value" :error="form.formError.value" @save="save" @close="emit('close')">
    <Boxes gap="0">
      <Box :size="50" class="py-0">
        <Field label="Title" id="qif-title" :error="form.errors.value.title">
          <input id="qif-title" v-model.trim="data.title" class="w-100" maxlength="120" required>
        </Field>
      </Box>
      <Box :size="50" class="py-0">
        <Field label="Price heading" id="qif-heading" :error="form.errors.value.price_heading" :help="`Empty: ${item?.group_name}.`">
          <input id="qif-heading" v-model.trim="data.price_heading" class="w-100" maxlength="80">
        </Field>
      </Box>
      <Box :size="100" class="py-0">
        <Field label="Text" id="qif-body" :error="form.errors.value.body">
          <MarkdownEditor id="qif-body" v-model="data.body" v-model:markdown="toolbar" class="w-100" min-height="200px"/>
        </Field>
      </Box>
      <Box :size="50" class="py-0">
        <Field label="Dettagli, when included or optional" id="qif-inc" :error="form.errors.value.detail_included">
          <textarea id="qif-inc" v-model="data.detail_included" class="w-100" rows="2" maxlength="2000"></textarea>
        </Field>
      </Box>
      <Box :size="50" class="py-0">
        <Field label="Dettagli, when declined" id="qif-dec" :error="form.errors.value.detail_declined">
          <textarea id="qif-dec" v-model="data.detail_declined" class="w-100" rows="2" maxlength="2000"></textarea>
        </Field>
      </Box>
      <Box :size="100" class="py-0">
        <Field label="Price lines" :error="form.errors.value.lines">
          <QuoteLinesEditor v-model="data.lines" id-prefix="qif"/>
        </Field>
      </Box>
      <Box v-if="canRefresh" :size="100" class="py-0">
        <Button size="S" invert class="m-0" :disabled="form.saving.value" @click="refresh">Copy again from the library</Button>
      </Box>
    </Boxes>
    <ConfirmDialog ref="confirmRef"/>
  </FormModal>
</template>
