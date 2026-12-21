<script setup>
// A quotation as the client receives it: the document alone, laid out for A4, in Italian. The
// browser's Print saves it as a PDF. The route is "bare" (App.vue shows no header or menu), and
// the colours are fixed: a printed page looks the same whatever the app's theme.
import { computed, ref, watch } from 'vue'
import MarkdownText from '@/mini/components/MarkdownText.vue'
import { api } from '@/api'
import { anyHours, euro, hours, ownHeading, priceRows, textGroups } from '@/utils/quotes'

const props = defineProps({
  number: { type: String, required: true },
})

const quote = ref(null)
const error = ref('')
watch(() => props.number, async () => {
  try {
    quote.value = await api(`quotes/${props.number}/`)
    document.title = `${quote.value.number} ${quote.value.title}`
  } catch (e) {
    error.value = e.status === 404 ? `There’s no quotation ${props.number}.` : (e.message || 'Could not load the quotation.')
  }
}, { immediate: true })

const groups = computed(() => (quote.value ? textGroups(quote.value.items) : []))
const prices = computed(() => (quote.value ? priceRows(quote.value.items) : []))
const withHours = computed(() => (quote.value ? anyHours(quote.value.items) : false))
const columns = computed(() => (withHours.value ? 4 : 3))
const it = amount => euro(amount, 'once', 'it')
const itUnit = (amount, unit) => euro(amount, unit, 'it')
// 2026-03-02 → 02/03/2026, as written: no time zone can move it.
const date = computed(() => (quote.value ? quote.value.date.split('-').reverse().join('/') : ''))
const totals = computed(() => quote.value?.totals)
const print = () => window.print()
const hasOptional = computed(() => totals.value && (Number(totals.value.optional.total) || Number(totals.value.optional.month)))
</script>

<template>
  <div class="quote-print">
    <p class="print-toolbar">
      <RouterLink v-if="quote" :to="{ name: 'quote', params: { number } }">← {{ number }}</RouterLink>
      <button type="button" @click="print">Print / Save as PDF</button>
    </p>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-else-if="!quote">…</p>

    <article v-else>
      <header>
        <h1>{{ quote.title }}</h1>
        <p class="quote-number">Preventivo {{ quote.number }} · {{ date }}</p>
      </header>

      <section v-if="quote.billing" class="client">
        <h3>Cliente</h3>
        <MarkdownText :text="quote.billing" :markdown="true"/>
      </section>
      <MarkdownText v-if="quote.intro" :text="quote.intro" :markdown="true" class="intro"/>

      <section v-for="g in groups" :key="g.name">
        <h2>{{ g.name }}</h2>
        <div v-for="item in g.items" :key="item.id" class="quote-item">
          <h3 v-if="ownHeading(g, item)">{{ item.title }}<span v-if="item.state === 'optional'" class="optional"> (opzionale)</span></h3>
          <MarkdownText v-if="item.body" :text="item.body" :markdown="true"/>
          <p v-if="item.detail" class="detail"><strong>Dettagli:</strong> {{ item.detail }}</p>
        </div>
      </section>

      <section class="page-break">
        <h2>Preventivo economico</h2>
        <h3>Dettaglio lavorazioni</h3>
        <table class="prices">
          <thead>
            <tr>
              <th>Lavorazione</th>
              <th v-if="withHours" class="num">Ore</th>
              <th>Dettaglio</th>
              <th class="num">Importo</th>
            </tr>
          </thead>
          <tbody v-for="s in prices" :key="s.heading">
            <tr class="heading"><th :colspan="columns">{{ s.heading }}</th></tr>
            <tr v-for="(l, li) in s.lines" :key="li" :class="{ optional: l.optional }">
              <td>{{ l.label }}<span v-if="l.optional"> (opzionale)</span></td>
              <td v-if="withHours" class="num">{{ hours(l.hours) || '-' }}</td>
              <td>{{ l.detail }}</td>
              <td class="num">{{ itUnit(l.amount, l.unit) }}</td>
            </tr>
          </tbody>
          <tfoot>
            <tr class="total">
              <th :colspan="columns - 1">TOTALE</th>
              <td class="num">{{ it(totals.counted.total) }}</td>
            </tr>
            <tr v-if="Number(totals.counted.month)">
              <td :colspan="columns - 1">Canoni mensili, non inclusi nel totale</td>
              <td class="num">{{ itUnit(totals.counted.month, 'month') }}</td>
            </tr>
            <tr v-if="hasOptional" class="optional">
              <td :colspan="columns - 1">Voci opzionali, non incluse nel totale</td>
              <td class="num">
                {{ it(totals.optional.total) }}<template v-if="Number(totals.optional.month)"><br>+ {{ itUnit(totals.optional.month, 'month') }}</template>
              </td>
            </tr>
          </tfoot>
        </table>
        <MarkdownText v-if="quote.tax_note" :text="quote.tax_note" :markdown="true" class="small"/>

        <h3>Validità</h3>
        <p>Validità del preventivo: {{ quote.validity_days }} gg dalla data del preventivo.</p>
        <template v-if="quote.payment_terms">
          <h3>Modalità di pagamento</h3>
          <MarkdownText :text="quote.payment_terms" :markdown="true"/>
        </template>

        <footer>
          <p>{{ date }}</p>
          <MarkdownText v-if="quote.issuer" :text="quote.issuer" :markdown="true"/>
        </footer>
      </section>
    </article>
  </div>
