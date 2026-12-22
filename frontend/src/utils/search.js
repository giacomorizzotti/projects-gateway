// The search behind Ctrl+K: everything the gateway knows, as entries, and how they rank.
//
// It's all in the browser already (the catalog store and the status, plus the standards, the
// backups and the docs of projects and platforms, read when the palette opens), so it searches as you type, with
// no requests.
//
// An entry: { key, kind, label, detail, badge, to, filter, fields: [{ label, text, context }] }.
// fields[0] is its name. Every word typed must be found in some field; accents and case don't
// count. A match in the name ranks first: at its start, then at a word's start, then inside.
// A match elsewhere shows where it was, with the text around it. A `context` field (the
// project an environment belongs to) helps a match but can't make one alone: "shop" lists
// the Rental shop project, not each of its environments, while "shop prod" finds its PROD.

export const fold = text => String(text ?? '').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()

export const KINDS = [
  { key: 'attention', label: 'Needs attention' },
  { key: 'project', label: 'Projects' },
  { key: 'environment', label: 'Environments' },
  { key: 'platform', label: 'Platforms' },
  { key: 'repository', label: 'Repositories' },
  { key: 'service', label: 'Services' },
  { key: 'domain', label: 'Domains' },
  { key: 'technology', label: 'Technologies' },
  { key: 'client', label: 'Clients' },
  { key: 'standard', label: 'Standards' },
  { key: 'doc', label: 'Docs' },
  { key: 'backup', label: 'Backups' },
  { key: 'page', label: 'Pages' },
]
const KIND_ORDER = Object.fromEntries(KINDS.map((k, i) => [k.key, i]))
const KIND_LABEL = Object.fromEntries(KINDS.map(k => [k.key, k.label]))

// The pages, with the words that should find them.
const PAGES = [
  { name: 'dashboard', label: 'Dashboard', words: 'home projects cards tree' },
  { name: 'status', label: 'Status', words: 'needs attention health checks history changes' },
  { name: 'platforms', label: 'Platforms', words: 'servers hosting' },
  { name: 'domains', label: 'Domains', words: 'registrar dns expiry' },
  { name: 'repositories', label: 'Repositories', words: 'git github' },
  { name: 'services', label: 'Services', words: 'accounts' },
  { name: 'standards', label: 'Standards', words: 'coding rules claude' },
  { name: 'backups', label: 'Backups', words: 'jobs runs targets' },
  { name: 'settings', label: 'Settings', words: 'groups clients technologies categories platform kinds hostings' },
]

