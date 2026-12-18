#!/usr/bin/env node
/**
 * Opaque-box Headless Chrome CDP Rendered E2E Verifier for EcoWings.
 *
 * Uses ONLY Node.js v26+ built-ins (`node:*` + globalThis.WebSocket) and
 * Chrome DevTools Protocol against Google Chrome headless.
 *
 * Usage:
 *   node tests/e2e/verify_rendered_e2e.mjs
 *   node tests/e2e/verify_rendered_e2e.mjs --base-url http://127.0.0.1:8000
 */

import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, "..", "..");
const CHROME_PATH =
  process.env.ECOWINGS_CHROME_PATH ||
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";

const PRESETS = {
  farmer: {
    email: "ramesh.farmer@ecowings.in",
    password: "Farmer@123",
    role: "farmer",
    nameHint: "Ramesh",
  },
  admin: {
    email: "admin.crm@ecowings.in",
    password: "Admin@123",
    role: "admin",
    nameHint: "Priya",
  },
};

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function getArgBaseUrl() {
  const args = process.argv.slice(2);
  for (let i = 0; i < args.length; i++) {
    if (args[i] === "--base-url" && args[i + 1]) {
      return args[i + 1];
    }
    if (args[i].startsWith("--base-url=")) {
      return args[i].slice("--base-url=".length);
    }
  }
  return process.env.ECOWINGS_BASE_URL || "";
}

function findFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on("error", reject);
    srv.listen(0, "127.0.0.1", () => {
      const addr = srv.address();
      const port = typeof addr === "object" && addr ? addr.port : 0;
      srv.close((err) => (err ? reject(err) : resolve(port)));
    });
  });
}

function killProcessTree(pid) {
  if (!pid) return;
  if (process.platform === "win32") {
    spawnSync("taskkill", ["/PID", String(pid), "/T", "/F"], {
      stdio: "ignore",
    });
  } else {
    try {
      process.kill(pid, "SIGKILL");
    } catch {
      // ignore already exited
    }
  }
}

async function waitForChromeExitOrKill(proc, gracefulMs = 1200) {
  if (!proc) return;
  const waitExit = (ms) =>
    new Promise((resolve) => {
      if (proc.exitCode !== null || proc.killed) {
        resolve(true);
        return;
      }
      const timer = setTimeout(() => {
        proc.removeListener("exit", onDone);
        proc.removeListener("close", onDone);
        resolve(false);
      }, ms);
      const onDone = () => {
        clearTimeout(timer);
        proc.removeListener("exit", onDone);
        proc.removeListener("close", onDone);
        resolve(true);
      };
      proc.once("exit", onDone);
      proc.once("close", onDone);
    });

  const exitedGracefully = await waitExit(gracefulMs);
  if (!exitedGracefully && proc.exitCode === null) {
    killProcessTree(proc.pid);
    await waitExit(2500);
  }
}

async function waitForHealth(baseUrl, timeoutMs = 15000, appProc = null) {
  const deadline = Date.now() + timeoutMs;
  let lastErr = "not started";
  while (Date.now() < deadline) {
    if (appProc && appProc.exitCode !== null) {
      throw new Error(`app.py exited prematurely with code ${appProc.exitCode}`);
    }
    try {
      const res = await fetch(`${baseUrl}/api/health`);
      if (res.ok) {
        const body = await res.json();
        if (body && body.status === "ok") {
          return;
        }
      }
      lastErr = `HTTP ${res.status}`;
    } catch (err) {
      lastErr = err instanceof Error ? err.message : String(err);
    }
    await sleep(150);
  }
  throw new Error(`Timed out waiting for ${baseUrl}/api/health (${lastErr})`);
}

async function startIsolatedServer() {
  const appPath = path.join(PROJECT_ROOT, "app.py");
  if (!fs.existsSync(appPath)) {
    throw new Error(`Missing app.py at ${appPath}`);
  }
  const tmpBase = process.env.ECOWINGS_TMP_DIR || os.tmpdir();
  const dataDir = fs.mkdtempSync(path.join(tmpBase, "ecowings_cdp_data_"));
  const logDir = fs.mkdtempSync(path.join(tmpBase, "ecowings_cdp_logs_"));
  const port = await findFreePort();
  const baseUrl = `http://127.0.0.1:${port}`;
  const outFd = fs.openSync(path.join(logDir, "stdout.log"), "w");
  const errFd = fs.openSync(path.join(logDir, "stderr.log"), "w");

  const proc = spawn("python", [appPath], {
    cwd: PROJECT_ROOT,
    env: {
      ...process.env,
      ECOWINGS_PORT: String(port),
      ECOWINGS_DATA_DIR: dataDir,
      PYTHONUTF8: "1",
      PYTHONIOENCODING: "utf-8",
    },
    stdio: ["ignore", outFd, errFd],
  });

  try {
    await waitForHealth(baseUrl, 15000, proc);
  } catch (err) {
    killProcessTree(proc.pid);
    try { fs.closeSync(outFd); } catch {}
    try { fs.closeSync(errFd); } catch {}
    const stderrTail = fs.existsSync(path.join(logDir, "stderr.log"))
      ? fs.readFileSync(path.join(logDir, "stderr.log"), "utf8").slice(-2000)
      : "";
    fs.rmSync(dataDir, { recursive: true, force: true });
    fs.rmSync(logDir, { recursive: true, force: true });
    throw new Error(`${err.message}\nSTDERR:\n${stderrTail}`);
  }

  return {
    baseUrl,
    cleanup() {
      killProcessTree(proc.pid);
      try { fs.closeSync(outFd); } catch {}
      try { fs.closeSync(errFd); } catch {}
      try {
        fs.rmSync(dataDir, { recursive: true, force: true, maxRetries: 10, retryDelay: 150 });
      } catch {}
      try {
        fs.rmSync(logDir, { recursive: true, force: true, maxRetries: 10, retryDelay: 150 });
      } catch {}
    },
  };
}

