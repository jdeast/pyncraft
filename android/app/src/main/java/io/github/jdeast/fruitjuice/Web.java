package io.github.jdeast.fruitjuice;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;

/**
 * Serves the Python and Scratch pages to the app's own web view, and is Python's way to Minecraft.
 * The other end is inapp.js and app.js in FruitJuice's docs/python, and scratch-app.js here.
 */
final class Web implements Game.Listener {
    static final int PORT = 14710;
    private static final byte DATA = 1, OPENED = 2, FAILED = 3, INPUT = 5, STOPPED = 9;
    private static final byte[] NOTHING = {};

    /** The device the app is on. */
    interface Host {
        /** One of the pages' files; null, or FileNotFoundException, if there is none. */
        InputStream open(String path) throws IOException;
        /** A page has got as far as working. */
        void works();
        /** Puts the /connect command on the clipboard. */
        void copy();
        /** Lets the reader choose where this goes. */
        void save(String name, byte[] file) throws IOException;
        /** The Scratch project being worked on, for next time. */
        void keep(byte[] project) throws IOException;
        InputStream kept() throws IOException;
    }

    /** Pictures the app leaves out, because there are 60 MB of them, come from here if there is a network. */
    private static final String PICTURES = "https://jdeast.github.io/FruitJuice/static/assets/";
    private static final String MAY_LOAD = "default-src 'self' 'unsafe-inline' 'unsafe-eval' data: blob: ws://localhost:* wss://localhost:* "
            + "ws://127.0.0.1:* wss://127.0.0.1:* https://cdn.assets.scratch.mit.edu https://assets.scratch.mit.edu https://jdeast.github.io";

    private final Host host;
    private final Bridge bridge = new Bridge(this);

    /** What is waiting for Python: a kind, then text. */
    private final LinkedBlockingDeque<byte[]> forPython = new LinkedBlockingDeque<>();
    private volatile boolean stopped;
    private Script script;

    // The news, guarded by itself.
    private final Object news = new Object();
    private int number = 1;
    private boolean encrypted;
    /** The latest words from the chat, and the number of the news each came with. */
    private final Deque<Map.Entry<Integer, String>> said = new ArrayDeque<>();

    Web(Host host) { this.host = host; }

    /** Returns the ports of the page, the game, Scratch and Python. */
    int[] start(int port, int gamePort, int scratchPort, int pythonPort) throws IOException {
        int[] p = bridge.start(gamePort, scratchPort, pythonPort);
        return new int[]{bridge.listen(port, this::serve), p[0], p[1], p[2]};
    }
    void stop() { bridge.stop(); }

    // ---- what the game tells us ----

    @Override public void connected(boolean yes) { tell(() -> { if (yes) encrypted = false; }); }
    @Override public void encrypted() { tell(() -> encrypted = true); }
    @Override public void chat(String who, String text) {
        String word = text.trim().toLowerCase(Locale.ROOT);
        if (word.equals("run") || word.equals("stop")) tell(() -> {
            said.add(new AbstractMap.SimpleEntry<>(number + 1, word));
            if (said.size() > 20) said.remove();
        });
    }
    private void tell(Runnable change) { synchronized (news) { change.run(); number++; news.notifyAll(); } }

    private String news(int after) throws InterruptedException {
        synchronized (news) {
            long end = System.nanoTime() + 25_000_000_000L;
            while (number == after) {
                long left = (end - System.nanoTime()) / 1_000_000;
                if (left <= 0) break;
                news.wait(left);
            }
            List<String> words = new ArrayList<>();
            // Whoever asks for the first time has no use for what was said before.
            if (after > 0) for (Map.Entry<Integer, String> w : said) if (w.getKey() > after) words.add(Json.quote(w.getValue()));
            return "{\"number\": " + number + ", \"connected\": " + bridge.game.connected() + ", \"encrypted\": " + encrypted
                    + ", \"said\": [" + String.join(", ", words) + "]}";
        }
    }

    // ---- the running program ----

    /** Runs a program's commands in order, on a thread of its own, so that Python need not wait. */
    private final class Script {
        private final BlockingQueue<String> lines = new LinkedBlockingQueue<>(20_000);
        private final Session session = new Session(bridge.game, this::answer);
        private final StringBuilder part = new StringBuilder();
        private volatile boolean over, silent;
        private final Thread thread;