const field = (label, text, context = false) => ({ label, text: Array.isArray(text) ? text.join(' ') : (text ?? ''), context })
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`

/** Every searchable thing, from what the stores hold. */
export function buildEntries({ catalog, attention = [], standards = [], backups = [], docs = [] }) {
  const out = []
  const add = entry => out.push({ ...entry, folded: entry.fields.map(f => fold(f.text)) })

  for (const page of PAGES) {
    add({ key: `page-${page.name}`, kind: 'page', label: page.label, to: { name: page.name },
          fields: [field('name', page.label), field('page', page.words)] })
  }

  for (const p of catalog.projects) {
    const to = { name: 'project', params: { slug: p.slug } }
    add({ key: `project-${p.id}`, kind: 'project', label: p.name, to,
          detail: [p.client_name, p.group_label].filter(Boolean).join(' · '),
          badge: p.status === 'active' ? '' : p.status_label,
          fields: [field('name', p.name), field('slug', p.slug), field('description', p.description),
                   field('client', p.client_name), field('technology', p.technology_names), field('notes', p.notes)] })
    for (const e of p.environments) {
      add({ key: `environment-${e.id}`, kind: 'environment', label: `${p.name} · ${e.name}`, to,
            detail: e.urls[0] || e.path, badge: e.planned ? 'planned' : '',
            fields: [field('name', e.name), field('URL', e.urls), field('path', e.path), field('branch', e.branch),
                     field('runtime', e.runtime), field('deploy', e.deploy), field('notes', e.notes),
                     field('project', p.name, true), field('platform', e.platform_detail?.name, true)] })
    }
  }

  for (const pl of catalog.platforms) {
    add({ key: `platform-${pl.id}`, kind: 'platform', label: pl.name, to: { name: 'platform', params: { slug: pl.slug } },
          detail: [pl.kind_label, pl.provider].filter(Boolean).join(' · '),
          fields: [field('name', pl.name), field('slug', pl.slug), field('provider', pl.provider), field('location', pl.location),
                   field('address', pl.public_ips), field('dynamic DNS', pl.dynamic_dns), field('hostname', pl.hostnames),
                   field('OS', pl.os), field('notes', pl.notes), field('cleanup', pl.cleanup_notes), field('kind', pl.kind_label, true)] })
  }

  for (const r of catalog.repositories) {
    const only = r.project_details.length === 1 ? r.project_details[0] : null
    add({ key: `repository-${r.id}`, kind: 'repository', label: r.name,
          to: only ? { name: 'project', params: { slug: only.slug } } : { name: 'repositories', hash: `#${r.slug}` },
          detail: [r.hosting_label, r.project_details.map(p => p.name).join(', ')].filter(Boolean).join(' · '),
          badge: r.status === 'active' ? '' : r.status,
          fields: [field('name', r.name), field('remote', r.remote_url), field('path', r.local_path),
                   field('description', r.github_description), field('notes', r.notes), field('language', r.language),
                   field('project', r.project_details.map(p => p.name), true)] })
  }

  for (const s of catalog.services) {
    add({ key: `service-${s.id}`, kind: 'service', label: s.name, to: { name: 'services', hash: `#${s.slug}` },
          detail: s.kind,
          fields: [field('name', s.name), field('kind', s.kind), field('link', s.url), field('account', s.account),
                   field('notes', s.notes), field('used by', s.project_details.map(p => p.name), true)] })
  }

  for (const d of catalog.domains) {
    add({ key: `domain-${d.id}`, kind: 'domain', label: d.name, to: { name: 'domains', hash: `#${d.name}` },
          detail: [d.registrar_service_details?.name || d.registrar, d.expires_on && `expires ${d.expires_on}`].filter(Boolean).join(' · '),
          fields: [field('name', d.name), field('registrar', d.registrar), field('DNS', d.dns_provider),
                   field('client', d.client_name), field('notes', d.notes)] })
  }

  // Technologies and clients open the dashboard filtered by them.
  for (const t of catalog.technologies) {
    add({ key: `technology-${t.id}`, kind: 'technology', label: t.name, to: { name: 'dashboard' }, filter: t.name,
          detail: plural(t.project_count ?? 0, 'project', 'projects'), fields: [field('name', t.name)] })
  }
  for (const c of catalog.clients) {
    add({ key: `client-${c.id}`, kind: 'client', label: c.name, to: { name: 'dashboard' }, filter: c.name,
          detail: plural(c.project_count ?? 0, 'project', 'projects'), fields: [field('name', c.name)] })
  }

  for (const s of standards) {
    add({ key: `standard-${s.id}`, kind: 'standard', label: s.title, to: { name: 'standards', hash: `#${s.slug}` },
          detail: s.summary, fields: [field('name', s.title), field('summary', s.summary), field('text', s.body)] })
  }

  for (const d of docs) {
    const kind = d.platform_detail ? 'platform' : 'project'
    const owner = d.platform_detail || d.project_detail
    add({ key: `doc-${d.id}`, kind: 'doc', label: d.title,
          to: { name: `${kind}-doc`, params: { slug: owner.slug, doc: d.slug } }, detail: owner.name,
          fields: [field('name', d.title), field('text', d.body), field(kind, owner.name, true)] })
  }

  for (const j of backups) {
    add({ key: `backup-${j.id}`, kind: 'backup', label: j.name, to: { name: 'backups', hash: `#${j.slug}` },
          detail: [j.kind_label, j.platform_detail?.name].filter(Boolean).join(' · '),
          badge: j.problem ? j.problem.severity : '',
          fields: [field('name', j.name), field('source', j.source), field('folder', j.folder),
                   field('project', j.project_detail?.name, true), field('platform', j.platform_detail?.name, true)] })
  }

  for (const item of attention) {
    add({ key: `attention-${item.key}`, kind: 'attention', label: item.title, detail: item.detail, badge: item.severity,
          to: attentionLink(item), fields: [field('name', item.title), field('detail', item.detail),
                                            field('project', item.project?.name, true)] })
  }
  return out
}

