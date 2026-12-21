<script setup>
// The quotations' library: the groups (the text's sections, in order), their blocks with default
// price lines, and the defaults every new quotation copies. A quotation copies the blocks it
// uses, so nothing here changes one already made.
import { computed, onMounted, ref } from 'vue'
import { NavArrowDown, NavArrowUp } from '@iconoir/vue'
import Container from '@/mini/components/Container.vue'
import Boxes from '@/mini/components/Boxes.vue'
import Box from '@/mini/components/Box.vue'
import Button from '@/mini/components/Button.vue'
import LoadingBox from '@/mini/components/LoadingBox.vue'
import MarkdownText from '@/mini/components/MarkdownText.vue'
import EditButton from '@/components/EditButton.vue'
import ListItemForm from '@/components/forms/ListItemForm.vue'
import QuoteBlockForm from '@/components/forms/QuoteBlockForm.vue'
import QuoteSettingsForm from '@/components/forms/QuoteSettingsForm.vue'
import { api } from '@/api'
import { useCatalogStore } from '@/stores/catalog'
import { euro } from '@/utils/quotes'

const catalog = useCatalogStore()
const groups = ref([])
const blocks = ref([])
const settings = ref(null)
const loading = ref(true)
const error = ref('')

async function load() {
  try {
    ;[groups.value, blocks.value, settings.value] = await Promise.all([
      api('quote-groups/'), api('quote-blocks/'), api('quote-settings/')])
    error.value = ''
  } catch (e) {
    error.value = e.message || 'Could not load the library.'
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  catalog.load()
  load()
})

const blocksOf = computed(() => Object.fromEntries(groups.value.map(g => [g.id, blocks.value.filter(b => b.group === g.id)])))
const serviceName = id => catalog.services.find(s => s.id === id)?.name

// Up and down, saved at once.
const moving = ref(false)
async function moveGroup(index, delta) {
  const ids = groups.value.map(g => g.id)
  ;[ids[index], ids[index + delta]] = [ids[index + delta], ids[index]]
  moving.value = true
  try {
    groups.value = await api('quote-groups/reorder/', { method: 'POST', body: { ids } })
    blocks.value = await api('quote-blocks/')
  } catch (e) {
    error.value = e.message
  } finally {
    moving.value = false
  }
}
async function moveBlock(group, index, delta) {
  const own = blocksOf.value[group.id].map(b => b.id)
  ;[own[index], own[index + delta]] = [own[index + delta], own[index]]
  // Every block's id: the others keep their places.
  const ids = groups.value.flatMap(g => (g.id === group.id ? own : blocksOf.value[g.id].map(b => b.id)))
  moving.value = true
  try {
    blocks.value = await api('quote-blocks/reorder/', { method: 'POST', body: { ids } })
  } catch (e) {
    error.value = e.message
  } finally {
    moving.value = false
  }
}

