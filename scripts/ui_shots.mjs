// Screenshots of a run in the web UI, for the thesis (docs/thesis/src/figures).
//
// The web UI keeps a run in the memory of the page, so a run cannot be reopened by its address.
// This script therefore drives one headless Chrome through the DevTools protocol, and every
// subcommand works on the same page, which stays open between the calls.
//
// Usage (from the root of the repository, with the stack running, see infra/pdc/README.md):
//   node scripts/ui_shots.mjs launch                    start the headless Chrome (keeps running)
//   node scripts/ui_shots.mjs open                      load the web UI
//   node scripts/ui_shots.mjs request <name> --paid     send a request of REQUESTS, wait for the job
//   node scripts/ui_shots.mjs approve all|<i,j,...>     tick planned steps of the proposal (from 0)
//   node scripts/ui_shots.mjs execute                   execute the ticked steps
//   node scripts/ui_shots.mjs sign | decline | exchange press the button of the contract panel
//   node scripts/ui_shots.mjs shot <file.png> <css selector> [<css selector> ...]
//   node scripts/ui_shots.mjs job <file.json>           store the record of the current job
//   node scripts/ui_shots.mjs text <css selector>       print the text of an element
//   node scripts/ui_shots.mjs quit                      close the Chrome
//
// `request` calls the language model with the key of the stack, so it costs money and it needs
// --paid. No other subcommand calls a model. Needs Node 22 or later (global WebSocket), no packages.

import { spawn } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";

const UI = process.env.WEB_UI_URL ?? "http://localhost:3001";
const ORCHESTRATOR = process.env.ORCHESTRATOR_HOST_URL ?? "http://localhost:8000";
const PORT = Number(process.env.UI_SHOTS_PORT ?? 9333);
const CHROME = process.env.CHROME_PATH ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";
// CSS pixels; with 1200 the timeline column is about 740 pixels wide. A card whose table is wider
// than that needs a wider window (UI_SHOTS_WIDTH); the page keeps its state when the width changes.
const WIDTH = Number(process.env.UI_SHOTS_WIDTH ?? 1200);
const HEIGHT = 1000;
const SCALE = 2;      // device pixels per CSS pixel, for print

const REQUESTS = {
  // The running scenario of the thesis (docs/demo-pdc-adatcsere.md, step 2).
  scenario: "Az UpskillCorp L&D csapata a BME VIK tárgykínálata alapján szeretne belső képzési ajánlót " +
    "építeni: mely tárgyak fedik a hiányzó készségeket, és mi az előtanulmányi sorrendjük. Nem kereskedelmi, " +
    "EU-n belüli felhasználás. Javasolj szolgáltatási láncot az adatforrástól a felhasználóig.",
  // The same request for commercial use (docs/demo-pdc-adatcsere.md, step 6).
  commercial: "Az UpskillCorp L&D csapata a BME VIK tárgykínálata alapján szeretne belső képzési ajánlót " +
    "építeni: mely tárgyak fedik a hiányzó készségeket, és mi az előtanulmányi sorrendjük. Kereskedelmi " +
    "felhasználás, EU-n belül. Javasolj szolgáltatási láncot az adatforrástól a felhasználóig.",
};

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function connect() {
  const targets = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
  const page = targets.find((t) => t.type === "page");
  if (!page) throw new Error("no page target; run `launch` first");
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((ok, fail) => { ws.onopen = ok; ws.onerror = () => fail(new Error("cannot connect to Chrome")); });
  let seq = 0;
  const pending = new Map();
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (!msg.id || !pending.has(msg.id)) return;
    const { ok, fail } = pending.get(msg.id);
    pending.delete(msg.id);
    if (msg.error) fail(new Error(msg.error.message)); else ok(msg.result);
  };
  const send = (method, params = {}) => new Promise((ok, fail) => {
    const id = ++seq;
    pending.set(id, { ok, fail });
    ws.send(JSON.stringify({ id, method, params }));
  });
  // Evaluate an expression in the page and return its JSON-serializable value.
  const evaluate = async (expression) => {
    const res = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (res.exceptionDetails) throw new Error(res.exceptionDetails.exception?.description ?? res.exceptionDetails.text);
    return res.result.value;
  };
  await send("Emulation.setDeviceMetricsOverride", { width: WIDTH, height: HEIGHT, deviceScaleFactor: SCALE, mobile: false });
  await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: "light" }] });
  return { send, evaluate, close: () => ws.close() };
}

