package io.github.jdeast.fruitjuice;

/** The app's bridge on a computer, for the tests. Prints its ports; ends when its input does. */
public class BridgeMain {
    public static void main(String[] args) throws Exception {
        Bridge b = new Bridge(new Game.Listener() {
            @Override public void connected(boolean yes) { }
            @Override public void encrypted() { System.err.println("encrypted"); }
            @Override public void chat(String who, String said) { }
        });
        int[] p = b.start(0, 0, 0);
        System.out.println(p[0] + " " + p[1] + " " + p[2]);
        System.out.flush();
        while (System.in.read() >= 0) { /* nothing to read */ }
        b.stop();
    }
}
