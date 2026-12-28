package io.github.jdeast.fruitjuice;

import io.github.jdeast.fruitjuice.Game.Refused;
import java.util.*;
import java.util.regex.*;

/** FruitJuice's names for blocks, in Bedrock's. */
final class Blocks {
    static final int MAX_BLOCKS = 1_000_000;
    private static final List<String> DIRECTIONS = Arrays.asList("NORTH", "SOUTH", "EAST", "WEST", "UP", "DOWN");

    /** names, shown, facings, numbered and creatures, as tables() in pyncraft/bedrock.py has them. Not written here, so that
        the app can be told about a new version of Minecraft without being installed again. */
    private static volatile Map<String, Object> tables = Collections.emptyMap();

    static void learn(String json) {
        Map<String, Object> t = Json.map(Json.parse(json));
        if (!(t.get("facings") instanceof List) || Json.map(t.get("names")).isEmpty()) throw new IllegalArgumentException("these are not the tables");
        tables = t;
    }
    private static String look(String table, String word, String otherwise) {
        Object found = Json.map(tables.get(table)).get(word);
        return found == null ? otherwise : found.toString();
    }

    final String name;
    /** Its states, written the ways Bedrock might want them, likeliest first. */
    final List<String> ways = new ArrayList<>();

    private Blocks(String name) { this.name = name; }

    /** OAK_STAIRS[half=top], NORTH */
    static Blocks of(String block, String facing) throws Refused {
        Matcher m = Pattern.compile("\\s*(\\w+)\\s*(?:\\[(.*)\\])?\\s*").matcher(block);
        String java = m.matches() ? m.group(1).toUpperCase(Locale.ROOT) : "";
        if (!java.matches("[A-Z0-9_]+")) throw new Refused("there is no block called " + block.trim());
        if (java.matches("[0-9]+")) throw new Refused("blocks go by name, like STONE, and not by number: " + java);
        Blocks b = new Blocks(look("names", java, java.toLowerCase(Locale.ROOT)));
        if (b.name.isEmpty()) throw new Refused(java + " cannot be placed in Bedrock by a program");
        List<String> fixed = new ArrayList<>();
        for (String state : m.group(2) == null ? new String[0] : m.group(2).split(";")) {
            if (state.isEmpty()) continue;
            String[] kv = (state + "= ").toLowerCase(Locale.ROOT).split("=");
            String key = kv[0].trim(), value = kv[1].trim();
            boolean slab = b.name.endsWith("_slab"), side = value.equals("top") || value.equals("bottom");
            boolean yesNo = value.equals("true") || value.equals("false");
            if (key.equals("facing")) facing = value;
            else if (key.equals("axis") && value.matches("[xyz]")) fixed.add("\"pillar_axis\"=\"" + value + "\"");
            else if (key.equals("half") && side && !slab) fixed.add("\"upside_down_bit\"=" + value.equals("top"));
            else if (key.equals("type") && side && slab) fixed.add("\"minecraft:vertical_half\"=\"" + value + "\"");
            else if ((key.equals("open") || key.equals("persistent")) && yesNo) fixed.add("\"" + key + "_bit\"=" + value);
            else throw new Refused("the state " + state + " does not work in Bedrock");
        }
        boolean turned = facing != null && !facing.trim().isEmpty();
        for (String f : turned ? facings(b.name, facing) : Collections.singletonList("")) {
            List<String> all = new ArrayList<>(fixed);
            if (!f.isEmpty()) all.add(f);
            b.ways.add(all.isEmpty() ? "" : " [" + String.join(",", all) + "]");
        }
        return b;
    }

    /** 63, ENDER_DRAGON or ender_dragon => ender_dragon */
    static String creature(String kind) throws Refused {
        String name = kind.trim().toUpperCase(Locale.ROOT);
        if (name.matches("[0-9]+")) {
            String number = name.replaceFirst("^0+(?=.)", "");
            name = look("numbered", number, "");
            if (name.isEmpty()) throw new Refused("there is no creature number " + number);
        }
        if (!name.matches("[A-Z][A-Z0-9_]*")) throw new Refused("there is no creature called " + kind.trim());
        String found = look("creatures", name, name.toLowerCase(Locale.ROOT));
        if (found.isEmpty()) throw new Refused("Bedrock cannot spawn " + name);
        return found;
    }

    static List<String> list(String table) {
        List<String> all = new ArrayList<>();
        Object found = tables.get(table);
        if (found instanceof List) for (Object o : (List<?>) found) all.add(o.toString());
        return all;
    }

    /** Why Bedrock cannot do this, to go after "is not supported in Bedrock" */
    static String why(String command) {
        String why = look("impossible", command, "");
        return why.isEmpty() ? "" : ": " + why;
    }

    /** evocation_illager => EVOKER */
    static String javaCreature(String kind) {
        if (kind.endsWith("_v2")) kind = kind.substring(0, kind.length() - 3);
        Collection<Object> old = Json.map(tables.get("numbered")).values();
        for (Map.Entry<String, Object> e : Json.map(tables.get("creatures")).entrySet())
            if (kind.equals(e.getValue()) && old.contains(e.getKey())) return e.getKey();
        return kind.toUpperCase(Locale.ROOT);
    }

    /** Each kind that can be spawned, as FruitJuice lists them: 90,PIG|ALLAY,ALLAY */
    static String creatures() {
        Map<String, String> old = new HashMap<>();
        for (String n : Json.map(tables.get("numbered")).keySet())
            try { old.put(creature(n), n); } catch (Refused e) { /* not in Bedrock */ }
        List<String> all = new ArrayList<>();
        for (String kind : list("summoned")) all.add(old.getOrDefault(kind, javaCreature(kind)) + "," + javaCreature(kind));
        return String.join("|", all);
    }