class CDPClient {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.nextId = 1;
    this.pending = new Map();
    this.listeners = new Map();
  }

  async connect() {
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error("WebSocket connect timeout")), 10000);
      this.ws.addEventListener("open", () => {
        clearTimeout(timer);
        resolve();
      });
      this.ws.addEventListener("error", (ev) => {
        clearTimeout(timer);
        reject(new Error(`WebSocket error: ${ev.message || "unknown"}`));
      });
    });

    this.ws.addEventListener("message", (event) => {
      const msg = JSON.parse(typeof event.data === "string" ? event.data : String(event.data));
      if (msg.id !== undefined) {
        const entry = this.pending.get(msg.id);
        if (entry) {
          this.pending.delete(msg.id);
          if (msg.error) {
            entry.reject(new Error(`CDP ${entry.method}: ${JSON.stringify(msg.error)}`));
          } else {
            entry.resolve(msg.result || {});
          }
        }
      } else if (msg.method) {
        const handlers = this.listeners.get(msg.method);
        if (handlers) {
          for (const fn of handlers) fn(msg.params || {});
        }
      }
    });
  }

  on(method, handler) {
    if (!this.listeners.has(method)) {
      this.listeners.set(method, []);
    }
    this.listeners.get(method).push(handler);
  }

  once(method, handler) {
    const wrapper = (params) => {
      const list = this.listeners.get(method) || [];
      this.listeners.set(method, list.filter((fn) => fn !== wrapper));
      handler(params);
    };
    this.on(method, wrapper);
    return wrapper;
  }

  send(method, params = {}, timeoutMs = 15000) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`CDP command timed out: ${method}`));
      }, timeoutMs);
      this.pending.set(id, {
        method,
        resolve: (res) => {
          clearTimeout(timer);
          resolve(res);
        },
        reject: (err) => {
          clearTimeout(timer);
          reject(err);
        },
      });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  async evaluate(expression) {
    const wrapped = `(async () => { return (${expression}); })()`;
    const res = await this.send("Runtime.evaluate", {
      expression: wrapped,
      returnByValue: true,
      awaitPromise: true,
    });
    if (res.exceptionDetails) {
      throw new Error(`Page eval exception: ${JSON.stringify(res.exceptionDetails)}`);
    }
    return res.result ? res.result.value : undefined;
  }

  async navigate(url) {
    const loadPromise = new Promise((resolve) => {
      const timer = setTimeout(resolve, 8000);
      this.once("Page.loadEventFired", () => {
        clearTimeout(timer);
        resolve();
      });
    });
    await this.send("Page.navigate", { url });
    await loadPromise;
    await sleep(450);
  }

  async reload() {
    const loadPromise = new Promise((resolve) => {
      const timer = setTimeout(resolve, 8000);
      this.once("Page.loadEventFired", () => {
        clearTimeout(timer);
        resolve();
      });
    });
    await this.send("Page.reload", { ignoreCache: true });
    await loadPromise;
    await sleep(450);
  }

  close() {
    try {
      this.ws.close();
    } catch {
      // ignore
    }
  }
}

async function launchChromeCDP() {
  if (!fs.existsSync(CHROME_PATH)) {
    throw new Error(`Chrome executable not found at ${CHROME_PATH}`);
  }
  const tmpBase = process.env.ECOWINGS_TMP_DIR || os.tmpdir();
  const profileDir = fs.mkdtempSync(path.join(tmpBase, "ecowings_chrome_"));
  const chromeArgs = [
    "--headless=new",
    "--no-sandbox",
    "--disable-gpu",
    "--disable-crash-reporter",
    "--no-first-run",
    "--no-default-browser-check",
    "--remote-debugging-port=0",
    "--window-size=1440,900",
    `--user-data-dir=${profileDir}`,
    "about:blank",
  ];

  const chrome = spawn(CHROME_PATH, chromeArgs, {
    stdio: ["ignore", "pipe", "pipe"],
  });

  const cleanupProfileAndProc = async (cdpClient = null) => {
    if (cdpClient) {
      try {
        await Promise.race([
          cdpClient.send("Browser.close", {}, 1500).catch(() => {}),
          sleep(1500),
        ]);
      } catch {
        // ignore if WebSocket is closed
      }
      cdpClient.close();
    }
    await waitForChromeExitOrKill(chrome, 1200);
    try { chrome.stdout?.destroy(); } catch {}
    try { chrome.stderr?.destroy(); } catch {}
    try { chrome.unref(); } catch {}
    await sleep(200);
    try {
      fs.rmSync(profileDir, { recursive: true, force: true, maxRetries: 20, retryDelay: 200 });
    } catch {
      // Best-effort cleanup if Windows transiently holds a profile lock
    }
  };

  let wsBrowserUrl;
  try {
    wsBrowserUrl = await new Promise((resolve, reject) => {
      let stderrBuf = "";
      const onData = (chunk) => {
        stderrBuf += chunk.toString("utf8");
        const m = stderrBuf.match(/DevTools listening on (ws:\/\/[^\s]+)/);
        if (m) {
          clearTimeout(timer);
          chrome.stderr.removeListener("data", onData);
          chrome.removeListener("exit", onExit);
          resolve(m[1]);
        }
      };
      const onExit = (code) => {
        clearTimeout(timer);
        chrome.stderr.removeListener("data", onData);
        reject(new Error(`Chrome exited prematurely (${code}). stderr=${stderrBuf}`));
      };
      const timer = setTimeout(() => {
        chrome.stderr.removeListener("data", onData);
        chrome.removeListener("exit", onExit);
        reject(new Error(`Chrome CDP startup timeout. stderr=${stderrBuf}`));
      }, 15000);

      chrome.stderr.on("data", onData);
      chrome.once("exit", onExit);
    });

    const cdpUrl = new URL(wsBrowserUrl);
    const targetsRes = await fetch(`http://127.0.0.1:${cdpUrl.port}/json/list`);
    const targets = await targetsRes.json();
    const pageTarget = targets.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
    if (!pageTarget) {
      throw new Error(`No CDP page target found in ${JSON.stringify(targets)}`);
    }

    const cdp = new CDPClient(pageTarget.webSocketDebuggerUrl);
    await cdp.connect();
    await cdp.send("Page.enable");
    await cdp.send("Runtime.enable");
    await cdp.send("Network.enable");
    await cdp.send("Log.enable");

    return {
      cdp,
      async cleanup() {
        await cleanupProfileAndProc(cdp);
      },
    };
  } catch (err) {
    await cleanupProfileAndProc(null);
    throw err;
  }
}

function assert(cond, msg) {
  if (!cond) {
    throw new Error(msg);
  }
}

