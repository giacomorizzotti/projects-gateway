// Docs (a project's or a platform's) as .md files, in (upload) and out (download).
import { ApiError } from '@/api'

export const MAX_DOC_CHARS = 200_000          // as the backend (projectdocs.models.MAX_BODY)

/** A .md file as a doc: its first "# heading" is the title, else the file's name. */
export async function docFromFile(file) {
  const body = await file.text()
  if (body.length > MAX_DOC_CHARS) throw new Error(`too long (over ${MAX_DOC_CHARS.toLocaleString()} characters)`)
  const heading = body.match(/^#[ \t]+(.+?)[ \t#]*$/m)
  const title = (heading ? heading[1] : file.name.replace(/\.(md|markdown|txt)$/i, '')).trim().slice(0, 120)
  return { title: title || 'Untitled', body }
}

/** The doc's text, saved as <slug>.md. */
export function downloadMarkdown(doc) {
  const url = URL.createObjectURL(new Blob([doc.body], { type: 'text/markdown;charset=utf-8' }))
  const link = Object.assign(document.createElement('a'), { href: url, download: `${doc.slug}.md` })
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

/** What a refused request said, field messages included. */
export function errorText(e) {
  if (e instanceof ApiError && e.data && typeof e.data === 'object' && !e.data.detail) {
    const messages = Object.values(e.data).flat().filter(m => typeof m === 'string')
    if (messages.length) return messages.join(' ')
  }
  return e.message || 'It didn’t work.'
}
