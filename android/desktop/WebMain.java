package io.github.jdeast.fruitjuice;

import java.io.*;

/** The whole app but its window, on a computer: WebMain folder [port]. Then open the page in a browser. */
public class WebMain {
    public static void main(String[] args) throws Exception {
        File web = new File(args[0]);
        int port = args.length > 1 ? Integer.parseInt(args[1]) : Web.PORT;
        File kept = File.createTempFile("kept", ".sb3");
        kept.deleteOnExit();
        Web w = new Web(new Web.Host() {
            @Override public InputStream open(String path) throws IOException { return new FileInputStream(new File(web, path)); }
            @Override public void copy() { System.out.println("copied"); }
            @Override public void save(String name, byte[] file) { System.out.println("saved " + name + " " + file.length); }
            @Override public void keep(byte[] project) throws IOException { try (OutputStream out = new FileOutputStream(kept)) { out.write(project); } }
            @Override public InputStream kept() throws IOException { return kept.length() == 0 ? null : new FileInputStream(kept); }
        });
        int[] p = w.start(port, 0, 0, 0);
        System.out.println(p[0] + " " + p[1] + " " + p[2] + " " + p[3]);
        System.out.flush();
        while (System.in.read() >= 0) { /* nothing to read */ }
        w.stop();
    }
}
