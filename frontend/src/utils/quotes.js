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
