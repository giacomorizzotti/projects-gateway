<script setup>
// The price lines of a block or of a quotation's item, edited in place: label, detail, hours
// (optional), amount, unit and which state of the section shows it. v-model is the list; it's
// saved with the form around it.
import { NavArrowDown, NavArrowUp, Xmark } from '@iconoir/vue'
import Button from '@/mini/components/Button.vue'
import { UNITS, WHENS } from '@/utils/quotes'

const lines = defineModel({ type: Array, required: true })
defineProps({
  idPrefix: { type: String, default: 'ql' },
})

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
    <div v-for="(line, i) in lines" :key="i" class="quote-line-row fb-bg b-rad-5 p-05 mb-05">
      <div class="flex flex-wrap gap-05 align-items-end">
        <label class="XS flex-grow">Label
          <input :id="`${idPrefix}-label-${i}`" v-model="line.label" class="w-100" maxlength="120" required>
        </label>
        <label class="XS">Hours
          <input v-model="line.hours" type="number" step="0.5" min="0" class="quote-line-number" placeholder="–">
        </label>
        <label class="XS">Amount (€)
          <input v-model="line.amount" type="number" step="0.01" class="quote-line-number" required>
        </label>
        <label class="XS">Unit
          <select v-model="line.unit">
            <option v-for="u in UNITS" :key="u.value" :value="u.value">{{ u.label }}</option>
          </select>
        </label>
        <label class="XS">Shown
          <select v-model="line.when">
            <option v-for="w in WHENS" :key="w.value" :value="w.value">{{ w.label }}</option>
          </select>
        </label>
        <span class="flex gap-025">
          <Button size="XS" invert class="m-0" :disabled="i === 0" :aria-label="`Move ${line.label || 'line'} up`" @click="move(i, -1)">
            <NavArrowUp width="14" height="14" aria-hidden="true"/>
          </Button>
          <Button size="XS" invert class="m-0" :disabled="i === lines.length - 1" :aria-label="`Move ${line.label || 'line'} down`" @click="move(i, 1)">
            <NavArrowDown width="14" height="14" aria-hidden="true"/>
          </Button>
          <Button size="XS" danger invert class="m-0" :aria-label="`Remove ${line.label || 'line'}`" @click="remove(i)">
            <Xmark width="14" height="14" aria-hidden="true"/>
          </Button>
        </span>
      </div>
      <label class="XS mt-025 line-detail">Detail
        <input v-model="line.detail" class="w-100" maxlength="2000">
      </label>
    </div>
    <Button size="S" invert class="m-0" @click="add">+ Line</Button>
  </div>
</template>

<style scoped>
.quote-line-number {
  width: 7rem;
}
.flex-grow {
  flex: 1 1 12rem;
}
.line-detail {
  display: block;
}
</style>
