import test from "node:test";
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { once } from "node:events";
import { existsSync, readFileSync, readdirSync, realpathSync, writeFileSync, mkdirSync, mkdtempSync, rmSync, symlinkSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { tmpdir } from "node:os";
import { fileURLToPath } from "node:url";
import { createHash } from "node:crypto";
import { createServer, request as httpRequest } from "node:http";
import { createContext, runInContext } from "node:vm";
import { createWorkbenchServer, buildPlan, recipes, inspectExperiment, runProgram } from "../scripts/workbench.mjs";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const listen = (server) => new Promise((ready) => server.listen(0, "127.0.0.1", () => ready(`http://127.0.0.1:${server.address().port}`)));
const post = (url, body) => fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const valid = { recipe: "code", workspace: "/tmp/source repo", task: "Improve edge cases", eval: "python3 /tmp/development.py", holdoutEval: "python3 /tmp/private.py", mutable: "src/**/*.py\nsrc/**/*.js", out: "/tmp/experiment result" };

// Start the workbench as a person does, with a temporary folder of its own so that
// leftovers show. Like a terminal, stop() signals the command and all it runs in front.
async function startCommand(argv, temp, env = {}) {
  const probe = createServer(); const base = await listen(probe); await new Promise((closed) => probe.close(closed));
  const child = spawn(argv[0], [...argv.slice(1), new URL(base).port], { detached: true, env: { ...process.env, TMPDIR: temp, ...env } });
  let output = ""; for (const stream of [child.stdout, child.stderr]) stream.on("data", (chunk) => { output += chunk; });
  const ended = new Promise((resolve) => child.on("close", (code) => resolve({ code, output })));
  await Promise.race([once(child.stdout, "data"), ended.then((end) => assert.fail(`The workbench did not start: ${JSON.stringify(end)}`))]);
  return { base, stop: (signal) => { process.kill(-child.pid, signal); return ended; } };
}

const until = async (ready) => { while (!ready()) await new Promise((wait) => setTimeout(wait, 50)); };

// A real climb with the scripted model. With a delay, its turns last until somebody stops it.
function startClimb(root, name, { evaluator, scenario = "staircase", delay = 0, candidates = 1, mutable = [], apply = "--no-apply" }) {
  const repo = join(root, `${name} source`); const experiment = join(root, `${name} climb`); const bin = join(root, "bin");
  mkdirSync(repo); mkdirSync(bin, { recursive: true });
  writeFileSync(join(repo, "solution.txt"), "0\n");
  writeFileSync(join(bin, "codex"), "#!/bin/sh\necho 'Logged in using ChatGPT'\n", { mode: 0o755 });
  const env = { ...process.env, PATH: `${bin}:${process.env.PATH}`, GIT_CONFIG_GLOBAL: "/dev/null", HILL_CLIMBER_CODEX_PATH: join(bin, "codex"), HILL_CLIMBER_CODEX_MODULE: join(ROOT, "tests", "fixtures", "fake_codex_sdk.mjs"), HILL_CLIMBER_FAKE_SCENARIO: scenario, HILL_CLIMBER_FAKE_DELAY_MS: String(delay) };
  for (const args of [["init", "-q"], ["add", "."], ["-c", "user.name=T", "-c", "user.email=t@localhost", "commit", "-qm", "baseline"]]) assert.equal(spawnSync("git", args, { cwd: repo, env }).status, 0);
  writeFileSync(join(root, `${name}.py`), `import json, sys\nvalue = int(open("solution.txt").read())\n${evaluator}\n`);
  const grade = `python3 '${join(root, `${name}.py`)}'`;
  const child = spawn("python3", [join(ROOT, "bin", "hill-climber"), "run", "--workspace", repo, "--task", `Improve ${name}`, "--eval", grade, "--holdout-eval", `${grade} holdout`, ...["solution.txt", ...mutable].flatMap((glob) => ["--mutable", glob]), "--candidates", String(candidates), "--rounds", "1", "--out", experiment, apply, "--json", "--quiet"], { env, stdio: "ignore" });
  return { experiment, env, ended: once(child, "close"), stop: () => child.kill("SIGTERM") };
}

// Just enough of a browser to run web/app.js as it is against the real server. It has
// no layout: what the page looks like still needs a real one.
class Element {
  constructor(tag, attributes = {}) {
    Object.assign(this, { tag, attributes, childNodes: [], parent: null, listeners: [], clientWidth: 700, disabled: false });
    Object.assign(this, { hidden: "hidden" in attributes, open: "open" in attributes, className: attributes.class ?? "", value: attributes.value ?? "", dataset: { tab: attributes["data-tab"] } });
  }
  get id() { return this.attributes.id; }
  get all() { return this.childNodes.filter((node) => node instanceof Element).flatMap((node) => [node, ...node.all]); }
  get textContent() { return this.childNodes.map((node) => node.textContent ?? node).join(""); }
  set textContent(value) { this.childNodes = [String(value)]; }
  get classList() { return { toggle: (name, on) => { this.className = [...this.className.split(" ").filter((entry) => entry !== name), ...(on ? [name] : [])].join(" "); } }; }
  append(...nodes) { for (const node of nodes) { if (node instanceof Element) node.parent = this; this.childNodes.push(node); } }
  replaceChildren(...nodes) { this.childNodes = []; this.append(...nodes); }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener(type, listener) { this.listeners.push([type, listener]); }
  async emit(type) { for (let node = this; node; node = node.parent) for (const [name, listener] of node.listeners) if (name === type) await listener({ type, target: this, preventDefault() {} }); }
  scrollIntoView() {}
  focus() {}
}
async function openPage(base) {
  const root = new Element("html"); let node = root;
  for (const [, end, tag, attributes, words] of readFileSync(join(ROOT, "web", "index.html"), "utf8").matchAll(/<(\/?)([a-z][a-z0-9]*)((?:"[^"]*"|[^">])*)>|([^<]+)/gi)) {
    if (words) node.append(words);
    else if (end) node = node.parent;
    else {
      const element = new Element(tag, Object.fromEntries([...attributes.matchAll(/([\w:-]+)(?:="([^"]*)")?/g)].map(([, name, value = ""]) => [name, value])));
      node.append(element);
      if (tag === "option" && "selected" in element.attributes) node.value = element.value;
      if (!attributes.endsWith("/") && !["br", "input", "link", "meta"].includes(tag)) node = element;
    }
  }
  const $ = (id) => root.all.find((element) => element.id === id);
  const window = Object.assign(new Element("window"), { scrollTo() {} });
  const location = { hash: "" };
  const page = createContext({
    window, location, Blob, URL, setTimeout, history: { replaceState: (state, title, hash) => { location.hash = hash; } }, navigator: { clipboard: { writeText: async () => {} } },
    document: { getElementById: $, createElement: (tag) => new Element(tag), createElementNS: (space, tag) => new Element(tag), createTextNode: (words) => words, querySelectorAll: (selector) => root.all.filter((element) => element.className.split(" ").includes(selector.slice(1))) },
    fetch: (path, options) => fetch(base + path, options), FormData: class { constructor(form) { return form.all.filter((element) => element.attributes.name).map((element) => [element.attributes.name, element.value]); } },
  });
  await runInContext(readFileSync(join(ROOT, "web", "app.js"), "utf8"), page);   // ends with the promise of initialize()
  return { $, page, window, location, fill: (values) => { for (const [id, value] of Object.entries(values)) $(id).value = value; } };
}

test("all task recipes produce bounded faithful CLI arguments, safely quoting hostile text", () => {
  for (const recipe of recipes) {
    const input = { ...valid, recipe: recipe.id, task: "Preserve café 'quotes'; $(touch /tmp/should-never-exist) `uname`\nsecond line", details: "A < B & JSON stays data", model: "chosen-model" };
    const plan = buildPlan(input);
    const parsed = spawnSync("python3", ["-c", "import json,shlex,sys; print(json.dumps(shlex.split(sys.argv[1])))", plan.command], { encoding: "utf8" });
    assert.equal(parsed.status, 0);
    const argv = JSON.parse(parsed.stdout);
    const value = (key) => argv.find((arg) => arg.startsWith(`${key}=`))?.slice(key.length + 1);
    assert.equal(value("--task"), input.task);
    assert.equal(value("--details"), input.details);
    assert.equal(value("--workspace"), input.workspace);
    assert.equal(value("--holdout-eval"), input.holdoutEval);
    assert.equal(value("--repeats"), String(recipe.repeats));
    assert.equal(value("--model"), "chosen-model");
    assert.equal(argv.filter((arg) => arg.startsWith("--mutable=")).length, 2);
    assert.equal(argv.at(-1), "--no-apply");
    assert.equal(plan.maxAttempts, 3);
    assert.match(plan.brief, /one-time unseen holdout/);
    const parserScript = "import json,runpy,sys; m=runpy.run_path(sys.argv[1]); args=m['build_parser']().parse_args(json.load(sys.stdin)); print(json.dumps(m['request_from'](args)))";
    const parsedRequest = spawnSync("python3", ["-c", parserScript, argv[1]], { input: JSON.stringify(argv.slice(2)), encoding: "utf8" });
    assert.equal(parsedRequest.status, 0, parsedRequest.stderr);
    assert.equal(JSON.parse(parsedRequest.stdout).task, input.task);
  }
});

test("leading dash objective/details survive the real CLI parser and malformed argv is refused", () => {
  const plan = buildPlan({ ...valid, task: "--help", details: "-preserve" });
  const source = "import json,runpy,shlex,sys; argv=shlex.split(sys.argv[1]); m=runpy.run_path(argv[1]); args=m['build_parser']().parse_args(argv[2:]); print(json.dumps(m['request_from'](args)))";
  const result = spawnSync("python3", ["-c", source, plan.command], { encoding: "utf8" });
  assert.equal(result.status, 0, result.stderr);
  assert.equal(JSON.parse(result.stdout).task, "--help");
  assert.equal(JSON.parse(result.stdout).details, "-preserve");
  assert.throws(() => buildPlan({ ...valid, eval: "python3 'unclosed" }), /command syntax/);
});

test("a slow computer or a json.py in the current folder does not spoil a plan", { skip: process.platform === "win32" }, () => {
  const root = mkdtempSync(join(tmpdir(), "hill-workbench-python-")); const { PATH } = process.env; const cwd = process.cwd();
  try {
    writeFileSync(join(root, "json.py"), "raise SystemExit('not the real one')\n");
    writeFileSync(join(root, "python3"), `#!/bin/sh\nsleep 2.5\nPATH='${PATH}' exec python3 "$@"\n`, { mode: 0o755 });
    process.env.PATH = `${root}:${PATH}`; process.chdir(root);
    assert.match(buildPlan(valid).command, /'--eval=python3 \/tmp\/development\.py'/);
  } finally { process.env.PATH = PATH; process.chdir(cwd); rmSync(root, { recursive: true, force: true }); }
});

test("invalid paths, task families, budgets and mutable surfaces are rejected", () => {
  const invalid = [null, [], {}, { recipe: "magic" }, { workspace: "." }, { out: "/tmp/source repo/evidence" }, { mutable: "../private/*" }, { mutable: "!secret" }, { mutable: "/tmp/src" }, { task: "" }, { maxTokens: -1 }, { candidates: 21 }, { rounds: 1.5 }, { minGain: "NaN" }, { repeats: null }, { reasoning: "automatic" }, { details: "\0secret" }, { evaluationParallel: 9 }];
  for (const item of invalid) assert.throws(() => buildPlan(item === null || Array.isArray(item) ? item : { ...valid, ...item, ...(Object.keys(item).length === 0 ? { task: "" } : {}) }));
  const warning = buildPlan({ ...valid, recipe: "performance", holdoutEval: valid.eval, mutable: "**/*", evaluationParallel: 5, repeats: 1 });
  assert.ok(warning.warnings.some((text) => text.includes("identical")));
  assert.ok(warning.warnings.some((text) => text.includes("noise floor")));
  assert.ok(warning.warnings.some((text) => text.includes("independent graders")));
});

test("plans go to a new folder where the CLI keeps its runs, unless the user names one", async () => {
  const previous = process.env.XDG_STATE_HOME;
  const server = createWorkbenchServer();
  try {
    const base = await listen(server);
    const cliDefault = "import json,runpy,sys; m=runpy.run_path(sys.argv[1]); print(m['request_from'](m['build_parser']().parse_args(['run','--workspace',sys.argv[2],'--task','t','--eval','a','--holdout-eval','b','--mutable','c']))['out'])";
    for (const state of ["/data/state", undefined]) {
      if (state) process.env.XDG_STATE_HOME = state; else delete process.env.XDG_STATE_HOME;
      const expected = spawnSync("python3", ["-c", cliDefault, join(ROOT, "bin", "hill-climber"), valid.workspace], { encoding: "utf8" }).stdout.trim();
      const plan = buildPlan({ ...valid, out: "" });
      assert.equal(plan.out.replace(/\d{8}-\d{6}$/, ""), expected.replace(/\d{8}-[\d-]+$/, "")); // the CLI may add digits
      assert.ok(plan.command.endsWith(`'--out=${plan.out}' '--no-apply'`));
      assert.equal(dirname((await (await fetch(`${base}/api/recipes`)).json()).out), dirname(expected));
      assert.ok(!plan.warnings.some((text) => text.includes("temporary folder")));
    }

    const { $, fill } = await openPage(base);
    const offered = $("out").value;
    assert.match(offered, /\/\.local\/state\/hill-climber\/climb-\d{8}-\d{6}$/);
    assert.equal($("experiment").placeholder, offered);
    fill({ task: valid.task, workspace: valid.workspace, eval: valid.eval, holdoutEval: valid.holdoutEval });
    const prepare = async () => { await $("plan-form").emit("submit"); assert.equal($("plan-error").textContent, ""); return $("out").value; };
    const first = await prepare();
    assert.match(first, /\/source repo-\d{8}-\d{6}$/);
    assert.ok($("launch-command").textContent.includes(`'--out=${first}'`));
    assert.equal($("experiment").value, first);
    await new Promise((wait) => setTimeout(wait, 1100));
    assert.notEqual(await prepare(), first);
    fill({ out: "/data/my climb" });
    for (const turn of [1, 2]) assert.equal(await prepare(), "/data/my climb", `turn ${turn}`);
    assert.ok($("launch-command").textContent.includes("'--out=/data/my climb'"));
  } finally {
    if (previous === undefined) delete process.env.XDG_STATE_HOME; else process.env.XDG_STATE_HOME = previous;
    await new Promise((closed) => server.close(closed));
  }
});

test("a plan warns about temporary folders under any of their names and refuses a folder in use", () => {
  const warns = (out) => buildPlan({ ...valid, workspace: "/data/repo", out }).warnings.some((text) => text.includes("temporary folder"));
  for (const folder of ["/tmp", tmpdir()]) for (const name of [folder, realpathSync(folder)]) assert.ok(warns(join(name, "not", "there")), name);
  for (const out of ["/tmpfiles/climb", "/data/tmp/climb"]) assert.ok(!warns(out), out);
  assert.throws(() => buildPlan({ ...valid, out: join(realpathSync("/tmp"), "source repo", "evidence") }), /outside the source repository/);
  assert.throws(() => buildPlan({ ...valid, workspace: "/data/repo", out: ROOT }), /already exists/);
});

test("timed-out inspection reaps its subprocess group even with detached stdio", { skip: process.platform === "win32" }, async () => {
  const root = mkdtempSync(join(tmpdir(), "hill-workbench-timeout-"));
  const pidPath = join(root, "descendant.pid");
  try {
    const source = `const {spawn}=require('node:child_process'); const {writeFileSync}=require('node:fs'); const child=spawn(process.execPath,['-e','setInterval(()=>{},1000)'],{stdio:'ignore'}); writeFileSync(process.argv[1],String(child.pid)); setInterval(()=>{},1000);`;
    await assert.rejects(runProgram(process.execPath, ["-e", source, pidPath], { timeout: 1500 }), /timed out/);
    const pid = Number(readFileSync(pidPath, "utf8"));
    let state = "";
    for (let index = 0; index < 50; index += 1) {
      state = spawnSync("ps", ["-o", "stat=", "-p", String(pid)], { encoding: "utf8" }).stdout.trim();
      if (!state || state.startsWith("Z")) break;
      await new Promise((resolve) => setTimeout(resolve, 20));
    }
    assert.ok(!state || state.startsWith("Z"), `descendant ${pid} still running: ${state}`);
  } finally { rmSync(root, { recursive: true, force: true }); }
});

test("loopback server guards origins, limits payloads, and verifies genuine demo evidence", async () => {
  const server = createWorkbenchServer();
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  let demoFolder;
  try {
    const request = (path, body, headers = {}) => fetch(base + path, { method: "POST", headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(body) });
    const recipesResponse = await fetch(base + "/api/recipes");
    assert.equal(recipesResponse.status, 200);
    assert.equal((await recipesResponse.json()).recipes.length, 6);
    assert.match(recipesResponse.headers.get("content-security-policy"), /frame-ancestors 'none'/);
    assert.match(recipesResponse.headers.get("x-robots-tag"), /noindex/);
    assert.equal((await request("/api/plan", valid, { Origin: "https://evil.example" })).status, 403);
    const hostileHostStatus = await new Promise((resolve, reject) => {
      const req = httpRequest(base + "/api/recipes", { headers: { Host: "evil.example" } }, (res) => { res.resume(); resolve(res.statusCode); });
      req.on("error", reject); req.end();
    });
    assert.equal(hostileHostStatus, 403);
    assert.equal((await request("/api/plan", valid, { "Sec-Fetch-Site": "cross-site" })).status, 403);
    assert.equal((await request("/api/demo", {}, { "Sec-Fetch-Site": "same-site" })).status, 403);
    assert.equal((await request("/api/demo", {}, { Origin: `http://localhost:${server.address().port}` })).status, 403);
    assert.equal((await fetch(base + "/api/demo")).status, 404);
    assert.equal((await request("/api/plan", valid, { "Content-Type": "text/plain" })).status, 415);
    assert.equal((await request("/api/plan", { ...valid, task: "x".repeat(70000) })).status, 413);
    assert.equal((await request("/api/inspect", { experiment: "/tmp/does-not-exist-hill-climber-evidence" })).status, 400);
    assert.equal((await fetch(base + "/SECURITY.md")).status, 404);
    const planResponse = await request("/api/plan", valid, { Origin: base });
    assert.equal(planResponse.status, 200);
    assert.equal((await planResponse.json()).maxAttempts, 3);
    const demoResponse = await request("/api/demo", {});
    const demo = await demoResponse.json();
    assert.equal(demoResponse.status, 200, JSON.stringify(demo));
    assert.equal(demo.demo, true);
    assert.equal(demo.verified, true);
    assert.equal(demo.inspect.result.status, "promoted");
    assert.equal(demo.inspect.result.incumbent.score, 10);
    assert.equal(demo.inspect.result.applied, false);
    assert.equal(demo.candidates.length, 6);
    assert.equal(demo.candidates.filter((candidate) => candidate.status === "kept").length, 2);
    const experiment = demo.inspect.experiment;
    demoFolder = dirname(experiment);
    const receiptFile = join(experiment, "receipt.json");
    const original = readFileSync(receiptFile, "utf8");
    try {
      const changed = JSON.parse(original); changed.incumbent.score = 9999;
      writeFileSync(receiptFile, JSON.stringify(changed));
      await assert.rejects(inspectExperiment(experiment), /receipt incumbent differs/);
    } finally { writeFileSync(receiptFile, original); }
    for (const change of [(receipt) => { receipt.patch.path = "/tmp/rogue.patch"; }, (receipt) => { receipt.patch.sha256 = "0".repeat(64); }, (receipt) => { receipt.source.head = "fake-commit"; }, (receipt) => { receipt.promotion.verdict = "retained"; }]) {
      try { const altered = JSON.parse(original); change(altered); writeFileSync(receiptFile, JSON.stringify(altered)); await assert.rejects(inspectExperiment(experiment), /E_EVIDENCE/); }
      finally { writeFileSync(receiptFile, original); }
    }
    const patchPath = join(experiment, "winner.patch");
    const originalPatch = readFileSync(patchPath);
    try { writeFileSync(patchPath, "altered patch"); await assert.rejects(inspectExperiment(experiment), /winner patch differs/); }
    finally { writeFileSync(patchPath, originalPatch); }
    try {
      const altered = JSON.parse(original); altered.wall_seconds = 123456789; writeFileSync(receiptFile, JSON.stringify(altered));
      assert.notEqual((await inspectExperiment(experiment)).inspect.result.wall_seconds, 123456789);
    } finally { writeFileSync(receiptFile, original); }
    const manifestPath = join(experiment, "manifest.json");
    const manifestOriginal = readFileSync(manifestPath, "utf8");
    for (const field of ["workspace", "id", "date"]) {
      try {
        const manifest = JSON.parse(manifestOriginal); const altered = JSON.parse(original);
        if (field === "workspace") { manifest.source.workspace = "/tmp/unrelated-source"; altered.source.workspace = manifest.source.workspace; }
        if (field === "id") manifest.experiment_id = "unrelated-experiment";
        if (field === "date") manifest.created_at = "2000-01-01T00:00:00.000Z";
        const bytes = JSON.stringify(manifest); writeFileSync(manifestPath, bytes);
        altered.evidence.manifest.sha256 = createHash("sha256").update(bytes).digest("hex"); writeFileSync(receiptFile, JSON.stringify(altered));
        if (field !== "date") await assert.rejects(inspectExperiment(experiment), /manifest identity differs/);
        else assert.ok((await inspectExperiment(experiment)).inspect.result.wall_seconds < 1000);
      } finally { writeFileSync(manifestPath, manifestOriginal); writeFileSync(receiptFile, original); }
    }
    const stateFile = join(experiment, "state.json");
    const stateOriginal = readFileSync(stateFile, "utf8");
    try {
      const changed = JSON.parse(stateOriginal); changed.status = "promoted-tampered";
      writeFileSync(stateFile, JSON.stringify(changed));
      await assert.rejects(inspectExperiment(experiment), /state projection hash mismatch/);
    } finally { writeFileSync(stateFile, stateOriginal); }
    assert.equal((await inspectExperiment(experiment)).verified, true);
    const retainedRoot = mkdtempSync(join(tmpdir(), "hill-workbench-retained-"));
    try {
      const fixture = "import json,sys\nfrom pathlib import Path\nfrom tests.test_hill_climber import HillClimberTests\nr,repo,out=HillClimberTests().run_climb(Path(sys.argv[1]),'cheater',apply=False)\nprint(json.dumps({'experiment':str(out),'exit':r.returncode}))";
      const retainedRun = spawnSync("python3", ["-c", fixture, retainedRoot], { encoding: "utf8", timeout: 60000 });
      assert.equal(retainedRun.status, 0, retainedRun.stderr);
      const retained = await inspectExperiment(JSON.parse(retainedRun.stdout).experiment);
      assert.equal(retained.inspect.result.status, "retained");
      assert.equal(retained.inspect.result.incumbent.score, 0);
      assert.equal(retained.developmentBest, 100);
      assert.equal(retained.inspect.result.promotion.verdict, "reverted");
    } finally { rmSync(retainedRoot, { recursive: true, force: true }); }
  } finally { await new Promise((resolve) => server.close(resolve)); }
  assert.equal(existsSync(demoFolder), false, "closing the server removes its demo");
});

test("an unfinished climb says whether it runs, why it ended and how to go on", { skip: process.platform === "win32", timeout: 180000 }, async () => {
  const root = realpathSync(mkdtempSync(join(tmpdir(), "hill-workbench-states-"))); const server = createWorkbenchServer(); const climbs = [];
  try {
    const { $, fill } = await openPage(await listen(server));
    const read = async (experiment) => {
      if (experiment) { fill({ experiment }); await $("inspect-form").emit("submit"); } else await $("refresh-result").emit("click");
      return $("inspect-error").textContent || [$("result-verdict").textContent, $("next-command").textContent && "can go on"].join();
    };
    const evidence = () => $("evidence-details").textContent;
    assert.match(await read(join(root, "slow climb")), /^There is no experiment in .*slow climb yet\. If you have prepared a climb, run its command first\.$/);

    const slow = startClimb(root, "slow", { evaluator: "print(json.dumps({'score': value, 'gates': {}}))", delay: 120000 }); climbs.push(slow);
    const owner = () => { try { return JSON.parse(readFileSync(join(slow.experiment, "run.lock"))).pid; } catch { return null; } };
    const working = (times) => existsSync(join(slow.experiment, "events.jsonl")) && readFileSync(join(slow.experiment, "events.jsonl"), "utf8").split('"candidate_started"').length > times;
    await until(() => working(1));
    assert.equal(await read(slow.experiment), "running,");
    assert.equal($("result-task").textContent, "Improve slow");
    assert.equal($("stat-final-label").textContent, "Kept so far");
    assert.match(evidence(), /Stop reasonStill running/);
    assert.equal($("copy-next").hidden, true);

    process.kill(owner(), "SIGKILL"); await slow.ended;
    assert.equal(await read(), "stopped,can go on");
    const again = spawn("sh", ["-c", $("next-command").textContent], { env: slow.env, stdio: "ignore" });
    const paused = once(again, "close"); climbs.push({ ended: paused, stop: () => again.kill("SIGTERM") });
    await until(() => working(2));
    assert.equal(await read(), "running,");
    process.kill(owner(), "SIGTERM"); await paused;
    assert.equal(await read(), "interrupted,can go on");

    const broken = startClimb(root, "broken", { evaluator: "print(json.dumps({'score': value, 'gates': {'required_checks': False}}))" }); climbs.push(broken);
    await broken.ended;
    assert.equal(await read(broken.experiment), "failed,can go on");
    assert.match($("result-explanation").textContent, /^This climb failed: untouched baseline failed a hard evaluator gate \(E_BASELINE_GATE\)\./);
    assert.match(evidence(), /Stop reasonE_BASELINE_GATE/);

    fill({ experiment: "/data/typed over" });
    await read(); assert.equal($("experiment").value, broken.experiment, "Refresh shows whose results these are");
    fill({ task: valid.task, workspace: valid.workspace, eval: valid.eval, holdoutEval: valid.holdoutEval });
    await $("plan-form").emit("submit");
    assert.equal($("plan-error").textContent, "");
    assert.notEqual($("experiment").value, broken.experiment);
    assert.equal($("result-content").hidden, true, "a new plan does not keep the results of an older climb");
  } finally {
    for (const { stop } of climbs) stop(); await Promise.all(climbs.map(({ ended }) => ended));
    await new Promise((closed) => server.close(closed)); rmSync(root, { recursive: true, force: true });
  }
});

test("a finished climb shows why candidates failed, whether the holdout ran and what was applied", { skip: process.platform === "win32", timeout: 180000 }, async () => {
  const root = realpathSync(mkdtempSync(join(tmpdir(), "hill-workbench-reasons-"))); const server = createWorkbenchServer();
  try {
    const { $, fill } = await openPage(await listen(server));
    const read = async (experiment) => { fill({ experiment }); await $("inspect-form").emit("submit"); assert.equal($("inspect-error").textContent, ""); };
    const evaluator = "if value == 4: sys.exit('grader_deps is not installed')\nprint(json.dumps({'score': -value, 'gates': {'parseable': True, 'even': value % 2 == 0}}))";
    const refused = startClimb(root, "refused", { evaluator, scenario: "multifile", candidates: 4, mutable: ["helper.txt"] }); await refused.ended;
    await read(refused.experiment);
    assert.equal($("result-verdict").textContent, "retained");
    assert.match($("evidence-details").textContent, /HoldoutNot run: no candidate beat the baseline/);
    const [, worse, outside, gate, crash] = $("candidate-table").textContent.split(/r01-c\d\d(?=[-−\d—])/);
    assert.match(worse, /rejected.*Passed gates: even, parseable/);
    assert.match(outside, /invalid.*E_MUTABLE_BOUNDARY.*Error: candidate r01-c02 changed forbidden paths: forbidden\.txt/);
    assert.match(gate, /rejectedhard_gate_failed.*Failed gates: even.*Passed gates: parseable/);
    assert.match(crash, /crashedE_EVALUATOR.*Error: development evaluator exited 1: grader_deps is not installed/);

    const applied = startClimb(root, "applied", { evaluator: "print(json.dumps({'score': value, 'gates': {}}))", apply: "--apply" }); await applied.ended;
    await read(applied.experiment);
    assert.equal($("stat-applied").textContent, "Yes");
    assert.equal($("result-explanation").textContent, "The selected gain passed final promotion and was applied to your source.");
    assert.match($("evidence-details").textContent, /Holdoutpromoted/);
  } finally { await new Promise((closed) => server.close(closed)); rmSync(root, { recursive: true, force: true }); }
});

test("chart labels fit on a phone and a small score is not shown as zero", async () => {
  const server = createWorkbenchServer();
  try {
    const { $, page } = await openPage(await listen(server));
    for (const width of [312, 1100]) for (const [rounds, score] of [[1, (round) => round * 0.13333], [12, (round) => round - 13096.05391], [100, (round) => round * 1e-6]]) {
      $("chart").clientWidth = width;
      page.drawChart(Array.from({ length: rounds }, (_, index) => ({ id: `r${index + 1}-c01`, round: index + 1, score: score(index + 1), verdict: "kept" })), score(0));
      const labels = (anchor) => $("chart").all.filter((element) => element.attributes["text-anchor"] === anchor).map((element) => ({ x: Number(element.attributes.x), text: element.textContent }));
      const [scores, axis] = [labels("end"), labels("middle")];
      assert.equal(new Set(scores.map(({ text }) => text)).size, 4, "each line has its own number");
      for (const { x, text } of scores) assert.ok(x >= 6 * text.length, `${text} is cut off at ${width} px`);
      assert.deepEqual([axis[0].text, axis.at(-1).text], ["Baseline", `Round ${rounds}`]);
      for (const [index, { x, text }] of axis.slice(1).entries()) assert.ok(x - axis[index].x >= 62, `${text} overlaps its neighbour at ${width} px`);
    }
    for (const [value, shown] of [[0.000005, /^0[.,]000005$/], [-0.123456, /^[-−]0[.,]12346$/], [0, /^0$/], [2.5, /^2[.,]5$/], [98765, /^98\D?765$/]]) assert.match(page.score(value), shown);
  } finally { await new Promise((closed) => server.close(closed)); }
});

test("Ctrl-C in the middle of a demo leaves no folder and no process behind", { skip: process.platform === "win32", timeout: 180000 }, async () => {
  const temp = mkdtempSync(join(tmpdir(), "hill-workbench-stop-"));
  try {
    const { base, stop } = await startCommand(["python3", join(ROOT, "bin", "hill-climber"), "ui", "--port"], temp);
    const request = post(`${base}/api/demo`, {}).catch(() => "cut off");
    while (!readdirSync(temp).some((name) => existsSync(join(temp, name, "experiment", "events.jsonl")))) await new Promise((wait) => setTimeout(wait, 20));
    const { code, output } = await stop("SIGINT");
    assert.equal(await request, "cut off");
    assert.equal(code, 130);
    assert.match(output, /^Hill Climber workbench: \S+\nKeep this terminal open\.[^\n]*\n$/);
    assert.deepEqual(readdirSync(temp), []);
    assert.equal(spawnSync("pgrep", ["-f", temp], { encoding: "utf8" }).stdout, "");
  } finally { rmSync(temp, { recursive: true, force: true }); }
});

test("personal Git and Codex settings do not break the demo, and a failure says why", { skip: process.platform === "win32", timeout: 180000 }, async () => {
  const root = mkdtempSync(join(tmpdir(), "hill-workbench-settings-"));
  const file = (name, content) => { writeFileSync(join(root, name), content, { mode: 0o755 }); return join(root, name); };
  const demo = async (env) => {
    const temp = mkdtempSync(join(root, "temp-"));
    const { base, stop } = await startCommand([process.execPath, join(ROOT, "scripts", "workbench.mjs")], temp, env);
    try {
      const response = await post(`${base}/api/demo`, {});
      if (!response.ok) assert.deepEqual(readdirSync(temp), [], "a failed demo leaves nothing");
      return { status: response.status, ...(await response.json()) };
    } finally { await stop("SIGTERM"); }
  };
  try {
    mkdirSync(join(root, "bin"));
    const settings = file("gitconfig", `[commit]\n\tgpgsign = true\n[gpg]\n\tprogram = /usr/bin/false\n[core]\n\thooksPath = ${root}\n`);
    file("pre-commit", "#!/bin/sh\nexit 1\n");
    const loggedOut = file("codex", "#!/bin/sh\necho 'Not logged in' >&2\nexit 1\n");
    const { status, error } = await demo({ GIT_CONFIG_GLOBAL: settings, HILL_CLIMBER_CODEX_PATH: loggedOut });
    assert.equal(status, 200, error);
    file("bin/git", "#!/bin/sh\necho 'xcrun: error: invalid active developer path' >&2\nexit 1\n");
    assert.deepEqual(await demo({ PATH: `${join(root, "bin")}:${process.env.PATH}` }), { status: 400, error: "The demo could not run. Git failed. xcrun: error: invalid active developer path" });
  } finally { rmSync(root, { recursive: true, force: true }); }
});

test("the workbench starts from a linked folder", { skip: process.platform === "win32", timeout: 60000 }, async () => {
  const temp = mkdtempSync(join(tmpdir(), "hill-workbench-link-"));
  try {
    symlinkSync(ROOT, join(temp, "link"));
    const { base, stop } = await startCommand([process.execPath, join(temp, "link", "scripts", "workbench.mjs")], temp);
    assert.equal((await fetch(base)).status, 200);
    assert.equal((await stop("SIGTERM")).code, 143);
  } finally { rmSync(temp, { recursive: true, force: true }); }
});

test("an installed copy runs the demo and keeps its guides, without pictures and project notes", { skip: process.platform === "win32" }, async () => {
  const root = mkdtempSync(join(tmpdir(), "hill-workbench-package-"));
  try {
    const packed = spawnSync("npm", ["pack", "--json", "--pack-destination", root], { cwd: ROOT, encoding: "utf8" });
    assert.equal(packed.status, 0, packed.stderr);
    const [{ filename, files }] = JSON.parse(packed.stdout);
    const carried = files.map((file) => file.path);
    const onGitHub = /^(\.github|assets|benchmarks)\/|^(CHANGELOG|CONTRIBUTING)\.md$/;
    for (const guide of ["README.md", "SKILL.md", ...readdirSync(join(ROOT, "docs")).map((name) => `docs/${name}`)].filter((path) => carried.includes(path))) {
      for (const [, link] of readFileSync(join(ROOT, guide), "utf8").matchAll(/\]\(([^)\s#]+)[^)]*\)/g)) {
        if (/^https?:/.test(link)) continue;
        const target = join(dirname(guide), link);
        assert.ok(carried.includes(target) || onGitHub.test(target), `${guide} links to ${target}, which the package leaves out`);
      }
    }
    assert.deepEqual(carried.filter((path) => onGitHub.test(path) || /^(tests\/test_|(AGENTS|DESIGN|plan|progress|decisions)\.md$)/.test(path)), []);
    assert.equal(spawnSync("tar", ["-xzf", join(root, filename), "-C", root]).status, 0);
    const temp = join(root, "temp"); mkdirSync(temp);
    const { base, stop } = await startCommand(["python3", join(root, "package", "bin", "hill-climber"), "ui", "--port"], temp);
    try {
      const refused = await post(`${base}/api/demo`, {});
      assert.equal(refused.status, 400);
      assert.match((await refused.json()).error, /^The demo could not run\. E_DEPENDENCY: Node dependencies are not installed.* Next: npm ci /);
      symlinkSync(join(ROOT, "node_modules"), join(root, "package", "node_modules"));
      const response = await post(`${base}/api/demo`, {});
      const demo = await response.json();
      assert.equal(response.status, 200, JSON.stringify(demo));
      assert.equal(demo.inspect.result.incumbent.score, 10);
      assert.equal((await post(`${base}/api/inspect`, { experiment: demo.inspect.experiment })).status, 200, "Refresh still works");
    } finally { assert.equal((await stop("SIGTERM")).code, 143); }
    assert.deepEqual(readdirSync(temp), []);
  } finally { rmSync(root, { recursive: true, force: true }); }
});
