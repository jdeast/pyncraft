package io.github.jdeast.fruitjuice;

import android.app.*;
import android.content.*;
import android.content.pm.ServiceInfo;
import android.content.res.Configuration;
import android.os.*;
import android.view.ViewGroup;
import java.io.*;

/** Keeps the bridge running while Minecraft is in front. */
public class BridgeService extends Service implements Web.Host, Page.Screen {
    private static final String STOP = "stop";

    /** Null until it has started, one way or the other. */
    static volatile String problem;
    static volatile boolean running;
    static volatile BridgeService now;

    private static final String NEWEST = "https://jdeast.github.io/pyncraft/app/";
    private Web web;
    private volatile Updates updates;
    private final Handler screen = new Handler(Looper.getMainLooper());
    private Page page;
    private Floating floating;

    @Override public void onCreate() {
        getSystemService(NotificationManager.class).createNotificationChannel(
                new NotificationChannel("bridge", "Connection to Minecraft", NotificationManager.IMPORTANCE_LOW));
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
        PendingIntent stop = PendingIntent.getService(this, 1, new Intent(this, BridgeService.class).setAction(STOP), PendingIntent.FLAG_IMMUTABLE);
        Notification n = new Notification.Builder(this, "bridge").setSmallIcon(android.R.drawable.ic_menu_compass)
                .setContentTitle(getString(R.string.app_name) + " is running").setContentText("Minecraft can connect to it.")
                .setContentIntent(open).addAction(new Notification.Action.Builder(null, "Stop", stop).build()).build();
        if (Build.VERSION.SDK_INT >= 34) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        else startForeground(1, n);

        problem = null;
        now = this;
        web = new Web(this);
        Bridge.thread(() -> {
            try {
                updates = new Updates(new File(getFilesDir(), "updates"), this::builtIn, NEWEST);
                try (InputStream in = updates.open("blocks.json")) { Blocks.learn(Updates.text(in)); }
                android.util.Log.i("pyncraft", "pages: " + updates.about());
                web.start(Web.PORT, Bridge.GAME_PORT, Bridge.SCRATCH_PORT, Bridge.PYTHON_PORT);
                running = true;
                // Not while the pages are loading.
                Thread.sleep(20_000);
                android.util.Log.i("pyncraft", "looked for an update: " + updates.check());
            } catch (InterruptedException e) { /* closing */
            } catch (IOException e) {
                web.stop();
                problem = "Another app is using the connection this one needs. If Bridge Test is running, stop it, then open this again.\n\n(" + e.getMessage() + ")";
            }
        });
    }

    private InputStream builtIn(String path) throws IOException { return getAssets().open("web/" + path); }
    @Override public InputStream open(String path) throws IOException { return updates.open(path); }
    @Override public void works() { updates.works(); }
    @Override public void save(String name, byte[] file) {
        screen.post(() -> {
            if (page == null) return;
            page.savingName = name;
            page.saving = file;
            wantsFile();
        });
    }

    // ---- the page, on the main thread ----

    Page page() { return page; }

    /** The app is in front: the page belongs in its window. */
    void toWindow(ViewGroup window) {
        if (page == null) {
            page = new Page(this, this);
            floating = new Floating(this, page, this::close);
        }
        floating.hide();
        page.putIn(window);
    }

    /** Something else is, which will be Minecraft. */
    void toPanel() { if (floating != null) floating.show(); }

    @Override public Activity activity() { return MainActivity.front(); }
    @Override public boolean seen() { return MainActivity.front() != null || floating != null && floating.open(); }

    /** Only an activity can ask for one, so the app comes to the front if it is not there. */
    @Override public void wantsFile() {
        MainActivity a = MainActivity.front();
        if (a != null) a.askForFile();
        else startActivity(new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
    }

    @Override public void onConfigurationChanged(Configuration c) {
        super.onConfigurationChanged(c);
        if (floating != null) floating.turned();
    }

    @Override public void keep(byte[] project) throws IOException {
        // Written beside it first: a tablet may run out of battery half way.
        File part = new File(getFilesDir(), "kept.part");
        try (OutputStream out = new FileOutputStream(part)) { out.write(project); }
        if (!part.renameTo(new File(getFilesDir(), "kept.sb3"))) throw new IOException("could not keep the project");
    }
    @Override public InputStream kept() throws IOException {
        File f = new File(getFilesDir(), "kept.sb3");
        return f.exists() ? new FileInputStream(f) : null;
    }

    @Override public void copy() {
        screen.post(() -> getSystemService(ClipboardManager.class)
                .setPrimaryClip(ClipData.newPlainText("command", "/connect localhost:" + Bridge.GAME_PORT)));
    }

    @Override public int onStartCommand(Intent i, int flags, int id) {
        if (i != null && STOP.equals(i.getAction())) {
            close();
        }
        return START_NOT_STICKY;
    }
    private void close() {
        stopSelf();
        MainActivity.close();
    }
    @Override public void onDestroy() {
        running = false;
        now = null;
        if (floating != null) floating.hide();
        if (page != null) page.destroy();
        page = null;
        Bridge.thread(web::stop);
    }
    @Override public IBinder onBind(Intent i) { return null; }
}
