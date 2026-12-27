package io.github.jdeast.fruitjuice;

import io.github.jdeast.fruitjuice.Game.Refused;
import java.util.*;
import java.util.concurrent.*;
import java.util.regex.*;

/**
 * One connected script: FruitJuice's commands in, Bedrock's out, and the answers translated back.
 * Commands that change something say nothing unless they fail; the others always answer.
 * The same as Session in pyncraft/bedrock.py, and held to the same tests.
 */
final class Session {
    interface Reply { void line(String text) throws Exception; }

    /** Reading is one question per block, a few hundred a second. */
    static final int MAX_READ = 10_000;
    /** Ten hearts, or ten drumsticks. */
    private static final int FULL = 20;
    /**
     * Healing starts a moment after /effect, and may go on for a second. Damage done before it
     * ends is healed again.
     */
    private static final int HEALING_MS = 1200;
    private static final ExecutorService POOL = Executors.newCachedThreadPool(r -> {
        Thread t = new Thread(r, "retry");
        t.setDaemon(true);
        return t;
    });

    final Queue<String[]> chats = new ConcurrentLinkedQueue<>();
    private final Game game;
    private final Reply reply;
    /** Bedrock has no numbers for players. */
    private final Map<Integer, String> names = new LinkedHashMap<>();
    /** Whoever typed /connect, to begin with. */
    private String player = "@s";
    /** Still on their way: what to report for each, or null. */
    private final List<CompletableFuture<String>> setters = new ArrayList<>();

    Session(Game game, Reply reply) { this.game = game; this.reply = reply; }

    /** Runs one FruitJuice command and sends back its answer, if it has one. */
    void line(String line) throws Exception {
        if (line.trim().isEmpty()) return;
        Matcher m = Pattern.compile("\\s*([\\w.]+)\\((.*)\\)\\s*", Pattern.DOTALL).matcher(line);
        if (!m.matches()) {
            settle();
            reply.line("Fail,Malformed command. Expected name(arguments), got: " + line.trim());
            return;
        }
        String name = m.group(1);
        String[] args = m.group(2).isEmpty() ? new String[0] : m.group(2).split(",", -1);
        CompletableFuture<?> going;
        try { going = set(name, args); } catch (Exception e) { going = Game.failed(e); }
        if (going != null) {
            // Not waited for: one at a time, a wall would take minutes.
            setters.add(going.handle((ok, e) -> e == null ? null : failure(name, e)));
            // What follows setPlayer is about that player, so it has to be reported by then.
            if (setters.size() >= 2 * Game.MAX_WAITING || name.equals("player.setPlayer")) settle();
            return;
        }
        // Clients expect the failures of earlier setters before this answer.
        settle();
        String answer;
        try { answer = get(name, args); } catch (Exception e) { answer = failure(name, e); }
        reply.line(answer == null ? "Fail," + name + " is not supported in Bedrock." : answer);
    }

    /** Waits for everything sent so far, and reports what failed. */
    void settle() throws Exception {
        for (CompletableFuture<String> f : setters) {
            String bad = f.get();
            if (bad != null) reply.line(bad);
        }
        setters.clear();
    }

    private static String failure(String name, Throwable e) {
        while (e.getCause() != null && (e instanceof CompletionException || e instanceof ExecutionException)) e = e.getCause();
        String why = e instanceof NumberFormatException ? "that is not a number. " + e.getMessage() : String.valueOf(e.getMessage());
        return "Fail," + name + ": " + why.trim().replaceAll("\\s+", " ");
    }

    // ---- commands that change something: null if there is no such command ----