// null = closed; { block } to edit, { group } for a new block in that group.
const editingBlock = ref(null)
// null = closed; { group } to edit, {} for a new one.
const editingGroup = ref(null)
const editingSettings = ref(false)
async function saved() {
  editingBlock.value = null
  editingGroup.value = null
  editingSettings.value = false
  await load()
}

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`
const GROUP_FIELDS = [{ key: 'name', label: 'Name' }]
const groupDelete = g => (g.block_count ? '' : `Delete the group ${g.name}? It has no blocks.`)
const groupHint = g => (g.block_count ? `${plural(g.block_count, 'block is', 'blocks are')} in it: move or delete them to delete it.` : '')
</script>

<template>
  <Container>
    <Boxes>
      <Box :size="100">
        <p class="S m-0"><RouterLink :to="{ name: 'quotes' }" class="light-grey-text underline">Quotes</RouterLink></p>
        <h1 class="mt-0 mb-0">Library</h1>
        <p class="light-grey-text mt-0">
          The blocks quotations are made of, by group, each with its default price lines. A quotation copies a block when it adds it:
          editing one here never changes a quotation already made.
        </p>
        <p class="m-0 flex flex-wrap align-items-center gap-05">
          <Button size="S" class="m-0" hard :disabled="loading || !groups.length" @click="editingBlock = { group: groups[0] }">+ New block</Button>
          <Button size="S" invert class="m-0" :disabled="loading" @click="editingGroup = {}">+ New group</Button>
          <Button size="S" invert class="m-0" :disabled="loading" @click="editingSettings = true">Defaults</Button>
        </p>
      </Box>

      <Box :size="100" v-if="loading"><LoadingBox dark/></Box>
      <Box :size="100" v-else-if="error"><p class="danger-box">{{ error }}</p></Box>

      <template v-else>
        <Box :size="100" class="wrap-anywhere">
          <div class="fb-bg p-2">
            <div class="flex justify-content-between align-items-start">
              <h3 class="m-0">Defaults for a new quotation</h3>
              <EditButton label="Edit the defaults" class="ms-05" @click="editingSettings = true"/>
            </div>
            <p class="S light-grey-text">
              Valid for {{ settings.validity_days }} days. The issuer is typed in each quotation.
            </p>
            <h4 class="S grey-text mb-025">Payment terms</h4>
            <MarkdownText v-if="settings.payment_terms" :text="settings.payment_terms" :markdown="true" class="S"/>
            <p v-else class="S muted-text m-0">None.</p>
            <h4 class="S grey-text mb-025">Tax note</h4>
            <MarkdownText v-if="settings.tax_note" :text="settings.tax_note" :markdown="true" class="S"/>
            <p v-else class="S muted-text m-0">None.</p>
          </div>
        </Box>

        <Box v-if="!groups.length" :size="100"><p class="muted-text m-0">No group yet: add one, then its blocks.</p></Box>

        <Box v-for="(g, gi) in groups" :key="g.id" :size="100" class="wrap-anywhere">
          <div class="fb-bg p-2">
            <div class="flex justify-content-between align-items-center gap-05">
              <h2 class="m-0">{{ g.name }}</h2>
              <span class="flex align-items-center gap-025">
                <Button size="XS" invert class="m-0" :disabled="moving || gi === 0" :aria-label="`Move ${g.name} up`" @click="moveGroup(gi, -1)">
                  <NavArrowUp width="14" height="14" aria-hidden="true"/>
                </Button>
                <Button size="XS" invert class="m-0" :disabled="moving || gi === groups.length - 1" :aria-label="`Move ${g.name} down`" @click="moveGroup(gi, 1)">
                  <NavArrowDown width="14" height="14" aria-hidden="true"/>
                </Button>
                <EditButton :label="`Edit the group ${g.name}`" class="ms-05" @click="editingGroup = { group: g }"/>
              </span>
            </div>
            <p v-if="!blocksOf[g.id].length" class="S muted-text">No block yet.</p>
            <div v-for="(b, bi) in blocksOf[g.id]" :key="b.id" class="block-row mt-1 pt-1">
              <div class="flex justify-content-between align-items-start gap-05">
                <div>
                  <h3 class="m-0">{{ b.title }}</h3>
                  <p class="XS m-0 mt-025 flex flex-wrap gap-05 align-items-center">
                    <span v-if="b.always" class="success-box XS m-0">always</span>
                    <span v-if="b.service" class="service-box XS m-0">{{ serviceName(b.service) }}</span>
                    <span v-if="b.price_heading" class="muted-text">priced under “{{ b.price_heading }}”</span>
                  </p>
                </div>
                <span class="flex align-items-center gap-025">
                  <Button size="XS" invert class="m-0" :disabled="moving || bi === 0" :aria-label="`Move ${b.title} up`" @click="moveBlock(g, bi, -1)">
                    <NavArrowUp width="14" height="14" aria-hidden="true"/>
                  </Button>
                  <Button size="XS" invert class="m-0" :disabled="moving || bi === blocksOf[g.id].length - 1" :aria-label="`Move ${b.title} down`" @click="moveBlock(g, bi, 1)">
                    <NavArrowDown width="14" height="14" aria-hidden="true"/>
                  </Button>
                  <EditButton :label="`Edit ${b.title}`" class="ms-05" @click="editingBlock = { block: b }"/>
                </span>
              </div>
              <MarkdownText v-if="b.body" :text="b.body" :markdown="true" class="S mt-05"/>
              <p v-if="b.detail_included" class="S m-0"><span class="grey-text">Dettagli (included):</span> {{ b.detail_included }}</p>
              <p v-if="b.detail_declined" class="S m-0"><span class="grey-text">Dettagli (declined):</span> {{ b.detail_declined }}</p>
              <table v-if="b.lines.length" class="data-table XS mt-05">
                <tbody>
                  <tr v-for="(l, li) in b.lines" :key="li">
                    <td class="white-text dark-grey-border">{{ l.label }}<div v-if="l.detail" class="light-grey-text">{{ l.detail }}</div></td>
                    <td class="nowrap light-grey-text dark-grey-border">{{ l.when === 'declined' ? 'when declined' : l.when === 'both' ? 'either way' : '' }}</td>
                    <td class="right nowrap white-text dark-grey-border">{{ euro(l.amount, l.unit) }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <Button size="S" invert class="m-0 mt-1" @click="editingBlock = { group: g }">+ Block in {{ g.name }}</Button>
          </div>
        </Box>
      </template>
    </Boxes>

    <QuoteBlockForm :visible="!!editingBlock" :block="editingBlock?.block || null" :groups="groups"
                    :group="editingBlock?.group?.id ?? null" @close="editingBlock = null" @saved="saved"/>
    <ListItemForm :visible="!!editingGroup" endpoint="quote-groups/" noun="group" :item="editingGroup?.group || null"
                  :fields="GROUP_FIELDS" :deleteMessage="editingGroup?.group ? groupDelete(editingGroup.group) : ''"
                  :hint="editingGroup?.group ? groupHint(editingGroup.group) : ''" @close="editingGroup = null" @saved="saved"/>
    <QuoteSettingsForm :visible="editingSettings" :settings="settings" @close="editingSettings = false" @saved="saved"/>
  </Container>
</template>

<style scoped>
.nowrap {
  white-space: nowrap;
}
</style>
