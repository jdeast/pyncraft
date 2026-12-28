// What Scratch needs besides FruitJuice's page when it lives in the app: Run and
// Stop where the stage is hidden, saving to the tablet, keeping the project, and
// word from Minecraft.
(function () {
    "use strict";
    const PAGE_KEY = "pyncraft.page";

    function tell(what, body) {
        return fetch("/api/" + what, {method: "POST", headers: {"X-FruitJuice": "1"}, body: body || ""});
    }
    function make(tag, cls, text, click) {
        const e = document.createElement(tag);
        e.className = cls;
        e.textContent = text;
        if (click) e.onclick = click;
        return e;
    }
    try { localStorage.setItem(PAGE_KEY, "scratch"); } catch (e) { /* opens on Python next time */ }

    // ---- the bar ----

    const run = function () { if (window.vm) window.vm.greenFlag(); };
    const stop = function () { if (window.vm) window.vm.stopAll(); };
    const bar = make("div", "", "");
    bar.id = "pyncraft";
    const link = make("button", "link", "Minecraft", function () { help.hidden = !help.hidden; });
    bar.append(link, make("button", "run", "Run", run), make("button", "stop", "Stop", stop),
        make("button", "", "Examples", function () { examples.hidden = !examples.hidden; help.hidden = true; }),
        make("button", "", "Stage", function () {
            document.body.classList.toggle("stage");
            window.dispatchEvent(new Event("resize"));      // the blocks measure themselves again
        }),
        make("button", "", "Python", async function () {
            await keep(true);
            try { localStorage.setItem(PAGE_KEY, "python"); } catch (e) { /* no matter */ }
            window.onbeforeunload = null;
            location.href = "/";
        }));

    const help = make("section", "", "");
    help.className = "pyncraft-card";
    const examples = make("section", "pyncraft-card", "");
    examples.hidden = true;
    help.innerHTML = '<h2>Connect Minecraft</h2>' +
        '<p class="encrypted" hidden><strong>Minecraft asked for an encrypted connection.</strong> In its Settings, turn off Require Encrypted Websockets, then type the command again.</p>' +
        '<ol><li>Tap the round Pyncraft button at the right edge. Minecraft opens, and Pyncraft floats on top of it: tap the button to see this again. If you have no button, use a split screen, or get the newest app from jdeast.github.io/pyncraft. Switching away from Minecraft disconnects it.</li>' +
        '<li>In Minecraft\'s Settings, turn off <strong>Require Encrypted Websockets</strong>. You only do this once.</li>' +
        '<li>Open a world with <strong>cheats</strong> on.</li>' +
        '<li>Open the chat and type <code>/connect localhost:14712</code> <button class="copy">Copy</button><br>If nothing happens, close Minecraft completely, open it again, and retype the command.</li></ol>' +
        '<p>The blocks are under <strong>Minecraft</strong>, at the bottom left. Press Run, or say <strong>run</strong> and <strong>stop</strong> in Minecraft\'s chat.</p>' +
        '<button class="close">Close</button> <a href="/notices.txt">About and licenses</a>';
    help.querySelector(".copy").onclick = function () { tell("copy"); this.textContent = "Copied"; };
    help.querySelector(".close").onclick = function () { help.hidden = true; };
    document.body.append(bar, help, examples);

    // ---- examples ----

    const EXAMPLES = {
        "Hello world": "Hello world", "Stone path": "stone path", "Rainbows": "rainbows", "Rainbow tower": "rainbow_tower",
        "Spiral": "spiral", "Spiral with the turtle": "spiral turtle", "Island": "build_island",
        "House": "build_rectangular_multistory_house", "3D wave (very big)": "3d wave",
    };
    examples.append(make("h2", "", "Examples"),
        make("p", "", "Stand in the open, in Creative, and then choose one. It will build beside you when you press Run, and some lift you up to watch."));
    for (const name of Object.keys(EXAMPLES)) examples.append(make("button", "", name, function () { openExample(EXAMPLES[name]); }));
    examples.append(make("p", "", ""), make("button", "close", "Close", function () { examples.hidden = true; }));

    async function openExample(file) {
        const vm = window.vm;
        if (!connected) { window.alert("Connect Minecraft first, so that the example can be put where you are."); examples.hidden = true; help.hidden = false; return; }
        const mine = vm.runtime.targets.some(function (t) { return Object.keys(t.blocks._blocks).length > 0; });
        if (mine && !window.confirm("Replace the project you have open? Save it first, under File, if you want to keep it.")) return;
        examples.hidden = true;
        try {
            await joining;
            const here = String(await minecraft("getPlayerVector", {mode: 1})).split(",").map(Number);
            if (here.length !== 3 || here.some(isNaN)) throw new Error("Minecraft did not say where you are.");
            const r = await fetch("examples/" + encodeURIComponent(file) + ".sb3");
            if (!r.ok) throw new Error("The example is missing.");
            vm.stopAll();
            await vm.loadProject(await r.arrayBuffer());
            bringTo({x0: Math.floor(here[0]) + 30, y0: Math.floor(here[1]), z0: Math.floor(here[2])});
            changed = true;
        } catch (e) { window.alert("Could not open the example. " + (e && e.message || e)); }
    }

    // The examples were made for a flat world, where the ground is at -60, and for
    // places of their own. Elsewhere that is inside solid rock, and they take the
    // player along. They all say where in x0, y0 and z0.
    function bringTo(place) {
        for (const t of window.vm.runtime.targets) {
            const blocks = t.blocks._blocks;
            for (const b of Object.values(blocks)) {
                if (b.opcode !== "data_setvariableto" || !(b.fields.VARIABLE.value in place)) continue;
                const text = blocks[b.inputs.VALUE.block].fields.TEXT;
                if (text && !isNaN(text.value)) text.value = String(place[b.fields.VARIABLE.value]);
            }
            t.blocks.resetCache();
        }
        window.vm.refreshWorkspace();
    }

    // ---- saving ----

    // Scratch saves by clicking a link to something in memory, which only a
    // browser knows what to do with.
    document.addEventListener("click", function (e) {
        const a = e.target.closest && e.target.closest("a[download]");
        if (!a || !a.href.startsWith("blob:")) return;
        e.preventDefault();
        e.stopPropagation();
        fetch(a.href).then(function (r) { return r.blob(); })
            .then(function (b) { return tell("save?name=" + encodeURIComponent(a.download), b); });
    }, true);

    // ---- keeping the project ----

    let changed = false, keeping = null;
    function keep(now) {
        if (keeping) return keeping;
        if (!window.vm || !(changed || now) || !loaded) return Promise.resolve();
        changed = false;
        keeping = window.vm.saveProjectSb3()
            .then(function (b) { return tell("keep", b); })
            .then(function (r) { if (!r.ok) throw new Error("status " + r.status); })
            .catch(function (e) { changed = true; console.error("could not keep the project", e); })
            .then(function () { keeping = null; });
        return keeping;
    }
    setInterval(keep, 5000);
    document.addEventListener("visibilitychange", function () { if (document.hidden) keep(); });

    // ---- starting ----

    let loaded = false, connected = false, joining = Promise.resolve();
    const wait = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
    const minecraft = function (block, args) { return window.vm.runtime._primitives["FruitJuice_" + block](args || {}, {}); };

    // A project opens where its author left it, which on a narrow screen is often
    // behind the palette. Bring the first script out, and show Minecraft's blocks.
    function tidy() {
        try {
            const space = window.Blockly.getMainWorkspace(), box = space.getBlocksBoundingBox(), m = space.getMetrics();
            space.toolbox_.setSelectedCategoryById("FruitJuice");
            if (box.width > 0) space.scrollbar.set(box.x * space.scale - m.contentLeft - 30, box.y * space.scale - m.contentTop - 30);
        } catch (e) { console.error("could not tidy the blocks", e); }
    }

    async function begin() {
        while (!(window.vm && window.vm.extensionManager.isExtensionLoaded("FruitJuice") && window.vm.runtime.targets.length)) await wait(100);
        window.vm.runtime.on("PROJECT_LOADED", function () { setTimeout(tidy, 500); });
        setTimeout(tidy, 500);
        try {
            const r = await fetch("/kept.sb3");
            if (r.ok) await window.vm.loadProject(await r.arrayBuffer());
        } catch (e) { console.error("could not open the kept project", e); }
        window.vm.on("PROJECT_CHANGED", function () { changed = true; });
        loaded = true;
        tell("ready");
        listen();
    }

    // The page asks and is kept waiting until there is news, because timers
    // nearly stop while it is not on the screen.
    async function listen() {
        let seen = 0;
        while (true) {
            try {
                const r = await tell("news?after=" + seen);
                if (!r.ok) throw new Error("status " + r.status);
                const news = await r.json();
                seen = news.number;
                link.classList.toggle("on", news.connected);
                help.querySelector(".encrypted").hidden = !news.encrypted;
                if (news.encrypted) help.hidden = false;
                if (news.connected && !connected) {
                    help.hidden = true;
                    // So that a project need not begin with a connect block.
                    joining = minecraft("connect_p", {ip: "localhost", port: "14711"}).catch(function (e) { console.error(e); });
                }
                connected = news.connected;
                for (const word of news.said) (word === "run" ? run : stop)();
            } catch (e) {
                console.error(e);
                await wait(1000);
            }
        }
    }
    begin();
})();