function attentionLink(item) {
  if (item.project) return { name: 'project', params: { slug: item.project.slug } }
  if (item.platform) return { name: 'platform', params: { slug: item.platform.slug } }
  return { name: item.page || 'status' }
}

// 0-2 in the name (its start, a word's start, inside), 3-4 elsewhere; -1 not found.
function rank(text, word, isName) {
  const at = text.indexOf(word)
  if (at < 0) return -1
  const wordStart = at === 0 || !/[\p{L}\p{N}]/u.test(text[at - 1])
  if (isName) return at === 0 ? 0 : wordStart ? 1 : 2
  return wordStart ? 3 : 4
}

const SNIPPET = 80

function snippet(text, word) {
  const line = text.replace(/\s+/g, ' ').trim()
  if (line.length <= SNIPPET) return line
  const at = Math.max(fold(line).indexOf(word), 0)
  const start = Math.max(0, Math.min(at - 25, line.length - SNIPPET))
  return (start > 0 ? '…' : '') + line.slice(start, start + SNIPPET).trim() + (start + SNIPPET < line.length ? '…' : '')
}

/**
 * The entries matching `query`, as CommandPalette's groups: the group holding the best match
 * first, each with its best `perGroup` items.
 */
export function search(entries, query, { perGroup = 6 } = {}) {
  const words = fold(query).split(/\s+/).filter(Boolean)
  if (!words.length) return []
  const whole = words.join(' ')
  const hits = []
  for (const entry of entries) {
    let score = 0
    let own = false
    let where = null
    let found = true
    for (const word of words) {
      let best = null
      entry.folded.forEach((text, i) => {
        if (!text) return
        const r = rank(text, word, i === 0)
        if (r >= 0 && (best === null || r < best.r)) best = { r, i }
      })
      if (best === null) { found = false; break }
      score += best.r
      if (!entry.fields[best.i].context) own = true
      if (best.i > 0 && !where && !entry.fields[best.i].context) where = { i: best.i, word }
    }
    if (!found || !own) continue
    if (entry.folded[0] === whole) score -= 1           // the exact name
    const f = where && entry.fields[where.i]
    hits.push({ entry, score, detail: f ? `${f.label}: ${snippet(f.text, where.word)}` : entry.detail })
  }

  const byKind = {}
  for (const hit of hits) (byKind[hit.entry.kind] ||= []).push(hit)
  return Object.entries(byKind)
    .map(([kind, list]) => {
      list.sort((a, b) => a.score - b.score || a.entry.label.length - b.entry.label.length
                          || a.entry.label.localeCompare(b.entry.label))
      return { key: kind, label: KIND_LABEL[kind], total: list.length, best: list[0].score,
               items: list.slice(0, perGroup).map(hit => item(hit.entry, hit.detail)) }
    })
    .sort((a, b) => a.best - b.best || KIND_ORDER[a.key] - KIND_ORDER[b.key])
}

/** What the palette lists before anything is typed: what needs attention (no info), and the pages. */
export function startingGroups(entries) {
  return ['attention', 'page']
    .map(kind => ({ key: kind, label: KIND_LABEL[kind],
                    items: entries.filter(e => e.kind === kind && e.badge !== 'info').map(e => item(e)) }))
    .filter(g => g.items.length)
}

function item(entry, detail = entry.detail) {
  return { key: entry.key, label: entry.label, detail, badge: entry.badge, to: entry.to, filter: entry.filter }
}
