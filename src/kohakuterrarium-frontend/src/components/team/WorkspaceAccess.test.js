import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, describe, expect, it, vi } from "vitest"

vi.mock("@/stores/runtimeScope", () => ({ getRuntimeScope: () => "current-host" }))
vi.mock("@/utils/i18n", () => ({ useI18n: () => ({ t: (key) => key }) }))
vi.mock("@/utils/api", () => ({ default: { get: vi.fn(), put: vi.fn() } }))

import api from "@/utils/api"
import WorkspaceAccess from "./WorkspaceAccess.vue"

const state = (path, trusted, web = false, edit = false) => ({
  data: {
    path,
    settings_file: ".qoder/settings.local.json",
    trusted,
    web,
    edit,
    rules: { allow: web ? ["WebSearch", "WebFetch"] : [], ask: [], deny: [] },
  },
})
const toggle = (wrapper, tool) => wrapper.get(`[data-test="workspace-access-${tool}"]`)
async function settle() {
  await vi.advanceTimersByTimeAsync(250)
  await flushPromises()
}
afterEach(() => {
  vi.useRealTimers()
  vi.resetAllMocks()
})

describe("workspace permissions", () => {
  it("saves only the chosen permission and ignores a previous working directory response", async () => {
    vi.useFakeTimers()
    let previous
    api.get.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          previous = resolve
        }),
    )
    api.get.mockResolvedValueOnce(state("/current", true))
    api.put.mockResolvedValueOnce(state("/current", true, true))
    const wrapper = mount(WorkspaceAccess, { props: { path: "/previous" } })
    await settle()
    await wrapper.setProps({ path: "/current" })
    await settle()
    previous(state("/previous", false))
    await flushPromises()
    expect(toggle(wrapper, "web").element.disabled).toBe(false)
    await toggle(wrapper, "web").setValue(true)
    expect(wrapper.emitted("pending").at(-1)).toEqual([true])
    await toggle(wrapper, "save").trigger("click")
    await flushPromises()
    expect(api.put).toHaveBeenCalledWith("/ext/local-cli/workspace-access", {
      path: "/current",
      cli: "qoder",
      rules: { allow: ["WebSearch", "WebFetch"] },
      expected_rules: { allow: [] },
    })
    expect(wrapper.emitted("pending").at(-1)).toEqual([false])
    wrapper.unmount()
  })

  it("leaves grants disabled for untrusted workspaces and remote workers", async () => {
    vi.useFakeTimers()
    api.get.mockResolvedValueOnce(state("/current", false))
    const wrapper = mount(WorkspaceAccess, { props: { path: "/current" } })
    await settle()
    expect(toggle(wrapper, "untrusted").exists()).toBe(true)
    expect(toggle(wrapper, "edit").element.disabled).toBe(true)
    await wrapper.setProps({ remote: true })
    await settle()
    expect(api.get).toHaveBeenCalledTimes(1)
    expect(api.put).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it("shows the native rule lists and sends only the changed list to the selected CLI", async () => {
    vi.useFakeTimers()
    api.get.mockResolvedValueOnce(state("/current", true)).mockResolvedValueOnce({
      data: {
        path: "/current",
        settings_file: ".cursor/cli.json",
        trusted: true,
        rules: { allow: ["Shell(ls)"], deny: [] },
      },
    })
    api.put.mockRejectedValueOnce({ response: { status: 409, data: { detail: "Rules changed" } } })
    const wrapper = mount(WorkspaceAccess, { props: { path: "/current" } })
    await settle()
    await toggle(wrapper, "cli").setValue("agy")
    await settle()
    expect(toggle(wrapper, "agy").text()).toContain("~/.gemini/antigravity-cli/settings.json")
    expect(api.get).toHaveBeenCalledTimes(1)
    await toggle(wrapper, "cli").setValue("cursor")
    await settle()
    expect(wrapper.find('[data-test="workspace-access-rule-ask"]').exists()).toBe(false)
    await toggle(wrapper, "rule-deny").setValue("Read(notes/private.md)\n")
    expect(toggle(wrapper, "cli").element.disabled).toBe(true)
    await toggle(wrapper, "save").trigger("click")
    await flushPromises()
    expect(api.put).toHaveBeenCalledWith("/ext/local-cli/workspace-access", {
      path: "/current",
      cli: "cursor",
      rules: { deny: ["Read(notes/private.md)"] },
      expected_rules: { deny: [] },
    })
    expect(wrapper.get('[role="alert"]').text()).toBe("Rules changed")
    expect(toggle(wrapper, "rule-deny").element.value).toContain("Read(notes/private.md)")
    wrapper.unmount()
  })
})
