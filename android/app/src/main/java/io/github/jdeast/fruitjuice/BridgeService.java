package io.github.jdeast.fruitjuice;

import android.app.*;
import android.content.*;
import android.content.pm.ServiceInfo;
import android.os.*;
import java.io.IOException;

/** Keeps the bridge running while Minecraft is in front. */
public class BridgeService extends Service {
    private static final String STOP = "stop";

    /** Null until it has started, one way or the other. */
    static volatile String problem;
    static volatile boolean running;

    private Web web;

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
        web = new Web(path -> getAssets().open("web/" + path), this::copy);
        Bridge.thread(() -> {
            try {
                web.start(Web.PORT, Bridge.GAME_PORT, Bridge.SCRATCH_PORT, Bridge.PYTHON_PORT);
                running = true;
            } catch (IOException e) {
                web.stop();
                problem = "Another app is using the connection this one needs. If Bridge Test is running, stop it, then open this again.\n\n(" + e.getMessage() + ")";
            }
        });
    }

    private void copy() {
        new Handler(Looper.getMainLooper()).post(() -> getSystemService(ClipboardManager.class)
                .setPrimaryClip(ClipData.newPlainText("command", "/connect localhost:" + Bridge.GAME_PORT)));
    }

    @Override public int onStartCommand(Intent i, int flags, int id) {
        if (i != null && STOP.equals(i.getAction())) {
            stopSelf();
            MainActivity.close();
        }
        return START_NOT_STICKY;
    }
    @Override public void onDestroy() { running = false; Bridge.thread(web::stop); }
    @Override public IBinder onBind(Intent i) { return null; }
}
