package io.github.jdeast.fruitjuice;

import java.io.*;

/** The whole app but its window, on a computer: WebMain folder [port [folder-for-updates address]]. Then open the page in a browser. */
public class WebMain {
    public static void main(String[] args) throws Exception {
        File web = new File(args[0]);
        int port = args.length > 1 ? Integer.parseInt(args[1]) : Web.PORT;
        File kept = File.createTempFile("kept", ".sb3");
        kept.deleteOnExit();
        Updates.BuiltIn builtIn = path -> new FileInputStream(new File(web, path));
        File dir = new File(args.length > 2 ? args[2] : java.nio.file.Files.createTempDirectory("updates").toString());
        dir.mkdirs();
        Updates updates = new Updates(dir, builtIn, args.length > 3 ? args[3] : "");
        try (InputStream in = updates.open("blocks.json")) { Blocks.learn(Updates.text(in)); }
        Web w = new Web(new Web.Host() {
            @Override public InputStream open(String path) throws IOException { return updates.open(path); }
            @Override public void works() { updates.works(); }
            @Override public void copy() { System.out.println("copied"); }
            @Override public void save(String name, byte[] file) { System.out.println("saved " + name + " " + file.length); }
            @Override public void keep(byte[] project) throws IOException { try (OutputStream out = new FileOutputStream(kept)) { out.write(project); } }
            @Override public InputStream kept() throws IOException { return kept.length() == 0 ? null : new FileInputStream(kept); }
        });
        int[] p = w.start(port, 0, 0, 0);
        System.out.println(p[0] + " " + p[1] + " " + p[2] + " " + p[3]);
        System.out.println(updates.about());
        if (args.length > 3) System.out.println(updates.check());
        System.out.flush();
        while (System.in.read() >= 0) { /* nothing to read */ }
        w.stop();
        System.out.println("stopped");
        System.out.flush();
        // On a device the process often lives on, and is used again.
        if (args.length > 4) Thread.sleep(Long.parseLong(args[4]));
    }
}
