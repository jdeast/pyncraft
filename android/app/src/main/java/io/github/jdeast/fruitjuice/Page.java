package io.github.jdeast.fruitjuice;

import android.annotation.SuppressLint;
import android.app.*;
import android.content.*;
import android.net.Uri;
import android.os.*;
import android.view.*;
import android.webkit.*;
import android.widget.*;

/**
 * The one page, which moves between the app's window and the panel over Minecraft without starting
 * again. It belongs to neither, so whatever it asks for has to be put on the screen here.
 * Everything in here runs on the main thread.
 */
final class Page {
    static final String HOME = "http://127.0.0.1:" + Web.PORT + "/";

    /**
     * Android's own list for a select needs an activity to belong to. This is one made of HTML.
     */
    private static final String SELECT = "(function(){if(window.pyncraftSelect)return;window.pyncraftSelect=true;"
            + "document.addEventListener('mousedown',function(e){"
            + "var s=e.target.closest&&e.target.closest('select');if(!s||s.disabled||s.multiple)return;e.preventDefault();if(document.activeElement)document.activeElement.blur();"
            + "var back=document.createElement('div');back.style.cssText='position:fixed;inset:0;z-index:99999;background:rgba(0,0,0,.35);display:flex;align-items:center;justify-content:center';"
            + "var list=document.createElement('div');list.style.cssText='background:#fff;color:#1d241b;max-height:85%;min-width:220px;max-width:90%;overflow:auto;border-radius:8px;padding:6px 0;font:17px system-ui,sans-serif';"
            + "back.onclick=function(){back.remove()};"
            + "Array.from(s.options).forEach(function(o){"
            + "if(o.parentNode.label&&o===o.parentNode.children[0]){var h=document.createElement('div');h.textContent=o.parentNode.label;h.style.cssText='padding:8px 16px 2px;font-weight:600;font-size:14px';list.append(h)}"
            + "if(o.hidden)return;var d=document.createElement('div');d.textContent=o.textContent;d.style.cssText='padding:11px 20px;'+(o.selected?'background:#dcebd6;':'')+(o.disabled?'opacity:.5;':'');"
            + "if(!o.disabled)d.onclick=function(ev){ev.stopPropagation();back.remove();if(o.selected)return;s.value=o.value;o.selected=true;"
            + "s.dispatchEvent(new Event('input',{bubbles:true}));s.dispatchEvent(new Event('change',{bubbles:true}))};"
            + "list.append(d)});"
            + "back.append(list);document.body.append(back)},true)})()";

    interface Screen {
        /** An activity in front, or null when the page is in the panel. */
        Activity activity();
        /** Whether anybody can see the page. */
        boolean seen();
        /** The page wants a file: one of the two below is waiting. */
        void wantsFile();
    }

    private final Context context;
    private final Screen screen;
    private WebView web;

    /** What is being saved, until the reader has said where. */
    String savingName;
    byte[] saving;
    /** The page's question for a file, until it is answered. */
    ValueCallback<Uri[]> opening;

    Page(Service service, Screen screen) {
        this.context = new ContextThemeWrapper(service, android.R.style.Theme_DeviceDefault_Light);
        this.screen = screen;
        make();
    }

    @SuppressLint("SetJavaScriptEnabled")       // it is our own page, and may go nowhere else
    private void make() {
        web = new WebView(context);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);           // where the program is kept
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(true);          // the file the reader picked
        s.setUseWideViewPort(true);             // so that Scratch can be a little smaller than life
        s.setLoadWithOverviewMode(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        // A program goes on while Minecraft covers this window.
        web.setRendererPriorityPolicy(WebView.RENDERER_PRIORITY_IMPORTANT, false);
        web.setWebChromeClient(new WebChromeClient() {         // for the page's questions
            @Override public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> answer, FileChooserParams p) {
                if (opening != null) opening.onReceiveValue(null);
                opening = answer;
                screen.wantsFile();
                return true;
            }
            @Override public boolean onJsAlert(WebView v, String url, String text, JsResult r) {
                if (!screen.seen()) {           // the program would wait for an answer nobody can give
                    Toast.makeText(context, text, Toast.LENGTH_LONG).show();
                    r.confirm();
                } else ask(text, null, r, false);
                return true;
            }
            @Override public boolean onJsConfirm(WebView v, String url, String text, JsResult r) {
                if (screen.seen()) ask(text, null, r, true); else r.cancel();
                return true;
            }
            @Override public boolean onJsPrompt(WebView v, String url, String text, String suggested, JsPromptResult r) {
                if (screen.seen()) ask(text, suggested == null ? "" : suggested, r, true); else r.cancel();
                return true;
            }
            @Override public boolean onJsBeforeUnload(WebView v, String url, String text, JsResult r) { r.confirm(); return true; }
        });
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) { return !r.getUrl().toString().startsWith(HOME); }
            @Override public void onPageFinished(WebView v, String url) { v.evaluateJavascript(SELECT, null); }
            @Override public boolean onRenderProcessGone(WebView v, RenderProcessGoneDetail d) {
                if (v != web) return true;
                ViewGroup where = (ViewGroup) v.getParent();
                if (where != null) where.removeView(v);
                v.destroy();
                make();
                if (where != null) putIn(where);
                return true;
            }
        });
        web.loadUrl(HOME);
    }

    private void ask(String text, String suggested, JsResult r, boolean mayCancel) {
        Activity a = screen.activity();
        AlertDialog.Builder b = new AlertDialog.Builder(a != null ? a : context).setMessage(text);
        EditText typed = suggested == null ? null : new EditText(b.getContext());
        if (typed != null) { typed.setText(suggested); typed.setSingleLine(); b.setView(typed); }
        b.setPositiveButton(android.R.string.ok, (d, w) -> {
            if (typed != null) ((JsPromptResult) r).confirm(typed.getText().toString()); else r.confirm();
        });
        if (mayCancel) b.setNegativeButton(android.R.string.cancel, (d, w) -> r.cancel());
        b.setOnCancelListener(d -> r.cancel());
        AlertDialog d = b.create();
        if (a == null) d.getWindow().setType(WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY);
        try { d.show(); } catch (WindowManager.BadTokenException e) { r.cancel(); }
    }

    /** First among whatever else is there, and so underneath it. */
    void putIn(ViewGroup where) {
        if (web.getParent() == where) return;
        if (web.getParent() != null) ((ViewGroup) web.getParent()).removeView(web);
        where.addView(web, 0, new ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
    }

    void focus() { web.requestFocus(); }

    void destroy() {
        if (web.getParent() != null) ((ViewGroup) web.getParent()).removeView(web);
        web.destroy();
    }
}
