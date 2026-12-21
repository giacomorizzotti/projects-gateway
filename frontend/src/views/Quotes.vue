<script setup>
// Quotations: the list, and "+ New" (client, title, date; the rest from the client, the settings
// and the library). Each one is composed on its own page from the library's blocks.
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import Container from '@/mini/components/Container.vue'
import Boxes from '@/mini/components/Boxes.vue'
import Box from '@/mini/components/Box.vue'
import Button from '@/mini/components/Button.vue'
import LoadingBox from '@/mini/components/LoadingBox.vue'
import QuoteForm from '@/components/forms/QuoteForm.vue'
import { api } from '@/api'
import { useCatalogStore } from '@/stores/catalog'
import { formatDate } from '@/utils/format'
import { STATUS_BOX, STATUS_LABEL, euro } from '@/utils/quotes'

const router = useRouter()
const catalog = useCatalogStore()
const quotes = ref([])
const loading = ref(true)
const error = ref('')

async function load() {
  try {
    quotes.value = await api('quotes/')
    error.value = ''
  } catch (e) {
    error.value = e.message || 'Could not load the quotations.'
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  catalog.load()
  load()
})

const creating = ref(false)
function created(quote) {
  creating.value = false
  router.push({ name: 'quote', params: { number: quote.number } })
}
</script>

<template>
  <Container>
    <Boxes>
      <Box :size="100">
        <h1 class="mb-0">Quotes</h1>
        <p class="light-grey-text mt-0">
          Quotations composed from the library’s blocks: each block is copied in, so editing the library never changes one already made.
          Print one to save it as a PDF.
        </p>
        <p class="m-0 flex flex-wrap align-items-center gap-05">
          <Button size="S" class="m-0" hard @click="creating = true">+ New quotation</Button>
          <RouterLink :to="{ name: 'quote-library' }" class="btn-invert S m-0">Library</RouterLink>
        </p>
      </Box>

      <Box :size="100" v-if="loading"><LoadingBox dark/></Box>
      <Box :size="100" v-else-if="error"><p class="danger-box">{{ error }}</p></Box>
      <Box :size="100" v-else-if="!quotes.length"><p class="muted-text m-0">No quotation yet.</p></Box>
      <Box :size="100" v-else class="wrap-anywhere">
        <table class="data-table S">
          <thead>
            <tr><th class="grey-text dark-grey-border">Number</th><th class="grey-text dark-grey-border">Date</th><th class="grey-text dark-grey-border">Client</th><th class="grey-text dark-grey-border">Title</th><th class="right grey-text dark-grey-border">Total</th><th class="grey-text dark-grey-border">Status</th></tr>
          </thead>
          <tbody>
            <tr v-for="q in quotes" :key="q.id">
              <td class="nowrap dark-grey-border">
                <RouterLink :to="{ name: 'quote', params: { number: q.number } }" class="white-text underline bold">{{ q.number }}</RouterLink>
              </td>
              <td class="nowrap white-text dark-grey-border">{{ formatDate(q.date) }}</td>
              <td class="white-text dark-grey-border">{{ q.client_name || '–' }}</td>
              <td class="white-text dark-grey-border">{{ q.title }}</td>
              <td class="right nowrap white-text dark-grey-border">
                {{ euro(q.totals.counted.total) }}
                <div v-if="Number(q.totals.counted.month)" class="XS light-grey-text">+ {{ euro(q.totals.counted.month, 'month') }}</div>
              </td>
              <td class="nowrap dark-grey-border"><span :class="[STATUS_BOX[q.status], 'XS m-0']">{{ STATUS_LABEL[q.status] }}</span></td>
            </tr>
          </tbody>
        </table>
      </Box>
    </Boxes>
    <QuoteForm :visible="creating" @close="creating = false" @saved="created"/>
  </Container>
</template>

<style scoped>
.nowrap {
  white-space: nowrap;
}
</style>
