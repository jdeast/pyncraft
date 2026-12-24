"""Collect the files the app carries: the Python and Scratch pages, Python itself, and pyncraft.

    python android/get_web.py                          # the page as pinned below
    python android/get_web.py --page ../FruitJuice     # the page in a checkout
    python android/get_web.py --page ../FruitJuice --publish site/app
                                                       # and as the app fetches updates

Run it before building. They go to app/src/main/assets/web, which is not in git:
40 MB, and every byte of it can be had again. Downloads are pinned and checked.
"""
import argparse
import hashlib
import io
import json
import pathlib
import re
import shutil
import sys
import time
import urllib.request
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
WEB = HERE / "app/src/main/assets/web"
CACHE = HERE / ".downloads"

FRUITJUICE = "f31236866adf737f0a94ca9fd5cdc4c235a7b7a1"
PAGE = ["index.html", "app.js", "worker.js", "inapp.js", "pipe.js", "examples.js", "browser.py"]
REPO_ZIP = "https://codeload.github.com/jdeast/FruitJuice/zip/%s"

PYODIDE = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/"
CODEMIRROR = "https://cdn.jsdelivr.net/npm/codemirror@5.65.21/"
# file in the app => (where it comes from, its sha256)
PINNED = {
    "pyodide/pyodide.mjs": (PYODIDE + "pyodide.mjs", "1bb8cc14f9405aaa7cd4e00c12edd0a8539de9cc026618d6ee5a9663f367dc70"),
    "pyodide/pyodide.asm.mjs": (PYODIDE + "pyodide.asm.mjs", "22514b8be6980e28a02c8b1d6387ce8dfe666fc4edf8d547cff5dce29ff4d972"),
    "pyodide/pyodide.asm.wasm": (PYODIDE + "pyodide.asm.wasm", "e14d49ceca9b4a0e274ea918f3a898de2d3880b6e5573a6cfe1a2267ecc70329"),
    "pyodide/python_stdlib.zip": (PYODIDE + "python_stdlib.zip", "2bd3394a145bfbbe5bbc9d9d6ab9136abbb986c6fef6c142b3a2962227aa5c28"),
    "pyodide/pyodide-lock.json": (PYODIDE + "pyodide-lock.json", "5dc2fc119108bc148c7457dc86e7675b5c87e1cafd420b9c34c1eaef7b36c010"),
    "pyodide/numpy-2.4.6-cp314-cp314-pyemscripten_2026_0_wasm32.whl": (
        PYODIDE + "numpy-2.4.6-cp314-cp314-pyemscripten_2026_0_wasm32.whl", "a292c1f5d7d8a2208cd5e94fc467604c131cabcd2fc14fed6eefde121e7fabdf"),
    "codemirror/codemirror.css": (CODEMIRROR + "lib/codemirror.css", "eb494ea972d2661ef86f7f6ac656dd6786d721e49c9c1b46e1eb967e4b6f9bf3"),
    "codemirror/codemirror.js": (CODEMIRROR + "lib/codemirror.js", "e98aac5ffa07bae58acd4ff07c4293059f8921c0ae0eba506929d8c6f41c9288"),
    "codemirror/python.js": (CODEMIRROR + "mode/python/python.js", "19a59ca387addb04e95002c9adbe2b8c231427ce49369ac537107e3088a6947c"),
}

# What the pages need the app to be able to do; SHELL in Updates.java is what it
# can. An app that is behind does not take the update.
SHELL = 1

CONFIG = """// Written by android/get_web.py in the pyncraft repository.
export const APP = true;
export const PYODIDE = new URL("./pyodide/", import.meta.url).href;
export const PYNCRAFT = new URL("./pyncraft.zip", import.meta.url).href;
"""


class Checkout:
    """FruitJuice's docs folder and Scratch examples, on this computer or from GitHub."""

    def __init__(self, folder):
        if folder:
            self.read = lambda name: (folder / "docs" / name).read_bytes()
            self.example = lambda name: (folder / "scratch/examples" / name).read_bytes()
            self.names = [f.relative_to(folder / "docs").as_posix() for f in (folder / "docs").rglob("*") if f.is_file()]
            return
        kept = CACHE / (FRUITJUICE + ".zip")
        if not kept.exists():
            CACHE.mkdir(exist_ok=True)
            kept.write_bytes(download(REPO_ZIP % FRUITJUICE))
        pack = zipfile.ZipFile(kept)
        top = pack.namelist()[0].split("/")[0] + "/docs/"
        self.read = lambda name: pack.read(top + name)
        self.example = lambda name: pack.read(top.replace("/docs/", "/scratch/examples/") + name)
        self.names = [n[len(top):] for n in pack.namelist() if n.startswith(top) and not n.endswith("/")]


# The ones made only of what Bedrock can do. scratch-app.js lists them too.
EXAMPLES = ["Hello world", "stone path", "rainbows", "rainbow_tower", "spiral", "spiral turtle",
            "build_island", "build_rectangular_multistory_house", "3d wave"]


