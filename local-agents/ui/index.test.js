import { describe, expect, it, vi } from "vitest";
import { mount, flushPromises } from "@vue/test-utils";
import { createMockHost } from "@kohakuterrarium/ui-sdk";
import register, { sampleTeam } from "./index.js";

const state = {
  types: {
    qoder: {
      label: "Qoder CLI",
      model: "qwen4-max",
      models: [
        {
          name: "qwen4-max",
          variation_groups: {
            reasoning: { high: {}, xhigh: {} },
            context: { "1m": {}, "400k": {} },
          },
        },
        {
          name: "deepseek-v4.1-flash-max-1m",
          variation_groups: { reasoning: { max: {}, high: {} } },
        },
        { name: "efficient", variation_groups: {} },
      ],
    },
    agy: {
      label: "agy CLI",
      model: "argon",
      models: [
        {
          name: "argon",
          variation_groups: { reasoning: { low: {}, high: {} } },
        },
      ],
    },
  },
  saved: ["stored_team"],
};

describe("team configuration workflow", () => {
  it("changes the leader, clears incompatible model options, previews and saves the actual form", async () => {
    const preview = vi.fn(() => ({
      yaml: "generated recipe",
      ref: "@local-cli/terrariums/teams/qwen_deepseek",
      command: "kt run example --mode tui",
    }));
    const save = vi.fn(() => ({
      yaml: "saved recipe",
      ref: "@local-cli/terrariums/teams/qwen_deepseek",
      command: "kt run saved --mode tui",
      path: "/tmp/saved/terrarium.yaml",
    }));
    const host = createMockHost({
      package: "local-cli",
      owner: { state, actions: { preview, save } },
    });
    await host.register(register);
    const rail = mount(host.registered.rail.get("team-role-entry").component);
    await rail.find('[data-test="team-role-entry"]').trigger("click");
    expect(host.openedTabs).toEqual(["local-cli/team-builder"]);
    rail.unmount();
    const wrapper = mount(host.registered.tab.get("team-builder").component);
    expect(wrapper.findAll("fieldset")).toHaveLength(2);
    let second = wrapper.findAll("fieldset")[1];
    await second.findAll("select")[1].setValue("lead");
    expect(wrapper.vm.team.nodes.filter((n) => n.role === "lead")).toHaveLength(
      1,
    );
    expect(wrapper.vm.team.nodes[1].name).toBe("root");
    expect(wrapper.vm.team.nodes[0].name).not.toBe("root");
    await second.findAll("select")[0].setValue("agy");
    expect(wrapper.vm.team.nodes[1].model).toBe("argon");
    expect(wrapper.vm.team.nodes[1].variations).toEqual({});
    const first = wrapper.findAll("fieldset")[0];
    await first.findAll("select")[2].setValue("efficient");
    expect(wrapper.vm.team.nodes[0].variations).toEqual({});
    expect(first.findAll("select")).toHaveLength(3);
    await wrapper
      .findAll("button")
      .find((b) => b.text() === "预览配方")
      .trigger("click");
    await flushPromises();
    expect(preview.mock.calls[0][0].team).toEqual(
      JSON.parse(JSON.stringify(wrapper.vm.team)),
    );
    expect(wrapper.text()).toContain("尚未保存");
    await wrapper
      .findAll("button")
      .find((b) => b.text() === "保存新配方")
      .trigger("click");
    await flushPromises();
    expect(save).toHaveBeenCalledTimes(1);
    expect(wrapper.text()).toContain("配方已保存");
    expect(wrapper.text()).toContain("kt run saved --mode tui");
    await wrapper.find(".team-toolbar input").setValue("changed_team");
    expect(wrapper.text()).toContain("配置已更改");
    wrapper.unmount();
  });

  it("loads saved roles, adds reviewers and shows save errors without claiming success", async () => {
    const stored = sampleTeam();
    stored.name = "stored_team";
    const host = createMockHost({
      package: "local-cli",
      owner: {
        state,
        actions: {
          load: () => stored,
          save: () => {
            throw new Error("team already exists");
          },
        },
      },
    });
    await host.register(register);
    const wrapper = mount(host.registered.tab.get("team-builder").component);
    await wrapper.find(".team-toolbar select").setValue("stored_team");
    await wrapper
      .findAll("button")
      .find((b) => b.text() === "载入配置")
      .trigger("click");
    await flushPromises();
    expect(wrapper.vm.team.name).toBe("stored_team");
    await wrapper
      .findAll("button")
      .find((b) => b.text().includes("添加成员"))
      .trigger("click");
    expect(wrapper.findAll("fieldset")).toHaveLength(3);
    await wrapper
      .findAll("fieldset")[2]
      .findAll("select")[1]
      .setValue("reviewer");
    expect(wrapper.vm.team.nodes[2].role).toBe("reviewer");
    await wrapper
      .findAll("button")
      .find((b) => b.text() === "保存新配方")
      .trigger("click");
    await flushPromises();
    expect(wrapper.find('[role="alert"]').text()).toContain(
      "team already exists",
    );
    expect(wrapper.text()).not.toContain("配方已保存");
    wrapper.unmount();
  });
});