        Script(Script before) {
            bridge.game.sessions.add(session);
            thread = new Thread(() -> {
                try {
                    // The last program's blocks go first.
                    if (before != null) before.thread.join();
                    while (true) {
                        String line = lines.poll(200, TimeUnit.MILLISECONDS);
                        if (line != null) session.line(line);
                        else if (over) break;
                    }
                    session.settle();
                } catch (Exception e) { /* stopped */ }
                finally { bridge.game.sessions.remove(session); }
            }, "script");
            thread.setDaemon(true);
            thread.start();
        }
        private void answer(String line) { if (!silent) forPython.add(item(DATA, line + "\n")); }

        /** What is there may end in the middle of a line. */
        void send(String text) throws InterruptedException {
            part.append(text);
            int from = 0;
            for (int end; (end = part.indexOf("\n", from)) >= 0; from = end + 1) {
                String line = part.substring(from, end);
                while (!lines.offer(line, 100, TimeUnit.MILLISECONDS)) if (stopped || over) return;
            }
            part.delete(0, from);
        }
        /** Lets what was sent be finished, or drops it. */
        void end(boolean drop) { silent = true; if (drop) lines.clear(); over = true; }
    }

    private static byte[] item(byte kind, String text) {
        byte[] t = text.getBytes(StandardCharsets.UTF_8), all = new byte[t.length + 1];
        all[0] = kind;
        System.arraycopy(t, 0, all, 1, t.length);
        return all;
    }

    private byte[] api(String what, Map<String, String> q, byte[] body) throws Exception {
        switch (what) {
            case "begin": stopped = false; forPython.clear(); return NOTHING;
            case "open": {
                String host = q.getOrDefault("host", "localhost");
                synchronized (this) {
                    if (script != null) script.end(false);
                    script = null;
                    forPython.clear();
                    if (!host.equals("localhost") && !host.equals("127.0.0.1"))
                        forPython.add(item(FAILED, "This app connects to Minecraft on this device only, not to " + host + "."));
                    else if (!bridge.game.connected())
                        forPython.add(item(FAILED, "Minecraft is not connected yet. In Minecraft, type  /connect localhost:" + Bridge.GAME_PORT));
                    else { script = new Script(last); last = script; forPython.add(new byte[]{OPENED}); }
                }
                return NOTHING;
            }
            case "send": {
                Script s;
                synchronized (this) { s = script; }
                if (s != null) s.send(new String(body, StandardCharsets.UTF_8));
                return stopped ? new byte[]{STOPPED} : NOTHING;
            }
            case "read": {
                if (stopped) return new byte[]{STOPPED};
                byte[] first = forPython.poll(wait(q), TimeUnit.MILLISECONDS);
                if (stopped) return new byte[]{STOPPED};
                if (first == null) return NOTHING;
                if (first[0] != DATA) return first;
                // Everything there is, in one go: Python asks for each piece separately.
                ByteArrayOutputStream all = new ByteArrayOutputStream();
                all.write(first);
                for (byte[] next; (next = forPython.poll()) != null; ) {
                    if (next[0] != DATA) { forPython.addFirst(next); break; }
                    all.write(next, 1, next.length - 1);
                }
                return all.toByteArray();
            }
            case "pause": {
                long end = System.nanoTime() + wait(q) * 1_000_000;
                while (!stopped && System.nanoTime() < end) Thread.sleep(Math.max(1, Math.min(20, (end - System.nanoTime()) / 1_000_000)));
                return stopped ? new byte[]{STOPPED} : NOTHING;
            }
            case "input": forPython.add(item(INPUT, new String(body, StandardCharsets.UTF_8))); return NOTHING;
            case "stop":
                stopped = true;
                forPython.add(new byte[]{STOPPED});         // wakes whoever is reading
                synchronized (this) { if (script != null) script.end(true); }
                return NOTHING;
            case "end":
                synchronized (this) { if (script != null) script.end("true".equals(q.get("stopped"))); script = null; }
                return NOTHING;
            case "say":
                bridge.game.command("tellraw @a {\"rawtext\": [{\"text\": " + Json.quote(new String(body, StandardCharsets.UTF_8)) + "}]}");
                return NOTHING;
            case "ready": host.works(); return NOTHING;
            case "copy": host.copy(); return NOTHING;
            case "save": host.save(q.getOrDefault("name", "file").replaceAll("[\\\\/:*?\"<>|\\p{Cntrl}]", "_"), body); return NOTHING;
            case "keep": host.keep(body); return NOTHING;
            case "news": return news(Integer.parseInt(q.getOrDefault("after", "0"))).getBytes(StandardCharsets.UTF_8);
            default: return null;
        }
    }
    private Script last;

