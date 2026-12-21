// Quotations: the item states, the units, euro amounts, and the document's two views of the items
// (the text by group, the price table by heading). The printed document is in Italian, like the
// clients who read it; the app around it is in English.

export const STATES = [
  { value: 'included', label: 'Included', help: 'In the text; its lines counted in the total.' },
  { value: 'optional', label: 'Optional', help: 'In the text; its lines shown, never counted.' },
  { value: 'declined', label: 'Declined', help: 'In the text with its “not requested” line.' },
  { value: 'left_out', label: 'Left out', help: 'Not in the document. Its edits are kept.' },
]
export const STATE_LABEL = Object.fromEntries(STATES.map(s => [s.value, s.label]))
export const STATE_BOX = { included: 'success-box', optional: 'info-box', declined: 'light-grey-box', left_out: '' }

export const UNITS = [
  { value: 'once', label: 'One-off' },
  { value: 'year', label: 'Per year' },
  { value: 'month', label: 'Per month' },
]
export const WHENS = [
  { value: 'included', label: 'When included' },
  { value: 'declined', label: 'When declined' },
  { value: 'both', label: 'Either way' },
]

export const QUOTE_STATUSES = [
  { value: 'draft', label: 'Draft', box: 'light-grey-box' },
  { value: 'sent', label: 'Sent', box: 'info-box' },
  { value: 'accepted', label: 'Accepted', box: 'success-box' },
  { value: 'declined', label: 'Declined', box: 'danger-box' },
]
export const STATUS_LABEL = Object.fromEntries(QUOTE_STATUSES.map(s => [s.value, s.label]))
export const STATUS_BOX = Object.fromEntries(QUOTE_STATUSES.map(s => [s.value, s.box]))

const EURO = new Intl.NumberFormat('it-IT', { style: 'currency', currency: 'EUR' })
const UNIT_SUFFIX = { en: { once: '', year: '/year', month: '/month' }, it: { once: '', year: '/anno', month: '/mese' } }

// "1.500,00 €", "50,00 €/anno": Italian figures, the unit in the page's language.
export function euro(amount, unit = 'once', lang = 'en') {
  return EURO.format(Number(amount || 0)) + (UNIT_SUFFIX[lang][unit] || '')
}

// Hours as typed ("6", "1.5" → "6", "1,5").
export function hours(value) {
  if (value === null || value === undefined || value === '') return ''
  return Number(value).toLocaleString('it-IT', { maximumFractionDigits: 1 })
}

// The items in the document (not left out), by group, in their order: [{ name, items }].
export function textGroups(items) {
  const groups = []
  for (const item of items) {
    if (item.state === 'left_out') continue
    let group = groups[groups.length - 1]
    if (!group || group.name !== item.group_name) groups.push(group = { name: item.group_name, items: [] })
    group.items.push(item)
  }
  return groups
}

// A group with one item of the same name ("Credits") shows no second heading for it.
export const ownHeading = (group, item) => !(group.items.length === 1 && item.title.trim().toLowerCase() === group.name.trim().toLowerCase())

// The price table: the shown lines, under their headings (the item's price heading, or its group),
// in the items' order. Optional items' lines are marked: they're never in the total.
export function priceRows(items) {
  const sections = []
  for (const item of items) {
    if (!item.shown_lines?.length) continue
    const heading = item.price_heading || item.group_name
    let section = sections[sections.length - 1]
    if (!section || section.heading !== heading) sections.push(section = { heading, lines: [] })
    for (const line of item.shown_lines) section.lines.push({ ...line, optional: item.state === 'optional' })
  }
  return sections
}

export const anyHours = items => items.some(i => (i.shown_lines || []).some(l => l.hours !== null && l.hours !== ''))

// "2.310,00 €", or with the yearly and monthly parts after it when there are any.
export function totalsText(part, lang = 'en') {
  const recurring = [Number(part.year) && euro(part.year, 'year', lang), Number(part.month) && euro(part.month, 'month', lang)].filter(Boolean)
  return { total: euro(part.total, 'once', lang), recurring }
}

