package io.github.jdeast.fruitjuice;

import android.annotation.SuppressLint;
import android.app.Service;
import android.content.*;
import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.provider.Settings;
import android.view.*;
import android.widget.*;

/**
 * A button over Minecraft, and the page in a panel beside it. Minecraft keeps the whole screen, so
 * it has no reason to start again, and nothing of Android's is in front of its own buttons.
 * Dragging the button onto the cross at the bottom closes the app.
 */
final class Floating {
    private final Context context;
    private final WindowManager windows;
    private final Page page;
    private final SharedPreferences kept;
    private final Runnable close;
    private final int size, slop;

    private final FrameLayout panel;
    private final ImageView button;
    private final TextView cross;
    private final WindowManager.LayoutParams panelAt = window(), buttonAt = window(), crossAt = window();
    private boolean shown, open;
    /** Where the button was left: which side, and how far down, from 0 to 1. */
    private boolean right;
    private float down;

    static boolean allowed(Context c) { return Settings.canDrawOverlays(c); }

    Floating(Service service, Page page, Runnable close) {
        this.context = service;
        this.page = page;
        this.close = close;
        windows = service.getSystemService(WindowManager.class);
        kept = service.getSharedPreferences("floating", Context.MODE_PRIVATE);
        right = kept.getBoolean("right", true);
        down = kept.getFloat("down", 0.4f);
        size = dp(service, 52);
        slop = ViewConfiguration.get(service).getScaledTouchSlop();

        panel = new FrameLayout(service) {
            @Override public boolean dispatchTouchEvent(MotionEvent e) {
                // Whichever of the two was touched last gets the keyboard.
                if (e.getActionMasked() == MotionEvent.ACTION_OUTSIDE) { keys(false); return true; }
                if (e.getActionMasked() == MotionEvent.ACTION_DOWN) keys(true);
                return super.dispatchTouchEvent(e);
            }
            @Override public boolean dispatchKeyEvent(KeyEvent e) {
                if (e.getKeyCode() != KeyEvent.KEYCODE_BACK) return super.dispatchKeyEvent(e);
                if (e.getAction() == KeyEvent.ACTION_UP) open(false);
                return true;
            }
        };
        panel.setBackgroundColor(Color.WHITE);
        panel.setVisibility(View.GONE);
        panelAt.softInputMode = WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE;

        button = button(service);
        button.setOnTouchListener(new Drag());
        buttonAt.width = buttonAt.height = size;

        cross = new TextView(service);
        cross.setText("\u2715");
        cross.setTextSize(28);
        cross.setTextColor(Color.WHITE);
        cross.setGravity(Gravity.CENTER);
        cross.setContentDescription("Close Pyncraft");
        cross.setVisibility(View.GONE);
        crossAt.width = crossAt.height = size * 3 / 2;
        crossAt.flags |= WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE;
    }

    static int dp(Context c, int n) { return Math.round(n * c.getResources().getDisplayMetrics().density); }

    /** The same button is in the app's window, where it goes to Minecraft. */
    static ImageView button(Context c) {
        ImageView b = new ImageView(c);
        GradientDrawable round = new GradientDrawable();
        round.setShape(GradientDrawable.OVAL);
        round.setColor(0xFFFDF8E4);
        round.setStroke(dp(c, 2), 0xFF2F7A2B);
        b.setBackground(round);
        b.setImageResource(R.drawable.icon);
        b.setClipToOutline(true);
        b.setPadding(dp(c, 8), dp(c, 8), dp(c, 8), dp(c, 8));
        b.setContentDescription("Pyncraft");
        b.setAlpha(0.8f);
        return b;
    }

    private static WindowManager.LayoutParams window() {
        WindowManager.LayoutParams p = new WindowManager.LayoutParams(WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL
                | WindowManager.LayoutParams.FLAG_WATCH_OUTSIDE_TOUCH, PixelFormat.TRANSLUCENT);
        p.gravity = Gravity.TOP | Gravity.LEFT;
        p.setTitle("Pyncraft");
        return p;
    }

    /** Whether the page can be seen in the panel. */
    boolean open() { return shown && open; }

    /** Puts the button there, with the panel closed. The page goes on running in it. */
    void show() {
        if (shown || !allowed(context)) return;
        open = false;
        panel.setVisibility(View.GONE);
        page.putIn(panel);
        place();
        try {
            windows.addView(panel, panelAt);
            windows.addView(cross, crossAt);
            windows.addView(button, buttonAt);          // the later one is in front
        } catch (WindowManager.BadTokenException | SecurityException e) {
            remove(cross);
            remove(panel);
            return;
        }
        shown = true;
    }

    void hide() {
        if (!shown) return;
        shown = open = false;
        remove(button);
        remove(cross);
        remove(panel);
    }
    private void remove(View v) { if (v.isAttachedToWindow() || v.getWindowToken() != null || v.getParent() != null) windows.removeViewImmediate(v); }

