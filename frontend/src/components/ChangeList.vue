<script setup>
// The change log (writes made through the Claude connector): who changed what, and each field's
// value before and after, to put a wrong one back by hand with the forms.
import { formatDateTime } from '@/utils/format'

defineProps({
  changes: { type: Array, required: true },
  showProject: { type: Boolean, default: true },
})

const LONG = 80

function show(value) {
  if (value === null || value === undefined || value === '') return '–'
  if (Array.isArray(value)) return value.length ? value.join(', ') : '–'
  if (typeof value === 'boolean') return value ? 'yes' : 'no'
  return String(value)
}

// Long text (notes) is cut in the table; the whole value is in the tooltip.
const short = value => (show(value).length > LONG ? `${show(value).slice(0, LONG)}…` : show(value))
</script>

<template>
  <table class="data-table S change-table">
    <tbody>
      <tr v-for="c in changes" :key="c.id">
        <td class="nowrap">
          {{ formatDateTime(c.at) }}
          <div class="XS grey-text">{{ c.username || 'someone' }}<template v-if="c.source !== 'connector'"> · {{ c.source }}</template></div>
        </td>
        <td>
          <span :class="[c.action === 'created' ? 'success-bg' : 'info-bg', 'flag border-0 p-05 me-05']">{{ c.action_label.toLowerCase() }}</span>
          <template v-if="showProject">
            <RouterLink v-if="c.project" :to="{ name: 'project', params: { slug: c.project.slug } }" class="project-text">{{ c.project.name }}</RouterLink>
            <RouterLink v-else-if="c.platform" :to="{ name: 'platform', params: { slug: c.platform.slug } }" class="platform-text">{{ c.platform.name }}</RouterLink>
            <span v-else>{{ c.project_name }}</span>
          </template>
          <span v-if="c.target !== 'project'" class="light-grey-text"><template v-if="showProject">&nbsp;&nbsp;·&nbsp;&nbsp;</template>{{ c.target_label.toLowerCase() }} {{ c.label }}</span>
          <span v-else-if="!showProject" class="light-grey-text">the project</span>
          <ul class="change-fields XS">
            <li v-for="f in c.fields" :key="f.field">
              <span class="grey-text">{{ f.field }}:</span>
              <template v-if="f.before !== null">
                <span class="light-grey-text strike" :title="show(f.before)">{{ short(f.before) }}</span>
                <span class="grey-text"> → </span>
              </template>
              <span class="white-text" :title="show(f.after)">{{ short(f.after) }}</span>
            </li>
          </ul>
        </td>
      </tr>
    </tbody>
  </table>
</template>

<style scoped>
.change-fields {
  list-style: none;
  padding: 0;
  margin: .5em 0 0;
}
.change-fields li {
  margin: 0;
  overflow-wrap: anywhere;
}
.strike {
  text-decoration: line-through;
}
.nowrap {
  white-space: nowrap;
}
/* The Status page's tables. */
.change-table tbody tr td {
  color: var(--white);
  background-color: var(--false-black);
  border-bottom: 2px solid var(--black);
  padding: var(--padding);
  vertical-align: top;
}
</style>
