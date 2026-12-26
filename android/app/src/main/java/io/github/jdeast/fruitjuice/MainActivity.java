package io.github.jdeast.fruitjuice;

import android.app.*;
import android.content.*;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.view.*;
import android.webkit.ValueCallback;
import android.widget.*;
import java.io.*;
import java.lang.ref.WeakReference;

/** The app's own window. The page in it belongs to BridgeService, and leaves for the panel over Minecraft. */
public class MainActivity extends Activity {
    private static final int SAVE = 1, OPEN = 2;
    private static final String MINECRAFT = "com.mojang.minecraftpe";
    private static WeakReference<MainActivity> now = new WeakReference<>(null);

    private final Handler clock = new Handler(Looper.getMainLooper());
    private FrameLayout room;
    private boolean started;
    /** Android's file chooser is in front, and not Minecraft. */
    private boolean choosing;

    static void close() { MainActivity a = now.get(); if (a != null) a.finishAndRemoveTask(); }

    /** The window, if it is in front. */
    static MainActivity front() { MainActivity a = now.get(); return a != null && a.started ? a : null; }

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        now = new WeakReference<>(this);
        choosing = b != null && b.getBoolean("choosing");
        if (Build.VERSION.SDK_INT >= 33) requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"}, 1);
        startForegroundService(new Intent(this, BridgeService.class));
        message("Starting…");
    }
    @Override protected void onSaveInstanceState(Bundle b) { super.onSaveInstanceState(b); b.putBoolean("choosing", choosing); }

    private void message(String text) {
        room = null;
        TextView t = new TextView(this);
        t.setText(text);
        t.setTextSize(18);
        t.setGravity(Gravity.CENTER);
        t.setPadding(48, 48, 48, 48);
        setContentView(t);
    }

    @Override protected void onStart() { super.onStart(); started = true; waitForBridge(); }
    @Override protected void onStop() {
        super.onStop();
        started = false;
        clock.removeCallbacksAndMessages(null);
        BridgeService s = BridgeService.now;
        if (s != null && room != null && !choosing && !isFinishing() && !isChangingConfigurations()) s.toPanel();
    }

    private void waitForBridge() {
        BridgeService s = BridgeService.now;
        if (BridgeService.running && s != null) open(s);
        else if (BridgeService.problem != null) {
            message(BridgeService.problem);
            stopService(new Intent(this, BridgeService.class));
        } else clock.postDelayed(this::waitForBridge, 50);
    }

    private void open(BridgeService s) {
        if (room == null) {
            room = new FrameLayout(this);
            ImageView b = Floating.button(this);
            int size = Floating.dp(this, 52);
            FrameLayout.LayoutParams at = new FrameLayout.LayoutParams(size, size, Gravity.RIGHT | Gravity.CENTER_VERTICAL);
            at.rightMargin = Floating.dp(this, 6);
            b.setOnClickListener(v -> toMinecraft());
            room.addView(b, at);
            setContentView(room);
        }
        s.toWindow(room);
        askForFile();
    }

    // ---- to Minecraft ----

    private void toMinecraft() {
        if (Floating.allowed(this)) { minecraft(); return; }
        new AlertDialog.Builder(this).setTitle("Float over Minecraft")
                .setMessage("Pyncraft can stay on top of Minecraft as a small button, so there is no need for a split screen. Tap the button to see your program, and again to put it away. To close Pyncraft, drag the button onto the cross at the bottom.\n\n"
                        + "Android asks you to allow this once. On the next screen, find Pyncraft, turn it on, and come back.")
                .setPositiveButton("Next", (d, w) -> {
                    try { startActivity(new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:" + getPackageName()))); }
                    catch (ActivityNotFoundException e) { say("This device has no setting for that. A split screen still works."); }
                })
                .setNegativeButton("Not now", null).show();
    }

    private void minecraft() {
        Intent i = getPackageManager().getLaunchIntentForPackage(MINECRAFT);
        if (i != null) startActivity(i);
        else {
            say("Open Minecraft yourself. The button will still be there.");
            moveTaskToBack(true);
        }
    }
    private void say(String text) { Toast.makeText(this, text, Toast.LENGTH_LONG).show(); }

    // ---- files, which the page asks for ----

    void askForFile() {
        BridgeService s = BridgeService.now;
        Page page = s == null ? null : s.page();
        if (page == null || choosing) return;
        // Any type: Android does not know what an .sb3 is.
        if (page.opening != null) {
            if (!ask(new Intent(Intent.ACTION_GET_CONTENT).setType("*/*"), OPEN)) { page.opening.onReceiveValue(null); page.opening = null; }
        } else if (page.saving != null) {
            if (!ask(new Intent(Intent.ACTION_CREATE_DOCUMENT).setType("application/octet-stream").putExtra(Intent.EXTRA_TITLE, page.savingName), SAVE)) page.saving = null;
        }
    }

    private boolean ask(Intent what, int code) {
        try {
            choosing = true;
            startActivityForResult(what.addCategory(Intent.CATEGORY_OPENABLE), code);
            return true;
        } catch (ActivityNotFoundException e) {
            choosing = false;
            say("This device has no app for choosing files.");
            return false;
        }
    }

    @Override protected void onActivityResult(int code, int result, Intent data) {
        super.onActivityResult(code, result, data);
        choosing = false;
        Uri where = result == RESULT_OK && data != null ? data.getData() : null;
        BridgeService s = BridgeService.now;
        Page page = s == null ? null : s.page();
        if (page == null) return;
        if (code == OPEN && page.opening != null) {
            ValueCallback<Uri[]> opening = page.opening;
            page.opening = null;
            opening.onReceiveValue(where == null ? null : new Uri[]{where});
        }
        if (code == SAVE) {
            byte[] file = page.saving;
            page.saving = null;
            if (where == null || file == null) return;
            Bridge.thread(() -> {
                String said = "Saved";
                try (OutputStream out = getContentResolver().openOutputStream(where, "wt")) { out.write(file); }
                catch (IOException | RuntimeException e) { said = "Could not save: " + e.getMessage(); }
                String text = said;
                runOnUiThread(() -> say(text));
            });
        }
    }

    @SuppressWarnings("deprecation")
    @Override public void onBackPressed() { moveTaskToBack(true); }

    @Override protected void onDestroy() {
        clock.removeCallbacksAndMessages(null);
        if (isFinishing()) stopService(new Intent(this, BridgeService.class));
        super.onDestroy();
    }
}