    private void open(boolean yes) {
        if (!shown) return;
        open = yes;
        panel.setVisibility(yes ? View.VISIBLE : View.GONE);
        button.setAlpha(yes ? 1 : 0.8f);
        keysTo(yes);
        place();
        update();
        if (yes) page.focus();
    }

    private void keys(boolean here) {
        if (!open || here == ((panelAt.flags & WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE) == 0)) return;
        keysTo(here);
        windows.updateViewLayout(panel, panelAt);
    }
    private void keysTo(boolean here) {
        if (here) panelAt.flags &= ~WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE;
        else panelAt.flags |= WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE;
    }

    /** The screen has been turned. */
    void turned() { if (shown) { place(); update(); } }

    private void update() {
        windows.updateViewLayout(panel, panelAt);
        windows.updateViewLayout(button, buttonAt);
    }

    @SuppressWarnings("deprecation")
    private Point room() {
        Point p = new Point();
        windows.getDefaultDisplay().getSize(p);
        return p;
    }

    /**
     * The panel takes the button's side of a wide screen, or the bottom of a tall one, and leaves
     * some of Minecraft to be seen and played. The button moves to the panel's edge, off the page.
     */
    private void place() {
        Point room = room();
        boolean wide = room.x > room.y;
        panelAt.width = wide ? Math.min(room.x - size, Math.max(dp(context, 480), room.x * 6 / 10)) : room.x;
        panelAt.height = wide ? room.y : room.y * 6 / 10;
        panelAt.x = wide && right ? room.x - panelAt.width : 0;
        panelAt.y = room.y - panelAt.height;
        buttonAt.x = right ? room.x - size : 0;
        buttonAt.y = Math.round(down * (room.y - size));
        if (!open) return;
        if (wide) buttonAt.x = right ? panelAt.x - size : panelAt.width;
        else buttonAt.y = panelAt.y - size;
    }

    /** Shows the cross, in the middle at the bottom, for as long as the button is being moved. */
    private void cross(boolean yes) {
        cross.setVisibility(yes ? View.VISIBLE : View.GONE);
        if (!yes) return;
        Point room = room();
        crossAt.x = (room.x - crossAt.width) / 2;
        crossAt.y = room.y - crossAt.height - size / 2;
        windows.updateViewLayout(cross, crossAt);
    }

    /** Whether the button is on the cross, or below it. The cross turns red to say so. */
    private boolean onCross() {
        int across = buttonAt.x + size / 2 - crossAt.x - crossAt.width / 2;
        int above = crossAt.y + crossAt.height / 2 - buttonAt.y - size / 2;
        // One pushed too far, off the bottom, was meant for it too.
        boolean on = Math.hypot(across, Math.max(0, above)) < crossAt.width * 0.75;
        GradientDrawable round = new GradientDrawable();
        round.setShape(GradientDrawable.OVAL);
        round.setColor(on ? 0xFFC62828 : 0xCC333333);
        round.setStroke(dp(context, 2), Color.WHITE);
        cross.setBackground(round);
        return on;
    }

    /**
     * A tap opens or closes. Anything longer moves the button, which then goes to the nearest side,
     * or closes the app if it was left on the cross.
     */
    private final class Drag implements View.OnTouchListener {
        private float fromX, fromY;
        private int x, y;
        private boolean moving;

        @SuppressLint("ClickableViewAccessibility")
        @Override public boolean onTouch(View v, MotionEvent e) {
            switch (e.getActionMasked()) {
                case MotionEvent.ACTION_DOWN:
                    fromX = e.getRawX(); fromY = e.getRawY();
                    x = buttonAt.x; y = buttonAt.y;
                    moving = false;
                    return true;
                case MotionEvent.ACTION_MOVE:
                    float dx = e.getRawX() - fromX, dy = e.getRawY() - fromY;
                    if (!moving && Math.hypot(dx, dy) < slop) return true;
                    if (!moving) cross(true);
                    moving = true;
                    buttonAt.x = x + Math.round(dx);
                    buttonAt.y = y + Math.round(dy);
                    windows.updateViewLayout(button, buttonAt);
                    onCross();
                    return true;
                case MotionEvent.ACTION_UP:
                    if (!moving) { open(!open); return true; }
                    cross(false);
                    // Not from in here: it takes this button away.
                    if (onCross()) { v.post(close); return true; }
                    Point room = room();
                    right = buttonAt.x + size / 2 > room.x / 2;
                    if (!open || room.x > room.y) down = Math.max(0, Math.min(1, buttonAt.y / (float) (room.y - size)));
                    kept.edit().putBoolean("right", right).putFloat("down", down).apply();
                    place();
                    update();
                    return true;
                case MotionEvent.ACTION_CANCEL:
                    cross(false);
                    place();
                    update();
                    return true;
                default: return false;
            }
        }
    }
}