// The lines as the API takes them: an empty hours field is no hours.
export const cleanLines = lines => lines.map(({ label, detail, hours, amount, unit, when }) => ({
  label, detail: detail || '', hours: hours === '' || hours === undefined ? null : hours, amount: amount === '' ? '0' : amount, unit, when,
}))

// The app renders Markdown with single line breaks kept (mini's useMarkdown, breaks: true), so an
// address typed on three lines shows on three. Plain Markdown joins them: end each such line with
// two spaces (a hard break), outside code fences, so another editor shows the same lines.
function hardBreaks(text) {
  const lines = String(text ?? '').split('\n')
  let fence = false
  return lines.map((line, i) => {
    if (/^\s*(```|~~~)/.test(line)) fence = !fence
    const next = lines[i + 1]
    if (fence || next === undefined || !line.trim() || !next.trim() || line.endsWith('  ')) return line
    return `${line}  `
  }).join('\n')
}

// The quotation as a Markdown document: the print view's sections, in its order and with its
// Italian words (keep the two in step), for pasting into another editor or keeping a plain copy.
export function quoteMarkdown(quote) {
  const cell = text => String(text ?? '').replace(/\s*\n\s*/g, ' ').replace(/\|/g, '\\|')
  const it = (amount, unit = 'once') => euro(amount, unit, 'it')
  const date = quote.date.split('-').reverse().join('/')
  const out = [`# ${quote.title}`, `Preventivo ${quote.number} · ${date}`]
  if (quote.billing) out.push('### Cliente', hardBreaks(quote.billing))
  if (quote.intro) out.push(hardBreaks(quote.intro))

  for (const group of textGroups(quote.items)) {
    out.push(`## ${group.name}`)
    for (const item of group.items) {
      if (ownHeading(group, item)) out.push(`### ${item.title}${item.state === 'optional' ? ' (opzionale)' : ''}`)
      if (item.body) out.push(hardBreaks(item.body))
      if (item.detail) out.push(`**Dettagli:** ${item.detail}`)
    }
  }

  const withHours = anyHours(quote.items)
  const row = (label, hrs, detail, amount) => `| ${[label, ...(withHours ? [hrs] : []), detail, amount].join(' | ')} |`
  const table = [
    row('Lavorazione', 'Ore', 'Dettaglio', 'Importo'),
    `|---|${withHours ? '---:|' : ''}---|---:|`,
  ]
  for (const section of priceRows(quote.items)) {
    table.push(row(`**${cell(section.heading)}**`, '', '', ''))
    for (const l of section.lines) {
      table.push(row(cell(l.label) + (l.optional ? ' (opzionale)' : ''), hours(l.hours) || '-', cell(l.detail), it(l.amount, l.unit)))
    }
  }
  const { counted, optional } = quote.totals
  table.push(row('**TOTALE**', '', '', `**${it(counted.total)}**`))
  if (Number(counted.month)) table.push(row('Canoni mensili, non inclusi nel totale', '', '', it(counted.month, 'month')))
  if (Number(optional.total) || Number(optional.month)) {
    const amount = it(optional.total) + (Number(optional.month) ? ` + ${it(optional.month, 'month')}` : '')
    table.push(row('Voci opzionali, non incluse nel totale', '', '', amount))
  }
  out.push('## Preventivo economico', '### Dettaglio lavorazioni', table.join('\n'))
  if (quote.tax_note) out.push(hardBreaks(quote.tax_note))

  out.push('### Validità', `Validità del preventivo: ${quote.validity_days} gg dalla data del preventivo.`)
  if (quote.payment_terms) out.push('### Modalità di pagamento', hardBreaks(quote.payment_terms))
  out.push('---', date)
  if (quote.issuer) out.push(hardBreaks(quote.issuer))
  return out.map(block => block.trim()).filter(Boolean).join('\n\n') + '\n'
}
