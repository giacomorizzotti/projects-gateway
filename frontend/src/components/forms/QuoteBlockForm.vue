<script setup>
// Create (block = null) or edit one block of the quotations' library: its text, the "Dettagli:"
// lines it shows when included or declined, and its default price lines. Quotations copy it when
// they add it, so editing it here never changes one already made.
import { computed, reactive, ref, watch } from 'vue'
import Boxes from '@/mini/components/Boxes.vue'
import Box from '@/mini/components/Box.vue'
import MarkdownEditor from '@/mini/components/MarkdownEditor.vue'
import FormModal from '@/components/forms/FormModal.vue'
import Field from '@/components/forms/Field.vue'
import QuoteLinesEditor from '@/components/QuoteLinesEditor.vue'
import { api } from '@/api'
import { useForm } from '@/composables/useForm'
import { useCatalogStore } from '@/stores/catalog'
import { cleanLines } from '@/utils/quotes'

const props = defineProps({
  visible: Boolean,
  block: { type: Object, default: null },
  groups: { type: Array, required: true },
  group: { type: Number, default: null },          // a new block's group
})
const emit = defineEmits(['close', 'saved'])

const catalog = useCatalogStore()
const form = useForm(['group', 'title', 'body', 'always', 'detail_included', 'detail_declined', 'price_heading', 'service', 'lines'])
const data = reactive({})
const toolbar = ref(true)

watch(() => props.visible, (visible) => {
  if (!visible) return
  form.reset()
  toolbar.value = true
  const b = props.block
  Object.assign(data, {
    group: b?.group ?? props.group ?? props.groups[0]?.id ?? null,
    title: b?.title ?? '',
    body: b?.body ?? '',
    always: b?.always ?? false,
    detail_included: b?.detail_included ?? '',
    detail_declined: b?.detail_declined ?? '',
    price_heading: b?.price_heading ?? '',
    service: b?.service ?? null,
    lines: (b?.lines ?? []).map(l => ({ ...l })),
  })
}, { immediate: true })

const services = computed(() => [...catalog.services].sort((a, b) => a.name.localeCompare(b.name)))

async function save() {
  const body = { ...data, lines: cleanLines(data.lines) }
  const ok = await form.run(() => props.block
    ? api(`quote-blocks/${props.block.id}/`, { method: 'PATCH', body })
    : api('quote-blocks/', { method: 'POST', body }))
  if (ok) emit('saved')
}

async function remove() {
  const ok = await form.run(() => api(`quote-blocks/${props.block.id}/`, { method: 'DELETE' }))
  if (ok) emit('saved')
}

const deleteMessage = computed(() => props.block
  ? `Delete the block ${props.block.title}? Quotations that have it keep their copy.` : '')
</script>

<template>
  <FormModal :visible="visible" :title="block ? `Edit ${block.title}` : 'New block'"
             :saving="form.saving.value" :error="form.formError.value" :deleteMessage="deleteMessage"
             @save="save" @close="emit('close')" @delete="remove">
    <Boxes gap="0">
      <Box :size="50" class="py-0">
        <Field label="Title" id="qbf-title" :error="form.errors.value.title" help="The section’s heading in the document.">
          <input id="qbf-title" v-model.trim="data.title" class="w-100" maxlength="120" required>
        </Field>
      </Box>
      <Box :size="25" class="py-0">
        <Field label="Group" id="qbf-group" :error="form.errors.value.group">
          <select id="qbf-group" v-model="data.group" class="w-100">
            <option v-for="g in groups" :key="g.id" :value="g.id">{{ g.name }}</option>
          </select>
        </Field>
      </Box>
      <Box :size="25" class="py-0">
        <Field :error="form.errors.value.always" help="Included in every new quotation.">
          <label class="S chip"><input type="checkbox" v-model="data.always"> Always</label>
        </Field>
      </Box>
      <Box :size="100" class="py-0">
        <Field label="Text" id="qbf-body" :error="form.errors.value.body"
               help="Markdown, under the title. {client}, {project} and {date} become the quotation’s when it’s added.">
          <MarkdownEditor id="qbf-body" v-model="data.body" v-model:markdown="toolbar" class="w-100" min-height="220px"/>
        </Field>
      </Box>
      <Box :size="50" class="py-0">
        <Field label="Dettagli, when included" id="qbf-inc" :error="form.errors.value.detail_included">
          <textarea id="qbf-inc" v-model="data.detail_included" class="w-100" rows="2" maxlength="2000"></textarea>
        </Field>
      </Box>
      <Box :size="50" class="py-0">
        <Field label="Dettagli, when declined" id="qbf-dec" :error="form.errors.value.detail_declined"
               help="The “not requested” line.">
          <textarea id="qbf-dec" v-model="data.detail_declined" class="w-100" rows="2" maxlength="2000"></textarea>
        </Field>
      </Box>
      <Box :size="50" class="py-0">
        <Field label="Price heading" id="qbf-heading" :error="form.errors.value.price_heading"
               help="Its lines’ heading in the price table. Empty: the group’s name.">
          <input id="qbf-heading" v-model.trim="data.price_heading" class="w-100" maxlength="80">
        </Field>
      </Box>
      <Box :size="50" class="py-0">
        <Field label="Service" id="qbf-service" :error="form.errors.value.service" help="The service it sells, if any.">
          <select id="qbf-service" v-model="data.service" class="w-100">
            <option :value="null">None</option>
            <option v-for="s in services" :key="s.id" :value="s.id">{{ s.name }}</option>
          </select>
        </Field>
      </Box>
      <Box :size="100" class="py-0">
        <Field label="Price lines" :error="form.errors.value.lines" help="Copied into each quotation that adds the block.">
          <QuoteLinesEditor v-model="data.lines" id-prefix="qbf"/>
        </Field>
      </Box>
    </Boxes>
  </FormModal>
</template>
