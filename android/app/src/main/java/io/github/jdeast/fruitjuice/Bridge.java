package io.github.jdeast.fruitjuice;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

/**
 * Lets scripts on this device program a Bedrock world on this device, with no server.
 * Minecraft connects to GAME_PORT with /connect. To scripts this looks like a FruitJuice server.
 * Everything listens to this device only.
 */
final class Bridge {
    static final int GAME_PORT = 14712, SCRATCH_PORT = 14711, PYTHON_PORT = 4711;

    interface Handler { void serve(Socket s) throws Exception; }

    final Game game;
    private final Game.Listener listener;
    private final List<ServerSocket> doors = Collections.synchronizedList(new ArrayList<>());
    /** Whoever has come in. Guarded by itself, as is stopped. */
    private final Set<Socket> guests = new HashSet<>();
    private boolean stopped;

    Bridge(Game.Listener listener) { this.listener = listener; game = new Game(listener); }

    /** Returns the ports in use, in this order; 0 asks for any free one. */
    int[] start(int gamePort, int scratchPort, int pythonPort) throws IOException {
        return new int[]{listen(gamePort, this::serveGame), listen(scratchPort, this::serveScratch), listen(pythonPort, this::servePython)};
    }

    /**
     * Hangs up on everyone too. Android may keep the process for the next time the app is opened,
     * and the new page would go on using the old page's connections, to this bridge.
     */
    void stop() {
        game.hangUp();
        synchronized (doors) {
            for (ServerSocket d : doors) try { d.close(); } catch (IOException e) { /* closing */ }
        }
        synchronized (guests) {
            stopped = true;
            for (Socket s : guests) try { s.close(); } catch (IOException e) { /* closing */ }
        }
        game.close();
        game.clock.shutdownNow();
    }

    /** "localhost" may be either of two addresses. The second is a bonus. */
    int listen(int port, Handler handler) throws IOException {
        for (String host : new String[]{"127.0.0.1", "::1"}) {
            ServerSocket door = new ServerSocket();
            try {
                door.setReuseAddress(true);
                door.bind(new InetSocketAddress(InetAddress.getByName(host), port));
            } catch (IOException e) {
                door.close();
                if (host.equals("127.0.0.1")) throw e;
                break;
            }
            port = door.getLocalPort();
            doors.add(door);
            thread(() -> {
                while (true) {
                    Socket s;
                    try { s = door.accept(); } catch (IOException e) { return; }
                    synchronized (guests) {
                        if (stopped) { try { s.close(); } catch (IOException e) { /* closing */ } return; }
                        guests.add(s);
                    }
                    thread(() -> {
                        try { s.setTcpNoDelay(true); handler.serve(s); } catch (Exception e) { /* it went away */ }
                        finally {
                            try { s.close(); } catch (IOException e) { /* closing */ }
                            synchronized (guests) { guests.remove(s); }
                        }
                    });
                }
            });
        }
        return port;
    }

    static void thread(Runnable r) {
        Thread t = new Thread(r, "fruitjuice");
        t.setDaemon(true);
        t.start();
    }

    private WebSocket shake(Socket s, boolean isGame) throws IOException {
        s.setSoTimeout(10_000);
        DataInputStream in = new DataInputStream(new BufferedInputStream(s.getInputStream()));
        Map<String, String> head = WebSocket.readHead(in);
        if (head == null) return null;
        // It asks for this only when "Require Encrypted Websockets" is on.
        if (isGame && head.getOrDefault("sec-websocket-protocol", "").contains("wsencrypt")) { listener.encrypted(); return null; }
        // Without this, any web page could reach into the world.
        if (!allowed(head.get("origin"))) return null;
        WebSocket ws = WebSocket.accept(s, in, head);
        s.setSoTimeout(0);
        return ws;
    }

    /** No origin means it is not a web page. */
    static boolean allowed(String origin) {
        return origin == null || origin.equals("https://jdeast.github.io")
                || origin.matches("https?://(localhost|127\\.0\\.0\\.1|\\[::1\\])(:\\d+)?");
    }

    private void serveGame(Socket s) throws Exception {
        WebSocket ws = shake(s, true);
        if (ws != null) game.serve(ws);
    }

    private void serveScratch(Socket s) throws Exception {
        WebSocket ws = shake(s, false);
        if (ws == null) return;
        Session session = new Session(game, line -> ws.send(line + "\n"));
        game.sessions.add(session);
        try {
            for (String text; (text = ws.receive()) != null; ) for (String line : text.split("\n")) session.line(line);
            session.settle();
        } finally { game.sessions.remove(session); }
    }

    private void servePython(Socket s) throws Exception {
        OutputStream out = s.getOutputStream();
        Session session = new Session(game, line -> { out.write((line + "\n").getBytes(StandardCharsets.UTF_8)); out.flush(); });
        game.sessions.add(session);
        try (BufferedReader in = new BufferedReader(new InputStreamReader(s.getInputStream(), StandardCharsets.UTF_8))) {
            for (String line; (line = in.readLine()) != null; ) session.line(line);
            session.settle();
        } finally { game.sessions.remove(session); }
    }
}
