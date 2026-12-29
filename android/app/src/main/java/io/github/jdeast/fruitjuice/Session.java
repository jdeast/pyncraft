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
    /** FruitJuice searches for creatures in at most 128 by 128 blocks. */
    private static final int MAX_SEARCH = 128;
    private static final int MAX_EXPLOSION = 20;
    private static final long A_TICK = 50;
    private static final List<String> DIMENSIONS = Arrays.asList("overworld", "nether", "the_end");
    /**
     * Healing starts a moment after /effect, and may go on for a second. Damage done before it
     * ends is healed again.
     */
    private static final int HEALING_MS = 1200;
    /** Where a creature holds or wears something, in Bedrock's words. */
    private static final Map<String, String> WORN = new HashMap<>();
    static {
        WORN.put("HAND", "slot.weapon.mainhand"); WORN.put("OFF_HAND", "slot.weapon.offhand"); WORN.put("HEAD", "slot.armor.head");
        WORN.put("CHEST", "slot.armor.chest"); WORN.put("LEGS", "slot.armor.legs"); WORN.put("FEET", "slot.armor.feet");
    }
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
        reply.line(answer == null ? "Fail," + name + " is not supported in Bedrock" + Blocks.why(name) + "." : answer);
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
            case "world.setContainerItem": count(a, 5, 6); return fillSlot(at(a, 0), String.valueOf(floor(a[3])), a[4], a.length > 5 ? a[5] : "1");
            case "world.createExplosion": {
                // Bedrock's explosions come from things that explode. TNT waits four seconds, so
                // it is a minecart with TNT, or an End crystal for a big one.
                count(a, 3, 4);
                int[] p = at(a, 0);
                double power = a.length > 3 ? number(a[3]) : 4;
                if (power < 0) throw new Refused("explosion power must be a positive number, got " + a[3].trim());
                if (power > MAX_EXPLOSION) throw new Refused("explosion power " + a[3].trim() + " is too big; the most is " + MAX_EXPLOSION + " (TNT is 4)");
                if (power < 5) return game.command(String.format(Locale.US, "summon tnt_minecart %d %d %d ~ ~ minecraft:on_instant_prime", p[0], p[1], p[2]));
                return CompletableFuture.allOf(game.command(String.format(Locale.US, "summon ender_crystal %d %d %d", p[0], p[1], p[2])),
                        game.command(String.format(Locale.US, "damage @e[type=ender_crystal,x=%d,y=%d,z=%d,r=2,c=1] 1", p[0], p[1], p[2])));
            }
            case "player.setAbsPos":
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
            case "player.setDirection": return point(who(a, 3), rest(a, 3));
            case "player.setRotation": return turn(who(a, 1), degrees(rest(a, 1)[0]), "~");
            case "player.setPitch": return turn(who(a, 1), "~", degrees(rest(a, 1)[0]));
            case "player.addForce": push(who(a, 3), rest(a, 3)); return CompletableFuture.completedFuture(null);
            case "entity.setPos": count(a, 4, 4); return game.command(String.format(Locale.US, "tp %s %.3f %.3f %.3f", creature(a[0]), number(a[1]), number(a[2]), number(a[3])));
            case "entity.setTile": { count(a, 4, 4); int[] p = at(a, 1); return game.command(String.format(Locale.US, "tp %s %d %d %d", creature(a[0]), p[0], p[1], p[2])); }
            case "entity.setDirection": count(a, 4, 4); return point(creature(a[0]), Arrays.copyOfRange(a, 1, 4));
            case "entity.setRotation": count(a, 2, 2); return turn(creature(a[0]), degrees(a[1]), "~");
            case "entity.setPitch": count(a, 2, 2); return turn(creature(a[0]), "~", degrees(a[1]));
            case "entity.setItem": {
                count(a, 3, 4);
                String who = creature(a[0]), amount = a.length > 3 ? a[3] : "1";
                if (!who.startsWith("\"")) return wear(who, a[1], a[2], amount, "");
                // A command cannot move what a player has there, so it is not replaced.
                return wear(who, a[1], a[2], amount, " keep").handle((ok, e) -> {
                    if (e == null) return null;
                    while (e instanceof CompletionException && e.getCause() != null) e = e.getCause();
                    throw new CompletionException(String.valueOf(e.getMessage()).contains("replace none slot")
                            ? new Refused(who.replace("\"", "") + " has something there already") : e);
                });
            }
            case "entity.addForce": count(a, 4, 4); push(creature(a[0]), Arrays.copyOfRange(a, 1, 4)); return CompletableFuture.completedFuture(null);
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
                // Bedrock can only fill it, and make them hungry. So fill it, and then take off the
                // rest: a second of hunger costs 1/40 for each level of it.
                String who = who(a, 1);
                int less = FULL - Math.min(FULL, Math.max(0, whole(rest(a, 1)[0])));
                Object latest = new Object();
                game.healths.put(who + " food", latest);
                CompletableFuture<?> fill = game.command("effect " + who + " saturation 1 20 true");
                int seconds = (less * 40 + 249) / 250;
                return less == 0 ? fill : fill.thenCompose(ok -> later(HEALING_MS)).thenCompose(ok ->
                    game.healths.get(who + " food") == latest
                            ? game.command("effect " + who + " hunger " + seconds + " " + (less * 40 + seconds - 1) / seconds + " true")
                            : CompletableFuture.completedFuture(null));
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

    /** @s, "Steve" or @e[tag=x], and what else has to be true => one selector */
    private static String selected(String who, String more) {
        if (who.startsWith("\"")) who = "@a[name=" + who + "]";
        if (more.isEmpty()) return who;
        return who.endsWith("]") ? who.substring(0, who.length() - 1) + "," + more + "]" : who + "[" + more + "]";
    }

    private static String degrees(String s) throws Refused { return String.format(Locale.US, "%.2f", number(s)); }

    private CompletableFuture<?> point(String who, String[] along) throws Refused {
        double x = number(along[0]), y = number(along[1]), z = number(along[2]);
        return turn(who, String.format(Locale.US, "%.2f", Math.toDegrees(Math.atan2(-x, z))),
                String.format(Locale.US, "%.2f", Math.toDegrees(-Math.atan2(y, Math.hypot(x, z)))));
    }

    private CompletableFuture<?> turn(String who, String yaw, String pitch) { return move(who, "~ ~ ~ " + yaw + " " + pitch); }

    /** Teleports from where they are. In a plain /tp, ~ is whoever typed /connect. */
    private CompletableFuture<?> move(String who, String where) {
        return game.command(who.equals("@s") ? "tp @s " + where : "execute as " + selected(who, "") + " at @s run tp @s " + where);
    }

    /**
     * Bedrock cannot throw anybody, so carry them along the way they would have gone. Another push
     * in the air adds to the first.
     */
    private void push(String who, String[] force) throws Refused {
        double x = number(force[0]), y = number(force[1]), z = number(force[2]);
        double[] speed = {x, y, z}, going = game.flights.putIfAbsent(who, speed);
        if (going != null) synchronized (going) { going[0] += x; going[1] += y; going[2] += z; }
        else POOL.execute(() -> { try { fly(who, speed); } catch (InterruptedException e) { /* closing */ } finally { game.flights.remove(who, speed); } });
    }

    private boolean step(String who, double x, double y, double z) {
        try { result(move(who, String.format(Locale.US, "~%.3f ~%.3f ~%.3f true", x, y, z))); return true; } catch (Exception e) { return false; }
    }

    private void fly(String who, double[] speed) throws InterruptedException {
        long due = System.nanoTime() / 1_000_000;
        for (int i = 0; i < 400; i++) {
            double x, y, z;
            synchronized (speed) { x = speed[0]; y = speed[1]; z = speed[2]; }
            if (!step(who, x, y, z)) {
                // Up along a wall, or on along a ceiling, or landed.
                if ((x != 0 || z != 0) && step(who, 0, y, 0)) synchronized (speed) { speed[0] = speed[2] = 0; }
                else if (y > 0 && step(who, x, 0, z)) synchronized (speed) { speed[1] = 0; }
                else return;
            }
            synchronized (speed) { speed[0] *= .91; speed[1] = (speed[1] - .08) * .98; speed[2] *= .91; }
            due += A_TICK;
            Thread.sleep(Math.max(0, due - System.nanoTime() / 1_000_000));
        }
    }

    private CompletableFuture<?> fillSlot(int[] p, String slot, String item, String amount) throws Refused {
        return replace(String.format(Locale.US, "block %d %d %d slot.container %s", p[0], p[1], p[2], slot), item, amount);
    }

    private CompletableFuture<?> replace(String where, String item, String amount) throws Refused {
        String[] what = Blocks.item(item);
        int n = what[0].equals("air") ? 1 : whole(amount);
        return game.command(String.format(Locale.US, "replaceitem %s %s %d %s", where, what[0], n, what[1]))
                .handle((ok, e) -> {
                    if (e == null) return null;
                    while (e instanceof CompletionException && e.getCause() != null) e = e.getCause();
                    throw new CompletionException(String.valueOf(e.getMessage()).contains("Unexpected \"" + what[0] + "\"")
                            ? new Refused("there is no item called " + item.trim()) : e);
                });
    }

    private CompletableFuture<?> wear(String who, String where, String item, String amount, String keep) throws Refused {
        String slot = WORN.get(where.trim().toUpperCase(Locale.ROOT));
        if (slot == null) throw new Refused("an item goes on HAND, OFF_HAND, HEAD, CHEST, LEGS or FEET, not " + where.trim());
        return replace("entity " + who + " " + slot + " 0" + keep, item, amount);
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
        catch (ExecutionException e) {
            Throwable why = e.getCause();
            while (why instanceof CompletionException && why.getCause() != null) why = why.getCause();
            throw why instanceof Exception ? (Exception) why : e;
        }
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
            case "world.getBlockData": count(a, 3, 3); return "minecraft:" + states(at(a, 0)).toLowerCase(Locale.ROOT).replace(';', ',');
            case "world.getBlocksData": {
                count(a, 6, 6);
                int[] lo = new int[3], hi = new int[3];
                double volume = Blocks.corners(at(a, 0), at(a, 3), lo, hi);
                if (volume > MAX_READ / 5) throw new Refused(String.format(Locale.US, "that region is %.0f blocks; the most Bedrock can read at once with their states is %d", volume, MAX_READ / 5));
                List<String> kinds = new ArrayList<>(), which = new ArrayList<>();
                for (int y = lo[1]; y <= hi[1]; y++)
                    for (int x = lo[0]; x <= hi[0]; x++)
                        for (int z = lo[2]; z <= hi[2]; z++) {
                            String one = states(new int[]{x, y, z});
                            if (!kinds.contains(one)) kinds.add(one);
                            which.add(String.valueOf(kinds.indexOf(one)));
                        }
                return String.join("|", kinds) + "/" + String.join(",", which);
            }
            case "world.getBlockTypes": return String.join(",", Blocks.list("blocks"));
            case "world.getEntityTypes": return Blocks.creatures();
            case "world.addContainerItem": {
                // In the first empty slot. Bedrock does not say what is in a chest, but it can be
                // told not to replace anything.
                count(a, 4, 5);
                int[] p = at(a, 0);
                synchronized (game.chests) {
                    for (int slot = 0; slot < 54; slot++) {
                        try { result(fillSlot(p, slot + " keep", a[3], a.length > 4 ? a[4] : "1")); return String.valueOf(slot); }
                        catch (Refused e) {
                            if (e.getMessage().contains("must be a value")) break;
                            if (!e.getMessage().contains("replace none slot")) throw e;
                        }
                    }
                }
                throw new Refused("there is no room left in the chest at " + p[0] + "," + p[1] + "," + p[2]);
            }
            // The world is always the one the player is in, since the rest is not loaded.
            case "world.getWorlds": return String.join("|", DIMENSIONS);
            case "world.getCurrentWorld": return world(player);
            case "world.setWorld": {
                count(a, 1, 1);
                String wanted = a[0].trim().toLowerCase(Locale.ROOT);
                if (wanted.equals("world")) wanted = "overworld";
                if (wanted.startsWith("world_")) wanted = wanted.substring(6);
                if (!DIMENSIONS.contains(wanted)) throw new Refused("there is no world called " + a[0].trim() + ". There are " + String.join(", ", DIMENSIONS));
                if (!wanted.equals(world(player))) throw new Refused("Bedrock only builds where the player is, so go to " + wanted + " first");
                return wanted;
            }
            case "world.getEntities": count(a, 6, 7); return entities(at(a, 0), at(a, 3), a.length > 6 ? a[6].trim() : "");
            case "player.getWorld": return world(who(a, 0));
            case "player.getPitch": return String.valueOf(pitch(who(a, 0)));
            case "player.getDirection": return direction(who(a, 0));
            case "entity.getPos": count(a, 1, 1); return position(where(creature(a[0])));
            case "entity.getTile": count(a, 1, 1); return tile(where(creature(a[0])));
            case "entity.getRotation": count(a, 1, 1); return String.valueOf(where(creature(a[0]))[3]);
            case "entity.getPitch": count(a, 1, 1); return String.valueOf(pitch(creature(a[0])));
            case "entity.getDirection": count(a, 1, 1); return direction(creature(a[0]));
            case "entity.remove": {
                count(a, 1, 1);
                String who = creature(a[0]);
                if (who.startsWith("\"")) throw new Refused("a player cannot be removed, and " + a[0].trim() + " is " + who.replace("\"", ""));
                ask("kill " + who);
                return a[0].trim();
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
            case "player.getAbsPos":
            case "player.getPos": return position(where(who(a, 0)));
            case "player.getTile": return tile(where(who(a, 0)));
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
            case "entity.getName": {
                count(a, 1, 1);
                String who = creature(a[0]);
                return who.startsWith("\"") ? named(a[0]) : ((List<?>) ask("testfor " + who).get("victim")).get(0).toString();
            }
            case "world.spawnEntity": count(a, 4, 4); return String.valueOf(spawn(Blocks.creature(a[3]), at(a, 0)));
            case "world.removeEntities":
                count(a, 5, 5);
                for (String kind : Blocks.removable(a[4]))
                    kill(String.format(Locale.US, "type=%s,x=%.2f,y=%.2f,z=%.2f,r=%.2f", kind, number(a[0]), number(a[1]), number(a[2]), number(a[3])));
                return "";
            case "world.setNearestItem":    // for the Scratch page, which goes by what is close
                count(a, 7, 7);
                for (String kind : Blocks.removable(a[4])) {
                    try {
                        result(wear(String.format(Locale.US, "@e[type=%s,x=%.2f,y=%.2f,z=%.2f,r=%.2f,c=1]", kind, number(a[0]), number(a[1]), number(a[2]), number(a[3])), a[5], a[6], "1", ""));
                        return "";
                    } catch (Refused e) { if (!e.getMessage().contains("No targets")) throw e; }
                }
                throw new Refused("there is no " + Blocks.javaCreature(Blocks.removable(a[4]).get(0)) + " that close");
            case "world.removeSpawned": count(a, 0, 0); kill("type=!player,tag=" + mark()); return "";
            default: return null;
        }
    }

    /**
     * Bedrock says its own number for the one it made, but no command takes that. So tag it, and
     * with whose it is, for removeSpawned. It is the one that was not there just before: a pet may
     * be standing in the same place. These go out together, so nothing has time to walk in.
     */
    private int spawn(String kind, int[] p) throws Exception {
        String mine = mark(), tag = newTag(), near = String.format(Locale.US, "tag @e[type=!player,x=%d,y=%d,z=%d,r=", p[0], p[1], p[2]);
        game.command(near + "4] add pyncraft_before");
        CompletableFuture<Map<String, Object>> made = game.command(String.format(Locale.US, "summon %s %d %d %d", kind, p[0], p[1], p[2]));
        CompletableFuture<?> marked = game.command(near + "2,tag=!pyncraft_before] add " + tag);
        CompletableFuture<?> owned = game.command("tag @e[tag=" + tag + "] add " + mine);
        CompletableFuture<?> cleared = game.command("tag @e[tag=pyncraft_before] remove pyncraft_before");
        CompletableFuture.allOf(marked, owned, cleared).handle((ok, e) -> null).get();    // it is no failure to find nothing
        int i = game.number(String.valueOf(result(made).getOrDefault("uId", tag)), kind);
        game.creatures.get(i)[2] = tag;
        return i;
    }

    private static String newTag() { return "pyncraft_" + UUID.randomUUID().toString().replace("-", "").substring(0, 12); }

    /**
     * A number from spawnEntity, getEntities or getPlayerIds => who that is, for a command. Bedrock
     * has no selector for its own numbers, so a creature that is asked about gets a tag.
     */
    private String creature(String id) throws Exception {
        int i = id.trim().matches("\\d{1,9}") ? Integer.parseInt(id.trim()) : -1;
        if (names.containsKey(i)) return quoted(names.get(i));
        String[] it = game.creatures.get(i);
        if (it == null) throw new Refused("there is no entity " + id.trim());
        if (it[2] != null) return "@e[tag=" + it[2] + "]";
        String tag = newTag(), tagged = "@e[tag=" + tag + "]";
        for (int tries = 0; tries < 5; tries++) {
            Map<String, Object> p = null;
            for (Map<String, Object> d : found("@e[type=" + it[1] + "]")) if (it[0].equals(d.get("uniqueId"))) p = Json.map(d.get("position"));
            if (p == null) break;
            quietly(String.format(Locale.US, "tag @e[type=%s,x=%.3f,y=%.3f,z=%.3f,r=1,c=1] add %s", it[1], coordinate(p, "x"), coordinate(p, "y"), coordinate(p, "z"), tag));
            List<Map<String, Object>> got = found(tagged);
            if (got.size() == 1 && it[0].equals(got.get(0).get("uniqueId"))) { it[2] = tag; return tagged; }
            quietly("tag " + tagged + " remove " + tag);        // another one was closer
        }
        throw new Refused("entity " + id.trim() + " is gone, or too far away");
    }

    /** Where these are, and which way they face. */
    private List<Map<String, Object>> details(String target) throws Exception { return details(game.command("querytarget " + target)); }

    private static List<Map<String, Object>> details(CompletableFuture<Map<String, Object>> asked) throws Exception {
        Object details = result(asked).get("details");
        if (details instanceof String && !((String) details).isEmpty()) details = Json.parse((String) details);
        List<Map<String, Object>> all = new ArrayList<>();
        if (details instanceof List) for (Object d : (List<?>) details) all.add(Json.map(d));
        return all;
    }

    /** The same, when there may be none. */
    private List<Map<String, Object>> found(String target) throws Exception { return found(game.command("querytarget " + target)); }

    private static List<Map<String, Object>> found(CompletableFuture<Map<String, Object>> asked) throws Exception {
        try { return details(asked); }
        catch (Refused e) {
            if (e.getMessage().contains("No targets") || e.getMessage().contains("Syntax")) return new ArrayList<>();   // or no such kind, in this version
            throw e;
        }
    }

    /** Bedrock says where things are, but not what they are. So go by what they are called, and make sure by asking for only that kind. */
    private String entities(int[] a, int[] b, String kind) throws Exception {
        int[] lo = new int[3], hi = new int[3];
        Blocks.corners(a, b, lo, hi);
        if (hi[0] - lo[0] >= MAX_SEARCH || hi[2] - lo[2] >= MAX_SEARCH)
            throw new Refused("the most that can be searched is " + MAX_SEARCH + " by " + MAX_SEARCH + " blocks. Search it in parts");
        // A block more all around, and then cut to size by where they stand.
        String box = String.format(Locale.US, "x=%d,y=%d,z=%d,dx=%d,dy=%d,dz=%d", lo[0] - 1, lo[1] - 1, lo[2] - 1, hi[0] - lo[0] + 2, hi[1] - lo[1] + 2, hi[2] - lo[2] + 2);
        Map<Object, String> kinds = new HashMap<>();
        List<Map<String, Object>> found = new ArrayList<>();
        if (!kind.isEmpty()) {
            for (String one : kind.equalsIgnoreCase("PLAYER") ? Collections.singletonList("player") : Blocks.removable(kind))
                for (Map<String, Object> d : found("@e[type=" + one + "," + box + "]")) { kinds.put(d.get("uniqueId"), one); found.add(d); }
        } else {
            found = found("@e[" + box + "]");
            Set<Object> unknown = new HashSet<>();
            for (Map<String, Object> d : found) unknown.add(d.get("uniqueId"));
            Set<String> likely = new LinkedHashSet<>(), rest = new LinkedHashSet<>(Blocks.list("summoned"));
            Object called = found.isEmpty() ? null : ask("testfor @e[" + box + "]").get("victim");
            if (called instanceof List) for (Object n : (List<?>) called) {
                String guess = n.toString().trim().toLowerCase(Locale.ROOT).replaceAll("\\W+", "_");
                if (rest.contains(guess)) likely.add(guess);
            }
            likely.addAll(Arrays.asList("player", "item", "villager_v2", "zombie_villager_v2"));
            rest.addAll(Arrays.asList("painting", "falling_block"));
            rest.removeAll(likely);
            for (Set<String> some : Arrays.asList(likely, rest)) {
                if (unknown.isEmpty()) break;
                // All at once: one by one they would take longer than a script waits.
                Map<String, CompletableFuture<Map<String, Object>>> asked = new LinkedHashMap<>();
                for (String one : some) asked.put(one, game.command("querytarget @e[type=" + one + "," + box + "]"));
                for (Map.Entry<String, CompletableFuture<Map<String, Object>>> e : asked.entrySet())
                    for (Map<String, Object> d : found(e.getValue())) { kinds.put(d.get("uniqueId"), e.getKey()); unknown.remove(d.get("uniqueId")); }
            }
        }
        if (kinds.containsValue("player")) players();
        List<String> all = new ArrayList<>();
        for (Map<String, Object> d : found) {
            String one = kinds.get(d.get("uniqueId"));
            if (one == null) continue;      // it has gone since
            Map<String, Object> p = Json.map(d.get("position"));
            double[] w = {coordinate(p, "x"), coordinate(p, "y") - (one.equals("player") ? Game.EYE_HEIGHT : 0), coordinate(p, "z")};
            boolean inside = true;
            for (int i = 0; i < 3; i++) { double v = Math.floor(w[i] + (i == 1 ? .01 : 0)); inside &= lo[i] <= v && v <= hi[i]; }
            if (!inside) continue;
            int id = 0;
            if (one.equals("player")) {
                Object who = ((List<?>) ask(String.format(Locale.US, "testfor @a[x=%.3f,y=%.3f,z=%.3f,r=2,c=1]", w[0], w[1], w[2])).get("victim")).get(0);
                for (Map.Entry<Integer, String> e : names.entrySet()) if (e.getValue().equals(who)) id = e.getKey();
            } else id = game.number(String.valueOf(d.get("uniqueId")), one);
            all.add(id + "," + Blocks.javaCreature(one) + "," + position(w));
        }
        return String.join("|", all);
    }

    private String world(String who) throws Exception {
        List<Map<String, Object>> d = details(who);
        if (d.isEmpty()) throw new Refused("Minecraft did not say where the player is");
        Object n = d.get(0).get("dimension");
        return DIMENSIONS.get(n instanceof Number ? ((Number) n).intValue() : 0);
    }

    /**
     * It is not in /querytarget. But selectors can ask for a range of it, so ask about all of them,
     * and then about tenths of the one that fits.
     */
    private double pitch(String who) throws Exception {
        double low = -90, step = 10;
        for (int round = 0; round < 3; round++, step /= 10) {
            List<CompletableFuture<Map<String, Object>>> all = new ArrayList<>();
            for (int i = 0; i < (round == 0 ? 18 : 10); i++)
                all.add(game.command("testfor " + selected(who, String.format(Locale.US, "rxm=%.2f,rx=%.2f", low + step * i, low + step * (i + 1)))));
            int hit = -1;
            for (int i = 0; i < all.size(); i++) try { all.get(i).get(); if (hit < 0) hit = i; } catch (ExecutionException e) { /* not there */ }
            if (hit < 0) throw new Refused("Minecraft did not say where they are looking");
            low += step * hit;
        }
        return Math.round((low + step * 5) * 100) / 100.0;
    }

    private String direction(String who) throws Exception {
        double yaw = Math.toRadians(where(who)[3]), pitch = Math.toRadians(pitch(who));
        return String.format(Locale.US, "%.4f,%.4f,%.4f", -Math.sin(yaw) * Math.cos(pitch), -Math.sin(pitch), Math.cos(yaw) * Math.cos(pitch));
    }

    /** OAK_STAIRS[facing=east;half=top], as setBlock takes it. */
    private String states(int[] p) throws Exception {
        String java = result(block(p)), name = Blocks.named(java);
        if (name == null) return java;
        String look = String.format(Locale.US, "testforblock %d %d %d %s [", p[0], p[1], p[2], name);
        List<Map.Entry<String, Map<String, Object>>> having = game.having.get(name);
        if (having == null) {
            // Whether it knows the state, and not whether it has this value.
            having = new ArrayList<>();
            List<Map.Entry<String, Map<String, Object>>> kinds = Blocks.readable(name);
            List<CompletableFuture<Map<String, Object>>> all = new ArrayList<>();
            for (Map.Entry<String, Map<String, Object>> kind : kinds) all.add(game.command(look + kind.getValue().values().iterator().next() + "]"));
            for (int i = 0; i < all.size(); i++) {
                try { result(all.get(i)); } catch (Refused e) { if (e.getMessage().contains("nvalid") || e.getMessage().contains("Syntax")) continue; }
                having.add(kinds.get(i));
            }
            game.having.put(name, having);
        }
        Map<String, String> is = new LinkedHashMap<>();
        for (Map.Entry<String, Map<String, Object>> kind : having) {
            Map<String, CompletableFuture<Map<String, Object>>> all = new LinkedHashMap<>();
            for (Map.Entry<String, Object> e : kind.getValue().entrySet()) all.put(e.getKey(), game.command(look + e.getValue() + "]"));
            for (Map.Entry<String, CompletableFuture<Map<String, Object>>> e : all.entrySet())
                try { result(e.getValue()); is.putIfAbsent(kind.getKey(), e.getKey()); } catch (Refused no) { /* not that way */ }
        }
        List<String> said = new ArrayList<>();
        for (Map.Entry<String, String> e : is.entrySet()) said.add(e.getKey() + "=" + e.getValue());
        return said.isEmpty() ? java : java + "[" + String.join(";", said) + "]";
    }

    private static String position(double[] w) { return w[0] + "," + Math.round(w[1] * 1000) / 1000.0 + "," + w[2]; }
    private static String tile(double[] w) { return (int) Math.floor(w[0]) + "," + (int) Math.floor(w[1] + 0.01) + "," + (int) Math.floor(w[2]); }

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

    private void kill(String which) throws Exception { quietly("kill @e[" + which + "]"); }

    /** For when there may be nothing to do it to. */
    private void quietly(String command) throws Exception {
        try { ask(command); }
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
        List<Map<String, Object>> all = details(who);
        if (all.isEmpty()) throw new Refused("Minecraft did not say where the player is");
        Map<String, Object> d = all.get(0), p = Json.map(d.get("position"));
        double yaw = d.get("yRot") instanceof Number ? ((Number) d.get("yRot")).doubleValue() : 0;
        return new double[]{coordinate(p, "x"), coordinate(p, "y") - (who.startsWith("@e") ? 0 : Game.EYE_HEIGHT), coordinate(p, "z"), ((yaw % 360) + 360) % 360};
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
