"""How the Android app updates itself, with the app's own Java, a small pretend
set of pages, and a pretend GitHub Pages. Skipped where there is no JDK."""
import functools
import hashlib
import http.client
import http.server
import json
import os
import pathlib
import shutil
import subprocess
import threading
import urllib.request

import pytest

from pyncraft import bedrock

ANDROID = pathlib.Path(__file__).parent.parent / "android"


@pytest.fixture(scope="session")
def web_main(tmp_path_factory):
    home = os.environ.get("JAVA_HOME")
    javac, java = (shutil.which(name, path=os.path.join(home, "bin") if home else None) for name in ("javac", "java"))
    if not (javac and java):
        pytest.skip("no JDK")
    source = ANDROID / "app/src/main/java/io/github/jdeast/fruitjuice"
    names = ("Json", "WebSocket", "Game", "Blocks", "Session", "Bridge", "Web", "Updates")
    out = tmp_path_factory.mktemp("classes")
    subprocess.run([javac, "--release", "11", "-encoding", "UTF-8", "-d", str(out),
                    *[str(source / (n + ".java")) for n in names], str(ANDROID / "desktop/WebMain.java")], check=True)
    return [java, "-cp", str(out), "io.github.jdeast.fruitjuice.WebMain"]


def version(folder, page, made, publish=False, shell=1, **more):
    """A set of pages whose index.html says `page`, in the APK's form or the published one."""
    files = {"index.html": page, "blocks.json": json.dumps(bedrock.tables()), "browser.py": "same", **more}
    shas = {name: hashlib.sha256(text.encode()).hexdigest() for name, text in files.items()}
    folder.mkdir(parents=True, exist_ok=True)
    if publish:
        (folder / "files").mkdir(exist_ok=True)
    for name, text in files.items():
        (folder / "files" / shas[name] if publish else folder / name).write_bytes(text.encode())
    (folder / "manifest.json").write_text(json.dumps(
        {"id": hashlib.sha256((page + str(more)).encode()).hexdigest(), "made": made, "shell": shell, "files": shas}))
    return shas


class App:
    def __init__(self, command, tmp_path):
        self.command, self.tmp = command, tmp_path
        self.apk, self.site = tmp_path / "apk", tmp_path / "site"
        self.site.mkdir()
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(self.site))
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def start(self, works=True, read="index.html"):
        """Open the app, let it look for an update, and close it => (what it showed, what came of looking)"""
        p = subprocess.Popen([*self.command, str(self.apk), "0", str(self.tmp / "data"),
                              "http://127.0.0.1:%d/" % self.server.server_port],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            port = p.stdout.readline().split()[0]
            p.stdout.readline()
            looked = p.stdout.readline().strip()
            base = "http://127.0.0.1:%s/" % port
            shown = urllib.request.urlopen(base + read).read().decode()
            if works:
                urllib.request.urlopen(base + "browser.py").read()
            return shown, looked
        finally:
            p.communicate(timeout=20)


@pytest.fixture
def app(web_main, tmp_path):
    a = App(web_main, tmp_path)
    version(a.apk, "one", 100)
    yield a
    a.server.shutdown()


def test_a_new_version_is_used_from_the_next_start(app):
    version(app.site, "two", 200, publish=True)
    assert app.start() == ("one", "ready for next time")
    assert app.start() == ("two", "up to date")
    assert app.start() == ("two", "up to date")


def test_without_a_network_it_goes_on_with_what_it_has(app):
    version(app.site, "two", 200, publish=True)
    app.start()
    app.server.shutdown()
    app.server.server_close()
    shown, looked = app.start()
    assert shown == "two" and looked.startswith("could not look")


def test_a_version_that_does_not_work_is_given_up(app):
    version(app.site, "two", 200, publish=True)
    app.start()
    app.start()
    version(app.site, "broken", 300, publish=True)
    assert app.start()[0] == "two"
    assert app.start(works=False)[0] == "broken"
    assert app.start(works=False)[0] == "broken"
    assert app.start() == ("two", "did not work here")
    assert app.start() == ("two", "did not work here")
    version(app.site, "mended", 400, publish=True)
    assert app.start() == ("two", "ready for next time")
    assert app.start()[0] == "mended"


def test_closing_it_once_before_it_has_started_is_no_fault(app):
    version(app.site, "two", 200, publish=True)
    app.start()
    assert app.start(works=False)[0] == "two"
    assert app.start()[0] == "two"
    assert app.start()[0] == "two"


def test_a_damaged_file_is_not_used(app):
    shas = version(app.site, "two", 200, publish=True)
    (app.site / "files" / shas["index.html"]).write_text("tampered")
    assert app.start() == ("one", "a file did not arrive whole")
    assert app.start()[0] == "one"


def test_a_missing_file_leaves_things_as_they_are(app):
    shas = version(app.site, "two", 200, publish=True)
    (app.site / "files" / shas["index.html"]).unlink()
    assert app.start()[1].startswith("could not look")
    assert app.start()[0] == "one"


def test_what_needs_a_newer_app_or_is_older_is_left(app):
    version(app.site, "two", 200, publish=True, shell=99)
    assert app.start() == ("one", "needs a new app")
    version(app.site, "zero", 50, publish=True)
    assert app.start() == ("one", "older than this one")


def test_a_newer_apk_wins_over_an_older_update(app):
    version(app.site, "two", 200, publish=True)
    app.start()
    app.start()
    version(app.apk, "three", 300)
    assert app.start()[0] == "three"


def test_a_file_that_only_moved_is_found(app):
    version(app.apk, "one", 100, **{"old.js": "the same"})
    version(app.site, "two", 200, publish=True, **{"new/place.js": "the same"})
    app.start()
    assert app.start(read="new/place.js")[0] == "the same"


def test_nonsense_in_place_of_a_manifest(app):
    (app.site / "manifest.json").write_text("<html>no such page</html>")
    assert app.start()[1].startswith("could not look")
    assert app.start()[0] == "one"


def test_closing_the_app_hangs_up(web_main, tmp_path):
    """Android may keep the process for next time. A page that still had a
    connection to the last bridge was told that Minecraft was not connected."""
    version(tmp_path / "apk", "page", 1)
    p = subprocess.Popen([*web_main, str(tmp_path / "apk"), "0", str(tmp_path / "data"), "", "20000"],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        port = int(p.stdout.readline().split()[0])
        page = http.client.HTTPConnection("localhost", port, timeout=5)
        page.request("GET", "/index.html")
        assert page.getresponse().read() == b"page"
        p.stdin.close()
        while p.stdout.readline().strip() != "stopped":
            pass
        assert p.poll() is None
        assert page.sock.recv(1) == b""
    except ConnectionResetError:
        pass                                # hung up, only less politely
    finally:
        p.kill()