    private CompletableFuture<?> set(String name, String[] a) throws Exception {
        switch (name) {
            case "world.setBlock": {
                count(a, 4, 6);
                if (a.length > 5 && !a[5].trim().isEmpty()) throw new Refused("choosing which face to attach to does not work in Bedrock");
                int[] p = at(a, 0);
                return place(String.format(Locale.US, "setblock %d %d %d ", p[0], p[1], p[2]), p, Blocks.of(a[3], a.length > 4 ? a[4] : null));
            }
            case "world.setBlocks": {
                count(a, 7, 8);
                Blocks b = Blocks.of(a[6], null);
                List<CompletableFuture<?>> all = new ArrayList<>();
                for (int[] x : Blocks.boxes(at(a, 0), at(a, 3)))
                    all.add(place(String.format(Locale.US, "fill %d %d %d %d %d %d ", x[0], x[1], x[2], x[3], x[4], x[5]), x, b));
                return CompletableFuture.allOf(all.toArray(new CompletableFuture<?>[0]));
            }
            case "player.setPlayer":
                count(a, 1, 1);
                playerId(a[0]);
                player = quoted(a[0]);
                return CompletableFuture.completedFuture(null);
            case "player.setPos": {
                String who = who(a, 3);
                a = rest(a, 3);
                return game.command(String.format(Locale.US, "tp %s %.3f %.3f %.3f", who, number(a[0]), number(a[1]), number(a[2])));
            }
            case "player.setTile": {
                String who = who(a, 3);
                int[] p = at(rest(a, 3), 0);
                return game.command(String.format(Locale.US, "tp %s %d %d %d", who, p[0], p[1], p[2]));
            }
            case "player.setDirection": {
                String who = who(a, 3);
                a = rest(a, 3);
                double x = number(a[0]), y = number(a[1]), z = number(a[2]);
                return game.command(String.format(Locale.US, "tp %s ~ ~ ~ %.2f %.2f", who,
                        Math.toDegrees(Math.atan2(-x, z)), Math.toDegrees(-Math.atan2(y, Math.hypot(x, z)))));
            }
            case "player.setHealth": {
                // Bedrock can neither set nor read it, only heal and hurt. So heal all the way, and
                // then take off the rest. Magic goes through armor.
                String who = who(a, 1);
                int hurt = FULL - Math.min(FULL, Math.max(0, whole(rest(a, 1)[0])));
                Object latest = new Object();
                game.healths.put(who, latest);
                CompletableFuture<?> heal = game.command("effect " + who + " instant_health 1 10 true");
                return hurt == 0 ? heal : heal.thenCompose(ok -> later(HEALING_MS)).thenCompose(ok ->
                    // Unless it has been set again since: hurting twice could kill.
                    game.healths.get(who) == latest ? game.command("damage " + who + " " + hurt + " magic")
                                                    : CompletableFuture.completedFuture(null));
            }
            case "player.setFoodLevel": {
                String who = who(a, 1);
                if (whole(rest(a, 1)[0]) < FULL) throw new Refused("Bedrock can only fill food all the way up, which is " + FULL);
                return game.command("effect " + who + " saturation 1 20 true");
            }
            case "player.sendTitle": {
                String who = who(a, 5);
                a = rest(a, 5);
                List<CompletableFuture<?>> all = new ArrayList<>();
                all.add(game.command(String.format(Locale.US, "titleraw %s times %d %d %d", who, (int) number(a[2]), (int) number(a[3]), (int) number(a[4]))));
                if (!a[1].isEmpty()) all.add(game.command("titleraw " + who + " subtitle " + rawtext(decode(a[1]))));
                all.add(game.command("titleraw " + who + " title " + rawtext(decode(a[0]))));
                return CompletableFuture.allOf(all.toArray(new CompletableFuture<?>[0]));
            }
            case "chat.post": return game.command("tellraw @a " + rawtext(String.join(",", a)));
            case "events.clear": chats.clear(); return CompletableFuture.completedFuture(null);
            default: return null;
        }
    }

    /** Done after a while, on a thread that may wait for room to send a command. */
    private CompletableFuture<Void> later(int ms) {
        CompletableFuture<Void> done = new CompletableFuture<>();
        game.clock.schedule(() -> POOL.execute(() -> done.complete(null)), ms, TimeUnit.MILLISECONDS);
        return done;
    }

    /**
     * Bedrock calls it a failure when the block is there already. That is what the script wanted,
     * so look before passing the failure on. And when Bedrock does not take a state the way it was
     * written, try the next way.
     */
    private CompletableFuture<?> place(String command, int[] where, Blocks b) {
        int known = b.ways.size() > 1 ? game.ways.getOrDefault(b.name, 0) : 0;
        int first = known < b.ways.size() ? known : 0;
        CompletableFuture<Object> done = new CompletableFuture<>();
        game.command(command + b.name + b.ways.get(first)).whenComplete((ok, e) -> {
            if (e == null) { worked(b, first); done.complete(null); return; }
            // Not here: this is the thread the game's answers arrive on.
            POOL.execute(() -> {
                try { again(command, where, b, first, (Exception) e); done.complete(null); }
                catch (Exception bad) { done.completeExceptionally(bad); }
            });
        });
        return done;
    }

    private void worked(Blocks b, int way) { if (b.ways.size() > 1) game.ways.put(b.name, way); }

    private void again(String command, int[] where, Blocks b, int first, Exception why) throws Exception {
        List<Integer> order = new ArrayList<>();
        order.add(first);
        for (int i = 0; i < b.ways.size(); i++) if (i != first) order.add(i);
        for (int i : order) {
            String block = b.name + b.ways.get(i);
            if (i != first) {
                try { ask(command + block); worked(b, i); return; } catch (Refused e) { why = e; }
            }
            // Anything but these two is about how the block was written.
            if (b.ways.size() > 1 && !Pattern.compile("placed|outside").matcher(why.getMessage()).find()) continue;
            try { ask(String.format(Locale.US, "testforblock %d %d %d ", where[0], where[1], where[2]) + block); }
            catch (Refused e) { throw why; }
            worked(b, i);
            return;
        }
        throw new Refused(b.name + " cannot face that way in Bedrock, or is not a block: " + why.getMessage());
    }