async function waitFor(evaluate, expression, what, timeoutMs = 30_000) {
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    const value = await evaluate(expression);
    if (value) return value;
    if (Date.now() > deadline) throw new Error(`timed out waiting for ${what}`);
    await sleep(500);
  }
}

const jobIdExpr = `(document.querySelector(".chat p code")?.textContent ?? null)`;
const notBusyExpr = `!document.querySelector('.chat button[type="submit"]')?.disabled`;
// Presses the button with the given label and reports whether it existed and was enabled.
const pressExpr = (label) => `(() => {
  const b = [...document.querySelectorAll("button")].find((x) => x.textContent.trim() === ${JSON.stringify(label)});
  if (!b || b.disabled) return false;
  b.click();
  return true;
})()`;

const commands = {
  async launch() {
    const profile = join(tmpdir(), `ui-shots-profile-${Date.now()}`);
    mkdirSync(profile, { recursive: true });
    const child = spawn(CHROME, [
      "--headless=new", `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`,
      `--window-size=${WIDTH},${HEIGHT}`, "--no-first-run", "--hide-scrollbars", "about:blank",
    ], { detached: true, stdio: "ignore" });
    child.unref();
    for (let i = 0; i < 40; i++) {
      try { await fetch(`http://127.0.0.1:${PORT}/json/version`); console.log(`Chrome is listening on port ${PORT}`); return; }
      catch { await sleep(250); }
    }
    throw new Error("Chrome did not start");
  },

  async open() {
    const { send, evaluate, close } = await connect();
    await send("Page.navigate", { url: UI });
    // The header shows the answer of the health route; the mandate badge only appears once it arrived.
    await waitFor(evaluate, `document.querySelectorAll(".chips .badge").length >= 3 && !!document.querySelector(".chat textarea")`, "the web UI and the mediator behind it");
    console.log(await evaluate(`[...document.querySelectorAll(".chips .badge")].map((b) => b.textContent).join(" | ")`));
    close();
  },

  async request(name, flag) {
    const message = REQUESTS[name];
    if (!message) throw new Error(`unknown request "${name}"; known: ${Object.keys(REQUESTS).join(", ")}`);
    if (flag !== "--paid") throw new Error("`request` calls the language model and costs money: pass --paid");
    const { evaluate, close } = await connect();
    // A controlled React field only notices a value that is set through the native setter.
    await evaluate(`(() => {
      const ta = document.querySelector(".chat textarea");
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, ${JSON.stringify(message)});
      ta.dispatchEvent(new Event("input", { bubbles: true }));
      const box = document.querySelector('.chat input[type="checkbox"]');
      if (!box.checked) box.click();
    })()`);
    await sleep(300);
    const before = await evaluate(jobIdExpr);
    if (!await evaluate(pressExpr("Indítás"))) throw new Error("the start button is not available");
    const id = await waitFor(evaluate, `(() => { const id = ${jobIdExpr}; return id && id !== ${JSON.stringify(before)} ? id : null; })()`, "the job id");
    console.log(`job ${id}`);
    for (;;) {
      const view = await (await fetch(`${ORCHESTRATOR}/jobs/${id}`)).json();
      if (view.status !== "running") { console.log(`status ${view.status}`); break; }
      await sleep(3000);
    }
    await waitFor(evaluate, notBusyExpr, "the page to show the finished job");
    close();
  },

  async approve(which = "all") {
    const { evaluate, close } = await connect();
    const count = await evaluate(`document.querySelectorAll('.approve input[type="checkbox"]').length`);
    const wanted = which === "all" ? [...Array(count).keys()] : which.split(",").map(Number);
    await evaluate(`(() => {
      const boxes = [...document.querySelectorAll('.approve input[type="checkbox"]')];
      for (const i of ${JSON.stringify(wanted)}) if (!boxes[i].checked) boxes[i].click();
    })()`);
    console.log(`ticked ${wanted.length} of ${count} planned steps; \`execute\` sends them`);
    close();
  },

  async execute() {
    const { evaluate, close } = await connect();
    if (!await evaluate(pressExpr("Jóváhagyott lépések végrehajtása"))) throw new Error("nothing is ticked, or the form is not available");
    // The approval form disappears once the steps were executed; after a failed execution it stays.
    await waitFor(evaluate, `!document.querySelector(".approve") && ${notBusyExpr}`, "the execution of the steps", 120_000);
    console.log(await evaluate(`[...document.querySelectorAll(".execution li")].map((li) => li.innerText.replace(/\\n/g, " ").slice(0, 160)).join("\\n")`));
    close();
  },

  async sign() { await contractAction("Szerződés aláírása"); },
  async decline() { await contractAction("Nem írom alá"); },

  async exchange() {
    const { evaluate, close } = await connect();
    const rows = `document.querySelectorAll(".exchange-row").length`;
    const before = await evaluate(rows);
    if (!await evaluate(pressExpr("Adatcsere kérése"))) throw new Error("the exchange button is not available");
    await waitFor(evaluate, `${rows} > ${before} && ${notBusyExpr}`, "the result of the exchange", 120_000);
    console.log(await evaluate(`[...document.querySelectorAll(".exchange-row")].at(-1).innerText.replace(/\\n/g, " | ")`));
    close();
  },

  async shot(file, ...selectors) {
    if (!file || selectors.length === 0) throw new Error("usage: shot <file.png> <css selector> [<css selector> ...]");
    const { send, evaluate, close } = await connect();
    // The union of the boxes of the selected elements, in page coordinates, with a small margin.
    const box = await evaluate(`(() => {
      const rects = ${JSON.stringify(selectors)}.map((s) => {
        const el = document.querySelector(s);
        if (!el) throw new Error("no element matches " + s);
        const r = el.getBoundingClientRect();
        return { left: r.left + scrollX, top: r.top + scrollY, right: r.right + scrollX, bottom: r.bottom + scrollY };
      });
      const m = 4;
      const left = Math.max(0, Math.min(...rects.map((r) => r.left)) - m), top = Math.max(0, Math.min(...rects.map((r) => r.top)) - m);
      return { x: left, y: top, width: Math.max(...rects.map((r) => r.right)) + m - left, height: Math.max(...rects.map((r) => r.bottom)) + m - top };
    })()`);
    const { data } = await send("Page.captureScreenshot", { format: "png", clip: { ...box, scale: 1 }, captureBeyondViewport: true });
    const out = resolve(file);
    mkdirSync(dirname(out), { recursive: true });
    writeFileSync(out, Buffer.from(data, "base64"));
    console.log(`${out}: ${Math.round(box.width * SCALE)} x ${Math.round(box.height * SCALE)} px`);
    close();
  },

  async job(file) {
    if (!file) throw new Error("usage: job <file.json>");
    const { evaluate, close } = await connect();
    const id = await evaluate(jobIdExpr);
    close();
    if (!id) throw new Error("the page shows no job");
    const view = await (await fetch(`${ORCHESTRATOR}/jobs/${id}`)).json();
    const out = resolve(file);
    mkdirSync(dirname(out), { recursive: true });
    writeFileSync(out, JSON.stringify(view, null, 2) + "\n");
    console.log(`${out}: job ${id}, status ${view.status}`);
  },

  async text(selector) {
    const { evaluate, close } = await connect();
    console.log(await evaluate(`document.querySelector(${JSON.stringify(selector)})?.innerText ?? "(no such element)"`));
    close();
  },

  async quit() {
    const { send } = await connect();
    await send("Browser.close").catch(() => {});
    console.log("Chrome closed");
  },
};

async function contractAction(label) {
  const { evaluate, close } = await connect();
  const badge = `(document.querySelector(".contract header .badge")?.textContent ?? null)`;
  const before = await evaluate(badge);
  if (!await evaluate(pressExpr(label))) throw new Error(`the button "${label}" is not available`);
  await waitFor(evaluate, `${badge} !== ${JSON.stringify(before)} && ${notBusyExpr}`, "the new state of the contract", 60_000);
  console.log(`contract: ${before} -> ${await evaluate(badge)}`);
  close();
}

const [name, ...args] = process.argv.slice(2);
if (!commands[name]) {
  console.error(`usage: node scripts/ui_shots.mjs ${Object.keys(commands).join("|")} ...`);
  process.exit(2);
}
commands[name](...args).then(() => process.exit(0), (err) => { console.error(`error: ${err.message}`); process.exit(1); });
