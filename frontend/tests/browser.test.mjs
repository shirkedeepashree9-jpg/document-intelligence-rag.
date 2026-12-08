import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { chromium } from "../.tools/playwright-core/index.mjs";

const cwd = fileURLToPath(new URL("../", import.meta.url));
const axe = fileURLToPath(new URL("../.tools/axe-core/axe.min.js", import.meta.url));
const base = "http://127.0.0.1:5182";
const tools = { executablePath: process.env.NOVA_BROWSER || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" };
let browser;
let server;

const DOC = {
  artifact_id: "NOV-TEST-v2.0", document_id: "NOV-TEST", file: "NOV-TEST-v2.0.pdf", title: "Test schedule",
  classification: "Synthetic training data", department: "Reliability", version: "2.0", machine_id: "NVM-TEST",
  document_type: "maintenance", effective_date: "2025-01-15", status: "current", authorized_roles: ["Maintenance Planner"],
  page_count: 2, sha256: "test",
};
const ANSWER = {
  status: "answered", answer: "45 simulation cycles", evidence_count: 1, conflicts: [], attempts: [], model: "fixture",
  citations: [{
    source_id: "S1", document_id: DOC.document_id, version: DOC.version, page_number: 2, filename: DOC.file,
    document_name: DOC.title, chunk_id: "c1", excerpts: ["45 simulation cycles"],
  }],
};
const BENCHMARK = {
  experiment: { corpus_version: "test", config: { top_k: 5 } },
  quality: ["all", "exact_fact_lookup"].map((category) => ({
    strategy: "hybrid", split: "test", category, questions: 2, requests_with_errors: 1, statuses: {},
    errors: { invalid_output: 1 }, missing: { judge_disabled: 1 },
    metrics: [
      { family: "deterministic", metric: "recall_at_k", mean: .5, n: 2 },
      { family: "deterministic", metric: "citation_validity", mean: 1, n: 1 },
      { family: "llm_judged", metric: "faithfulness", mean: .5, n: 2 },
    ],
  })),
};
const EMPTY_MONITOR = {
  started_at: "2025-01-01T00:00:00Z", scope: "current_process", requests: 0, client_errors: 0, server_errors: 0,
  latency_sample_count: 0, p50_ms: null, p95_ms: null, recent: [], endpoints: [], generation_attempts: 0,
  generation_errors: 0, input_tokens: null, output_tokens: null, last_model: null,
};

before(async () => {
  server = spawn(process.execPath, ["node_modules/vite/bin/vite.js", "preview", "--host", "127.0.0.1", "--port", "5182", "--strictPort"],
    { cwd, stdio: "ignore" });
  for (let tries = 0; tries < 40; tries += 1) {
    try { if ((await fetch(base)).ok) break; } catch { /* wait for ready */ }
    if (tries === 39) throw Error("Vite preview did not start");
    await new Promise((resolve) => setTimeout(resolve, 125));
  }
  browser = await chromium.launch({ ...tools, headless: true });
});

after(async () => {
  await browser?.close();
  server?.kill();
});

async function client(options = {}) {
  const page = await browser.newPage({ viewport: options.viewport ?? { width: 1440, height: 900 } });
  const errors = [];
  const requests = [];
  const state = { empty: false, removed: false, upload: false, abstain: false, failStream: false, populatedMonitor: false, missingBenchmark: false };
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("**/api/v1/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname.replace("/api/v1", "");
    const token = req.headers().authorization;
    const method = req.method();
    requests.push({ path, method, token });
    const data = (body, status = 200) => route.fulfill({ json: body, status });
    const problem = (code, message, status = 400) => data({ error: { code, message, request_id: "browser-fixture" } }, status);
    if (path === "/health/live") return data({ status: "ok" });
    if (path === "/health/ready") return data({ status: "ready", dependencies: { sqlite: true, ollama: true } });
    if (path === "/session") {
      const role = token?.split(" ")[1];
      if (!["admin", "engineer", "maintenance", "viewer"].includes(role)) return problem("invalid_token", "Invalid access token.", 401);
      return data({ sub: `test-${role}`, role, iat: 0, exp: Math.floor(Date.now() / 1000) + 3600 });
    }
    assert.ok(token, `Protected test request lacks token: ${path}`);
    if (path === "/chat/stream") {
      const query = req.postDataJSON();
      requests.at(-1).query = query;
      const result = state.abstain ? { ...ANSWER, status: "abstained", answer: "No evidence was found.", citations: [] } : ANSWER;
      return route.fulfill({ contentType: "text/event-stream",
        body: state.failStream ? 'event: progress\ndata: {"status":"processing"}\n\n'
          : `event: progress\ndata: {"status":"processing"}\n\nevent: final\ndata: ${JSON.stringify(result)}\n\n`,
      });
    }
    if (path.endsWith("/pdf")) return route.fulfill({ contentType: "application/pdf", body: "%PDF-1.4\n%%EOF" });
    if (path === "/documents" && method === "GET") {
      const collection = state.removed || state.empty ? [] : [DOC];
      return data({ documents: collection, total: collection.length });
    }
    if (path === "/documents" && method === "POST") {
      assert.match(req.headers()["content-type"], /^multipart\/form-data/);
      assert.match(req.postData(), /DEMO-NEW/);
      state.upload = true;
      return data({ job_id: "1".repeat(32), artifact_id: "DEMO-NEW-v1.0", status: "queued", operation: "upload" }, 202);
    }
    if (path === "/documents/NOV-TEST-v2.0" && method === "DELETE") {
      state.removed = true;
      return data({ job_id: "2".repeat(32), artifact_id: DOC.artifact_id, status: "queued", operation: "delete" }, 202);
    }
    if (path.startsWith("/jobs/")) {
      const upload = path.endsWith("1".repeat(32));
      return data({ job_id: path.split("/").at(-1), artifact_id: upload ? "DEMO-NEW-v1.0" : DOC.artifact_id,
        status: "succeeded", operation: upload ? "upload" : "delete", error_code: null });
    }
    if (path.startsWith("/evaluation/")) {
      if (state.missingBenchmark) return problem("benchmark_not_found", "No summary is available.", 404);
      return data(BENCHMARK);
    }
    if (path === "/monitoring") return data(state.populatedMonitor ? {
      ...EMPTY_MONITOR, requests: 2, p50_ms: 10, p95_ms: 15, client_errors: 1, generation_attempts: 1,
      generation_errors: 0, last_model: "Fixture model", input_tokens: 80, output_tokens: 10,
      recent: [{ observed_at: "2025-01-01T00:00:00Z", status: 200, duration_ms: 10 }],
      endpoints: [{ endpoint: "POST /api/v1/chat", requests: 2, errors: 1 }],
    } : EMPTY_MONITOR);
    return problem("route_not_found", "Unknown fixture endpoint.", 404);
  });
  return { page, state, requests, errors };
}