    private Map<String, Object> ask(String command) throws Exception { return result(game.command(command)); }

    private static <T> T result(CompletableFuture<T> f) throws Exception {
        try { return f.get(); }
        catch (ExecutionException e) { throw e.getCause() instanceof Exception ? (Exception) e.getCause() : e; }
    }

    // ---- commands that answer: null if there is no such command ----

    private String get(String name, String[] a) throws Exception {
        switch (name) {
            case "world.getBlock": count(a, 3, 3); return result(block(at(a, 0)));
            case "world.getBlocks": {
                count(a, 6, 6);
                int[] lo = new int[3], hi = new int[3];
                double volume = Blocks.corners(at(a, 0), at(a, 3), lo, hi);
                if (volume > MAX_READ) throw new Refused(String.format(Locale.US, "that region is %.0f blocks; the most Bedrock can read at once is %d", volume, MAX_READ));
                List<CompletableFuture<String>> all = new ArrayList<>();
                for (int y = lo[1]; y <= hi[1]; y++)
                    for (int x = lo[0]; x <= hi[0]; x++)
                        for (int z = lo[2]; z <= hi[2]; z++) all.add(block(new int[]{x, y, z}));
                List<String> found = new ArrayList<>();
                for (CompletableFuture<String> f : all) found.add(result(f));
                return String.join(",", found);
            }
            case "world.getHeight": {
                count(a, 2, 2);
                Map<String, Object> body = ask(String.format(Locale.US, "gettopsolidblock %d 319 %d", floor(a[0]), floor(a[1])));
                return String.valueOf(Json.map(body.get("position")).get("y"));
            }
            case "world.getPlayerIds": {
                List<String> ids = new ArrayList<>();
                for (int i : players()) ids.add(String.valueOf(i));
                return String.join("|", ids);
            }
            case "world.getPlayerId": count(a, 1, 1); return String.valueOf(playerId(a[0]));
            case "player.getPos": { double[] w = where(who(a, 0)); return w[0] + "," + Math.round(w[1] * 1000) / 1000.0 + "," + w[2]; }
            case "player.getTile": { double[] w = where(who(a, 0)); return (int) Math.floor(w[0]) + "," + (int) Math.floor(w[1] + 0.01) + "," + (int) Math.floor(w[2]); }
            case "player.getRotation": return String.valueOf(where(who(a, 0))[3]);
            case "events.chat.posts": {
                if (chats.isEmpty()) return "";
                players();
                List<String> all = new ArrayList<>();
                for (String[] c; (c = chats.poll()) != null; ) {
                    int id = 0;
                    for (Map.Entry<Integer, String> e : names.entrySet()) if (e.getValue().equals(c[0])) id = e.getKey();
                    all.add(id + "," + c[1].trim().replaceAll("\\s+", " "));
                }
                return String.join("|", all);
            }
            case "entity.getName": count(a, 1, 1); return named(a[0]);
            case "world.spawnEntity": {
                count(a, 4, 4);
                spawn(Blocks.creature(a[3]), at(a, 0));
                return "-1";
            }
            case "world.removeEntities": {
                count(a, 5, 5);
                int[] p = at(a, 0);
                int distance = whole(a[3]);
                for (String kind : Blocks.removable(a[4]))
                    kill(String.format(Locale.US, "type=%s,x=%d,y=%d,z=%d,r=%d", kind, p[0], p[1], p[2], distance));
                return "";
            }
            case "world.removeSpawned": count(a, 0, 0); kill("type=!player,tag=" + mark()); return "";
            default: return null;
        }
    }

    /**
     * Bedrock does not say which one it made, so mark it, for removeSpawned. It is the one that was
     * not there just before: a pet may be standing in the same place. These go out together, so
     * nothing has time to walk in.
     */
    private void spawn(String kind, int[] p) throws Exception {
        String mine = mark(), near = String.format(Locale.US, "tag @e[type=!player,x=%d,y=%d,z=%d,r=", p[0], p[1], p[2]);
        game.command(near + "4] add pyncraft_before");
        CompletableFuture<Map<String, Object>> made = game.command(String.format(Locale.US, "summon %s %d %d %d", kind, p[0], p[1], p[2]));
        CompletableFuture<?> marked = game.command(near + "2,tag=!pyncraft_before] add " + mine);
        CompletableFuture<?> cleared = game.command("tag @e[tag=pyncraft_before] remove pyncraft_before");
        CompletableFuture.allOf(marked, cleared).handle((ok, e) -> null).get();    // it is no failure to find nothing
        result(made);
    }

