<script setup>
// One quotation, composed from the library: every block, group by group, with its state here
// (included, optional, declined, left out). Picking a state for a block it doesn't have yet copies
// the block in; from then on its text and lines are this quotation's own (edit them with ✎).
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import Container from '@/mini/components/Container.vue'
import Boxes from '@/mini/components/Boxes.vue'
import Box from '@/mini/components/Box.vue'
import Button from '@/mini/components/Button.vue'
import LoadingBox from '@/mini/components/LoadingBox.vue'
import EditButton from '@/components/EditButton.vue'
import QuoteForm from '@/components/forms/QuoteForm.vue'
import QuoteItemForm from '@/components/forms/QuoteItemForm.vue'
import { api } from '@/api'
import { useCatalogStore } from '@/stores/catalog'
import { formatDate } from '@/utils/format'
import { STATES, STATE_BOX, STATUS_BOX, STATUS_LABEL, euro, quoteMarkdown } from '@/utils/quotes'
import { downloadMarkdown } from '@/utils/docs'

const props = defineProps({
  number: { type: String, required: true },
})

const router = useRouter()
const catalog = useCatalogStore()
catalog.load()
const quote = ref(null)
const groups = ref([])
const blocks = ref([])
const loading = ref(true)
const error = ref('')

async function load() {
  try {
    ;[quote.value, groups.value, blocks.value] = await Promise.all([
      api(`quotes/${props.number}/`), api('quote-groups/'), api('quote-blocks/')])
    error.value = ''
  } catch (e) {
    error.value = e.status === 404 ? `There’s no quotation ${props.number}.` : (e.message || 'Could not load the quotation.')
  } finally {
    loading.value = false
  }
}
watch(() => props.number, () => { loading.value = true; load() }, { immediate: true })

// The library's groups and blocks, each with its item here if it has one; then the items whose
// block left the library (or moved group), under the group they were copied from.
const sections = computed(() => {
  if (!quote.value) return []
  const items = quote.value.items
  const byBlock = Object.fromEntries(items.filter(i => i.block).map(i => [i.block, i]))
  const placed = new Set()
  const out = groups.value.map(g => {
    const rows = blocks.value.filter(b => b.group === g.id).map(b => {
      const item = byBlock[b.id] || null
      if (item) placed.add(item.id)
      return { key: `b${b.id}`, title: item?.title || b.title, block: b, item }
    })
    return { name: g.name, rows }
  })
  for (const item of items) {
    if (placed.has(item.id)) continue
    let section = out.find(s => s.name === item.group_name)
    if (!section) out.push(section = { name: item.group_name, rows: [] })
    section.rows.push({ key: `i${item.id}`, title: item.title, block: null, item })
  }
  return out.filter(s => s.rows.length)
})

const stateOf = row => row.item?.state || 'left_out'
const detailOf = row => row.item?.detail || ''

const busy = ref(false)
// Bumped after each change: the state chips are drawn again from the data, so a refused change
// doesn't leave the clicked chip looking chosen (a :checked that didn't change isn't re-applied).
const rendered = ref(0)
async function setState(row, state) {
  busy.value = true
  try {
    if (row.item) await api(`quote-items/${row.item.id}/`, { method: 'PATCH', body: { state } })
    else await api('quote-items/', { method: 'POST', body: { quote: props.number, block: row.block.id, state } })
    quote.value = await api(`quotes/${props.number}/`)
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
    rendered.value++
  }
}

const editingQuote = ref(false)
const editingItem = ref(null)
async function saved() {
  editingQuote.value = false
  editingItem.value = null
  await load()
}
// A new number is a new address: go there (the watch on the number loads it), or the old one 404s.
function quoteSaved(quote) {
  if (quote.number === props.number) return saved()
  editingQuote.value = false
  router.replace({ name: 'quote', params: { number: quote.number } })
}
function deleted() {
  editingQuote.value = false
  router.push({ name: 'quotes' })
}

const totals = computed(() => quote.value?.totals)
const printRoute = computed(() => router.resolve({ name: 'quote-print', params: { number: props.number } }).href)
</script>

