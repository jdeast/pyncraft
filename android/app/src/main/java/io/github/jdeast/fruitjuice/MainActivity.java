package io.github.jdeast.fruitjuice;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Intent;
import android.os.*;
import android.view.Gravity;
import android.webkit.*;
import android.widget.TextView;
import java.lang.ref.WeakReference;

/** A window on the page that Web serves. */
public class MainActivity extends Activity {
    private static final String HOME = "http://127.0.0.1:" + Web.PORT + "/";
    private static WeakReference<MainActivity> now = new WeakReference<>(null);

    private final Handler clock = new Handler(Looper.getMainLooper());
    private WebView page;

    static void close() { MainActivity a = now.get(); if (a != null) a.finishAndRemoveTask(); }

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
        s.setAllowContentAccess(false);
        // A program goes on while Minecraft covers this window.
        page.setRendererPriorityPolicy(WebView.RENDERER_PRIORITY_IMPORTANT, false);
        page.setWebChromeClient(new WebChromeClient());         // for the page's questions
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