    /** A tag for each player, since two may be programming in one world. */
    private String mark() throws Exception {
        String tag = game.tag;
        if (tag == null) {
            Object name;
            try { name = ask("getlocalplayername").get("localplayername"); } catch (Refused e) { name = null; }
            game.tag = tag = "pyncraft_by_" + (name == null ? "" : name.toString().replaceAll("\\W", "_"));
        }
        return tag;
    }

    private void kill(String which) throws Exception {
        try { ask("kill @e[" + which + "]"); }
        catch (Refused e) { if (!e.getMessage().contains("No targets")) throw e; }
    }

    /** Bedrock only answers "is it this?", but when it is not, it says what it is. */
    private CompletableFuture<String> block(int[] p) {
        CompletableFuture<String> out = new CompletableFuture<>();
        game.command(String.format(Locale.US, "testforblock %d %d %d air", p[0], p[1], p[2])).whenComplete((ok, e) -> {
            if (e == null) { out.complete("AIR"); return; }
            Matcher m = Pattern.compile("\\bis (.+?) \\(").matcher(String.valueOf(e.getMessage()));
            if (m.find()) out.complete(Blocks.shown(m.group(1)));
            else out.completeExceptionally(e);
        });
        return out;
    }

    /** x, y of the feet, z, yaw */
    private double[] where(String who) throws Exception {
        Object details = ask("querytarget " + who).get("details");
        if (details instanceof String && !((String) details).isEmpty()) details = Json.parse((String) details);
        if (!(details instanceof List) || ((List<?>) details).isEmpty()) throw new Refused("Minecraft did not say where the player is");
        Map<String, Object> d = Json.map(((List<?>) details).get(0)), p = Json.map(d.get("position"));
        double yaw = d.get("yRot") instanceof Number ? ((Number) d.get("yRot")).doubleValue() : 0;
        return new double[]{coordinate(p, "x"), coordinate(p, "y") - Game.EYE_HEIGHT, coordinate(p, "z"), ((yaw % 360) + 360) % 360};
    }
    private static double coordinate(Map<String, Object> p, String axis) throws Refused {
        if (!(p.get(axis) instanceof Number)) throw new Refused("Minecraft did not say where the player is");
        return ((Number) p.get(axis)).doubleValue();
    }

    private List<Integer> players() throws Exception {
        Object all = ask("list").get("players");
        List<String> here = new ArrayList<>();
        for (String n : String.valueOf(all == null ? "" : all).split(",")) if (!n.trim().isEmpty()) here.add(n.trim());
        for (String n : here) if (!names.containsValue(n)) names.put(names.size() + 1, n);
        List<Integer> ids = new ArrayList<>();
        for (Map.Entry<Integer, String> e : names.entrySet()) if (here.contains(e.getValue())) ids.add(e.getKey());
        return ids;
    }
    private int playerId(String name) throws Exception {
        players();
        for (Map.Entry<Integer, String> e : names.entrySet()) if (e.getValue().equals(name)) return e.getKey();
        throw new Refused("That player is not in the game.");
    }
    private String named(String id) throws Refused {
        String n = id.trim().matches("\\d{1,9}") ? names.get(Integer.parseInt(id.trim())) : null;
        if (n == null) throw new Refused("there is no player number " + id.trim());
        return n;
    }

    /** pyncraft may put a player's id in front. */
    private String who(String[] a, int count) throws Refused {
        if (a.length == count + 1 && a[0].trim().matches("\\d+")) return quoted(named(a[0]));
        count(a, count, count);
        return player;
    }
    private static String[] rest(String[] a, int count) { return a.length > count ? Arrays.copyOfRange(a, 1, a.length) : a; }

    private static void count(String[] a, int least, int most) throws Refused {
        if (a.length < least || a.length > most)
            throw new Refused("expected " + (least == most ? "" + least : least + " to " + most) + " arguments, got " + a.length);
    }
    private static double number(String s) throws Refused {
        double d = Double.parseDouble(s.trim());
        if (Double.isNaN(d) || Math.abs(d) > 1e8) throw new Refused("that number is too big: " + s.trim());
        return d;
    }
    private static int whole(String s) throws Refused { return (int) Math.floor(number(s) + 0.5); }
    private static int floor(String s) throws Refused { return (int) Math.floor(number(s)); }
    private static int[] at(String[] a, int i) throws Refused { return new int[]{floor(a[i]), floor(a[i + 1]), floor(a[i + 2])}; }

    /** A player's name for a command line. Names cannot hold a quote. */
    private static String quoted(String s) { return "\"" + s.replace("\"", "").replace("\n", " ") + "\""; }
    private static String rawtext(String s) { return "{\"rawtext\": [{\"text\": " + Json.quote(s) + "}]}"; }
    /** FruitJuice 0.5.8's %2C for a comma, leaving any other percent sign alone. */
    private static String decode(String s) { return s.replace("%2C", ",").replace("%25", "%"); }
}