<template>
  <Container>
    <Boxes>
      <Box :size="100" v-if="loading"><LoadingBox dark/></Box>
      <Box :size="100" v-else-if="error && !quote"><p class="danger-box">{{ error }}</p></Box>

      <template v-else-if="quote">
        <Box :size="100">
          <p class="S m-0"><RouterLink :to="{ name: 'quotes' }" class="light-grey-text underline">Quotes</RouterLink></p>
          <div class="flex justify-content-between align-items-start gap-05">
            <h1 class="mt-0 mb-0">{{ quote.title }}</h1>
            <EditButton :label="`Edit ${quote.number}`" class="ms-05" @click="editingQuote = true"/>
          </div>
          <p class="light-grey-text mt-0 flex flex-wrap align-items-center gap-05">
            <span class="bold white-text">{{ quote.number }}</span>
            <span>· {{ formatDate(quote.date) }}</span>
            <span>· {{ quote.client_name || 'no client' }}</span>
            <span :class="[STATUS_BOX[quote.status], 'XS m-0']">{{ STATUS_LABEL[quote.status] }}</span>
          </p>
          <p class="m-0 flex flex-wrap align-items-center gap-05">
            <a :href="printRoute" target="_blank" rel="noopener noreferrer" class="btn S m-0 hard">Print / PDF</a>
            <Button size="S" invert class="m-0" @click="downloadMarkdown({ slug: quote.number, body: quoteMarkdown(quote) })">Download .md</Button>
            <RouterLink :to="{ name: 'quote-library' }" class="btn-invert S m-0">Library</RouterLink>
          </p>
          <p v-if="error" class="danger-box S mt-1">{{ error }}</p>
        </Box>

        <Box :size="100">
          <div class="fb-bg p-2 flex flex-wrap gap-2">
            <div>
              <p class="XS grey-text m-0">Total</p>
              <p class="L bold m-0">{{ euro(totals.counted.total) }}</p>
              <p class="XS muted-text m-0">one-off {{ euro(totals.counted.once) }} + first year {{ euro(totals.counted.year) }}</p>
            </div>
            <div v-if="Number(totals.counted.month)">
              <p class="XS grey-text m-0">Monthly, not in the total</p>
              <p class="L m-0">{{ euro(totals.counted.month, 'month') }}</p>
            </div>
            <div v-if="Number(totals.optional.total) || Number(totals.optional.month)">
              <p class="XS grey-text m-0">Optional, not in the total</p>
              <p class="L m-0">{{ euro(totals.optional.total) }}</p>
              <p v-if="Number(totals.optional.month)" class="XS muted-text m-0">+ {{ euro(totals.optional.month, 'month') }}</p>
            </div>
          </div>
        </Box>

        <Box v-if="!sections.length" :size="100">
          <p class="muted-text m-0">The library is empty: add groups and blocks there first.</p>
        </Box>

        <Box v-for="s in sections" :key="s.name" :size="100" class="wrap-anywhere">
          <div class="fb-bg p-2">
            <h2 class="mt-0 mb-05">{{ s.name }}</h2>
            <div v-for="row in s.rows" :key="row.key" class="quote-row py-075">
              <div class="flex flex-wrap justify-content-between align-items-center gap-05 mb-075">
                <div>
                  <span :class="['bold grey-text', { 'light-grey-text': stateOf(row) === 'left_out' }]">{{ row.title }}</span>
                  <span v-if="row.item && !row.block" class="XS muted-text"> · no longer in the library</span>
                </div>
                <span class="flex flex-wrap align-items-center gap-05">
                  <span :key="`${row.key}-${rendered}`" class="flex flex-wrap gap-05" role="radiogroup"
                        :aria-label="`${row.title}: in this quotation`">
                    <label v-for="st in STATES" :key="st.value" class="chip XS" :title="st.help">
                      <input type="radio" :name="`state-${row.key}`" :value="st.value" :checked="stateOf(row) === st.value"
                             :disabled="busy" @change="setState(row, st.value)"> {{ st.label }}
                    </label>
                  </span>
                  <EditButton v-if="row.item" :label="`Edit ${row.title} in this quotation`" @click="editingItem = row.item"/>
                </span>
              </div>
              <template v-if="stateOf(row) !== 'left_out'">
                <span :class="[STATE_BOX[row.item.state], 'XS b-rad-20 m-0 me-05']" v-if="row.item.state === 'optional'">optional</span>
                <p v-if="detailOf(row)" class="S light-grey-text m-0 mt-025">Dettagli: {{ detailOf(row) }}</p>
                <p v-for="(l, li) in row.item.shown_lines" :key="li" class="S m-0 mt-025 flex justify-content-between gap-1">
                  <span>{{ l.label }}<span v-if="l.detail" class="muted-text"> · {{ l.detail }}</span></span>
                  <span class="">
                    {{ euro(l.amount, l.unit) }}
                  </span>
                </p>
              </template>
            </div>
          </div>
        </Box>
      </template>
    </Boxes>

    <QuoteForm :visible="editingQuote" :quote="quote" @close="editingQuote = false" @saved="quoteSaved" @deleted="deleted"/>
    <QuoteItemForm :visible="!!editingItem" :item="editingItem" @close="editingItem = null" @saved="saved"/>
  </Container>
</template>

<style scoped>
.quote-row + .quote-row {
  border-top: 1px solid var(--dark-grey);
}
.data-table {
  thead {
    tr {
      th {
        color: var(--white);
      }
    }
  }
}
</style>
