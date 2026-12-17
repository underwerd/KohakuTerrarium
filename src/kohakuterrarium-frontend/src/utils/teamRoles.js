import api from "@/utils/api"

export const ROLE_IDS = ["lead", "executor", "reviewer", "researcher", "custom"]
const target = (value) => encodeURIComponent(value)
export const teamRolesAPI = {
  async catalog() {
    return (await api.get("/ext/local-cli/roles/catalog")).data
  },
  async get(group) {
    return (await api.get(`/ext/local-cli/roles/${target(group)}`)).data
  },
  async save(group, member, values) {
    return (await api.put(`/ext/local-cli/roles/${target(group)}/${target(member)}`, values)).data
  },
  async rename(group, member, name) {
    return (await api.put(`/ext/local-cli/roles/${target(group)}/${target(member)}/name`, { name }))
      .data
  },
  async prepare(values) {
    return (await api.post("/ext/local-cli/roles/prepare", values)).data
  },
}

export const defaultTeam = () => ({
  name: "team",
  nodes: [
    {
      name: "root",
      type: "qoder",
      role: "lead",
      model: "qwen4-max",
      variations: { reasoning: "xhigh", context: "1m" },
      instructions: "",
    },
    {
      name: "deepseek",
      type: "qoder",
      role: "executor",
      model: "deepseek-v4.1-flash-max-1m",
      variations: {},
      instructions: "",
    },
  ],
})
