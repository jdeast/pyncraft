// Do the pages start and work? Run before anything is published to people's
// tablets: node android/desktop/smoke.mjs classes web-folder
// Needs Chrome (or CHROME) and Node 22. Nothing is fetched from the network.
import {spawn} from "node:child_process";
import {mkdtempSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";

const [classes, web] = process.argv.slice(2);
const kids = [];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
function finish(problem) {
    for (const k of kids) k.kill();
    console.log(problem ? "FAIL " + problem : "all well");
    process.exit(problem ? 1 : 0);
}
setTimeout(() => finish("took too long"), 180000);

const app = spawn("java", ["-cp", classes, "io.github.jdeast.fruitjuice.WebMain", web, "0"]);
kids.push(app);
app.stderr.pipe(process.stdout);
const [pagePort, gamePort, scratchPort] = String(await new Promise((r) => app.stdout.once("data", r))).split(/\s/);
const base = "http://127.0.0.1:" + pagePort;

// A game that agrees to everything and writes it down.
const commands = [];
const game = new WebSocket("ws://127.0.0.1:" + gamePort);
game.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.header.messagePurpose !== "commandRequest") return;
    const line = m.body.commandLine;
    commands.push(line);
    const body = {statusCode: 0};
    if (line.startsWith("querytarget")) body.details = JSON.stringify([{position: {x: 1.5, y: 65.62, z: -3.5}, yRot: 0}]);
    if (line === "list") body.players = "alex";
    game.send(JSON.stringify({header: {requestId: m.header.requestId, messagePurpose: "commandResponse"}, body}));
};
const say = (text) => game.send(JSON.stringify({header: {messagePurpose: "event", eventName: "PlayerMessage"}, body: {sender: "alex", message: text, type: "chat"}}));

const chrome = spawn(process.env.CHROME || "google-chrome", ["--headless=new", "--no-sandbox", "--remote-debugging-port=9399",
    "--user-data-dir=" + mkdtempSync(join(tmpdir(), "smoke-")), "--no-first-run", "about:blank"], {stdio: "ignore"});
kids.push(chrome);
let tab;
for (let i = 0; i < 60 && !tab; i++) {
    try { tab = await (await fetch("http://127.0.0.1:9399/json/new?about:blank", {method: "PUT"})).json(); } catch { await sleep(500); }
}
if (!tab) finish("Chrome did not start");
const cdp = new WebSocket(tab.webSocketDebuggerUrl);
await new Promise((r) => { cdp.onopen = r; });
let n = 0;
const waiting = {}, thrown = [];
cdp.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.id) waiting[m.id](m);
    else if (m.method === "Runtime.exceptionThrown") thrown.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
    else if (m.method === "Page.javascriptDialogOpening") ask("Page.handleJavaScriptDialog", {accept: true});
};
const ask = (method, params) => new Promise((r) => { waiting[++n] = r; cdp.send(JSON.stringify({id: n, method, params: params || {}})); });
const run = async (js) => (await ask("Runtime.evaluate", {expression: js, awaitPromise: true, returnByValue: true})).result?.result?.value;
async function until(what, test, seconds) {
    for (let i = 0; i < seconds * 10; i++) { if (await test()) { console.log("ok   " + what); return; } await sleep(100); }
    finish(what + (thrown.length ? "\n" + thrown.join("\n") : ""));
}
await ask("Runtime.enable");
await ask("Page.enable");
// The ports are not the usual ones here.
await ask("Page.addScriptToEvaluateOnNewDocument", {source:
    `{const W = WebSocket; window.WebSocket = class extends W { constructor(u, p) { super(String(u).replace(":14711", ":${scratchPort}"), p); } };}`});

await ask("Page.navigate", {url: base + "/"});
await until("Python starts", async () => (await run("document.getElementById('status')?.textContent")) === "Ready", 90);
await run(`document.querySelector(".CodeMirror").CodeMirror.setValue(
    "from pyncraft.minecraft import Minecraft\\nmc = Minecraft.create()\\nmc.setBlock(1, 2, 3, 'OAK_STAIRS', 'NORTH')\\nprint(mc.player.getTilePos().x)")`);
say("run");
await until("a Python program runs from the chat", async () => (await run("document.getElementById('status').textContent")) === "Finished", 20);
await until("its block arrives", () => commands.includes('setblock 1 2 3 oak_stairs ["weirdo_direction"=3]'), 5);

await run("document.getElementById('scratch').click()");
await until("Scratch starts, with Minecraft's blocks", () => run("!!(window.vm && vm.extensionManager.isExtensionLoaded('FruitJuice') && document.querySelector('#pyncraft .link.on'))"), 60);
await run("[...document.querySelectorAll('.pyncraft-card button')].find((b) => b.textContent === 'Rainbow tower').click()");
await until("an example opens where the player is", () => run("vm.runtime.targets.some((t) => Object.values(t.blocks._blocks).some((b) => b.fields.TEXT?.value === '31'))"), 15);
await run("document.querySelector('#pyncraft .run').click()");
await until("and builds", () => commands.filter((c) => /^setblock .*_(concrete|wool)/.test(c)).length > 100, 20);
if (thrown.length) finish("errors on the page:\n" + thrown.join("\n"));
finish();
