<template>
  <section class="kt-v2-edge rounded-lg border p-3 flex flex-col gap-2 text-xs" data-test="workspace-access">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h3 class="font-medium">{{ t("team.accessTitle") }}</h3>
      <select v-model="cli" :aria-label="t('team.accessCli')" :disabled="dirty || saving" :class="FIELD" class="px-2 py-1" data-test="workspace-access-cli">
        <option value="qoder">Qoder CLI</option>
        <option value="cursor">Cursor CLI (Grok)</option>
        <option value="agy">AGY CLI</option>
      </select>
    </div>
    <p v-if="remote" class="text-warm-500">{{ t("team.accessRemote") }}</p>
    <p v-else-if="cli === 'agy'" class="text-warm-600 dark:text-warm-300" data-test="workspace-access-agy">
      {{ t("team.accessAgy") }}
      <code class="break-all">~/.gemini/antigravity-cli/settings.json</code>
    </p>
    <p v-else-if="!directory" class="text-warm-500">{{ t("team.accessChoose") }}</p>
    <p v-else-if="loading" class="text-warm-500">{{ t("team.loading") }}</p>
    <template v-else-if="current">
      <p class="text-warm-600 dark:text-warm-300">
        {{ t("team.accessScope") }} <code class="break-all">{{ current.settings_file }}</code>
      </p>
      <p v-if="!current.trusted" class="text-amber-shadow dark:text-amber-light" data-test="workspace-access-untrusted">{{ t("team.accessTrust") }}</p>
      <div v-if="cli === 'qoder'" class="flex flex-wrap gap-x-5 gap-y-2">
        <label class="flex items-center gap-2">
          <input v-model="edit" type="checkbox" :disabled="saving || !current.trusted" data-test="workspace-access-edit" />
          {{ t("team.accessEdit") }}
        </label>
        <label class="flex items-center gap-2">
          <input v-model="web" type="checkbox" :disabled="saving || !current.trusted" data-test="workspace-access-web" />
          {{ t("team.accessWeb") }}
        </label>
      </div>
      <details class="kt-v2-line border-t pt-2" data-test="workspace-access-rules">
        <summary class="cursor-pointer font-medium">
          {{ t("team.accessRules") }} <span class="font-normal text-warm-500">· {{ ruleCount }}</span>
        </summary>
        <div class="mt-2 flex flex-col gap-2">
          <p class="text-warm-600 dark:text-warm-300">{{ t(cli === "qoder" ? "team.accessQoderOrder" : "team.accessCursorOrder") }}</p>
          <label v-for="key in keys" :key="key" class="flex flex-col gap-1">
            <span class="font-medium">{{ t(`team.accessRule.${key}`) }}</span>
            <textarea v-model="draft[key]" :class="FIELD" class="w-full min-h-16 px-2 py-1 font-mono" rows="2" spellcheck="false" :disabled="saving || !current.trusted" :placeholder="examples[key]" :data-test="`workspace-access-rule-${key}`" />
          </label>
        </div>
      </details>
      <div class="flex flex-wrap items-center gap-2">
        <button type="button" class="kt-v2-edge rounded-md border px-2 py-1 disabled:opacity-45" :disabled="!dirty || saving || !current.trusted" data-test="workspace-access-save" @click="save">
          {{ t(saving ? "team.saving" : "team.accessSave") }}
        </button>
        <button v-if="dirty && !saving" type="button" class="text-iolite" @click="apply(current)">{{ t("team.accessDiscard") }}</button>
        <button v-if="!current.trusted" type="button" class="text-iolite" @click="load">{{ t("team.accessRecheck") }}</button>
        <button v-if="conflict" type="button" class="text-iolite" @click="load">{{ t("team.accessReload") }}</button>
        <span v-if="saved && !dirty" role="status">{{ t("team.accessSaved") }}</span>
      </div>
    </template>
    <a :href="DOCS[cli]" target="_blank" rel="noopener noreferrer" class="w-fit text-iolite dark:text-iolite-light hover:underline">{{ t("team.accessDocs") }}</a>
    <p v-if="error" class="text-coral" role="alert">{{ error }}</p>
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from "vue"
import { getRuntimeScope } from "@/stores/runtimeScope"
import { useI18n } from "@/utils/i18n"
import api from "@/utils/api"

