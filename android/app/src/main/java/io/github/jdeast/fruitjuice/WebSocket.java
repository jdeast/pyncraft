package io.github.jdeast.fruitjuice;

import java.io.*;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.util.*;

/** The server's end of one websocket. */
final class WebSocket {
    private final Socket socket;
    private final DataInputStream in;
    private final OutputStream out;

    private WebSocket(Socket s, DataInputStream in) throws IOException { socket = s; this.in = in; out = s.getOutputStream(); }

    /** The first line of a request under "", then its headers in lower case; null if it is not HTTP. */
    static Map<String, String> readHead(DataInputStream in) throws IOException {
        ByteArrayOutputStream head = new ByteArrayOutputStream();
        int end = 0;
        while (end < 4) {
            int b = in.readUnsignedByte();
            // Scratch tries an encrypted connection first, which begins with this byte. Turned
            // away at once, it goes on to a plain one.
            if (head.size() == 0 && b == 0x16) return null;
            head.write(b);
            end = b == "\r\n\r\n".charAt(end) ? end + 1 : b == '\r' ? 1 : 0;
            if (head.size() > 32768) return null;
        }
        Map<String, String> h = new HashMap<>();
        String[] lines = head.toString("ISO-8859-1").split("\r\n");
        h.put("", lines[0]);
        for (int i = 1; i < lines.length; i++) {
            int c = lines[i].indexOf(':');
            if (c > 0) h.put(lines[i].substring(0, c).trim().toLowerCase(Locale.ROOT), lines[i].substring(c + 1).trim());
        }
        return h;
    }

    /** Answers the handshake whose head has been read. */
    static WebSocket accept(Socket s, DataInputStream in, Map<String, String> headers) throws IOException {
        String key = headers.get("sec-websocket-key");
        if (key == null) return null;
        byte[] sha;
        try {
            sha = MessageDigest.getInstance("SHA-1").digest((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").getBytes(StandardCharsets.US_ASCII));
        } catch (GeneralSecurityException e) { throw new IOException(e); }
        s.getOutputStream().write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                + "Sec-WebSocket-Accept: " + Base64.getEncoder().encodeToString(sha) + "\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
        return new WebSocket(s, in);
    }

    /** The next whole message, or null once it is closed. */
    String receive() throws IOException {
        ByteArrayOutputStream message = new ByteArrayOutputStream();
        while (true) {
            int first, second;
            try { first = in.readUnsignedByte(); second = in.readUnsignedByte(); } catch (EOFException e) { return null; }
            long size = second & 0x7F;
            if (size == 126) size = in.readUnsignedShort();
            else if (size == 127) size = in.readLong();
            if (size < 0 || size + message.size() > 16_000_000) return null;
            byte[] mask = new byte[4];
            if ((second & 0x80) != 0) in.readFully(mask);
            byte[] data = new byte[(int) size];
            in.readFully(data);
            for (int i = 0; i < data.length; i++) data[i] ^= mask[i % 4];
            int kind = first & 0x0F;
            if (kind == 8) { frame(8, Arrays.copyOf(data, Math.min(2, data.length))); return null; }
            if (kind == 9) frame(10, data);
            else if (kind <= 2) {
                message.write(data);
                if ((first & 0x80) != 0) return message.toString("UTF-8");
            }
        }
    }

    void send(String text) throws IOException { frame(1, text.getBytes(StandardCharsets.UTF_8)); }

    private synchronized void frame(int kind, byte[] data) throws IOException {
        ByteArrayOutputStream b = new ByteArrayOutputStream(data.length + 10);
        b.write(0x80 | kind);
        if (data.length < 126) b.write(data.length);
        else if (data.length < 65536) { b.write(126); b.write(data.length >> 8); b.write(data.length); }
        else { b.write(127); for (int i = 56; i >= 0; i -= 8) b.write((int) ((long) data.length >> i)); }
        b.write(data);
        out.write(b.toByteArray());
        out.flush();
    }

    void close() {
        try { frame(8, new byte[]{3, (byte) 232}); } catch (IOException e) { /* it has gone */ }
        try { socket.close(); } catch (IOException e) { /* closing */ }
    }
}