async function uiSwitchRole(cdp, roleKey) {
  const preset = PRESETS[roleKey];
  const result = await cdp.evaluate(`(() => {
    const email = ${JSON.stringify(preset.email)};
    const password = ${JSON.stringify(preset.password)};
    const role = ${JSON.stringify(preset.role)};
    const nameHint = ${JSON.stringify(preset.nameHint)}.toLowerCase();

    const visible = (el) => {
      if (!el) return false;
      const st = getComputedStyle(el);
      return st.display !== "none" && st.visibility !== "hidden";
    };

    // 1. Try one-click preset buttons/controls
    const buttons = Array.from(document.querySelectorAll("button, a, [role='button']"));
    const presetBtn = buttons.find((b) => {
      const txt = (b.textContent || "").toLowerCase();
      const attr = ((b.getAttribute("data-role") || "") + " " + (b.getAttribute("data-email") || "")).toLowerCase();
      return visible(b) && !/logout|sign out/i.test(txt) && (
        attr.includes(role) ||
        attr.includes(email) ||
        txt.includes(email) ||
        (txt.includes(role) && (txt.includes("login") || txt.includes("switch") || txt.includes("preset") || txt.includes("demo") || txt.includes(nameHint)))
      );
    });
    if (presetBtn) {
      presetBtn.click();
      return { method: "preset-button", label: (presetBtn.textContent || "").trim() };
    }

    // 2. Try preset <select> dropdown
    const selects = Array.from(document.querySelectorAll("select"));
    for (const sel of selects) {
      const opt = Array.from(sel.options).find((o) => {
        const v = (o.value + " " + o.textContent).toLowerCase();
        return v.includes(role) || v.includes(email);
      });
      if (opt) {
        sel.value = opt.value;
        sel.dispatchEvent(new Event("change", { bubbles: true }));
        return { method: "preset-select", value: opt.value };
      }
    }

    // 3. Try opening login modal or filling email/password form directly
    const openLoginBtn = buttons.find((b) => visible(b) && /sign in|login|account|switch/i.test(b.textContent || ""));
    if (openLoginBtn) openLoginBtn.click();

    const emailInput = document.querySelector("input[type='email'], input[name*='email' i]");
    const passInput = document.querySelector("input[type='password'], input[name*='pass' i]");
    if (emailInput && passInput) {
      emailInput.value = email;
      emailInput.dispatchEvent(new Event("input", { bubbles: true }));
      passInput.value = password;
      passInput.dispatchEvent(new Event("input", { bubbles: true }));
      const form = emailInput.closest("form");
      const submit = form ? form.querySelector("button[type='submit'], button, input[type='submit']") : null;
      if (submit) {
        submit.click();
      } else if (form) {
        form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
      }
      return { method: "login-form" };
    }
    return { method: "none" };
  })()`);

  await sleep(600);

  // Verify session actually changed via same-origin fetch; if UI opened a modal asynchronously, retry form fill
  let me = await cdp.evaluate(`fetch('/api/auth/me', { credentials: 'same-origin' }).then(r => r.json())`);
  if (!me?.user || me.user.role !== preset.role) {
    await cdp.evaluate(`(() => {
      const email = ${JSON.stringify(preset.email)};
      const password = ${JSON.stringify(preset.password)};
      const role = ${JSON.stringify(preset.role)};
      const visible = (el) => {
        if (!el) return false;
        const st = getComputedStyle(el);
        return st.display !== "none" && st.visibility !== "hidden" && el.getBoundingClientRect().width > 0;
      };
      const presetBtn = Array.from(document.querySelectorAll("button, [role='button']")).find((b) => {
        if (b.closest("main")) return false;
        if (!visible(b)) return false;
        const txt = (b.textContent || "").toLowerCase();
        return txt.includes(email) || (txt.includes(role) && !/logout|sign out/i.test(txt));
      });
      if (presetBtn) { presetBtn.click(); return; }
      const emailInput = document.querySelector("input[type='email'], input[name*='email' i]");
      const passInput = document.querySelector("input[type='password'], input[name*='pass' i]");
      if (emailInput && passInput) {
        emailInput.value = email;
        emailInput.dispatchEvent(new Event("input", { bubbles: true }));
        passInput.value = password;
        passInput.dispatchEvent(new Event("input", { bubbles: true }));
        const form = emailInput.closest("form");
        const submit = form ? form.querySelector("button[type='submit'], button") : null;
        if (submit) submit.click();
      }
    })()`);
    await sleep(600);
    me = await cdp.evaluate(`fetch('/api/auth/me', { credentials: 'same-origin' }).then(r => r.json())`);
  }

  assert(
    me?.user && me.user.role === preset.role,
    `Expected UI role switch to '${preset.role}' (${result.method}), got user=${JSON.stringify(me?.user)}`
  );
  return result;
}

