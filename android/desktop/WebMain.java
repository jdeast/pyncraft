package io.github.jdeast.fruitjuice;

import java.io.*;

/** The whole app but its window, on a computer: WebMain folder [port]. Then open the page in a browser. */
public class WebMain {
    public static void main(String[] args) throws Exception {
        File web = new File(args[0]);
        int port = args.length > 1 ? Integer.parseInt(args[1]) : Web.PORT;
        Web w = new Web(path -> new FileInputStream(new File(web, path)), () -> System.out.println("copied"));
        int[] p = w.start(port, 0, 0, 0);
        System.out.println(p[0] + " " + p[1] + " " + p[2] + " " + p[3]);
        System.out.flush();
        while (System.in.read() >= 0) { /* nothing to read */ }
        w.stop();
    }
}