def add_scratch(docs):
    (WEB / "scratch/examples").mkdir(parents=True)
    for name in EXAMPLES:
        (WEB / "scratch/examples" / (name + ".sb3")).write_bytes(docs.example(name + ".sb3"))
    for name in docs.names:
        # The rest of the pictures are for the tutorials and libraries, 60 MB of them.
        if name in ("lib.min.js", "chunks/gui.js", "scratch.js", "static/scratch.png") or \
                name.startswith("static/blocks-media/") or (name.startswith("static/assets/") and name.endswith(".svg")):
            target = WEB / "scratch" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(docs.read(name))
    for file in (HERE / "web").iterdir():
        (WEB / "scratch" / file.name).write_bytes(file.read_bytes())
    text = docs.read("index.html").decode("utf-8")
    if text.count("</head>") != 1 or text.count("</body>") != 1:
        raise SystemExit("Scratch's index.html is not as expected")
    # A little smaller than life, so that more than the palette fits beside Minecraft.
    text = text.replace("</head>", """<script>
if (innerWidth < 820) document.querySelector('meta[name="viewport"]').content = "width=820";
</script><link rel="stylesheet" href="scratch-app.css"></head>""")
    text = text.replace("</body>", '<script src="scratch-app.js"></script></body>')
    (WEB / "scratch/index.html").write_text(text, encoding="utf-8", newline="\n")


def plain(name, data):
    """The same bytes wherever the checkout was made: Windows adds to line endings."""
    return data.replace(b"\r\n", b"\n") if name.endswith((".html", ".js", ".css", ".py", ".svg", ".json")) else data


def write_manifest(publish):
    files = {}
    for file in sorted(f for f in WEB.rglob("*") if f.is_file()):
        name = file.relative_to(WEB).as_posix()
        data = plain(name, file.read_bytes())
        file.write_bytes(data)
        files[name] = hashlib.sha256(data).hexdigest()
    made = {"shell": SHELL, "files": files}
    made["id"] = hashlib.sha256(json.dumps(made, sort_keys=True).encode()).hexdigest()
    made["made"] = int(time.time())
    text = json.dumps(made, indent=1)
    (WEB / "manifest.json").write_text(text, encoding="utf-8", newline="\n")
    if publish:
        (publish / "files").mkdir(parents=True, exist_ok=True)
        for name, sha in files.items():
            shutil.copyfile(WEB / name, publish / "files" / sha)
        (publish / "manifest.json").write_text(text, encoding="utf-8", newline="\n")
    return made["id"]


def download(url):
    with urllib.request.urlopen(url, timeout=120) as r:
        return r.read()


def pinned(url, sha):
    kept = CACHE / sha
    if kept.exists():
        return kept.read_bytes()
    data = download(url)
    found = hashlib.sha256(data).hexdigest()
    if found != sha:
        raise SystemExit("%s\n  has changed: expected sha256 %s\n  and got %s" % (url, sha, found))
    CACHE.mkdir(exist_ok=True)
    kept.write_bytes(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--page", type=pathlib.Path, help="a FruitJuice checkout to take the page from")
    parser.add_argument("--publish", type=pathlib.Path, help="also write the files the way the app fetches updates")
    options = parser.parse_args()

    if WEB.exists():
        shutil.rmtree(WEB)
    for name, (url, sha) in PINNED.items():
        target = WEB / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(pinned(url, sha))

    docs = Checkout(options.page)
    add_scratch(docs)
    for name in PAGE:
        data = docs.read("python/" + name)
        if name == "index.html":
            text = data.decode("utf-8")
            text, n = re.subn(r"https://cdn\.jsdelivr\.net/npm/codemirror@[\d.]+/(?:lib|mode/python)/", "codemirror/", text)
            text = re.sub(r' integrity="[^"]*" crossorigin="anonymous"', "", text)
            if n != 3 or "https://" in text:
                raise SystemExit("index.html is not as expected; it would still load something from the network")
            data = text.encode("utf-8")
        (WEB / name).write_bytes(data)
    (WEB / "config.js").write_text(CONFIG, encoding="utf-8", newline="\n")

    # The library as it is in this checkout.
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as z:
        for file in sorted((HERE.parent / "pyncraft").glob("*.py")):
            # Always the same bytes for the same files.
            info = zipfile.ZipInfo("pyncraft/" + file.name, (2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            z.writestr(info, plain(file.name, file.read_bytes()), zipfile.ZIP_STORED)
    (WEB / "pyncraft.zip").write_bytes(packed.getvalue())

    (WEB / "notices.txt").write_bytes(plain("notices.py", (HERE / "notices.txt").read_bytes()))
    sys.path.insert(0, str(HERE.parent))
    from pyncraft import bedrock
    (WEB / "blocks.json").write_text(json.dumps(bedrock.tables(), indent=1), encoding="utf-8", newline="\n")

    print("version", write_manifest(options.publish))
    size = sum(f.stat().st_size for f in WEB.rglob("*") if f.is_file())
    print("%s: %.1f MB" % (WEB, size / 1e6))


if __name__ == "__main__":
    main()