const props = defineProps({
  path: { type: String, default: "" },
  remote: Boolean,
})
const emit = defineEmits(["pending"])
const { t } = useI18n()
const FIELD = "kt-v2-edge kt-v2-panel rounded-md border text-warm-800 dark:text-warm-100 disabled:opacity-60"
const DOCS = {
  qoder: "https://docs.qoder.com/cli/permissions",
  cursor: "https://cursor.com/docs/cli/reference/permissions",
  agy: "https://antigravity.google/docs/cli-permissions",
}
const EXAMPLES = {
  qoder: { allow: "Bash(git status)\nRead(/notes/**)\nEdit(/results/**)", ask: "Edit(/drafts/**)", deny: "Read(*.pem)" },
  cursor: { allow: "Shell(ls)\nWebFetch(arxiv.org)\nRead(notes/**)", deny: "Read(**/*.pem)" },
}
const WEB_TOOLS = ["WebSearch", "WebFetch"]
const cli = ref("qoder")
const directory = computed(() => props.path.trim())
const current = ref(null)
const draft = ref({})
const edit = ref(false)
const loading = ref(false)
const saving = ref(false)
const saved = ref(false)
const error = ref("")
const conflict = ref(false)
let generation = 0
let timer
const keys = computed(() => (cli.value === "qoder" ? ["allow", "ask", "deny"] : ["allow", "deny"]))
const examples = computed(() => EXAMPLES[cli.value])
const normalize = (rules) => rules.map((rule) => rule.trim()).filter(Boolean)
const lists = computed(() => Object.fromEntries(keys.value.map((key) => [key, normalize((draft.value[key] || "").split("\n"))])))
const ruleCount = computed(() => Object.values(lists.value).reduce((count, rules) => count + rules.length, 0))
const changed = computed(() => (current.value ? keys.value.filter((key) => JSON.stringify(lists.value[key]) !== JSON.stringify(normalize(current.value.rules[key]))) : []))
const dirty = computed(() => current.value && (changed.value.length || edit.value !== current.value.edit))
const web = computed({
  get: () => WEB_TOOLS.every((tool) => lists.value.allow.includes(tool)),
  set: (enabled) => {
    const rules = lists.value.allow.filter((rule) => !WEB_TOOLS.includes(rule))
    if (enabled) rules.push(...WEB_TOOLS)
    draft.value.allow = rules.join("\n")
  },
})
watch(
  () => Boolean(dirty.value || saving.value),
  (pending) => emit("pending", pending),
)

function apply(data) {
  current.value = data
  draft.value = Object.fromEntries(keys.value.map((key) => [key, data.rules[key].join("\n")]))
  edit.value = data.edit
}
function fail(err) {
  conflict.value = err.response?.status === 409
  const detail = err.response?.data?.detail
  error.value = typeof detail === "string" ? detail : t("team.accessUnavailable")
}
async function load() {
  if (!directory.value || props.remote || cli.value === "agy") return
  const request = ++generation
  loading.value = true
  error.value = ""
  conflict.value = false
  saved.value = false
  try {
    const { data } = await api.get("/ext/local-cli/workspace-access", { params: { path: directory.value, cli: cli.value } })
    if (request === generation) apply(data)
  } catch (err) {
    if (request === generation) fail(err)
  } finally {
    if (request === generation) loading.value = false
  }
}
async function save() {
  if (!dirty.value || !current.value?.trusted || saving.value) return
  const request = generation
  const body = { path: current.value.path, cli: cli.value }
  if (changed.value.length) {
    body.rules = Object.fromEntries(changed.value.map((key) => [key, lists.value[key]]))
    body.expected_rules = Object.fromEntries(changed.value.map((key) => [key, current.value.rules[key]]))
  }
  if (edit.value !== current.value.edit) body.edit = edit.value
  saving.value = true
  saved.value = false
  error.value = ""
  conflict.value = false
  try {
    const { data } = await api.put("/ext/local-cli/workspace-access", body)
    if (request === generation) {
      apply(data)
      saved.value = true
    }
  } catch (err) {
    if (request === generation) fail(err)
  } finally {
    saving.value = false
  }
}
watch(
  () => [directory.value, props.remote, cli.value, getRuntimeScope()],
  () => {
    generation++
    clearTimeout(timer)
    current.value = null
    saved.value = false
    error.value = ""
    conflict.value = false
    loading.value = Boolean(directory.value && !props.remote && cli.value !== "agy")
    if (loading.value) timer = setTimeout(load, 220)
  },
  { immediate: true },
)
onBeforeUnmount(() => {
  generation++
  clearTimeout(timer)
  emit("pending", false)
})
</script>