</template>

<style>
/* Not scoped: the rules must reach into MarkdownText's own elements, and win over main.scss's
   white text for the dark app. Everything is under .quote-print, so nothing leaks out. */
@page {
  size: A4;
  margin: 18mm 16mm;
}
.quote-print {
  background: #fff;
  min-height: 100vh;
  max-width: 190mm;
  margin: 0 auto;
  padding: 12mm 10mm;
  font-size: 11pt;
  line-height: 1.45;
}
.quote-print,
.quote-print :is(h1, h2, h3, h4, h5, h6, p, li, td, th, strong, span, a) {
  color: #1a1a1a;
}
.quote-print h1 {
  font-size: 22pt;
  margin: 0 0 2mm;
}
.quote-print h2 {
  font-size: 15pt;
  margin: 8mm 0 3mm;
  border-bottom: 1px solid #999;
  padding-bottom: 1mm;
}
.quote-print h3 {
  font-size: 12pt;
  margin: 6mm 0 1.5mm;
}
.quote-print p {
  margin: 0 0 2.5mm;
}
/* mini gives a heading that opens its box no top margin (!important), and here every section
   and every item opens with one: the space above them goes on the section and the item. */
.quote-print section {
  margin-top: 10mm;
}
.quote-print .quote-item + .quote-item {
  margin-top: 6mm;
}
.quote-print .client, .quote-print .intro {
  margin-bottom: 8mm;
}
.quote-print .quote-number {
  color: #555;
  margin: 0 0 6mm;
}
/* "Dettagli" says what this quotation includes: a tinted box with a dark edge, apart from the text
   and from the notes. print-color-adjust keeps its fill on paper (browsers drop backgrounds). */
.quote-print .detail {
  margin-top: 3mm;
  padding: 2mm 3mm;
  background: #eef0f5;
  border-left: 3px solid #1a1a1a;
  -webkit-print-color-adjust: exact;
  print-color-adjust: exact;
}
/* A block's notes ("> " in its Markdown) are asides, not quotations: mini's blockquote is a pull
   quote, with wide padding and large quotation marks. */
.quote-print blockquote {
  margin: 2mm 0;
  padding: 0.5mm 0 0.5mm 4mm;
  border-left: 2px solid #bbb;
}
.quote-print blockquote::before,
.quote-print blockquote::after {
  content: none;
}
.quote-print blockquote :is(p, li, strong, em, a) {
  color: #444;
}
.quote-print blockquote p {
  margin: 0;
}
.quote-print .optional,
.quote-print .optional :is(td, span) {
  color: #555;
  font-style: italic;
}
.quote-print .prices {
  width: 100%;
  border-collapse: collapse;
  font-size: 10pt;
  margin: 2mm 0 3mm;
}
.quote-print .prices :is(th, td) {
  text-align: left;
  vertical-align: top;
  padding: 1.5mm 2mm;
  border-bottom: 1px solid #ccc;
}
.quote-print .prices .heading th {
  background: #eee;
  font-weight: 700;
}
.quote-print .prices .num {
  text-align: right;
  white-space: nowrap;
}
.quote-print .prices .total :is(th, td) {
  font-weight: 700;
  border-top: 2px solid #1a1a1a;
}
.quote-print .small {
  font-size: 9pt;
}
.quote-print footer {
  margin-top: 10mm;
}
.quote-print .print-toolbar {
  display: flex;
  gap: 1rem;
  align-items: center;
}
@media print {
  body {
    background: #fff !important;
  }
  .quote-print {
    padding: 0;
    max-width: none;
  }
  .quote-print .print-toolbar {
    display: none;
  }
  .quote-print .page-break {
    break-before: page;
  }
  .quote-print .quote-item,
  .quote-print .prices tr {
    break-inside: avoid;
  }
}
</style>