async function login(page, role) {
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Access token").fill(role);
  await dialog.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByRole("button", { name: "Sign out" }).waitFor();
}

async function axeCheck(page, context) {
  await page.addScriptTag({ path: axe });
  const violations = await page.evaluate(async () => {
    const result = await window.axe.run({
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
    });
    return result.violations.map(({ id, nodes }) => ({ id, targets: nodes.map((node) => node.target) }));
  });
  assert.deepEqual(violations, [], context);
}

test("assistant streams a validated answer, fetches the authorized PDF, and handles abstention and incomplete streams", async () => {
  const { page, state, requests, errors } = await client();
  await page.goto(base);
  await page.getByRole("heading", { name: "Knowledge Assistant" }).waitFor();
  await axeCheck(page, "assistant guest desktop");
  if (process.env.NOVA_ARTIFACTS) await page.screenshot({ path: `${process.env.NOVA_ARTIFACTS}/assistant-desktop.png` });
  assert.doesNotMatch(await page.locator("body").innerText(), /45 simulation cycles/);
  await login(page, "maintenance");
  await page.getByRole("button", { name: "Maintenance intervals" }).click();
  await page.getByLabel("Retrieval strategy").selectOption("rerank");
  await page.getByRole("button", { name: "Ask assistant" }).click();
  await page.getByText("45 simulation cycles", { exact: true }).waitFor();
  assert.equal(requests.find((req) => req.path === "/chat/stream").query.strategy, "rerank");
  assert.equal(requests.find((req) => req.path === "/chat/stream").query.document_id, "NOV-MNT-NVM-103");
  await page.getByRole("button", { name: /Open source S1/ }).click();
  await page.getByRole("link", { name: "Download PDF" }).waitFor();
  assert.match(await page.locator("iframe").getAttribute("src"), /#page=2$/);
  await axeCheck(page, "authorized source preview");
  await page.getByRole("button", { name: "Close dialog" }).focus();
  await page.keyboard.press("Escape");
  await page.getByRole("dialog").waitFor({ state: "detached" });
  state.abstain = true;
  await page.getByRole("button", { name: "Ask assistant" }).click();
  await page.getByText("Abstained", { exact: true }).waitFor();
  assert.equal(await page.getByRole("button", { name: /Open source S1/ }).count(), 0);
  state.failStream = true;
  await page.getByRole("button", { name: "Ask assistant" }).click();
  await page.getByRole("alert").getByText(/before a validated answer/).waitFor();
  assert.deepEqual(errors, []);
  await page.close();
});

test("admin can upload and withdraw documents and see job status", async () => {
  const { page, state, errors } = await client();
  await page.goto(base);
  await login(page, "admin");
  await page.getByRole("link", { name: "Document Management" }).click();
  await page.getByText(DOC.title).waitFor();
  await page.getByRole("button", { name: "Upload PDF" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Fictional PDF").setInputFiles({ name: "example.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-test") });
  await dialog.getByLabel("Document title").fill("Test upload");
  await dialog.getByLabel("Document ID").fill("DEMO-NEW");
  await dialog.getByLabel("Version", { exact: true }).fill("1.0");
  await dialog.getByLabel("Machine ID").fill("NVM-TEST");
  await dialog.getByLabel("Department").fill("Engineering");
  await dialog.getByLabel("Effective date").fill("2025-01-15");
  await dialog.getByLabel("Maintenance Planner", { exact: true }).check();
  await dialog.getByLabel(/I confirm/).check();
  await axeCheck(page, "upload modal");
  await dialog.getByRole("button", { name: "Queue upload" }).click();
  await page.getByText("DEMO-NEW-v1.0", { exact: true }).waitFor();
  assert.equal(state.upload, true);
  await page.getByLabel("Search documents").fill("absent ID");
  await page.getByRole("heading", { name: "No matching documents" }).waitFor();
  await page.getByLabel("Search documents").fill("Test schedule");
  await page.getByRole("button", { name: /Delete NOV-TEST/ }).click();
  await page.getByRole("button", { name: "Delete revision" }).click();
  await page.getByRole("heading", { name: "No documents available" }).waitFor();
  assert.equal(state.removed, true);
  assert.deepEqual(errors, []);
  await page.close();
});

test("mobile navigation and role allowlist keep restricted pages and controls out of the viewer workspace", async () => {
  const { page, errors } = await client({ viewport: { width: 390, height: 844 } });
  await page.goto(base);
  await login(page, "viewer");
  await axeCheck(page, "assistant mobile");
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  if (process.env.NOVA_ARTIFACTS) await page.screenshot({ path: `${process.env.NOVA_ARTIFACTS}/assistant-mobile.png` });
  await page.getByRole("button", { name: "Toggle navigation" }).click();
  assert.equal(await page.getByRole("link", { name: "Evaluation Dashboard" }).count(), 0);
  await page.getByRole("link", { name: "Document Management" }).click();
  await page.getByRole("heading", { name: "Document Management" }).waitFor();
  assert.equal(await page.getByRole("button", { name: "Upload PDF" }).count(), 0);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  await axeCheck(page, "document library mobile");
  await page.evaluate(() => { location.hash = "#evaluation"; });
  await page.getByRole("heading", { name: "Evaluation access restricted" }).waitFor();
  assert.deepEqual(errors, []);
  await page.close();
});

test("evaluation and monitoring display measured entries and explicit empty states", async () => {
  const { page, state, errors } = await client();
  await page.goto(base);
  await login(page, "engineer");
  await page.getByRole("link", { name: "Evaluation Dashboard" }).click();
  await page.getByRole("region", { name: "Retrieval comparison table" }).getByText("50.0%").waitFor();
  await page.getByLabel("Question category").selectOption("exact_fact_lookup");
  await page.getByLabel("Scoring method").selectOption("llm_judged");
  await page.getByText("faithfulness").waitFor();
  await axeCheck(page, "evaluation dashboard desktop");
  state.missingBenchmark = true;
  await page.getByLabel("Benchmark run").selectOption("retrieval");
  await page.getByRole("heading", { name: "No benchmark results" }).waitFor();
  await page.getByRole("link", { name: "System Monitoring" }).click();
  await page.getByRole("heading", { name: "No requests recorded" }).waitFor();
  state.populatedMonitor = true;
  await page.getByRole("button", { name: "Refresh" }).click();
  await page.getByText("Fixture model").waitFor();
  await page.getByText("15.0 ms").waitFor();
  await axeCheck(page, "system monitoring desktop");
  assert.deepEqual(errors, []);
  await page.close();
});
