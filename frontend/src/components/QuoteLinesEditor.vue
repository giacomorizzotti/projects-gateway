<script setup>
// The price lines of a block or of a quotation's item, edited in place: label, detail, hours
// (optional), amount, unit and which state of the section shows it. v-model is the list; it's
// saved with the form around it. Laid out like the other forms: Boxes of Fields.
import { NavArrowDown, NavArrowUp, Xmark } from '@iconoir/vue'
import Boxes from '@/mini/components/Boxes.vue'
import Box from '@/mini/components/Box.vue'
import Button from '@/mini/components/Button.vue'
import Field from '@/components/forms/Field.vue'
import { UNITS, WHENS } from '@/utils/quotes'

const lines = defineModel({ type: Array, required: true })
const props = defineProps({
  idPrefix: { type: String, default: 'ql' },
})
const id = (name, i) => `${props.idPrefix}-${name}-${i}`

function add() {
  lines.value = [...lines.value, { label: '', detail: '', hours: null, amount: '0', unit: 'once', when: 'included' }]
}
function remove(i) {
  lines.value = lines.value.filter((_, j) => j !== i)
}
function move(i, delta) {
  const next = [...lines.value]
  ;[next[i], next[i + delta]] = [next[i + delta], next[i]]
  lines.value = next
}
</script>

<template>
  <div>
    <div v-for="(line, i) in lines" :key="i" class="b-rad-5 py-1 mb-1 fw-bg">
      <Boxes gap="0">
        <Box :size="100" class="py-0 mb-1">
          <p class="flex gap-025">
            <Button size="XS" invert class="m-0" :disabled="i === 0" :aria-label="`Move ${line.label || 'line'} up`" @click="move(i, -1)">
              <NavArrowUp class="inline-icon" aria-hidden="true"/>
            </Button>
            <Button size="XS" invert class="m-0" :disabled="i === lines.length - 1" :aria-label="`Move ${line.label || 'line'} down`" @click="move(i, 1)">
              <NavArrowDown class="inline-icon" aria-hidden="true"/>
            </Button>
            <Button size="XS" danger invert class="m-0" :aria-label="`Remove ${line.label || 'line'}`" @click="remove(i)">
              <Xmark class="inline-icon" aria-hidden="true"/>
            </Button>
          </p>
        </Box>
        <Box :size="33" class="py-0">
          <Field label="Label" :id="id('label', i)">
            <input :id="id('label', i)" v-model="line.label" maxlength="120" required>
          </Field>
        </Box>
        <Box :size="16" class="py-0">
          <Field label="Hours" :id="id('hours', i)">
            <input :id="id('hours', i)" v-model="line.hours" type="number" step="0.5" min="0" placeholder="–">
          </Field>
        </Box>
        <Box :size="16" class="py-0">
          <Field label="Amount (€)" :id="id('amount', i)">
            <input :id="id('amount', i)" v-model="line.amount" type="number" step="0.01" required>
          </Field>
        </Box>
        <Box :size="33" class="py-0">
          <Field label="Unit" :id="id('unit', i)">
            <select :id="id('unit', i)" v-model="line.unit">
              <option v-for="u in UNITS" :key="u.value" :value="u.value">{{ u.label }}</option>
            </select>
          </Field>
        </Box>
        <Box :size="33" class="py-0">
          <Field label="Shown" :id="id('when', i)">
            <select :id="id('when', i)" v-model="line.when">
              <option v-for="w in WHENS" :key="w.value" :value="w.value">{{ w.label }}</option>
            </select>
          </Field>
        </Box>
        <Box :size="66" class="py-0">
          <Field label="Detail" :id="id('detail', i)">
            <input :id="id('detail', i)" v-model="line.detail" maxlength="2000">
          </Field>
        </Box>
      </Boxes>
    </div>
    <Button size="S" invert class="m-0" @click="add">+ Line</Button>
  </div>
</template>
