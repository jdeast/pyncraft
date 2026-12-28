package io.github.jdeast.fruitjuice;

import java.io.IOException;
import java.util.*;
import java.util.concurrent.*;

/** Whichever Bedrock game is connected, if one is. */
final class Game {
    /** Bedrock refuses more than 100 commands waiting at once. */
    static final int MAX_WAITING = 60;
    static final int TIMEOUT = 10;
    /** /querytarget gives the height of a player's eyes, not of their feet. */
    static final double EYE_HEIGHT = 1.62;

    interface Listener {
        void connected(boolean yes);
        /** The game insists on encryption, which this does not have. */
        void encrypted();
        void chat(String who, String said);
    }

    /** Reported to the script as a Fail line. */
    static final class Refused extends Exception {
        private static final long serialVersionUID = 1;
        Refused(String why) { super(why); }
    }

    /** Block => which of its Blocks.ways worked. */
    final Map<String, Integer> ways = new ConcurrentHashMap<>();
    /** Player => the last call that set their health. */
    final Map<String, Object> healths = new ConcurrentHashMap<>();
    // What follows is only true of the world that is connected.
    /** What marks the creatures spawned from here, once it is known. */
    volatile String tag;
    /** Number => Bedrock's own number, kind, and tag or null. */
    final Map<Integer, String[]> creatures = new ConcurrentHashMap<>();
    private final Map<String, Integer> numbers = new HashMap<>();
    /** Who => their speed, while they are in the air. */
    final Map<String, double[]> flights = new ConcurrentHashMap<>();
    /** Block => which of its Blocks.readable it has. */
    final Map<String, List<Map.Entry<String, Map<String, Object>>>> having = new ConcurrentHashMap<>();
    /** Two may not look for a free slot at once. */
    final Object chests = new Object();
    /**
     * Commands are in the grammar of a version of Minecraft, and sent with it. The oldest, 1,
     * always works, but it does not know how to write block states, and drops them without a word.
     * So use the version that the game says it is; 0 until then. Never make one up: that hung
     * Minecraft 1.26.71.
     */
    private volatile long version;
    private final Object asking = new Object();
    final Set<Session> sessions = ConcurrentHashMap.newKeySet();
    final ScheduledExecutorService clock = Executors.newSingleThreadScheduledExecutor(r -> {
        Thread t = new Thread(r, "timeouts");
        t.setDaemon(true);
        return t;
    });
    private final Map<String, CompletableFuture<Map<String, Object>>> waiting = new ConcurrentHashMap<>();
    private final Semaphore room = new Semaphore(MAX_WAITING, true);
    private final Listener listener;
    private volatile WebSocket ws;

    Game(Listener listener) { this.listener = listener; }

    boolean connected() { return ws != null; }

    /**
     * Runs one command. The future holds the body of the reply, or fails with Refused. Commands go
     * out in the order they are asked for. This waits for room, so never call it from the thread
     * that brings the replies.
     */
    CompletableFuture<Map<String, Object>> command(String line) {
        if (version == 0 && ws != null) {
            synchronized (asking) {         // everybody waits, or they get out of order
                if (version == 0) {
                    try { now("list").get(); }      // any answer says the version
                    catch (InterruptedException | ExecutionException e) { /* the next will say why */ }
                    if (version == 0) version = 1;
                }
            }
        }
        return now(line);
    }

    /** The number a script knows a creature by. Players have the low ones. */
    int number(String own, String kind) {
        synchronized (numbers) {
            Integer i = numbers.get(own);
            if (i == null) {
                numbers.put(own, i = 1001 + numbers.size());
                creatures.put(i, new String[]{own, kind, null});
            }
            return i;
        }
    }

