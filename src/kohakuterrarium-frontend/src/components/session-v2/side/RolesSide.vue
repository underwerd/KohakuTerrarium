<template>
  <div class="h-full overflow-y-auto p-4"><RoleEditor :group-id="ctx.sessionId.value" :member-id="payload.agent || ''" @saved="ctx.refresh" /></div>
</template>
<script setup>
import RoleEditor from "@/components/team/RoleEditor.vue"
import { useSessionV2 } from "@/components/session-v2/model/sessionContext"
defineProps({ payload: { type: Object, default: () => ({}) } })
const ctx = useSessionV2()
</script>
