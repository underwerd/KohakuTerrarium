<template>
  <div class="flex flex-col gap-3" data-test="team-composition">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <p class="text-xs text-warm-500">{{ t("team.newHint") }}</p>
      <button type="button" class="text-xs text-iolite disabled:opacity-45" :disabled="refreshing" data-test="team-refresh-models" @click="loadModels(true)">{{ t(refreshing ? "team.loading" : "team.refreshModels") }}</button>
    </div>
    <fieldset v-for="(member, index) in modelValue.nodes" :key="index" class="border kt-v2-edge rounded-lg p-3 flex flex-col gap-3">
      <div class="grid grid-cols-2 gap-3 text-xs">
        <label class="flex flex-col gap-1">{{ t("team.name") }}<input v-model="member.name" class="input-field" :disabled="member.role === 'lead'" /></label>
        <label class="flex flex-col gap-1"
          >{{ t("team.type")
          }}<select v-model="member.type" class="input-field" @change="changeType(member)">
            <option v-for="(type, id) in types" :key="id" :value="id">{{ type.label }}</option>
          </select></label
        >
        <label class="flex flex-col gap-1"
          >{{ t("team.role")
          }}<select v-model="member.role" class="input-field" @change="changeRole(index)">
            <option v-for="role in ROLE_IDS" :key="role" :value="role">{{ t(`team.role.${role}`) }}</option>
          </select></label
        >
        <label class="flex flex-col gap-1"
          >{{ t("team.model")
          }}<select v-model="member.model" class="input-field" @change="member.variations = {}">
            <option v-for="model in types[member.type]?.models || []" :key="model.name" :value="model.name">{{ model.name }}</option>
          </select></label
        >
        <label v-for="(options, group) in groups(member)" :key="group" class="flex flex-col gap-1"
          >{{ t(`team.${group}`)
          }}<select :value="member.variations[group] || ''" class="input-field" @change="setOption(member, group, $event.target.value)">
            <option value="">{{ t("team.defaults") }}</option>
            <option v-for="(_, key) in options" :key="key" :value="key">{{ key }}</option>
          </select></label
        >
      </div>
      <label class="flex flex-col gap-1 text-xs">{{ t("team.instructions") }}<textarea v-model="member.instructions" class="input-field" rows="3" maxlength="10000" /></label>
      <button v-if="modelValue.nodes.length > 2" type="button" class="self-start text-xs text-coral" @click="modelValue.nodes.splice(index, 1)">{{ t("team.remove") }}</button>
    </fieldset>
    <button type="button" class="self-start text-sm text-iolite" :disabled="modelValue.nodes.length >= 16" @click="add">＋ {{ t("team.add") }}</button>
    <p v-if="error" class="text-xs text-coral" role="alert">{{ error }}</p>
  </div>
</template>
<script setup>
import { onMounted, ref } from "vue"
import { ROLE_IDS, teamRolesAPI } from "@/utils/teamRoles"
import { useI18n } from "@/utils/i18n"
import { configAPI } from "@/utils/api"
const modelValue = defineModel({ type: Object, required: true })
const { t } = useI18n()
const types = ref({}),
  error = ref(""),
  refreshing = ref(false)
async function loadModels(force = false) {
  refreshing.value = true
  error.value = ""
  try {
    if (!force) types.value = (await teamRolesAPI.catalog()).types
    const report = await configAPI.syncCliModels(force)
    if (force || report) types.value = (await teamRolesAPI.catalog()).types
    if (force && report?.failed?.length) error.value = t("team.refreshModelsFailed", { cli: report.failed.join(", ") })
  } catch (err) {
    if (force || !Object.keys(types.value).length) error.value = err.response?.data?.detail || err.message
  } finally {
    refreshing.value = false
  }
}
onMounted(() => loadModels())
const groups = (member) => types.value[member.type]?.models.find((model) => model.name === member.model)?.variation_groups || {}
function changeType(member) {
  member.model = types.value[member.type]?.model || ""
  member.variations = {}
}
function setOption(member, group, value) {
  if (value) member.variations[group] = value
  else delete member.variations[group]
}
function changeRole(index) {
  const member = modelValue.value.nodes[index]
  if (member.role === "lead") {
    modelValue.value.nodes.forEach((other, i) => {
      if (i !== index && other.role === "lead") {
        other.role = "executor"
        other.name = `worker_${i + 1}`
      }
    })
    member.name = "root"
  } else if (member.name === "root") member.name = `worker_${index + 1}`
}
function add() {
  modelValue.value.nodes.push({ name: `worker_${modelValue.value.nodes.length + 1}`, type: "qoder", role: "executor", model: "deepseek-v4.1-flash-max-1m", variations: {}, instructions: "" })
}
</script>