    private static long wait(Map<String, String> q) { return Math.max(0, Math.min(1000, Long.parseLong(q.getOrDefault("ms", "0")))); }

    // ---- as much of a web server as one page needs ----

    private void serve(Socket s) throws Exception {
        DataInputStream in = new DataInputStream(new BufferedInputStream(s.getInputStream()));
        OutputStream out = s.getOutputStream();
        while (true) {
            Map<String, String> head = WebSocket.readHead(in);
            if (head == null) return;
            String[] first = head.get("").split(" ");
            if (first.length < 2) return;
            int size = Integer.parseInt(head.getOrDefault("content-length", "0"));
            if (size < 0 || size > 64_000_000) return;
            byte[] body = new byte[size];
            in.readFully(body);
            String[] target = first[1].split("\\?", 2);
            String path = URLDecoder.decode(target[0], "UTF-8"), type = "text/plain; charset=utf-8", status = "200 OK";
            byte[] answer = null;
            String elsewhere = "";
            // A web page elsewhere can point a name of its own at this device, but not change this header.
            if (!head.getOrDefault("host", "").matches("(localhost|127\\.0\\.0\\.1|\\[::1\\]):\\d+")) status = "403 Forbidden";
            else if (path.startsWith("/api/")) {
                // Only our own page can send this header: another would first have to ask, and is not answered.
                if (!first[0].equals("POST") || !"1".equals(head.get("x-fruitjuice"))) status = "403 Forbidden";
                else {
                    Map<String, String> q = new HashMap<>();
                    if (target.length > 1) for (String p : target[1].split("&")) {
                        String[] kv = p.split("=", 2);
                        q.put(kv[0], kv.length > 1 ? URLDecoder.decode(kv[1], "UTF-8") : "");
                    }
                    answer = api(path.substring(5), q, body);
                }
            } else if (first[0].equals("GET") && !path.contains("..")) {
                String file = path.substring(1) + (path.endsWith("/") ? "index.html" : "");
                type = type(file);
                // The Python page asks for this last, once Python itself is running.
                if (file.equals("browser.py")) host.works();
                try (InputStream f = file.equals("kept.sb3") ? host.kept() : host.open(file)) { if (f != null) answer = all(f); } catch (FileNotFoundException e) { /* 404 */ }
            }
            if (answer == null && path.matches("/scratch/static/assets/[0-9a-f]+\\.\\w+")) {
                status = "302 Found";
                elsewhere = "Location: " + PICTURES + path.substring(path.lastIndexOf('/') + 1) + "\r\n";
            }
            if (answer == null) {
                if (status.startsWith("200")) status = "404 Not Found";
                answer = status.getBytes(StandardCharsets.UTF_8);
                type = "text/plain; charset=utf-8";
            }
            ByteArrayOutputStream b = new ByteArrayOutputStream(answer.length + 200);
            b.write(("HTTP/1.1 " + status + "\r\nContent-Type: " + type + "\r\nContent-Length: " + answer.length
                    + "\r\n" + elsewhere + "Content-Security-Policy: " + MAY_LOAD
                    + "\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
            b.write(answer);
            out.write(b.toByteArray());
            out.flush();
        }
    }

    private static byte[] all(InputStream in) throws IOException {
        ByteArrayOutputStream b = new ByteArrayOutputStream();
        byte[] part = new byte[65536];
        for (int n; (n = in.read(part)) > 0; ) b.write(part, 0, n);
        return b.toByteArray();
    }

    private static String type(String file) {
        String end = file.substring(file.lastIndexOf('.') + 1);
        switch (end) {
            case "html": return "text/html; charset=utf-8";
            case "css": return "text/css; charset=utf-8";
            case "js": case "mjs": return "text/javascript; charset=utf-8";
            case "json": return "application/json";
            case "svg": return "image/svg+xml";
            case "png": return "image/png";
            case "wasm": return "application/wasm";
            case "py": return "text/plain; charset=utf-8";
            default: return "application/octet-stream";
        }
    }
}
