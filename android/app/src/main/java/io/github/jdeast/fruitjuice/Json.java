package io.github.jdeast.fruitjuice;

import java.util.*;

/** As much JSON as the game speaks. Its own, so that the bridge also runs, and is tested, off Android. */
final class Json {
    private final String s;
    private int i;
    private Json(String s) { this.s = s; }

    /** Map, List, String, Long, Double, Boolean or null. */
    static Object parse(String text) {
        Json j = new Json(text);
        Object v = j.value(0);
        j.space();
        if (j.i != text.length()) throw j.bad();
        return v;
    }

    @SuppressWarnings("unchecked")
    static Map<String, Object> map(Object o) {
        return o instanceof Map ? (Map<String, Object>) o : Collections.<String, Object>emptyMap();
    }

    static String quote(String t) {
        StringBuilder b = new StringBuilder("\"");
        for (char c : t.toCharArray())
            if (c == '"' || c == '\\') b.append('\\').append(c);
            else if (c == '\n') b.append("\\n");
            else if (c < 32) b.append(String.format("\\u%04x", (int) c));
            else b.append(c);
        return b.append('"').toString();
    }

    private IllegalArgumentException bad() { return new IllegalArgumentException("not JSON at " + i); }
    private void space() { while (i < s.length() && " \t\r\n".indexOf(s.charAt(i)) >= 0) i++; }
    private char peek() { space(); if (i >= s.length()) throw bad(); return s.charAt(i); }

    private Object value(int depth) {
        if (depth > 100) throw bad();
        char c = peek();
        if (c == '{') {
            Map<String, Object> m = new LinkedHashMap<>();
            i++;
            if (peek() == '}') { i++; return m; }
            while (true) {
                if (peek() != '"') throw bad();
                String key = string();
                if (peek() != ':') throw bad();
                i++;
                m.put(key, value(depth + 1));
                char end = peek();
                i++;
                if (end == '}') return m;
                if (end != ',') throw bad();
            }
        }
        if (c == '[') {
            List<Object> l = new ArrayList<>();
            i++;
            if (peek() == ']') { i++; return l; }
            while (true) {
                l.add(value(depth + 1));
                char end = peek();
                i++;
                if (end == ']') return l;
                if (end != ',') throw bad();
            }
        }
        if (c == '"') return string();
        int start = i;
        while (i < s.length() && ",]} \t\r\n".indexOf(s.charAt(i)) < 0) i++;
        String w = s.substring(start, i);
        if (w.equals("true")) return true;
        if (w.equals("false")) return false;
        if (w.equals("null")) return null;
        try { return w.matches("-?\\d{1,18}") ? (Object) Long.valueOf(w) : (Object) Double.valueOf(w); }
        catch (NumberFormatException e) { throw bad(); }
    }

    private String string() {
        StringBuilder b = new StringBuilder();
        i++;
        while (true) {
            if (i >= s.length()) throw bad();
            char c = s.charAt(i++);
            if (c == '"') return b.toString();
            if (c != '\\') { b.append(c); continue; }
            if (i >= s.length()) throw bad();
            c = s.charAt(i++);
            if (c == 'u') {
                if (i + 4 > s.length()) throw bad();
                b.append((char) Integer.parseInt(s.substring(i, i + 4), 16));
                i += 4;
            } else {
                int k = "nrtbf".indexOf(c);
                b.append(k < 0 ? c : "\n\r\t\b\f".charAt(k));
            }
        }
    }
}
