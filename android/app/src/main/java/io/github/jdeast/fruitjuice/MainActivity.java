package io.github.jdeast.fruitjuice;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.*;
import android.net.Uri;
import android.os.*;
import android.view.Gravity;
import android.webkit.*;
import android.widget.*;
import java.io.*;
import java.lang.ref.WeakReference;

/** A window on the page that Web serves. */
public class MainActivity extends Activity {
    private static final String HOME = "http://127.0.0.1:" + Web.PORT + "/";
    private static WeakReference<MainActivity> now = new WeakReference<>(null);

    private final Handler clock = new Handler(Looper.getMainLooper());
    private static final int SAVE = 1, OPEN = 2;
    private WebView page;
    /** What is being saved, until the reader has said where. */
    private byte[] saving;
    /** The page's question for a file, until it is answered. */
    private ValueCallback<Uri[]> opening;

    static void close() { MainActivity a = now.get(); if (a != null) a.finishAndRemoveTask(); }

    static void save(String name, byte[] file) {
        MainActivity a = now.get();
        if (a == null) return;
        a.runOnUiThread(() -> {
            a.saving = file;
            a.ask(new Intent(Intent.ACTION_CREATE_DOCUMENT).setType("application/octet-stream").putExtra(Intent.EXTRA_TITLE, name), SAVE);
        });
    }

    private boolean ask(Intent what, int code) {
        try {
            startActivityForResult(what.addCategory(Intent.CATEGORY_OPENABLE), code);
            return true;
        } catch (ActivityNotFoundException e) {
            Toast.makeText(this, "This device has no app for choosing files.", Toast.LENGTH_LONG).show();
            return false;
        }
    }

    @Override protected void onActivityResult(int code, int result, Intent data) {
        super.onActivityResult(code, result, data);
        Uri where = result == RESULT_OK && data != null ? data.getData() : null;
        if (code == OPEN && opening != null) {
            opening.onReceiveValue(where == null ? null : new Uri[]{where});
            opening = null;
        }
        if (code == SAVE) {
            byte[] file = saving;
            saving = null;
            if (where == null || file == null) return;
            Bridge.thread(() -> {
                String said = "Saved";
                try (OutputStream out = getContentResolver().openOutputStream(where, "wt")) { out.write(file); }
                catch (IOException | RuntimeException e) { said = "Could not save: " + e.getMessage(); }
                String text = said;
                runOnUiThread(() -> Toast.makeText(this, text, Toast.LENGTH_LONG).show());
            });
        }
    }

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        now = new WeakReference<>(this);
        if (Build.VERSION.SDK_INT >= 33) requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"}, 1);
        startForegroundService(new Intent(this, BridgeService.class));
        message("Starting…");
        waitForBridge();
    }

    private void message(String text) {
        TextView t = new TextView(this);
        t.setText(text);
        t.setTextSize(18);
        t.setGravity(Gravity.CENTER);
        t.setPadding(48, 48, 48, 48);
        setContentView(t);
    }

    private void waitForBridge() {
        if (BridgeService.running) open();
        else if (BridgeService.problem != null) {
            message(BridgeService.problem);
            stopService(new Intent(this, BridgeService.class));
        } else clock.postDelayed(this::waitForBridge, 50);
    }

    @SuppressLint("SetJavaScriptEnabled")       // it is our own page, and may go nowhere else
    private void open() {
        page = new WebView(this);
        WebSettings s = page.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);           // where the program is kept
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(true);          // the file the reader picked
        s.setUseWideViewPort(true);             // so that Scratch can be a little smaller than life
        s.setLoadWithOverviewMode(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        // A program goes on while Minecraft covers this window.
        page.setRendererPriorityPolicy(WebView.RENDERER_PRIORITY_IMPORTANT, false);
        page.setWebChromeClient(new WebChromeClient() {         // for the page's questions
            @Override public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> answer, FileChooserParams p) {
                if (opening != null) opening.onReceiveValue(null);
                // Any type: Android does not know what an .sb3 is.
                opening = answer;
                if (!ask(new Intent(Intent.ACTION_GET_CONTENT).setType("*/*"), OPEN)) opening = null;
                return opening != null;
            }
        });
        page.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) { return !r.getUrl().toString().startsWith(HOME); }
            @Override public boolean onRenderProcessGone(WebView v, RenderProcessGoneDetail d) { v.destroy(); page = null; open(); return true; }
        });
        setContentView(page);
        page.loadUrl(HOME);
    }

    @SuppressWarnings("deprecation")
    @Override public void onBackPressed() { moveTaskToBack(true); }

    @Override protected void onDestroy() {
        clock.removeCallbacksAndMessages(null);
        if (page != null) page.destroy();
        if (isFinishing()) stopService(new Intent(this, BridgeService.class));
        super.onDestroy();
    }
}
