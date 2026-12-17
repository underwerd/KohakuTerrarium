import { flushPromises, mount } from "@vue/test-utils"
import { beforeEach, describe, expect, it, vi } from "vitest"
vi.mock("@/stores/runtimeScope", () => ({ getRuntimeScope: () => "host-a" }))
vi.mock("@/utils/i18n", () => ({ useI18n: () => ({ t: (key) => key }) }))
vi.mock("@/utils/teamRoles", () => ({
  ROLE_IDS: ["lead", "executor", "reviewer", "researcher", "custom"],
  teamRolesAPI: { get: vi.fn(), save: vi.fn(), rename: vi.fn() },
}))
import { teamRolesAPI } from "@/utils/teamRoles"
import RoleEditor from "./RoleEditor.vue"

const rows = (group) => ({
  group_id: group,
  members: [
    {
      id: `${group}-lead`,
      name: "chief",
      role: "lead",
      instructions: "Plan",
      model: "qoder-coordinator/qwen4-max",
    },
    {
      id: `${group}-worker`,
      name: "worker",
      role: "executor",
      instructions: "Implement",
      model: "qoder-cli/deepseek",
    },
  ],
})
beforeEach(() => {
  vi.clearAllMocks()
  teamRolesAPI.get.mockImplementation(async (group) => rows(group))
  teamRolesAPI.rename.mockImplementation(async (group, id, name) => ({
    ...rows(group),
    members: rows(group).members.map((member) => (member.id === id ? { ...member, name } : member)),
  }))
})

describe("group role editor", () => {
  it("targets the selected agent, saves its role, and ignores an older group's in-flight save", async () => {
    teamRolesAPI.save.mockImplementation(async (group, id, values) => ({
      ...rows(group),
      members: rows(group).members.map((m) => (m.id === id ? { ...m, ...values } : m)),
    }))
    const wrapper = mount(RoleEditor, { props: { groupId: "a", memberId: "worker" } })
    await flushPromises()
    expect(wrapper.find('[data-test="role-member"]').element.value).toBe("a-worker")
    expect(wrapper.find('[data-test="role-name"]').element.value).toBe("worker")
    expect(wrapper.find('[data-test="role-rename"]').element.disabled).toBe(true)
    await wrapper.find('[data-test="role-instructions"]').setValue("Unsaved role draft")
    await wrapper.find('[data-test="role-name"]').setValue("  测试审查者  ")
    await wrapper.find('[data-test="role-rename"]').trigger("click")
    await flushPromises()
    expect(teamRolesAPI.rename).toHaveBeenCalledWith("a", "a-worker", "测试审查者")
    expect(wrapper.find('[data-test="role-name"]').element.value).toBe("测试审查者")
    expect(wrapper.find('[data-test="role-instructions"]').element.value).toBe("Unsaved role draft")
    // The parent adopts the stable ID after a name change; keep this member's draft.
    await wrapper.setProps({ memberId: "a-worker" })
    await flushPromises()
    expect(wrapper.find('[data-test="role-instructions"]').element.value).toBe("Unsaved role draft")
    expect(wrapper.emitted("saved")[0][0]).toEqual({
      renamed: { id: "a-worker", oldName: "worker", newName: "测试审查者" },
    })
    await wrapper.find('[data-test="role-kind"]').setValue("reviewer")
    await wrapper.find('[data-test="role-instructions"]').setValue("Review tests/ only")
    await wrapper.find('[data-test="role-apply"]').trigger("click")
    await flushPromises()
    expect(teamRolesAPI.save).toHaveBeenCalledWith("a", "a-worker", {
      role: "reviewer",
      instructions: "Review tests/ only",
    })
    expect(wrapper.find('[data-test="role-status"]').text()).toBe("team.saved")
    let resolve
    teamRolesAPI.save.mockImplementationOnce(
      () =>
        new Promise((done) => {
          resolve = done
        }),
    )
    await wrapper.find('[data-test="role-instructions"]').setValue("New A draft")
    await wrapper.find('[data-test="role-apply"]').trigger("click")
    await wrapper.setProps({ groupId: "b", memberId: "b-worker" })
    await flushPromises()
    resolve(rows("a"))
    await flushPromises()
    expect(wrapper.find('[data-test="role-member"]').element.value).toBe("b-worker")
    expect(wrapper.find('[data-test="role-instructions"]').element.value).toBe("Implement")
    expect(wrapper.find('[data-test="role-status"]').exists()).toBe(false)
    let finishRename
    teamRolesAPI.rename.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finishRename = resolve
        }),
    )
    await wrapper.find('[data-test="role-name"]').setValue("Old B response")
    await wrapper.find('[data-test="role-rename"]').trigger("click")
    await wrapper.setProps({ groupId: "c", memberId: "c-worker" })
    await flushPromises()
    finishRename(rows("b"))
    await flushPromises()
    expect(wrapper.find('[data-test="role-name"]').element.value).toBe("worker")
    expect(wrapper.find('[data-test="role-member"]').element.value).toBe("c-worker")
    wrapper.unmount()
  })
  it("preserves drafts on a busy response and retries without replacing the conversation", async () => {
    teamRolesAPI.save.mockRejectedValueOnce({ response: { status: 409 } }).mockResolvedValueOnce({
      ...rows("a"),
      members: rows("a").members.map((m) => (m.name === "worker" ? { ...m, role: "reviewer" } : m)),
    })
    const wrapper = mount(RoleEditor, { props: { groupId: "a", memberId: "worker" } })
    await flushPromises()
    await wrapper.find('[data-test="role-kind"]').setValue("reviewer")
    await wrapper.find('[data-test="role-apply"]').trigger("click")
    await flushPromises()
    expect(wrapper.find('[role="alert"]').text()).toBe("team.busy")
    expect(wrapper.find('[data-test="role-kind"]').element.value).toBe("reviewer")
    await wrapper.find('[data-test="role-apply"]').trigger("click")
    await flushPromises()
    expect(wrapper.emitted("saved")).toHaveLength(1)
    teamRolesAPI.rename
      .mockRejectedValueOnce({ response: { status: 409 } })
      .mockRejectedValueOnce({ response: { status: 400, data: { detail: "Duplicate name" } } })
    await wrapper.find('[data-test="role-name"]').setValue("reviewer")
    await wrapper.find('[data-test="role-rename"]').trigger("click")
    await flushPromises()
    expect(wrapper.find('[role="alert"]').text()).toBe("team.busy")
    expect(wrapper.find('[data-test="role-name"]').element.value).toBe("reviewer")
    await wrapper.find('[data-test="role-rename"]').trigger("click")
    await flushPromises()
    expect(wrapper.find('[role="alert"]').text()).toBe("Duplicate name")
    await wrapper.find('[data-test="role-name"]').setValue("   ")
    expect(wrapper.find('[data-test="role-rename"]').element.disabled).toBe(true)
    expect(wrapper.emitted("saved")).toHaveLength(1)
    wrapper.unmount()
  })
})
