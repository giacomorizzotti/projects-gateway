// A link to one item of a list page (/services#pay-demo, from the Ctrl+K search or a project's
// page) opens the page at that item, once the list has loaded, and marks it for a moment.
//
//   useScrollToHash(slug => `service-${slug}`, () => !catalog.loading)
//
// The router leaves the scrolling to the page when there's a hash (router/index.js).
import { nextTick, watch } from 'vue'
import { useRoute } from 'vue-router'

const MARKED_FOR = 2500

export function useScrollToHash(idFor, ready = () => true) {
  const route = useRoute()

  async function go() {
    const key = decodeURIComponent(route.hash.slice(1))
    if (!key || !ready()) return
    await nextTick()
    const el = document.getElementById(idFor(key))
    if (!el) {
      window.scrollTo({ top: 0 })
      return
    }
    el.scrollIntoView({ block: 'start' })
    el.classList.add('is-target')
    setTimeout(() => el.classList.remove('is-target'), MARKED_FOR)
  }

  watch([() => route.hash, () => !!ready()], go, { immediate: true })
}