    private CompletableFuture<Map<String, Object>> now(String line) {
        try { room.acquire(); } catch (InterruptedException e) { return failed(new Refused("stopped")); }
        WebSocket game = ws;
        if (game == null) {
            room.release();
            return failed(new Refused("no game is connected. In Minecraft, type /connect localhost:" + Bridge.GAME_PORT));
        }
        String id = UUID.randomUUID().toString();
        CompletableFuture<Map<String, Object>> reply = new CompletableFuture<>(), answer = new CompletableFuture<>();
        waiting.put(id, reply);
        ScheduledFuture<?> late = clock.schedule(() -> reply.completeExceptionally(new Refused("Minecraft did not answer /" + line)), TIMEOUT, TimeUnit.SECONDS);
        reply.whenComplete((body, e) -> {
            waiting.remove(id);
            late.cancel(false);
            room.release();
            if (e != null) answer.completeExceptionally(e);
            else if (!Long.valueOf(0).equals(body.getOrDefault("statusCode", 0L))) {
                Object why = body.get("statusMessage");
                answer.completeExceptionally(new Refused(why == null || why.equals("") ? "Minecraft refused /" + line : why.toString()));
            } else answer.complete(body);
        });
        try {
            send(game, "commandRequest", id, "{\"version\": " + Math.max(1, version) + ", \"commandLine\": " + Json.quote(line) + ", \"origin\": {\"type\": \"player\"}}");
        } catch (IOException e) { reply.completeExceptionally(new Refused("the game has disconnected")); }
        // It may have gone between the look above and the put.
        if (ws != game) reply.completeExceptionally(new Refused("the game has disconnected"));
        return answer;
    }

    static <T> CompletableFuture<T> failed(Throwable e) {
        CompletableFuture<T> f = new CompletableFuture<>();
        f.completeExceptionally(e);
        return f;
    }

    private static void send(WebSocket ws, String purpose, String id, String body) throws IOException {
        ws.send("{\"header\": {\"version\": 1, \"requestId\": \"" + id + "\", \"messagePurpose\": \"" + purpose
                + "\", \"messageType\": \"commandRequest\"}, \"body\": " + body + "}");
    }

    /** Talks to the game until it goes. */
    void serve(WebSocket mine) throws IOException {
        synchronized (this) {
            // One at a time, and the newest: Minecraft can drop a connection without a word, and
            // whoever typed /connect meant it.
            if (ws != null) drop();
            ws = mine;
        }
        listener.connected(true);
        try {
            send(mine, "subscribe", UUID.randomUUID().toString(), "{\"eventName\": \"PlayerMessage\"}");
            for (String text; (text = mine.receive()) != null; ) {
                try { received(Json.map(Json.parse(text))); } catch (IllegalArgumentException e) { /* not for us */ }
            }
        } finally {
            boolean last;
            synchronized (this) {
                last = ws == mine;
                if (last) drop();
            }
            if (last) listener.connected(false);
        }
    }

    /** Hangs up on the game, and tells whoever is waiting for it. */
    private void drop() {
        ws.close();
        ws = null;
        tag = null;
        version = 0;
        creatures.clear();
        synchronized (numbers) { numbers.clear(); }
        flights.clear();
        having.clear();
        for (CompletableFuture<Map<String, Object>> f : waiting.values()) f.completeExceptionally(new Refused("the game has disconnected"));
    }

    void close() { WebSocket w = ws; if (w != null) w.close(); }

    /** Has the game do it. When the bridge does, Minecraft 1.26.71 may cut off the next /connect as soon as it is there. */
    void hangUp() {
        WebSocket w = ws;
        if (w == null) return;
        try {
            send(w, "commandRequest", UUID.randomUUID().toString(), "{\"version\": 1, \"commandLine\": \"closewebsocket\", \"origin\": {\"type\": \"player\"}}");
            for (int i = 0; i < 20 && ws == w; i++) Thread.sleep(100);
        } catch (IOException | InterruptedException e) { /* it has gone */ }
        close();
    }

    private void received(Map<String, Object> message) {
        Map<String, Object> header = Json.map(message.get("header")), body = Json.map(message.get("body"));
        if (String.valueOf(body.get("statusMessage")).contains("Encrypted session required")) {
            listener.encrypted();
            close();        // sending more after this seems to be what crashed Minecraft
            return;
        }
        if (version == 0 && header.get("version") instanceof Long && (Long) header.get("version") > 1) version = (Long) header.get("version");
        Object id = header.get("requestId");
        CompletableFuture<Map<String, Object>> reply = id == null ? null : waiting.get(id.toString());
        if (reply != null) { reply.complete(body); return; }
        // The name and the fields have both moved between versions.
        Object event = header.get("eventName") != null ? header.get("eventName") : body.get("eventName");
        if (!"PlayerMessage".equals(event)) return;
        Map<String, Object> old = Json.map(body.get("properties"));
        Object said = body.getOrDefault("message", old.get("Message")), who = body.getOrDefault("sender", old.get("Sender"));
        if (said == null || !"chat".equals(body.getOrDefault("type", old.getOrDefault("MessageType", "chat")))) return;
        for (Session s : sessions) s.chats.add(new String[]{String.valueOf(who), said.toString()});
        listener.chat(String.valueOf(who), said.toString());
    }
}
