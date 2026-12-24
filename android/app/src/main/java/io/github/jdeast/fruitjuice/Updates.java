package io.github.jdeast.fruitjuice;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.util.*;

/**
 * Keeps the pages, Python and pyncraft up to date without a new APK.
 *
 * What is published is a manifest, which lists every file by its sha256, and the files under those
 * names. New ones are fetched while the app is in use and checked, and take over the next time it
 * starts. A version that has not worked twice running is given up for the one before.
 */
final class Updates {
    /** What the pages may count on from the app. Raise it, here and in get_web.py, when they need something new. */
    static final int SHELL = 1;
    private static final int TRIES = 2, MOST = 64_000_000;

    /** The files inside the APK, among them its own manifest.json. */
    interface BuiltIn { InputStream open(String path) throws IOException; }

    private static final class Version {
        final String text, id;
        final long made;
        final int shell;
        final Map<String, String> files = new LinkedHashMap<>();

        Version(String text) {
            this.text = text;
            Map<String, Object> m = Json.map(Json.parse(text));
            id = String.valueOf(m.get("id"));
            if (!(m.get("made") instanceof Long) || !(m.get("shell") instanceof Long) || !id.matches("[0-9a-f]{64}")) throw new IllegalArgumentException("not a manifest");
            made = (Long) m.get("made");
            shell = ((Long) m.get("shell")).intValue();
            for (Map.Entry<String, Object> e : Json.map(m.get("files")).entrySet()) {
                if (!String.valueOf(e.getValue()).matches("[0-9a-f]{64}")) throw new IllegalArgumentException("not a manifest");
                files.put(e.getKey(), (String) e.getValue());
            }
            if (!files.containsKey("index.html") || !files.containsKey("blocks.json")) throw new IllegalArgumentException("not all there");
        }
    }

    private final File dir;
    private final BuiltIn builtIn;
    private final String from;
    private final Version own;
    /** sha256 => where it is in the APK, which need not be where a newer version has it. */
    private final Map<String, String> inside = new HashMap<>();
    private volatile Version now;

    /** Decides which version this run uses. */
    Updates(File dir, BuiltIn builtIn, String from) throws IOException {
        this.dir = dir;
        this.builtIn = builtIn;
        this.from = from;
        try (InputStream in = builtIn.open("manifest.json")) { own = new Version(text(in)); }
        for (Map.Entry<String, String> e : own.files.entrySet()) inside.put(e.getValue(), e.getKey());
        file("files").mkdirs();
        choose();
    }

    private void choose() throws IOException {
        int tried = file("trying").exists() ? number(read("trying")) : 0;
        if (tried >= TRIES) {
            Version bad = version("now");
            if (bad != null) write("bad", bad.id);
            file("now").delete();
            file("before").renameTo(file("now"));
            file("trying").delete();
            tried = 0;
        }
        Version next = version("next");
        if (next != null && tried == 0) {
            file("before").delete();
            file("now").renameTo(file("before"));
            file("next").renameTo(file("now"));
            write("trying", "0");
        }
        Version kept = version("now");
        // A new APK may bring something newer than what was fetched before it.
        if (kept != null && (kept.made <= own.made || !complete(kept))) {
            for (String f : new String[]{"now", "before", "trying"}) file(f).delete();
            kept = null;
        }
        now = kept == null ? own : kept;
        if (file("trying").exists()) write("trying", String.valueOf(number(read("trying")) + 1));
    }

    /** A page has started, so this version is sound. */
    synchronized void works() { file("trying").delete(); }

    String about() { return (now == own ? "as installed, " : "updated, ") + now.id.substring(0, 7); }

    /** One of the files of the version in use, or null. */
    InputStream open(String path) throws IOException {
        String sha = now.files.get(path);
        if (sha == null) return null;
        return inside.containsKey(sha) ? builtIn.open(inside.get(sha)) : new FileInputStream(stored(sha));
    }

    /** Fetches a newer version, if there is one. Returns what came of it. */
    String check() {
        try {
            Version v = new Version(new String(fetch(from + "manifest.json", 1_000_000), StandardCharsets.UTF_8));
            Version next = version("next");
            if (v.id.equals(now.id) || next != null && v.id.equals(next.id)) return "up to date";
            if (v.made <= now.made) return "older than this one";
            if (v.shell > SHELL) return "needs a new app";
            if (file("bad").exists() && v.id.equals(read("bad"))) return "did not work here";
            for (String sha : v.files.values()) {
                if (inside.containsKey(sha) || stored(sha).exists()) continue;
                byte[] data = fetch(from + "files/" + sha, MOST);
                if (!sha.equals(sha256(data))) return "a file did not arrive whole";
                File part = file("part");
                try (OutputStream out = new FileOutputStream(part)) { out.write(data); }
                if (!part.renameTo(stored(sha))) return "could not be stored";
            }
            write("next", v.text);
            tidy();
            return "ready for next time";
        } catch (IOException | RuntimeException e) { return "could not look: " + e.getMessage(); }
    }

    /** Throws out files no version needs any more. */
    private void tidy() throws IOException {
        Set<String> needed = new HashSet<>();
        for (String name : new String[]{"now", "before", "next"}) { Version v = version(name); if (v != null) needed.addAll(v.files.values()); }
        File[] all = file("files").listFiles();
        if (all != null) for (File f : all) if (!needed.contains(f.getName())) f.delete();
    }

    private boolean complete(Version v) {
        for (String sha : v.files.values()) if (!inside.containsKey(sha) && !stored(sha).exists()) return false;
        return true;
    }

    private static byte[] fetch(String url, int most) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(15_000);
        c.setReadTimeout(30_000);
        try {
            if (c.getResponseCode() != 200) throw new IOException("status " + c.getResponseCode());
            try (InputStream in = c.getInputStream()) {
                ByteArrayOutputStream b = new ByteArrayOutputStream();
                byte[] part = new byte[65536];
                for (int n; (n = in.read(part)) > 0; ) {
                    b.write(part, 0, n);
                    if (b.size() > most) throw new IOException("too big");
                }
                return b.toByteArray();
            }
        } finally { c.disconnect(); }
    }

    private static String sha256(byte[] data) {
        try {
            StringBuilder b = new StringBuilder();
            for (byte x : MessageDigest.getInstance("SHA-256").digest(data)) b.append(String.format("%02x", x));
            return b.toString();
        } catch (NoSuchAlgorithmException e) { throw new IllegalStateException(e); }
    }

    private File file(String name) { return new File(dir, name); }
    private File stored(String sha) { return new File(file("files"), sha); }
    private static int number(String s) { try { return Integer.parseInt(s.trim()); } catch (NumberFormatException e) { return TRIES; } }

    private Version version(String name) {
        try { return file(name).exists() ? new Version(read(name)) : null; }
        catch (IOException | IllegalArgumentException e) { file(name).delete(); return null; }
    }
    private String read(String name) throws IOException { try (InputStream in = new FileInputStream(file(name))) { return text(in); } }
    private void write(String name, String text) throws IOException {
        File part = file("part");
        try (OutputStream out = new FileOutputStream(part)) { out.write(text.getBytes(StandardCharsets.UTF_8)); }
        if (!part.renameTo(file(name))) {               // Windows will not write over a file this way
            file(name).delete();
            if (!part.renameTo(file(name))) throw new IOException("could not write " + name);
        }
    }
    static String text(InputStream in) throws IOException {
        ByteArrayOutputStream b = new ByteArrayOutputStream();
        byte[] part = new byte[8192];
        for (int n; (n = in.read(part)) > 0; ) b.write(part, 0, n);
        return b.toString("UTF-8");
    }
}
