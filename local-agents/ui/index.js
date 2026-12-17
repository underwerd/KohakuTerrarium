import { computed, ref } from "./shared/vue.js";
import { defineExtension, useOwner, useExtension } from "./shared/sdk.js";

export const sampleTeam = () => ({
  name: "qwen_deepseek",
  nodes: [
    {
      name: "root",
      type: "qoder",
      role: "lead",
      model: "qwen4-max",
      variations: { reasoning: "xhigh", context: "1m" },
      instructions: "负责方案、任务拆解和最终验收。",
    },
    {
      name: "deepseek",
      type: "qoder",
      role: "executor",
      model: "deepseek-v4.1-flash-max-1m",
      variations: {},
      instructions: "负责底层实现、文件调查和测试，按文件范围执行并报告证据。",
    },
  ],
});

export function switchRole(nodes, index) {
  const node = nodes[index];
  if (node.role === "lead") {
    nodes.forEach((other, i) => {
      if (i !== index && other.role === "lead") {
        other.role = "executor";
        other.name = `${other.type}_worker_${i + 1}`;
      }
    });
    node.name = "root";
  } else if (node.name === "root") {
    node.name = `${node.type}_worker_${index + 1}`;
  }
}

const roleLabels = {
  lead: "负责人",
  executor: "执行者",
  reviewer: "审查者",
  researcher: "调研者",
  custom: "自定义",
};

