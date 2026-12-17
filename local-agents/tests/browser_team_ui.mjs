// Exercise the actual served UI; component mocks cannot catch module delivery failures.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import WebSocket from "../../src/kohakuterrarium-frontend/node_modules/ws/wrapper.mjs";

const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const profile = await mkdtemp(join(tmpdir(), "kt-role-browser-"));
const chrome = spawn(process.env.CHROME_BIN || "/usr/bin/google-chrome", [
  "--headless=new",
  "--window-size=1440,1100",
  "--disable-gpu",
  "--disable-dev-shm-usage",
  "--no-first-run",
  "--no-default-browser-check",
  "--remote-debugging-port=0",
  `--user-data-dir=${profile}`,
  "about:blank",
]);
let diagnostics = "";
chrome.stderr.on("data", (data) => {
  diagnostics += data.toString();
});
let socket;
let ownGroup = null;
const base = process.env.KT_TEST_URL || "http://127.0.0.1:18080";
const access = Boolean(process.env.KT_TEST_WORKSPACE_PARENT);
const liveModels = Boolean(process.env.KT_TEST_LIVE_MODELS);
const workspace = await mkdtemp(join(process.env.KT_TEST_WORKSPACE_PARENT || tmpdir(), "kt-native-roles-"));
const testName = "Role UI validation " + Date.now();
const request = async (path, options = {}) => {
  const response = await fetch(base.replace(/\/$/, "") + path, options);
  if (!response.ok) throw new Error(`HTTP ${response.status}: ${path}`);
  return response.status === 204 ? null : response.json();
};
try {
  for (let i = 0; i < 40 && !diagnostics.includes("DevTools listening"); i++)
    await pause(250);
  const port = diagnostics.match(
    /DevTools listening on ws:\/\/127\.0\.0\.1:(\d+)/,
  )?.[1];
  assert.ok(port, "Headless Chrome failed to start");
  const targets = await (
    await fetch(`http://127.0.0.1:${port}/json/list`)
  ).json();
  socket = new WebSocket(
    targets.find((target) => target.type === "page").webSocketDebuggerUrl,
  );
  await new Promise((resolve, reject) => {
    socket.once("open", resolve);
    socket.once("error", reject);
  });
  const pending = new Map();
  const exceptions = [];
  let nextId = 0;
  socket.on("message", (data) => {
    const message = JSON.parse(data);
    if (message.id) {
      const handler = pending.get(message.id);
      pending.delete(message.id);
      if (message.error) handler.reject(new Error(message.error.message));
      else handler.resolve(message.result);
    }
    if (message.method === "Runtime.exceptionThrown")
      exceptions.push(message.params.exceptionDetails.text);
  });
  const call = (method, params = {}) =>
    new Promise((resolve, reject) => {
      const id = ++nextId;
      pending.set(id, { resolve, reject });
      socket.send(JSON.stringify({ id, method, params }));
    });
  const evaluate = async (expression) => {
    const result = await call("Runtime.evaluate", {
      expression,
      returnByValue: true,
      awaitPromise: true,
    });
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.text);
    return result.result?.value;
  };
  const waitFor = async (expression, label, attempts = 100) => {
    for (let i = 0; i < attempts; i++) {
      if (await evaluate(expression)) return;
      const failure = await evaluate(
        "document.querySelector('[data-test=ext-error]')?.innerText",
      );
      assert.ok(
        !failure,
        `${label}: ${failure?.replace(/\/ui\/[^/]+\//g, "/ui/[asset]/")}`,
      );
      await pause(200);
    }
    console.log(
      "UI_TIMEOUT",
      label,
      await evaluate(
        "({alerts:Array.from(document.querySelectorAll('[role=alert]')).map(e=>e.innerText),dialogs:Array.from(document.querySelectorAll('[role=dialog]')).map(e=>e.innerText.slice(-1200)),buttons:Array.from(document.querySelectorAll('button')).filter(e=>e.getBoundingClientRect().width).map(e=>({text:e.innerText.slice(0,40),disabled:e.disabled,test:e.getAttribute('data-test')})).slice(-15)})",
      ),
    );
    const screenshot = await call("Page.captureScreenshot", { format: "png" });
    await writeFile(
      "/home/data/userhome/liaowenbin/.local/state/kohakuterrarium-local-cli/verification/native-role-failure.png",
      Buffer.from(screenshot.data, "base64"),
    );
    assert.fail(`Timed out: ${label}`);
  };
  await call("Runtime.enable");
  await call("Page.enable");
  await call("Page.navigate", { url: base });
  await waitFor("document.querySelector('[data-test=lab-new]')", "Lab");
  assert.equal(
    await evaluate("!!document.querySelector('[data-test=team-role-entry]')"),
    false,
    "No standalone role navigation",
  );
  await evaluate("document.querySelector('[data-test=lab-new]').click()");
  await waitFor(
    "document.querySelector('[data-test=new-mode-team]')",
    "integrated team creation",
  );
  await evaluate("document.querySelector('[data-test=new-mode-team]').click()");
  await waitFor(
    "document.querySelectorAll('[data-test=team-composition] select option').length>30",
    "team model catalog",
  );
  if (liveModels) {
    await evaluate("(()=>{const e=document.querySelector('[data-test=team-composition] fieldset select');e.value='agy';e.dispatchEvent(new Event('change',{bubbles:true}));})()");
    await waitFor("document.querySelector('[data-test=team-composition] fieldset option[value=gemini-4-neon-high]')", "new native AGY model in team catalog");
    await evaluate("(()=>{const e=document.querySelector('[data-test=team-composition] fieldset option[value=gemini-4-neon-high]').parentElement;e.value='gemini-4-neon-high';e.dispatchEvent(new Event('change',{bubbles:true}));})()");
    await waitFor("document.querySelector('[data-test=team-refresh-models]:enabled')", "initial CLI refresh", 250);
    await evaluate("document.querySelector('[data-test=team-refresh-models]').click()");
    await waitFor("document.querySelector('[data-test=team-refresh-models]:enabled')", "explicit CLI refresh", 250);
    assert.equal(await evaluate("document.querySelector('[data-test=team-composition] [role=alert]')?.innerText"), undefined);
    assert.equal(await evaluate("document.querySelector('[data-test=team-composition] fieldset option[value=gemini-4-neon-high]').parentElement.value"), "gemini-4-neon-high");
  }
  await evaluate(
    `(()=>{const set=(selector,value)=>{const e=document.querySelector(selector);e.value=value;e.dispatchEvent(new Event('input',{bubbles:true}))};set('[data-test=new-name]',${JSON.stringify(testName)});set('[data-test=new-pwd-input]',${JSON.stringify(workspace)});document.querySelector('[data-test=new-open-chat]').click();})()`,
  );
  if (access) {
    await waitFor("document.querySelector('[data-test=workspace-access-edit]:enabled')", "trusted workspace permissions");
    await evaluate("document.querySelector('[data-test=workspace-access-edit]').click();document.querySelector('[data-test=workspace-access-web]').click()");
    await waitFor("document.querySelector('[data-test=workspace-access-rule-allow]')?.value.includes('WebFetch')", "web shortcut updates the native rules");
    await evaluate(`(()=>{document.querySelector('[data-test=workspace-access-rules]').open=true;const e=document.querySelector('[data-test=workspace-access-rule-allow]');e.value += '\\nBash(touch allow-check)';e.dispatchEvent(new Event('input',{bubbles:true}));})()`);
    await waitFor("document.querySelector('[data-test=new-submit]').disabled", "unsaved permissions block launch");
    await evaluate("document.querySelector('[data-test=workspace-access-save]').click()");
    await waitFor("document.querySelector('[data-test=workspace-access] [role=status]')", "saved workspace permissions");
    const configured = await request("/api/ext/local-cli/workspace-access?path=" + encodeURIComponent(workspace));
    assert.equal(configured.path, workspace);
    assert.equal(configured.trusted && configured.edit && configured.web, true);
    assert.deepEqual(configured.rules.allow, ["WebSearch", "WebFetch", "Bash(touch allow-check)"]);
  }
  await evaluate("document.querySelector('[data-test=new-submit]').click()");
  await waitFor(
    "document.querySelector('[data-test=chat-edit-role]')",
    "new group chat",
  );
  const active = await request("/api/sessions/active");
  ownGroup = active.find((group) => group.name === testName)?.session_id;
  assert.ok(ownGroup, "UI created its own isolated group");
  const initial = await request(`/api/ext/local-cli/roles/${ownGroup}`);
  const worker = initial.members.find((member) => member.name === "deepseek");
  assert.ok(worker);
  if (liveModels) {
    await waitFor("document.querySelector('[data-test=v2-composer-model] .model-pill')?.textContent.includes('gemini-4-neon-high')", "created team lead picked up the new model");
    await evaluate("document.querySelector('[data-test=v2-composer-model] .model-pill').click()");
    await waitFor("Array.from(document.querySelectorAll('.model-row')).some(e=>e.textContent.includes('gemini-4-neon-low') && e.getClientRects().length)", "Neon Low available in chat switcher");
    await evaluate("Array.from(document.querySelectorAll('.model-row')).find(e=>e.textContent.includes('gemini-4-neon-low') && e.getClientRects().length).click()");
    const switchButton = "Array.from(document.querySelectorAll('.model-switcher-drawer button')).find(e=>e.textContent.trim()==='Switch' && e.getClientRects().length)";
    await waitFor(`(${switchButton}) && !(${switchButton}).disabled`, "Neon switch enabled");
    await evaluate(`(${switchButton}).click()`);
    await waitFor("document.querySelector('[data-test=v2-composer-model] .model-pill')?.textContent.includes('gemini-4-neon-low')", "live team lead switch");
    const creatures = await request(`/api/sessions/active/${ownGroup}/creatures`);
    assert.equal(creatures.find(c=>c.name==="root").llm_name, "agy-coordinator/gemini-4-neon-low");
    console.log("LIVE_MODELS_UI_PASS: refreshed AGY options, created a Neon lead and switched it to Neon Low");
  }
  if (access) {
    for (const member of initial.members) {
      const working = await request(`/api/sessions/${ownGroup}/creatures/${member.id}/working-dir`);
      assert.equal(working.pwd, workspace);
    }
  }
  await waitFor("Array.from(document.querySelectorAll('[data-test=switch-deepseek]')).some(e=>e.getClientRects().length)", "worker conversation switch");
  await evaluate("Array.from(document.querySelectorAll('[data-test=switch-deepseek]')).find(e=>e.getClientRects().length).click()");
  await evaluate(
    "document.querySelector('[data-test=chat-edit-role]').click()",
  );
  await waitFor(
    "document.querySelectorAll('[data-test=role-member] option').length===2",
    "chat role panel",
  );
  await evaluate(
    `(()=>{const e=document.querySelector('[data-test=role-member]');e.value=${JSON.stringify(worker.id)};e.dispatchEvent(new Event('change',{bubbles:true}));})()`,
  );
  await pause(100);
  await evaluate(
    `(()=>{const e=document.querySelector('[data-test=role-kind]');e.value='reviewer';e.dispatchEvent(new Event('change',{bubbles:true}));const t=document.querySelector('[data-test=role-instructions]');t.value='Review only: native chat validation';t.dispatchEvent(new Event('input',{bubbles:true}));})()`,
  );
  await evaluate("document.querySelector('[data-test=role-apply]').click()");
  await waitFor(
    "document.querySelector('[data-test=role-status]')",
    "save role in chat",
  );
  const edited = await request(`/api/ext/local-cli/roles/${ownGroup}`);
  assert.equal(
    edited.members.find((member) => member.id === worker.id).role,
    "reviewer",
  );
  async function renameVisible(name) {
    await evaluate(`(()=>{const e=Array.from(document.querySelectorAll('[data-test=role-editor]')).find(e=>e.getClientRects().length);const input=e.querySelector('[data-test=role-name]');input.value=${JSON.stringify(name)};input.dispatchEvent(new Event('input',{bubbles:true}));})()`);
    await evaluate("Array.from(document.querySelectorAll('[data-test=role-rename]')).find(e=>e.getClientRects().length).click()");
    await waitFor("Array.from(document.querySelectorAll('[data-test=role-editor]')).some(e=>e.getClientRects().length && e.querySelector('[data-test=role-status]') && e.querySelector('[data-test=role-rename]').disabled)", "save member name");
    const updated = await request(`/api/ext/local-cli/roles/${ownGroup}`);
    assert.equal(updated.members.find(m=>m.id===worker.id).name, name);
  }
  await evaluate("(()=>{const e=document.querySelector('[data-test=role-instructions]');e.value='Unsaved planning draft';e.dispatchEvent(new Event('input',{bubbles:true}));})()");
  await renameVisible("审查与验收");
  assert.equal(await evaluate("document.querySelector('[data-test=role-instructions]').value"), "Unsaved planning draft");
  await evaluate("(()=>{const e=document.querySelector('[data-test=role-instructions]');e.value='Review only: native chat validation';e.dispatchEvent(new Event('input',{bubbles:true}));})()");
  await waitFor("Array.from(document.querySelectorAll('[data-test=switch-审查与验收]')).some(e=>e.getClientRects().length && e.classList.contains('font-medium'))", "active chat follows renamed worker");
  await evaluate(
    "document.querySelector('[data-test=v2-side-close]').click();document.querySelector('[data-test=v2-tab-graph]').click()",
  );
  await waitFor(
    "document.querySelector('[data-test=v2-tab-graph-page] [role=radio]')",
    "group graph",
  );
  await evaluate(
    "document.querySelector('[data-test=v2-tab-graph-page] [role=radio]').click()",
  );
  const nodeSelector = `.vue-flow__node[data-id="${worker.id}"]`;
  await waitFor(
    `document.querySelector(${JSON.stringify(nodeSelector)})`,
    "worker network node",
  );
  await evaluate(
    `document.querySelector(${JSON.stringify(nodeSelector)}).click()`,
  );
  await waitFor(
    `document.querySelector('[data-test=role-member]')?.value===${JSON.stringify(worker.id)}`,
    "selected network agent role",
  );
  assert.equal(
    await evaluate("document.querySelector('[data-test=role-kind]').value"),
    "reviewer",
  );
  assert.equal(await evaluate("document.querySelector('[data-test=role-name]').value"), "审查与验收");
  await renameVisible("源码审查");
  await waitFor(`document.querySelector(${JSON.stringify(nodeSelector)})?.innerText.includes('源码审查')`, "renamed graph label");
  await evaluate(
    "(()=>{const e=document.querySelector('[data-test=role-instructions]');e.value='Review only: edited from Graph';e.dispatchEvent(new Event('input',{bubbles:true}));})()",
  );
  await evaluate("document.querySelector('[data-test=role-apply]').click()");
  await waitFor(
    "document.querySelector('[data-test=role-status]')",
    "save role in graph",
  );
  if (process.env.KT_TEST_SHOTS) {
    const screenshot = await call("Page.captureScreenshot", { format: "png" });
    await writeFile(
      process.env.KT_TEST_SHOTS,
      Buffer.from(screenshot.data, "base64"),
    );
  }
  await evaluate("document.querySelector('[data-test=v2-tab-chat]').click()");
  await waitFor("Array.from(document.querySelectorAll('[data-test=switch-源码审查]')).some(e=>e.getClientRects().length && e.classList.contains('font-medium'))", "chat follows Graph rename");
  await evaluate(
    "document.querySelector('[data-test=v2-tab-settings]').click()",
  );
  await waitFor(
    "document.querySelector('[data-section=roles]')",
    "group settings role section",
  );
  await evaluate("document.querySelector('[data-section=roles]').click()");
  await waitFor(
    "document.querySelectorAll('[data-test=role-member] option').length===2",
    "settings role editor",
  );
  await evaluate(
    `(()=>{const e=document.querySelector('[data-test=role-member]');e.value=${JSON.stringify(worker.id)};e.dispatchEvent(new Event('change',{bubbles:true}));})()`,
  );
  await pause(200);
  assert.equal(
    await evaluate(
      "document.querySelector('[data-test=role-instructions]').value",
    ),
    "Review only: edited from Graph",
  );
  assert.equal(await evaluate("document.querySelector('[data-test=role-name]').value"), "源码审查");
  await renameVisible("代码验收");
  if (access) {
    await evaluate("document.querySelector('[data-section=workspace]').click()");
    await waitFor("document.querySelector('[data-test=workspace-access-rule-allow]')?.value.includes('Bash(touch allow-check)')", "settings shows rules saved at creation");
    await evaluate("(()=>{const e=document.querySelector('[data-test=workspace-access-cli]');e.value='cursor';e.dispatchEvent(new Event('change',{bubbles:true}));})()");
    await waitFor("document.querySelector('[data-test=workspace-access]')?.innerText.includes('.cursor/cli.json')", "Cursor project permissions");
    await evaluate("(()=>{document.querySelector('[data-test=workspace-access-rules]').open=true;const e=document.querySelector('[data-test=workspace-access-rule-deny]');e.value='Read(private.txt)';e.dispatchEvent(new Event('input',{bubbles:true}));})()");
    await evaluate("document.querySelector('[data-test=workspace-access-save]').click()");
    await waitFor("document.querySelector('[data-test=workspace-access] [role=status]')", "saved Cursor workspace rules");
    const cursor = await request("/api/ext/local-cli/workspace-access?cli=cursor&path=" + encodeURIComponent(workspace));
    assert.deepEqual(cursor.rules, { allow: [], deny: ["Read(private.txt)"] });
  }
  await evaluate("document.querySelector('[data-test=v2-tab-chat]').click()");
  await waitFor("Array.from(document.querySelectorAll('[data-test=switch-代码验收]')).some(e=>e.getClientRects().length && e.classList.contains('font-medium'))", "chat follows Settings rename");
  if (access) {
    const subfolder = await mkdtemp(join(workspace, "extra-worker-"));
    const invalid = await fetch(`${base}/api/ext/local-cli/workspace-access/${ownGroup}/creatures`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ name: "invalid-workspace", config_path: "@local-cli/creatures/qoder", pwd: join(subfolder, "missing") }),
    });
    assert.equal(invalid.status, 400);
    assert.equal((await request(`/api/ext/local-cli/roles/${ownGroup}`)).members.length, 2);
    await waitFor("document.querySelector('[data-test=rail-add-agents]') || document.querySelector('[data-test=rail-add-collapsed]')", "add group member");
    await evaluate("(document.querySelector('[data-test=rail-add-agents]') || document.querySelector('[data-test=rail-add-collapsed]')).click()");
    await waitFor("document.querySelector('[data-test=add-workspace-input]')", "add member workspace");
    assert.equal(await evaluate("document.querySelector('[data-test=add-workspace-input]').placeholder"), workspace);
    await evaluate(`(()=>{const set=(key,value)=>{const e=document.querySelector('[data-test='+ key +']');e.value=value;e.dispatchEvent(new Event('input',{bubbles:true}));};set('add-name','workspace-check');set('add-path-input','@local-cli/creatures/qoder');set('add-workspace-input',${JSON.stringify(subfolder)});document.querySelector('[data-test=add-submit]').click()})()`);
    await waitFor("!document.querySelector('[data-test=add-dialog]')", "member starts in selected workspace");
    const working = await request(`/api/sessions/${ownGroup}/creatures/workspace-check/working-dir`);
    assert.equal(working.pwd, subfolder);
    console.log("WORKSPACE_UI_PASS: saved pre-approvals, shared team workspace and member override");
  }
  assert.equal(exceptions.length, 0, "Uncaught browser exception");
  await evaluate("document.querySelector('[data-test=rail-nav-lab]').click()");
  await waitFor(
    "document.querySelector('[data-test=lab-graph-all]')",
    "Lab network entry",
  );
  await evaluate("document.querySelector('[data-test=lab-graph-all]').click()");
  await waitFor(
    `Array.from(document.querySelectorAll(${JSON.stringify(nodeSelector)})).some(e=>e.getClientRects().length)`,
    "agent in all-groups network",
  );
  await evaluate(
    `Array.from(document.querySelectorAll(${JSON.stringify(nodeSelector)})).find(e=>e.getClientRects().length).click()`,
  );
  await waitFor(
    `Array.from(document.querySelectorAll('[data-test=role-editor]')).some(e=>e.getClientRects().length && e.querySelector('[data-test=role-member]')?.value===${JSON.stringify(worker.id)})`,
    "Lab network agent editor",
  );
  const networkRole = await evaluate(
    "Array.from(document.querySelectorAll('[data-test=role-editor]')).find(e=>e.getClientRects().length)?.querySelector('[data-test=role-instructions]')?.value",
  );
  assert.equal(networkRole, "Review only: edited from Graph");
  assert.equal(await evaluate("Array.from(document.querySelectorAll('[data-test=role-editor]')).find(e=>e.getClientRects().length)?.querySelector('[data-test=role-name]')?.value"), "代码验收");
  console.log(
    "NATIVE_ROLE_UI_PASS: Lab creation; rename from Chat, Graph and Settings; names, roles and stable IDs agree in Lab network",
  );
} finally {
  if (!ownGroup) {
    const active = await request("/api/sessions/active").catch(() => []);
    ownGroup = active.find((group) => group.name === testName)?.session_id;
  }
  if (ownGroup)
    await request(`/api/sessions/active/${ownGroup}`, { method: "DELETE" });
  socket?.close();
  if (chrome.exitCode === null) chrome.kill("SIGTERM");
  await Promise.race([
    new Promise((resolve) => chrome.once("exit", resolve)),
    pause(3000),
  ]);
  await rm(profile, { recursive: true, force: true, maxRetries: 6, retryDelay: 200 });
  await rm(workspace, { recursive: true, force: true });
}
