<template>
  <div class="p-5 max-w-3xl"><RoleEditor :group-id="ctx.sessionId.value" :member-id="memberId" @saved="ctx.refresh" /></div>
</template>
<script setup>
import { ref, watch } from "vue"
import RoleEditor from "@/components/team/RoleEditor.vue"
import { useSessionV2 } from "@/components/session-v2/model/sessionContext"
import { useSectionTarget } from "@/components/session-v2/settings/useSectionTarget"
const ctx = useSessionV2()
const target = useSectionTarget(ctx)
const memberId = ref("")
watch(
  () => [ctx.sessionId.value, target.value],
  () => {
    const member = ctx.instance.value?.creatures?.find((row) => row.name === target.value)
    memberId.value = member?.creature_id || member?.id || target.value || ""
  },
  { immediate: true },
)
</script>
