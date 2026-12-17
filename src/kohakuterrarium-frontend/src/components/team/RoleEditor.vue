<template>
  <section class="flex flex-col gap-3 text-sm" data-test="role-editor">
    <h3 class="font-medium text-warm-800 dark:text-warm-100">{{ t("team.title") }}</h3>
    <p class="text-xs text-warm-500">{{ t("team.hint") }}</p>
    <p v-if="loading" class="text-xs text-warm-500">{{ t("team.loading") }}</p>
    <template v-else-if="members.length">
      <label class="flex flex-col gap-1 text-xs"
        >{{ t("team.member") }}
        <select v-model="selected" class="input-field" data-test="role-member" :disabled="saving">
          <option v-for="member in members" :key="member.id" :value="member.id">{{ member.name }}</option>
        </select>
      </label>
      <label class="flex flex-col gap-1 text-xs"
        >{{ t("team.name") }}
        <div class="flex gap-2">
          <input v-model="name" class="input-field min-w-0 flex-1" maxlength="128" :disabled="saving" data-test="role-name" @keydown.enter.prevent="rename" />
          <button class="shrink-0 rounded-lg border border-warm-300 dark:border-warm-600 px-3 py-2 text-xs disabled:opacity-40" :disabled="!nameDirty || saving" data-test="role-rename" @click="rename">{{ t("team.rename") }}</button>
        </div>
      </label>
      <p class="text-xs font-mono break-all text-warm-500">{{ current?.model }}</p>
      <label class="flex flex-col gap-1 text-xs"
        >{{ t("team.role") }}
        <select v-model="role" class="input-field" data-test="role-kind" :disabled="saving">
          <option v-for="id in ROLE_IDS" :key="id" :value="id">{{ t(`team.role.${id}`) }}</option>
        </select>
      </label>
      <label class="flex flex-col gap-1 text-xs"
        >{{ t("team.instructions") }}
        <textarea v-model="instructions" class="input-field min-h-28" rows="5" maxlength="10000" :placeholder="t('team.instructionsPlaceholder')" :disabled="saving" data-test="role-instructions" />
      </label>
      <p v-if="current?.reports_to" class="text-xs text-warm-500">{{ t("team.reportsTo", { name: current.reports_to }) }}</p>
      <button class="self-start rounded-lg bg-iolite text-white px-3 py-2 text-xs disabled:opacity-40" :disabled="!dirty || saving" data-test="role-apply" @click="save">{{ t(saving ? "team.saving" : "team.save") }}</button>
    </template>
    <p v-else-if="!error" class="text-xs text-warm-500">{{ t("team.noMembers") }}</p>
    <p v-if="error" class="text-xs text-coral" role="alert">{{ error }}</p>
    <p v-if="status" class="text-xs text-aquamarine-shadow dark:text-aquamarine-light" data-test="role-status">{{ status }}</p>
  </section>
</template>

<script setup>
import { computed, onActivated, ref, watch } from "vue"
import { getRuntimeScope } from "@/stores/runtimeScope"
import { useI18n } from "@/utils/i18n"
import { ROLE_IDS, teamRolesAPI } from "@/utils/teamRoles"

const props = defineProps({ groupId: { type: String, required: true }, memberId: { type: String, default: "" } })
const emit = defineEmits(["saved"])
const { t } = useI18n()
const members = ref([]),
  selected = ref(""),
  name = ref(""),
  role = ref("custom"),
  instructions = ref("")
const loading = ref(false),
  saving = ref(false),
  error = ref(""),
  status = ref("")
const generation = ref(0)
watch(getRuntimeScope, () => generation.value++)
let sequence = 0
const current = computed(() => members.value.find((member) => member.id === selected.value))
const dirty = computed(() => current.value && (role.value !== current.value.role || instructions.value !== current.value.instructions))
const nameDirty = computed(() => current.value && name.value.trim() && name.value.trim() !== current.value.name)
function reset() {
  name.value = current.value?.name || ""
  role.value = current.value?.role || "custom"
  instructions.value = current.value?.instructions || ""
  status.value = ""
}
async function rename() {
  if (!nameDirty.value || saving.value) return
  const version = sequence,
    group = props.groupId,
    member = selected.value,
    oldName = current.value.name,
    newName = name.value.trim()
  saving.value = true
  error.value = ""
  status.value = ""
  try {
    const data = await teamRolesAPI.rename(group, member, newName)
    if (version !== sequence) return
    members.value = data.members
    name.value = current.value?.name || newName
    status.value = t("team.renamed")
    emit("saved", { renamed: { id: member, oldName, newName } })
  } catch (err) {
    if (version === sequence) error.value = err.response?.status === 409 ? t("team.busy") : err.response?.data?.detail || err.message
  } finally {
    saving.value = false
  }
}
watch(selected, reset)
async function load() {
  const version = ++sequence
  members.value = []
  error.value = ""
  status.value = ""
  loading.value = true
  if (!props.groupId) {
    loading.value = false
    return
  }
  try {
    const data = await teamRolesAPI.get(props.groupId)
    if (version !== sequence) return
    members.value = data.members
    const wanted = members.value.find((member) => [member.id, member.name].includes(props.memberId))
    selected.value = wanted?.id || members.value[0]?.id || ""
    reset()
  } catch (err) {
    if (version === sequence) error.value = err.response?.status === 404 ? t("team.unavailable") : err.response?.data?.detail || err.message
  } finally {
    if (version === sequence) loading.value = false
  }
}
async function save() {
  const version = sequence,
    group = props.groupId,
    member = selected.value
  saving.value = true
  error.value = ""
  status.value = ""
  try {
    const data = await teamRolesAPI.save(group, member, { role: role.value, instructions: instructions.value })
    if (version !== sequence) return
    members.value = data.members
    reset()
    status.value = t("team.saved")
    emit("saved")
  } catch (err) {
    if (version === sequence) error.value = err.response?.status === 409 ? t("team.busy") : err.response?.data?.detail || err.message
  } finally {
    saving.value = false
  }
}
watch(
  () => [props.groupId, props.memberId, generation.value],
  ([group, member, runtime], previous) => {
    if (previous && group === previous[0] && runtime === previous[2] && current.value && [current.value.id, current.value.name].includes(member)) return
    load()
  },
  { immediate: true },
)
onActivated(load)
</script>