async function runRenderedChecks(baseUrl) {
  const { cdp, cleanup } = await launchChromeCDP();
  const consoleErrors = [];
  const pageErrors = [];
  const http5xx = [];
  const failedRequests = [];
  let sensorResponseCount = 0;

  cdp.on("Runtime.consoleAPICalled", (params) => {
    if (params.type === "error") {
      const txt = (params.args || []).map((a) => a.value ?? a.description ?? "").join(" ");
      consoleErrors.push(txt || "console.error");
    }
  });
  cdp.on("Log.entryAdded", (params) => {
    if (params.entry && params.entry.level === "error") {
      consoleErrors.push(params.entry.text || "log error");
    }
  });
  cdp.on("Runtime.exceptionThrown", (params) => {
    pageErrors.push(params.exceptionDetails?.text || "uncaught exception");
  });
  cdp.on("Network.responseReceived", (params) => {
    if (params.response) {
      if (params.response.status >= 500) {
        http5xx.push(`${params.response.status} ${params.response.url}`);
      }
      if (params.response.status === 200 && /\/api\/soil\/sensor-reading\b/i.test(params.response.url)) {
        sensorResponseCount++;
      }
    }
  });
  cdp.on("Network.loadingFailed", (params) => {
    if (!params.canceled) {
      failedRequests.push(params.errorText || "loadingFailed");
    }
  });

  const report = {
    baseUrl,
    checks: {},
  };

  try {
    // 1. Route & Layout Audit across all 4 routes
    const routeStats = {};
    for (const route of ["/", "/forum", "/booking", "/soil-dashboard"]) {
      await cdp.navigate(`${baseUrl}${route}`);
      const info = await cdp.evaluate(`({
        title: document.title,
        textLen: (document.body.innerText || "").trim().length,
        scrollWidth: document.documentElement.scrollWidth,
        innerWidth: window.innerWidth,
        hasHorizontalOverflow: document.documentElement.scrollWidth > window.innerWidth + 2
      })`);
      assert(info.textLen > 50, `Route ${route} rendered empty body`);
      assert(!info.hasHorizontalOverflow, `Route ${route} has horizontal overflow (${info.scrollWidth} > ${info.innerWidth})`);
      routeStats[route] = info;
    }
    report.checks.routes = routeStats;

    // 2. Landing visual palette, semi-transparent ribbons, and R1 sections
    await cdp.navigate(`${baseUrl}/`);
    const landingAudit = await cdp.evaluate(`(() => {
      const parseRgb = (str) => {
        const m = (str || "").match(/rgba?\\((\\d+)\\s*,\\s*(\\d+)\\s*,\\s*(\\d+)(?:\\s*,\\s*([0-9.]+))?\\)/i);
        if (!m) return null;
        return { r: Number(m[1]), g: Number(m[2]), b: Number(m[3]), a: m[4] === undefined ? 1 : Number(m[4]) };
      };
      const bodyBg = parseRgb(getComputedStyle(document.body).backgroundColor);
      const htmlBg = parseRgb(getComputedStyle(document.documentElement).backgroundColor);
      const effectiveBg = (bodyBg && bodyBg.a > 0) ? bodyBg : (htmlBg && htmlBg.a > 0 ? htmlBg : { r: 255, g: 255, b: 255, a: 1 });
      const isLightPrimary = effectiveBg.r >= 235 && effectiveBg.g >= 235 && effectiveBg.b >= 235;

      let greenAccentCount = 0;
      let ribbonCount = 0;
      for (const el of document.querySelectorAll("*")) {
        const st = getComputedStyle(el);
        for (const prop of [st.backgroundColor, st.color, st.borderTopColor]) {
          const c = parseRgb(prop);
          if (c && c.a > 0 && c.g > c.r + 15 && c.g > c.b + 10) {
            greenAccentCount++;
          }
        }
        const bgC = parseRgb(st.backgroundColor);
        if (bgC && bgC.a > 0 && bgC.a < 1) ribbonCount++;
        if (st.backgroundImage && /rgba\\([^)]*,\\s*0?\\.\\d+\\s*\\)/i.test(st.backgroundImage)) {
          ribbonCount++;
        }
      }
      const txt = (document.body.innerText || "").toLowerCase();
      const hasSections = {
        vision: txt.includes("vision"),
        mission: txt.includes("mission"),
        farmers: txt.includes("farmer"),
        problems: txt.includes("fertilizer") || txt.includes("spraying") || txt.includes("soil"),
        services: txt.includes("forum") && txt.includes("soil"),
        join: txt.includes("join") || txt.includes("movement")
      };
      return { isLightPrimary, greenAccentCount, ribbonCount, hasSections };
    })()`);
    assert(landingAudit.isLightPrimary, `Expected white/light primary background: ${JSON.stringify(landingAudit)}`);
    assert(landingAudit.greenAccentCount > 0, "Expected green secondary palette accents in computed styles");
    assert(landingAudit.ribbonCount > 0, "Expected semi-transparent rgba ribbon styling in computed styles");
    for (const [k, v] of Object.entries(landingAudit.hasSections)) {
      assert(v, `Landing page missing R1 section/topic: ${k}`);
    }
    report.checks.landingVisuals = landingAudit;

    // 3. Soil Dashboard: 3-column side-by-side layout, sensor/manual mode, Farmer vs Admin analytics
    await cdp.navigate(`${baseUrl}/soil-dashboard`);
    const layoutAudit = await cdp.evaluate(`(() => {
      const patterns = [
        /sensor|manual|soil input|soil reading/i,
        /safe limit|icar|threshold/i,
        /recommend|fertilizer|suitable produce/i
      ];
      const mainRoot = document.querySelector("main") || document.body;
      const allEls = Array.from(mainRoot.querySelectorAll("section, article, div, aside"));
      const topLevelHeadings = (el) => {
        const h2s = Array.from(el.querySelectorAll("h2"));
        if (h2s.length > 0) return h2s;
        const h3s = Array.from(el.querySelectorAll("h3"));
        if (h3s.length > 0) return h3s;
        return Array.from(el.querySelectorAll("h1, h4"));
      };
      const findColumnBox = (idx) => {
        const targetPat = patterns[idx];
        const otherPats = patterns.filter((_, i) => i !== idx);
        const candidates = allEls.filter((el) => {
          const headings = topLevelHeadings(el);
          const hText = headings.map((h) => h.textContent || "").join(" | ");
          if (!targetPat.test(hText)) return false;
          if (otherPats.some((p) => p.test(hText))) return false;
          const r = el.getBoundingClientRect();
          return r.width >= 180 && r.height >= 100;
        });
        if (candidates.length === 0) return null;
        // Prefer the outermost single-column container (largest area without containing other columns)
        candidates.sort((a, b) => {
          const ra = a.getBoundingClientRect();
          const rb = b.getBoundingClientRect();
          return (rb.width * rb.height) - (ra.width * ra.height);
        });
        const r = candidates[0].getBoundingClientRect();
        return { left: r.left, right: r.right, top: r.top, width: r.width, height: r.height };
      };
      return {
        col1: findColumnBox(0),
        col2: findColumnBox(1),
        col3: findColumnBox(2),
        pageText: (document.body.innerText || "").toLowerCase()
      };
    })()`);

    assert(layoutAudit.col1 && layoutAudit.col2 && layoutAudit.col3, `Could not detect 3 columns: ${JSON.stringify(layoutAudit)}`);
    const { col1, col2, col3 } = layoutAudit;
    assert(col1.left < col2.left && col2.left < col3.left, `Columns not left-to-right: ${JSON.stringify({ col1, col2, col3 })}`);
    assert(col1.right <= col2.left + 24 && col2.right <= col3.left + 24, `Columns overlap horizontally: ${JSON.stringify({ col1, col2, col3 })}`);
    assert(Math.abs(col1.top - col2.top) < 80 && Math.abs(col2.top - col3.top) < 80, `Columns not vertically aligned side-by-side: ${JSON.stringify({ col1, col2, col3 })}`);

    // Trigger Sensor mode & Manual mode calculation + Save record
    const beforeSensorCount = sensorResponseCount;
    const sensorStep = await cdp.evaluate(`(async () => {
      const mainRoot = document.querySelector("main") || document.body;
      const visible = (el) => {
        if (!el) return false;
        const st = getComputedStyle(el);
        return st.display !== "none" && st.visibility !== "hidden";
      };
      const findMainBtn = (re, excludeRe = null) => {
        return Array.from(mainRoot.querySelectorAll("button, input[type='button'], input[type='submit']")).find((el) => {
          if (el.closest("nav, header, [role='tab']")) return false;
          if (el.getAttribute("role") === "tab") return false;
          if (!visible(el)) return false;
          const txt = (el.textContent || el.value || "").trim();
          if (/analytics/i.test(txt)) return false;
          if (excludeRe && excludeRe.test(txt)) return false;
          return re.test(txt);
        });
      };
      const readInputs = () => {
        const vals = {};
        for (const el of mainRoot.querySelectorAll("input, select")) {
          const k = (el.name || el.id || "").toLowerCase();
          if (k) vals[k] = String(el.value || "");
        }
        return vals;
      };

      const beforeBodyText = (document.body.innerText || "").trim();
      const beforeInputs = readInputs();
      const sensorBtn = findMainBtn(/fetch.*sensor|simulate.*sensor|sensor|simulate/i);
      if (sensorBtn) sensorBtn.click();
      await new Promise((r) => setTimeout(r, 200));
      const fetchBtn = findMainBtn(/fetch.*sensor|read.*sensor|simulate/i);
      if (fetchBtn && fetchBtn !== sensorBtn) fetchBtn.click();
      await new Promise((r) => setTimeout(r, 450));

      const afterBodyText = (document.body.innerText || "").trim();
      const afterInputs = readInputs();
      return {
        clickedSensor: Boolean(sensorBtn || fetchBtn),
        textChanged: afterBodyText !== beforeBodyText,
        inputsChanged: JSON.stringify(afterInputs) !== JSON.stringify(beforeInputs),
        hasSourceBadge: /simulat|remote/i.test(afterBodyText)
      };
    })()`);
    const afterSensorCount = sensorResponseCount;
    const sensorHasSimulatedOrReading =
      sensorStep.clickedSensor &&
      (sensorStep.textChanged || sensorStep.inputsChanged || afterSensorCount > beforeSensorCount) &&
      (sensorStep.hasSourceBadge || sensorStep.inputsChanged);
    assert(
      sensorHasSimulatedOrReading,
      `Sensor mode did not dynamically update reading/simulated state: ${JSON.stringify({ ...sensorStep, beforeSensorCount, afterSensorCount })}`
    );

    const soilInteraction = await cdp.evaluate(`(async () => {
      const mainRoot = document.querySelector("main") || document.body;
      const visible = (el) => {
        if (!el) return false;
        const st = getComputedStyle(el);
        return st.display !== "none" && st.visibility !== "hidden";
      };
      const setVal = (el, val) => {
        if (!el) return false;
        el.value = String(val);
        el.dispatchEvent(new Event("input", { bubbles: true }));
        el.dispatchEvent(new Event("change", { bubbles: true }));
        return true;
      };
      const clickMainBtn = (re, excludeAnalytics = true) => {
        const b = Array.from(mainRoot.querySelectorAll("button, input[type='button'], input[type='submit']")).find((el) => {
          if (el.closest("nav, header, [role='tab'], [role='tablist']")) return false;
          if (el.getAttribute("role") === "tab") return false;
          if (!visible(el)) return false;
          const txt = (el.textContent || el.value || "").trim();
          if (excludeAnalytics && /analytics/i.test(txt)) return false;
          return re.test(txt);
        });
        if (b) { b.click(); return (b.textContent || b.value || "").trim(); }
        return null;
      };
      const findColEl = (idx) => {
        const patterns = [
          /sensor|manual|soil input|soil reading/i,
          /safe limit|icar|threshold/i,
          /recommend|fertilizer|suitable produce/i
        ];
        const targetPat = patterns[idx];
        const otherPats = patterns.filter((_, i) => i !== idx);
        const topHeadings = (el) => {
          const h2s = Array.from(el.querySelectorAll("h2"));
          if (h2s.length > 0) return h2s;
          const h3s = Array.from(el.querySelectorAll("h3"));
          if (h3s.length > 0) return h3s;
          return Array.from(el.querySelectorAll("h1, h4"));
        };
        const cands = Array.from(mainRoot.querySelectorAll("section, article, div, aside")).filter((el) => {
          const hs = topHeadings(el).map((h) => h.textContent || "").join(" | ");
          if (!targetPat.test(hs) || otherPats.some((p) => p.test(hs))) return false;
          const r = el.getBoundingClientRect();
          return r.width >= 180 && r.height >= 100;
        });
        cands.sort((a, b) => {
          const ra = a.getBoundingClientRect();
          const rb = b.getBoundingClientRect();
          return (rb.width * rb.height) - (ra.width * ra.height);
        });
        return cands[0] || mainRoot;
      };

      clickMainBtn(/manual/i);
      const areaEl = mainRoot.querySelector("input[name*='area' i], input[id*='area' i]");
      setVal(areaEl, "3");
      const nEl = mainRoot.querySelector("input[name*='nitrogen' i], input[id*='nitrogen' i], input[name='n' i]");
      setVal(nEl, "115");

      const col2El = findColEl(1);
      const col3El = findColEl(2);
      const col3Before = (col3El.innerText || "").trim();

      const analyzeLabel =
        clickMainBtn(/^(analyze|calculate|update|get recommend|compute)/i) ||
        clickMainBtn(/analy|calculat|compute|recommend/i);
      await new Promise((r) => setTimeout(r, 500));

      const col2After = (col2El.innerText || "").trim();
      const col3After = (col3El.innerText || "").trim();

      const saveLabel = clickMainBtn(/save|submit record|persist/i, false);
      await new Promise((r) => setTimeout(r, 500));

      const bodyText = document.body.innerText || "";
      const recMatch = bodyText.match(/EW-SH-[A-Za-z0-9_-]+/);
      return {
        sensorHasSimulatedOrReading: true,
        analyzeLabel,
        saveLabel,
        col3Changed: col3After !== col3Before,
        hasFertilizerOutput:
          col3After !== col3Before &&
          /urea\\D+\\d+/i.test(col3After) &&
          /dap\\D+\\d+/i.test(col3After) &&
          /mop\\D+\\d+/i.test(col3After) &&
          /\\b(kg|bag|bags)\\b/i.test(col3After),
        hasCol2DynamicBadges: /\\b(low|deficient|optimal|high|acidic|alkaline|saline|safe)\\b/i.test(col2After),
        hasCol3ProduceAndActions: /\\b(wheat|rice|maize|mustard|crop|produce|action|apply|split|reduce|saving)\\b/i.test(col3After),
        hasRecordId: Boolean(recMatch),
        recordId: recMatch ? recMatch[0] : null
      };
    })()`);
    soilInteraction.sensorHasSimulatedOrReading = sensorHasSimulatedOrReading;
    assert(soilInteraction.hasFertilizerOutput, `Column 3 did not dynamically compute numeric Urea/DAP/MOP quantities: ${JSON.stringify(soilInteraction)}`);
    assert(soilInteraction.hasCol2DynamicBadges, `Column 2 did not display safe-limit status badges: ${JSON.stringify(soilInteraction)}`);
    assert(soilInteraction.hasCol3ProduceAndActions, `Column 3 did not display produce/action recommendations: ${JSON.stringify(soilInteraction)}`);
    assert(soilInteraction.hasRecordId && soilInteraction.recordId, `Saving soil record did not display EW-SH-... ID: ${JSON.stringify(soilInteraction)}`);

    // Farmer vs Admin restriction on Soil Analytics
    await uiSwitchRole(cdp, "farmer");
    await cdp.navigate(`${baseUrl}/soil-dashboard`);
    const farmerSoilText = await cdp.evaluate(`document.body.innerText || ""`);
    assert(!/EW-SH-\S+/.test(farmerSoilText), "Farmer view must not expose Admin soil analytics records");

    await uiSwitchRole(cdp, "admin");
    await cdp.navigate(`${baseUrl}/soil-dashboard`);
    await cdp.evaluate(`(() => {
      const candidates = Array.from(document.querySelectorAll("main button, main [role='tab'], main a, button, [role='tab'], a"));
      const tab = candidates.find((el) => {
        if (el.closest("nav, header")) return false;
        const txt = (el.textContent || "").trim();
        return /analytics|records|admin/i.test(txt) && !/login|sign in|logout|switch/i.test(txt);
      });
      if (tab) tab.click();
    })()`);
    await sleep(500);
    const adminSoilText = await cdp.evaluate(`document.body.innerText || ""`);
    assert(
      adminSoilText.includes(soilInteraction.recordId),
      `Admin Soil Analytics view did not display saved record ${soilInteraction.recordId}`
    );
    report.checks.soilDashboard = { col1, col2, col3, soilInteraction };

    // 4. Forum (/forum): Channels + Hindi/English Post & Reply + Reload Persistence
    await cdp.navigate(`${baseUrl}/forum`);
    const forumChannelsOk = await cdp.evaluate(`(() => {
      const txt = document.body.innerText || "";
      return txt.includes("Pan-India") && txt.includes("Punjab") && txt.includes("Uttar Pradesh") && txt.includes("Maharashtra");
    })()`);
    assert(forumChannelsOk, "Forum did not render Pan-India and key Indian state channels");

    const hindiTitle = "धान की फसल के लिए यूरिया सुझाव — Paddy Urea Tip";
    const hindiBody = "पौध रोपण के कितने दिन बाद पहली खाद डालें?";
    const hindiReply = "रोपाई के 21 दिन बाद ही संतुलित यूरिया डालें।";

    await cdp.evaluate(`(async () => {
      const setVal = (el, val) => {
        if (!el) return;
        el.value = val;
        el.dispatchEvent(new Event("input", { bubbles: true }));
        el.dispatchEvent(new Event("change", { bubbles: true }));
      };
      // Select Uttar Pradesh if channel control exists
      const chBtn = Array.from(document.querySelectorAll("button, a, li")).find((el) => /uttar pradesh/i.test(el.textContent || ""));
      if (chBtn) chBtn.click();
      const chSel = document.querySelector("select[name*='channel' i], select[id*='channel' i]");
      if (chSel) {
        const opt = Array.from(chSel.options).find((o) => /uttar-pradesh|uttar pradesh/i.test(o.value + " " + o.textContent));
        if (opt) setVal(chSel, opt.value);
      }
      await new Promise((r) => setTimeout(r, 250));

      const titleIn = document.querySelector("input[name*='title' i], input[id*='title' i], input[placeholder*='title' i]");
      const bodyIn = document.querySelector("textarea[name*='body' i], textarea[id*='body' i], textarea");
      const langSel = document.querySelector("select[name*='lang' i], select[id*='lang' i]");
      setVal(titleIn, ${JSON.stringify(hindiTitle)});
      setVal(bodyIn, ${JSON.stringify(hindiBody)});
      if (langSel) setVal(langSel, "hi");

      const form = titleIn ? titleIn.closest("form") : document.querySelector("form");
      const submitBtn = form ? form.querySelector("button[type='submit'], button") : null;
      if (submitBtn) submitBtn.click();
    })()`);
    await sleep(600);

    await cdp.reload();
    await cdp.evaluate(`(() => {
      const chBtn = Array.from(document.querySelectorAll("button, a, li")).find((el) => /uttar pradesh/i.test(el.textContent || ""));
      if (chBtn) chBtn.click();
    })()`);
    await sleep(450);

    const forumPostCheck = await cdp.evaluate(`(() => {
      const txt = document.body.innerText || "";
      return {
        hasExactTitle: txt.includes(${JSON.stringify(hindiTitle)}),
        hasReplacementChar: txt.includes("\ufffd")
      };
    })()`);
    assert(forumPostCheck.hasExactTitle, "Hindi+English forum post did not persist across reload");
    assert(!forumPostCheck.hasReplacementChar, "Forum text contains replacement character mojibake");

    // Interactive Forum Search & Role Filter check
    const forumSearchFilter = await cdp.evaluate(`(async () => {
      const mainRoot = document.querySelector("main") || document.body;
      const title = ${JSON.stringify(hindiTitle)};
      const setAndWait = async (el, val) => {
        el.value = val;
        el.dispatchEvent(new Event("input", { bubbles: true }));
        el.dispatchEvent(new Event("change", { bubbles: true }));
        const filterForm = el.closest("form");
        if (filterForm) {
          const submitBtn = filterForm.querySelector("button[type='submit'], input[type='submit']");
          if (submitBtn) submitBtn.click();
        }
        await new Promise((r) => setTimeout(r, 450));
      };
      let searchTested = false;
      const isChannelFilter = (el) => /channel|state/i.test((el.id || "") + " " + (el.name || "") + " " + (el.placeholder || ""));
      const searchCandidates = [
        ...Array.from(mainRoot.querySelectorAll("input[name='q' i], input[id='q' i]")),
        ...Array.from(mainRoot.querySelectorAll("input[name*='search' i], input[id*='search' i], input[placeholder*='search' i]")),
        ...Array.from(mainRoot.querySelectorAll("input[type='search']")),
      ];
      const searchIn = searchCandidates.find((el) => !isChannelFilter(el)) || searchCandidates[0] || null;
      if (searchIn) {
        await setAndWait(searchIn, "Paddy Urea Tip");
        const matched = (mainRoot.innerText || "").includes(title);
        await setAndWait(searchIn, "zzzzNoMatch999");
        const excluded = !(mainRoot.innerText || "").includes(title);
        await setAndWait(searchIn, "");
        const restored = (mainRoot.innerText || "").includes(title);
        searchTested = matched && excluded && restored;
      }

      let roleFilterTested = false;
      const isAllRoleOption = (o) =>
        !o.value || /\ball\b/i.test(o.textContent || "") || /^all$/i.test((o.value || "").trim());
      const roleCandidates = [
        ...Array.from(mainRoot.querySelectorAll("select[name='role' i], select[id*='role-filter' i]")),
        ...Array.from(mainRoot.querySelectorAll("select[name*='role' i], select[id*='role' i]")),
      ];
      const roleSel = roleCandidates.find((sel) => Array.from(sel.options).some(isAllRoleOption)) || null;
      if (roleSel) {
        const expOpt = Array.from(roleSel.options).find((o) => /expert/i.test(o.value + " " + o.textContent));
        const allOpt = Array.from(roleSel.options).find(isAllRoleOption);
        if (expOpt && allOpt) {
          await setAndWait(roleSel, expOpt.value);
          const filteredOutNonExpert = !(mainRoot.innerText || "").includes(title);
          await setAndWait(roleSel, allOpt.value);
          const restoredAfterRole = (mainRoot.innerText || "").includes(title);
          roleFilterTested = filteredOutNonExpert && restoredAfterRole;
        }
      }
      return {
        hasSearchInput: Boolean(searchIn),
        searchTested,
        hasRoleSelect: Boolean(roleSel),
        roleFilterTested
      };
    })()`);
    if (forumSearchFilter.hasSearchInput) {
      assert(forumSearchFilter.searchTested, `Forum search filter failed: ${JSON.stringify(forumSearchFilter)}`);
    }
    if (forumSearchFilter.hasRoleSelect) {
      assert(forumSearchFilter.roleFilterTested, `Forum role filter failed: ${JSON.stringify(forumSearchFilter)}`);
    }

    // Post Hindi reply (card-scoped, supporting Reply toggle button) and verify persistence across second reload
    const replySubmit = await cdp.evaluate(`(async () => {
      const mainRoot = document.querySelector("main") || document.body;
      const replyTxt = ${JSON.stringify(hindiReply)};
      const title = ${JSON.stringify(hindiTitle)};
      const visible = (el) => {
        if (!el) return false;
        const st = getComputedStyle(el);
        return st.display !== "none" && st.visibility !== "hidden";
      };
      const cards = Array.from(mainRoot.querySelectorAll("article, section, div"));
      const card = cards.reverse().find((el) => {
        const txt = el.textContent || "";
        if (!txt.includes(title)) return false;
        if (el.querySelector("input[name*='title' i], input[id*='title' i]")) return false;
        const hasReplyControl =
          Boolean(el.querySelector("textarea, input[name*='reply' i]")) ||
          Array.from(el.querySelectorAll("button, [role='button']")).some((b) => /\\breply\\b/i.test(b.textContent || ""));
        return hasReplyControl;
      });
      if (!card) return { foundCard: false, foundInput: false, clickedSubmit: false };

      let rInput = card.querySelector("textarea[name*='reply' i], input[name*='reply' i], textarea");
      if (!rInput || !visible(rInput)) {
        const toggleBtn = Array.from(card.querySelectorAll("button, [role='button']")).find(
          (b) => /\\breply\\b/i.test((b.textContent || "").trim()) && b.type !== "submit"
        );
        if (toggleBtn) {
          toggleBtn.click();
          await new Promise((r) => setTimeout(r, 200));
          rInput = card.querySelector("textarea[name*='reply' i], input[name*='reply' i], textarea");
        }
      }
      if (!rInput) return { foundCard: true, foundInput: false, clickedSubmit: false };

      rInput.value = replyTxt;
      rInput.dispatchEvent(new Event("input", { bubbles: true }));
      rInput.dispatchEvent(new Event("change", { bubbles: true }));
      const form = rInput.closest("form") || card;
      const btn = form.querySelector("button[type='submit'], input[type='submit'], button");
      if (!btn) return { foundCard: true, foundInput: true, clickedSubmit: false };
      btn.click();
      return { foundCard: true, foundInput: true, clickedSubmit: true };
    })()`);
    assert(
      replySubmit.foundCard && replySubmit.foundInput && replySubmit.clickedSubmit,
      `Card-scoped forum reply failed: ${JSON.stringify(replySubmit)}`
    );
    await sleep(600);

    await cdp.reload();
    await cdp.evaluate(`(() => {
      const chBtn = Array.from(document.querySelectorAll("button, a, li")).find((el) => /uttar pradesh/i.test(el.textContent || ""));
      if (chBtn) chBtn.click();
    })()`);
    await sleep(450);

    const forumReplyPersisted = await cdp.evaluate(`(document.body.innerText || "").includes(${JSON.stringify(hindiReply)})`);
    assert(forumReplyPersisted, "Hindi reply did not persist across second reload");
    report.checks.forumBilingualReload = { postPersisted: true, replyPersisted: true, forumSearchFilter };

    // 5. Service Booking (/booking): Farmer view restriction + booking submit + Admin CRM queue & status transitions
    await uiSwitchRole(cdp, "farmer");
    await cdp.navigate(`${baseUrl}/booking`);
    const farmerBookingHtml = await cdp.evaluate(`document.body.innerText || ""`);
    assert(!/EW-BK-\d+/.test(farmerBookingHtml), "Farmer view must not expose Admin CRM booking records");

    const bookingOutcome = await cdp.evaluate(`(async () => {
      const mainRoot = document.querySelector("main") || document.body;
      const bookingForm = mainRoot.querySelector("form[id*='booking' i], form") || mainRoot;
      const setByHint = (hints, val) => {
        const els = Array.from(bookingForm.querySelectorAll("input, select, textarea")).filter(
          (el) => el.type !== "hidden"
        );
        const match = els.find((el) => {
          const hay = ((el.name || "") + " " + (el.id || "") + " " + (el.placeholder || "")).toLowerCase();
          return hints.some((h) => hay.includes(h));
        });
        if (!match) return false;
        match.value = String(val);
        match.dispatchEvent(new Event("input", { bubbles: true }));
        match.dispatchEvent(new Event("change", { bubbles: true }));
        return true;
      };

      setByHint(["fullname", "full_name", "name"], "Harpreet Singh CDP");
      setByHint(["phone", "mobile"], "9876543210");
      setByHint(["state"], "Punjab");
      setByHint(["district"], "Ludhiana");
      setByHint(["village"], "Jagraon");
      setByHint(["pincode", "pin"], "142026");
      setByHint(["area", "acres"], "4");
      setByHint(["service"], "drone_spraying");
      setByHint(["date"], new Date(Date.now() + 5 * 86400000).toISOString().slice(0, 10));
      setByHint(["crop"], "Wheat");

      const btn = bookingForm.querySelector("button[type='submit'], input[type='submit'], button");
      if (btn) btn.click();
      await new Promise((r) => setTimeout(r, 600));
      const txt = document.body.innerText || "";
      const m = txt.match(/EW-BK-[A-Za-z0-9_-]+/);
      return { bookingId: m ? m[0] : null };
    })()`);
    assert(bookingOutcome.bookingId, "Booking submission did not display EW-BK-... confirmation ID");

    await uiSwitchRole(cdp, "admin");
    await cdp.navigate(`${baseUrl}/booking`);
    const openAdminCrmTab = async () => {
      await cdp.evaluate(`(() => {
        const candidates = Array.from(document.querySelectorAll("main button, main [role='tab'], main a, button, [role='tab'], a"));
        const tab = candidates.find((el) => {
          if (el.closest("nav, header")) return false;
          const txt = (el.textContent || "").trim();
          return /crm|queue|admin/i.test(txt) && !/login|sign in|logout|switch/i.test(txt);
        });
        if (tab) tab.click();
      })()`);
      await sleep(600);
    };
    await openAdminCrmTab();
    const adminHasBooking = await cdp.evaluate(
      `(document.body.innerText || "").includes(${JSON.stringify(bookingOutcome.bookingId)})`
    );
    assert(adminHasBooking, `Admin CRM view did not display booking ${bookingOutcome.bookingId}`);

    const transitionBookingStatus = async (targetStatus) => {
      const stepRes = await cdp.evaluate(`(async () => {
        const mainRoot = document.querySelector("main") || document.body;
        const bid = ${JSON.stringify(bookingOutcome.bookingId)};
        const target = ${JSON.stringify(targetStatus)};
        const statusTokens = ["pending", "contacted", "confirmed", "scheduled", "completed", "cancelled"];
        const isStatusSelect = (s) => {
          if (!s) return false;
          const matched = new Set();
          for (const o of Array.from(s.options || [])) {
            const val = (o.value || "").trim().toLowerCase();
            const txt = (o.textContent || "").trim().toLowerCase();
            for (const st of statusTokens) {
              const tokRe = new RegExp("(^|[^a-z])" + st + "([^a-z]|$)");
              if (val === st || tokRe.test(val) || tokRe.test(txt)) {
                matched.add(st);
              }
            }
          }
          return matched.size >= 2;
        };
        const rows = Array.from(mainRoot.querySelectorAll("tr, article, li, div"));
        const row = rows.reverse().find((el) => {
          if (!(el.textContent || "").includes(bid)) return false;
          return Boolean(
            Array.from(el.querySelectorAll("select")).some(isStatusSelect) ||
            Array.from(el.querySelectorAll("button, [role='button']")).some((b) => new RegExp(target, "i").test((b.textContent || "").trim()))
          );
        });
        if (!row) return { foundRow: false, updated: false };

        const sel = Array.from(row.querySelectorAll("select")).find(isStatusSelect);
        if (sel) {
          const opt = Array.from(sel.options).find((o) =>
            new RegExp("^" + target + "$", "i").test((o.value || "").trim()) ||
            new RegExp(target, "i").test((o.textContent || "").trim())
          );
          if (opt) {
            sel.value = opt.value;
            sel.dispatchEvent(new Event("change", { bubbles: true }));
            const saveBtn = Array.from(row.querySelectorAll("button, input[type='submit']")).find((b) =>
              /save|update|apply/i.test((b.textContent || b.value || "").trim())
            );
            if (saveBtn) saveBtn.click();
            return { foundRow: true, updated: true, via: "select" };
          }
        }
        const statusBtn = Array.from(row.querySelectorAll("button, [role='button']")).find((b) =>
          new RegExp(target, "i").test((b.textContent || "").trim())
        );
        if (statusBtn) {
          statusBtn.click();
          return { foundRow: true, updated: true, via: "button" };
        }
        return { foundRow: true, updated: false };
      })()`);
      assert(stepRes.foundRow && stepRes.updated, `Failed to transition CRM booking ${bookingOutcome.bookingId} to ${targetStatus}: ${JSON.stringify(stepRes)}`);
      await sleep(500);
    };

    await transitionBookingStatus("Contacted");
    await transitionBookingStatus("Confirmed");
    await cdp.reload();
    await openAdminCrmTab();
    const confirmedPersisted = await cdp.evaluate(`(() => {
      const mainRoot = document.querySelector("main") || document.body;
      const bid = ${JSON.stringify(bookingOutcome.bookingId)};
      const statusRe = /pending|contacted|confirmed|scheduled|completed|cancelled/i;
      const statusTokens = ["pending", "contacted", "confirmed", "scheduled", "completed", "cancelled"];
      const isStatusSelect = (s) => {
        if (!s) return false;
        const matched = new Set();
        for (const o of Array.from(s.options || [])) {
          const val = (o.value || "").trim().toLowerCase();
          const txt = (o.textContent || "").trim().toLowerCase();
          for (const st of statusTokens) {
            const tokRe = new RegExp("(^|[^a-z])" + st + "([^a-z]|$)");
            if (val === st || tokRe.test(val) || tokRe.test(txt)) {
              matched.add(st);
            }
          }
        }
        return matched.size >= 2;
      };
      const hasNonControlStatusText = (el) => {
        const clone = el.cloneNode(true);
        clone.querySelectorAll("select, option, button, [role='button']").forEach((n) => n.remove());
        return statusRe.test(clone.textContent || "");
      };
      const revRows = Array.from(mainRoot.querySelectorAll("tr, article, li, div")).reverse();
      const row =
        revRows.find((el) => {
          const txt = el.textContent || "";
          if (!txt.includes(bid)) return false;
          return (
            Array.from(el.querySelectorAll("select")).some(isStatusSelect) ||
            hasNonControlStatusText(el)
          );
        }) || revRows.find((el) => (el.textContent || "").includes(bid));
      if (!row) return false;
      const sel = Array.from(row.querySelectorAll("select")).find(isStatusSelect);
      if (sel) {
        return /confirmed/i.test(sel.value || "");
      }
      const clone = row.cloneNode(true);
      clone.querySelectorAll("select, option, button, [role='button']").forEach((n) => n.remove());
      return /confirmed/i.test(clone.textContent || "");
    })()`);
    assert(confirmedPersisted, `Admin CRM status transition to Confirmed did not persist after reload for ${bookingOutcome.bookingId}`);
    report.checks.bookingAndRbac = { bookingId: bookingOutcome.bookingId, adminVisible: true, crmStatusConfirmed: true };

    // 6. Mobile Responsive Viewport (375x812) Zero Horizontal Overflow Audit
    await cdp.send("Emulation.setDeviceMetricsOverride", {
      width: 375,
      height: 812,
      deviceScaleFactor: 1,
      mobile: true,
    });
    const mobileRoutes = {};
    try {
      for (const route of ["/", "/forum", "/booking", "/soil-dashboard"]) {
        await cdp.navigate(`${baseUrl}${route}`);
        const info = await cdp.evaluate(`({
          textLen: (document.body.innerText || "").trim().length,
          scrollWidth: document.documentElement.scrollWidth,
          innerWidth: window.innerWidth,
          hasHorizontalOverflow:
            document.documentElement.scrollWidth > 377 ||
            document.documentElement.scrollWidth > window.innerWidth + 2
        })`);
        assert(info.textLen > 50, `Mobile route ${route} rendered empty body`);
        assert(!info.hasHorizontalOverflow, `Mobile route ${route} has horizontal overflow (${info.scrollWidth} > ${info.innerWidth})`);
        mobileRoutes[route] = info;
      }
    } finally {
      await cdp.send("Emulation.clearDeviceMetricsOverride").catch(() => {});
    }
    report.checks.mobileRoutes = mobileRoutes;

    assert(consoleErrors.length === 0, `Console errors detected: ${JSON.stringify(consoleErrors)}`);
    assert(pageErrors.length === 0, `Page exceptions detected: ${JSON.stringify(pageErrors)}`);
    assert(http5xx.length === 0, `HTTP 5xx responses detected: ${JSON.stringify(http5xx)}`);
    assert(failedRequests.length === 0, `Failed network requests detected: ${JSON.stringify(failedRequests)}`);

    report.status = "PASS";
    return report;
  } finally {
    await cleanup();
  }
}

async function main() {
  const externalBase = getArgBaseUrl();
  let serverHandle = null;
  try {
    const baseUrl = externalBase
      ? externalBase.replace(/\/+$/, "")
      : (serverHandle = await startIsolatedServer()).baseUrl;

    const report = await runRenderedChecks(baseUrl);
    console.log(JSON.stringify(report, null, 2));
  } finally {
    if (serverHandle) {
      serverHandle.cleanup();
    }
  }
}

main()
  .then(() => {
    process.exit(0);
  })
  .catch((err) => {
    console.error(JSON.stringify({ status: "FAIL", error: err instanceof Error ? err.message : String(err) }, null, 2));
    process.exit(1);
  });