const TeamBuilder = {
  setup() {
    const owner = useOwner();
    const team = ref(sampleTeam());
    const result = ref(null);
    const error = ref("");
    const busy = ref(false);
    const selectedSaved = ref("");
    const types = computed(() => owner.state.value?.types || {});
    const saved = computed(() => owner.state.value?.saved || []);
    const stale = computed(
      () => result.value && result.value.spec !== JSON.stringify(team.value),
    );
    const models = (node) => types.value[node.type]?.models || [];
    const model = (node) => models(node).find((m) => m.name === node.model);
    const groups = (node) => model(node)?.variation_groups || {};

    function changeType(node) {
      node.model = types.value[node.type]?.model || "";
      node.variations = {};
    }
    function changeModel(node) {
      node.variations = {};
    }
    function chooseVariation(node, group, value) {
      if (value) node.variations[group] = value;
      else delete node.variations[group];
    }
    function addMember() {
      const number = team.value.nodes.length + 1;
      team.value.nodes.push({
        name: `worker_${number}`,
        type: "qoder",
        role: "executor",
        model: "deepseek-v4.1-flash-max-1m",
        variations: {},
        instructions: "",
      });
    }
    async function act(action) {
      busy.value = true;
      error.value = "";
      try {
        const spec = JSON.stringify(team.value);
        const response = await owner.call(action, { team: JSON.parse(spec) });
        result.value = { ...response, spec, saved: action === "save" };
        if (action === "save") await owner.refresh();
      } catch (e) {
        error.value = e.message || String(e);
      } finally {
        busy.value = false;
      }
    }
    async function load() {
      if (!selectedSaved.value) return;
      busy.value = true;
      error.value = "";
      try {
        team.value = await owner.call("load", { name: selectedSaved.value });
        result.value = null;
      } catch (e) {
        error.value = e.message || String(e);
      } finally {
        busy.value = false;
      }
    }
    return {
      team,
      result,
      error,
      busy,
      types,
      saved,
      selectedSaved,
      stale,
      roleLabels,
      models,
      model,
      groups,
      changeType,
      changeModel,
      chooseVariation,
      addMember,
      act,
      load,
      switchRole: (index) => switchRole(team.value.nodes, index),
    };
  },
  template: `
    <div class="local-cli-team">
      <h1>团队配置</h1>
      <p>为新团队选择每个成员的 Agent 类型、模型和角色，保存后启动生态瓶。负责人自动派单，成员的完成报告自动返回负责人。</p>
      <div class="team-toolbar">
        <label>团队名称<input v-model="team.name" placeholder="qwen_deepseek" maxlength="48" :disabled="busy" /></label>
        <label v-if="saved.length">已有配方<select v-model="selectedSaved" :disabled="busy"><option value="">选择配方</option><option v-for="name in saved" :key="name">{{ name }}</option></select></label>
        <button v-if="saved.length" @click="load" :disabled="busy || !selectedSaved">载入配置</button>
      </div>
      <p class="team-hint">团队名称与成员名称使用小写字母、数字、下划线或短横线。保留一位负责人（root），其他成员按职责分工。</p>
      <fieldset v-for="(node, index) in team.nodes" :key="index" :disabled="busy" class="team-member">
        <legend>成员 {{ index + 1 }} · {{ roleLabels[node.role] }}</legend>
        <div class="team-fields">
          <label>名称<input v-model="node.name" :disabled="node.role === 'lead'" maxlength="48" /></label>
          <label>Agent 类型<select v-model="node.type" @change="changeType(node)"><option v-for="(info, key) in types" :value="key" :key="key">{{ info.label }}</option></select></label>
          <label>角色<select v-model="node.role" @change="switchRole(index)"><option v-for="(label, key) in roleLabels" :value="key" :key="key">{{ label }}</option></select></label>
          <label class="team-model">模型<select v-model="node.model" @change="changeModel(node)"><option v-for="item in models(node)" :value="item.name" :key="item.name">{{ item.name }}</option></select></label>
          <label v-for="(options, group) in groups(node)" :key="group">{{ { reasoning: '推理档位', context: '上下文', speed: '速度' }[group] || group }}<select :value="node.variations[group] || ''" @change="chooseVariation(node, group, $event.target.value)"><option value="">模型默认</option><option v-for="(_, option) in options" :key="option" :value="option">{{ option }}</option></select></label>
        </div>
        <label>职责、任务范围与交付要求<textarea v-model="node.instructions" rows="3" maxlength="10000" placeholder="例如：仅修改 tests/，根据实现报告补充测试并独立验证。" /></label>
        <p class="team-hint" v-if="model(node)">模型默认：推理 {{ model(node).reasoning_effort || '由模型管理' }} · 上下文 {{ model(node).max_context || '由模型管理' }}。可调选项按模型实际能力显示。</p>
        <button v-if="team.nodes.length > 2" @click="team.nodes.splice(index, 1)">移除此成员</button>
      </fieldset>
      <div class="team-toolbar">
        <button @click="addMember" :disabled="busy || team.nodes.length >= 16">＋ 添加成员</button>
        <button @click="act('preview')" :disabled="busy">预览配方</button>
        <button class="team-primary" @click="act('save')" :disabled="busy">{{ busy ? '处理中…' : '保存新配方' }}</button>
      </div>
      <p v-if="error" class="team-error" role="alert">{{ error }}</p>
      <div v-if="result" class="team-result">
        <p v-if="stale" class="team-error">配置已更改，请重新预览或保存。</p>
        <template v-else>
          <strong>{{ result.saved ? '配方已保存' : '配方预览，尚未保存' }}</strong>
          <p v-if="result.saved">新建会话 → Terrarium（生态瓶），填写下面的配方，并选择目标项目的工作目录：</p>
          <pre>{{ result.ref }}</pre>
          <p v-if="result.saved">也可以在目标项目目录运行：</p>
          <pre v-if="result.saved">{{ result.command }}</pre>
        </template>
        <details><summary>查看 YAML 配方</summary><pre>{{ result.yaml }}</pre></details>
      </div>
      <p class="team-hint">每个成员有独立历史，共享启动时选择的工作目录。并行任务应分配不同文件；派单成功后需要等待执行者的实际报告。修改已有配方时请另存一个团队名称。</p>
    </div>
  `,
};

export default defineExtension((kt) => {
  kt.registerTab("team-builder", TeamBuilder);
  kt.registerRailGroup("team-role-entry", {
    setup() {
      const extension = useExtension();
      return { open: () => extension.openTab("team-builder") };
    },
    template: `<div class="px-3 py-2"><button type="button" data-test="team-role-entry" class="w-full flex items-center gap-2 px-3 py-2 rounded-lg border border-iolite/30 text-iolite hover:bg-iolite/10 text-left" @click="open"><span class="i-carbon-network-3" />团队分工</button></div>`,
  });
});
