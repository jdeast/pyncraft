package io.github.jdeast.fruitjuice;

import io.github.jdeast.fruitjuice.Game.Refused;
import java.util.*;
import java.util.regex.*;

/** FruitJuice's names for blocks, in Bedrock's. Keep in step with pyncraft/bedrock.py. */
final class Blocks {
    static final int MAX_BLOCKS = 1_000_000;
    private static final Map<String, String> TO_BEDROCK = new HashMap<>(), SHOWN = new HashMap<>();
    static {
        for (String p : ("BRICKS=brick_block SNOW=snow_layer SNOW_BLOCK=snow COBWEB=web TERRACOTTA=hardened_clay MELON=melon_block "
                + "LILY_PAD=waterlily SPAWNER=mob_spawner NOTE_BLOCK=noteblock POWERED_RAIL=golden_rail NETHER_BRICKS=nether_brick "
                + "END_STONE_BRICKS=end_bricks MAGMA_BLOCK=magma SLIME_BLOCK=slime SUGAR_CANE=reeds JACK_O_LANTERN=lit_pumpkin "
                + "DIRT_PATH=grass_path CAVE_AIR=air VOID_AIR=air OAK_DOOR=wooden_door REPEATER=unpowered_repeater "
                + "COMPARATOR=unpowered_comparator").split(" ")) TO_BEDROCK.put(p.split("=")[0], p.split("=")[1]);
        SHOWN.put("MONSTER_SPAWNER", "SPAWNER");
        SHOWN.put("REDSTONE_DUST", "REDSTONE_WIRE");
    }
    private static final List<String> STAIR_WAYS = Arrays.asList("EAST", "WEST", "SOUTH", "NORTH"),
            WAYS = Arrays.asList("DOWN", "UP", "NORTH", "SOUTH", "WEST", "EAST"),
            BED_WAYS = Arrays.asList("SOUTH", "WEST", "NORTH", "EAST");

    final String name;
    /** Its states, written the ways Bedrock might want them, likeliest first. */
    final List<String> ways = new ArrayList<>();

    private Blocks(String name) { this.name = name; }

    /** OAK_STAIRS[half=top], NORTH */
    static Blocks of(String block, String facing) throws Refused {
        Matcher m = Pattern.compile("\\s*(\\w+)\\s*(?:\\[(.*)\\])?\\s*").matcher(block);
        String java = m.matches() ? m.group(1).toUpperCase(Locale.ROOT) : "";
        if (!java.matches("[A-Z0-9_]+")) throw new Refused("there is no block called " + block.trim());
        Blocks b = new Blocks(TO_BEDROCK.containsKey(java) ? TO_BEDROCK.get(java) : java.toLowerCase(Locale.ROOT));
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

    /**
     * The ways Bedrock might write this facing for this block. It has a different one for each
     * family of blocks, and has moved blocks from one to another between versions. The wrong one
     * is refused, so they can be tried in turn.
     */
    private static List<String> facings(String name, String facing) throws Refused {
        facing = facing.trim().toUpperCase(Locale.ROOT);
        if (!WAYS.contains(facing)) throw new Refused("a block can face NORTH, SOUTH, EAST, WEST, UP or DOWN, not " + facing);
        boolean flat = STAIR_WAYS.contains(facing), stairs = name.endsWith("stairs");
        if (stairs || name.endsWith("trapdoor")) {
            if (!flat) throw new Refused(name + " cannot face " + facing);
            return Collections.singletonList((stairs ? "\"weirdo_direction\"=" : "\"direction\"=") + STAIR_WAYS.indexOf(facing));
        }
        String low = facing.toLowerCase(Locale.ROOT), axis = !flat ? "y" : low.endsWith("th") ? "z" : "x";
        List<String> l = new ArrayList<>();
        if (flat) l.add("\"minecraft:cardinal_direction\"=\"" + low + "\"");
        l.add("\"facing_direction\"=" + WAYS.indexOf(facing));
        l.add("\"minecraft:facing_direction\"=\"" + low + "\"");
        if (flat) l.add("\"direction\"=" + BED_WAYS.indexOf(facing));
        l.add("\"pillar_axis\"=\"" + axis + "\"");
        return l;
    }

    /** Block of Gold => GOLD_BLOCK, Jack o'Lantern => JACK_O_LANTERN */
    static String shown(String text) {
        String n = text.trim().toUpperCase(Locale.ROOT).replaceAll("[^\\p{L}\\p{N}_]+", "_").replaceAll("^_+|_+$", "");
        if (n.startsWith("BLOCK_OF_")) n = n.substring(9) + "_BLOCK";
        return SHOWN.containsKey(n) ? SHOWN.get(n) : n;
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