    /** RED_BED => bed, 14 */
    static String[] item(String item) throws Refused {
        String name = item.trim().toUpperCase(Locale.ROOT);
        if (!name.matches("[A-Z0-9_]+")) throw new Refused("there is no item called " + item.trim());
        String[] found = look("items", name, name.toLowerCase(Locale.ROOT)).split(" ");
        return new String[]{found[0], found.length > 1 ? found[1] : "0"};
    }

    /** The name Bedrock has for what getBlock answered, or null. */
    static String named(String java) {
        if (!java.matches("[A-Z0-9_]+")) return null;
        String name = look("names", java, java.toLowerCase(Locale.ROOT));
        return name.isEmpty() ? null : name;
    }

    /** The states that a block of this name may have: how FruitJuice calls it, then each value and Bedrock's way to write it. */
    static List<Map.Entry<String, Map<String, Object>>> readable(String name) {
        List<Map.Entry<String, Map<String, Object>>> all = new ArrayList<>();
        if (name.equals("air")) return all;
        for (Object family : (List<?>) tables.getOrDefault("facings", Collections.emptyList())) {
            List<?> f = (List<?>) family;
            if (!Pattern.compile(f.get(0).toString()).matcher(name).find()) continue;
            for (Object way : (List<?>) f.get(1)) {
                Map<String, Object> texts = new LinkedHashMap<>();
                for (Map.Entry<String, Object> e : Json.map(way).entrySet()) texts.put(e.getKey().toLowerCase(Locale.ROOT), e.getValue());
                if (!texts.values().toString().contains("pillar_axis")) all.add(new AbstractMap.SimpleEntry<>("facing", texts));
            }
            break;
        }
        Object states = tables.get("states");
        if (states instanceof List) for (Object state : (List<?>) states)
            all.add(new AbstractMap.SimpleEntry<>(((List<?>) state).get(0).toString(), Json.map(((List<?>) state).get(1))));
        return all;
    }

    /**
     * What to look for to remove these: also what /summon cannot make, but never players. The
     * villagers that the game makes are its villager_v2.
     */
    static List<String> removable(String kind) throws Refused {
        String name;
        try { name = creature(kind); }
        catch (Refused e) {
            name = kind.trim().toUpperCase(Locale.ROOT);
            if (name.matches("[0-9]+")) name = look("numbered", name.replaceFirst("^0+(?=.)", ""), "");
            if (!Json.map(tables.get("creatures")).containsKey(name)) throw e;
            name = name.toLowerCase(Locale.ROOT);
        }
        if (name.equals("player")) throw new Refused("players cannot be removed");
        return name.equals("villager") || name.equals("zombie_villager") ? Arrays.asList(name, name + "_v2") : Collections.singletonList(name);
    }

    /** The ways Bedrock might write this facing for this block, to be tried in turn. */
    private static List<String> facings(String name, String facing) throws Refused {
        facing = facing.trim().toUpperCase(Locale.ROOT);
        // block.STONE sends an old data value, which FruitJuice ignores as well.
        if (facing.matches("[0-9]+")) return Collections.singletonList("");
        if (!DIRECTIONS.contains(facing)) throw new Refused("a block can face NORTH, SOUTH, EAST, WEST, UP or DOWN, not " + facing);
        List<String> found = new ArrayList<>();
        for (Object family : (List<?>) tables.getOrDefault("facings", Collections.emptyList())) {
            List<?> f = (List<?>) family;       // a pattern, and the ways
            if (!Pattern.compile(f.get(0).toString()).matcher(name).find()) continue;
            for (Object way : (List<?>) f.get(1)) if (Json.map(way).containsKey(facing)) found.add(Json.map(way).get(facing).toString());
            break;
        }
        if (found.isEmpty()) throw new Refused(name + " cannot face " + facing);
        return found;
    }

    /** Block of Gold => GOLD_BLOCK, Jack o'Lantern => JACK_O_LANTERN */
    static String shown(String text) {
        String n = text.trim().toUpperCase(Locale.ROOT).replaceAll("[^\\p{L}\\p{N}_]+", "_").replaceAll("^_+|_+$", "");
        if (n.startsWith("BLOCK_OF_")) n = n.substring(9) + "_BLOCK";
        return look("shown", n, n);
    }

    /** Cuts a cuboid into pieces that /fill will take, which is 32768 blocks. */
    static List<int[]> boxes(int[] a, int[] b) throws Refused {
        int[] lo = new int[3], hi = new int[3];
        double volume = corners(a, b, lo, hi);
        if (volume > MAX_BLOCKS) throw new Refused(String.format(Locale.US, "that fill is %.0f blocks; the most is %d", volume, MAX_BLOCKS));
        List<int[]> out = new ArrayList<>();
        for (int x = lo[0]; x <= hi[0]; x += 32)
            for (int y = lo[1]; y <= hi[1]; y += 32)
                for (int z = lo[2]; z <= hi[2]; z += 32)
                    out.add(new int[]{x, y, z, Math.min(x + 31, hi[0]), Math.min(y + 31, hi[1]), Math.min(z + 31, hi[2])});
        return out;
    }

    /** Sorts two corners into lo and hi. Returns the number of blocks between them. */
    static double corners(int[] a, int[] b, int[] lo, int[] hi) {
        double volume = 1;
        for (int i = 0; i < 3; i++) {
            lo[i] = Math.min(a[i], b[i]);
            hi[i] = Math.max(a[i], b[i]);
            volume *= (double) hi[i] - lo[i] + 1;
        }
        return volume;
    }
}
