package dev.btrc.shim;

import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.view.InputDevice;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;

/** A window's modes (Shim.h's BtrcShimWindowMode): full screen hides the
 * system bars, pointer lock is the view system's pointer capture. Android
 * has no call that hands an application the system's own key combinations,
 * so there is no keyboard grab: AndroidShim.c answers for that mode.
 *
 * Everything here runs on the UI thread. A window's state is in its own
 * fields (Shim.Window); what changes is pushed as WINDOW_MODE_CHANGED. */
final class ShimModes {
    private ShimModes() {}

    /* Shim.h's modes and reasons: AndroidShim.c asserts each value. */
    static final int FULL_SCREEN = 0, POINTER_LOCK = 1;
    static final int REQUESTED = 0, USER = 1, FOCUS_LOST = 2, REFUSED = 3;

    /* How long the system has to answer a request before it counts as declined. */
    private static final long ANSWER_MILLISECONDS = 1000;

    private static final Handler ui = new Handler(Looper.getMainLooper());

    static void request(Shim.Window window, int mode, boolean on) {
        if (mode == FULL_SCREEN) {
            requestFullScreen(window, on);
        } else if (mode == POINTER_LOCK) {
            requestLock(window, on);
        }
    }

    /** What the last event for the mode said. */
    static boolean active(Shim.Window window, int mode) {
        return mode == FULL_SCREEN ? window.fullScreen : mode == POINTER_LOCK && window.pointerLocked;
    }

    private static void push(Shim.Window window, int mode, boolean on, int reason) {
        Shim.push(Shim.WINDOW_MODE_CHANGED, window.id, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, mode, reason, on ? 1 : 0, 0.0, null);
    }

    /** The window was shown, hidden or destroyed: the bars follow the window that has the screen now. */
    static void arranged() {
        restartBars();
    }

    /** The activity's own window has the focus again. */
    static void focused() {
        if (barsHidden) {
            setBars(true);
        }
        restartBars();
    }

    /** The window is no longer the active one: it gives up the pointer. */
    static void focusLost(Shim.Window window) {
        if (window == lost) {
            settleLoss(true);
            return;
        }
        if (!window.lockWanted) {
            return;
        }
        window.lockWanted = false;
        window.lockEndReason = FOCUS_LOST;
        if (window != holder) {
            /* It was waiting for another window to let go of the pointer. */
            push(window, POINTER_LOCK, false, REFUSED);
        } else if (flight == GRANT && !window.hasWindowFocus()) {
            /* The system grants capture only to the focused window. */
            giveUpGrant(window);
        } else {
            driveLock();
        }
    }

    /** The window is about to be shown as a sheet, which does not fill the screen. */
    static void sheeted(Shim.Window window) {
        if (window.fullScreenWanted) {
            boolean was = window.fullScreen;
            window.fullScreenWanted = false;
            window.fullScreen = false;
            push(window, FULL_SCREEN, false, was ? REQUESTED : REFUSED);
        }
    }

    /** The window left the native window it was in, and that window's capture with it. */
    static void detached(Shim.Window window) {
        if (window == lost) {
            settleLoss(true);
        }
        if (window != holder) {
            return;
        }
        boolean was = window.pointerLocked;
        ui.removeCallbacks(grantDue);
        abandoned = flight == GRANT;
        window.releasePointerCapture();
        holder = null;
        flight = NONE;
        window.pointerLocked = false;
        window.lockWanted = false;
        push(window, POINTER_LOCK, false, was ? FOCUS_LOST : REFUSED);
        driveLock();
    }

    /** The window is being destroyed: its modes end without events. */
    static void destroyed(Shim.Window window) {
        window.fullScreenWanted = false;
        window.fullScreen = false;
        window.lockWanted = false;
        if (window == lost) {
            ui.removeCallbacks(lossDue);
            lost = null;
            window.pointerLocked = false;
        }
        if (window == holder) {
            ui.removeCallbacks(grantDue);
            abandoned = flight == GRANT;
            window.releasePointerCapture();
            holder = null;
            flight = NONE;
            window.pointerLocked = false;
            driveLock();
        }
    }

    /* Full screen. The system bars are the activity's, so they follow the
     * window that has the screen: hidden while that window asks for full
     * screen. A swipe from an edge shows them over the content for a moment
     * and the system hides them again (View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY):
     * the window still fills the screen, so that is no change of the mode.
     * What is reported comes from what the system says about the bars: they
     * are hidden (on), or they stay or come back although this window asked
     * (off). */

    /* Whether the activity's window has been told to hide the bars. */
    private static boolean barsHidden;
    private static boolean barsWatched;
    /* What the system last said. */
    private static boolean barsVisible = true;
    /* The uptime by which bars this window asked to hide must be gone, or 0 when no clock runs. */
    private static long barsDeadline;

    private static final Runnable barsChanged = ShimModes::judgeBars;
    private static final Runnable barsDue = ShimModes::judgeBars;

    private static void requestFullScreen(Shim.Window window, boolean on) {
        if (on == window.fullScreenWanted) {
            return;
        }
        if (on && window.sheetDialog != null) {
            push(window, FULL_SCREEN, false, REFUSED);
            return;
        }
        boolean was = window.fullScreen;
        window.fullScreenWanted = on;
        if (!on) {
            window.fullScreen = false;
        }
        restartBars();
        if (!on && was) {
            push(window, FULL_SCREEN, false, REQUESTED);
        }
    }

    private static void endFullScreen(Shim.Window window, int reason) {
        window.fullScreenWanted = false;
        window.fullScreen = false;
        restartBars();
        push(window, FULL_SCREEN, false, reason);
    }

    private static void restartBars() {
        barsDeadline = 0;
        ui.removeCallbacks(barsDue);
        Shim.Window window = Shim.screenWindow();
        boolean hide = window != null && window.fullScreenWanted;
        if (hide != barsHidden) {
            setBars(hide);
        }
        judgeBars();
    }

    private static void setBars(boolean hide) {
        android.view.Window host = Shim.activity().getWindow();
        View decor = host.getDecorView();
        watchBars(decor);
        barsHidden = hide;
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController controller = host.getInsetsController();
            if (controller == null) {
                return;
            }
            int bars = WindowInsets.Type.statusBars() | WindowInsets.Type.navigationBars();
            if (hide) {
                controller.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
                controller.hide(bars);
            } else {
                controller.show(bars);
            }
        } else {
            setLegacyBars(decor, hide);
        }
    }

    private static void watchBars(View decor) {
        if (barsWatched) {
            return;
        }
        barsWatched = true;
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsets now = decor.getRootWindowInsets();
            barsVisible = now == null || barsVisible(now);
            decor.setOnApplyWindowInsetsListener((view, insets) -> {
                barsVisible = barsVisible(insets);
                ui.removeCallbacks(barsChanged);
                ui.post(barsChanged);
                return view.onApplyWindowInsets(insets);
            });
        } else {
            watchLegacyBars(decor);
        }
    }

    private static boolean barsVisible(WindowInsets insets) {
        return insets.isVisible(WindowInsets.Type.statusBars()) || insets.isVisible(WindowInsets.Type.navigationBars());
    }

    /* API 29 has no insets controller: the bars are hidden with the view's
     * system UI flags, and the system reports them with the same flags. */
    @SuppressWarnings("deprecation")
    private static final int LEGACY_HIDDEN = View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION;

    @SuppressWarnings("deprecation")
    private static void setLegacyBars(View decor, boolean hide) {
        int flags = LEGACY_HIDDEN | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY;
        int now = decor.getSystemUiVisibility();
        decor.setSystemUiVisibility(hide ? now | flags : now & ~flags);
    }

    @SuppressWarnings("deprecation")
    private static void watchLegacyBars(View decor) {
        decor.setOnSystemUiVisibilityChangeListener(visibility -> {
            barsVisible = (visibility & LEGACY_HIDDEN) != LEGACY_HIDDEN;
            ui.removeCallbacks(barsChanged);
            ui.post(barsChanged);
        });
    }

    /* Decide what the bars mean for the window that has the screen. Bars
     * that are still there get ANSWER_MILLISECONDS before they count: a hide
     * takes a moment, and the bars also show while another window (a dialog,
     * the notification shade) has the focus, which is not this window's
     * doing and is not judged. */
    private static void judgeBars() {
        Shim.Window window = Shim.screenWindow();
        if (window == null || !window.fullScreenWanted) {
            return;
        }
        if (!barsVisible) {
            barsDeadline = 0;
            ui.removeCallbacks(barsDue);
            if (!window.fullScreen) {
                window.fullScreen = true;
                push(window, FULL_SCREEN, true, REQUESTED);
            }
            return;
        }
        if (!Shim.activity().hasWindowFocus()) {
            barsDeadline = 0;
            ui.removeCallbacks(barsDue);
            return;
        }
        long now = SystemClock.uptimeMillis();
        if (barsDeadline == 0) {
            barsDeadline = now + ANSWER_MILLISECONDS;
            ui.postDelayed(barsDue, ANSWER_MILLISECONDS);
        } else if (now >= barsDeadline) {
            endFullScreen(window, window.fullScreen ? USER : REFUSED);
        }
    }

    /* Pointer lock. A native window has one capture, and the system answers
     * a request for it later, through onPointerCaptureChange, or not at all
     * when the window is not the focused one. So one request is under way at
     * a time: the next is made when the answer to the last has come. */

    private static final int NONE = 0, GRANT = 1, RELEASE = 2;
    /* The window whose capture is on or being asked for, and the request under way for it. */
    private static Shim.Window holder;
    private static int flight;
    /* A request for capture was given up before the system answered it. */
    private static boolean abandoned;

    private static final Runnable grantDue = ShimModes::grantOverdue;

    /* A capture the system ended without being asked, while the window still
     * had the focus. The system can tell a window it lost the capture before
     * it tells it it lost the focus, so the reason waits up to
     * LOSS_MILLISECONDS for the focus to follow. Until then the lock is still
     * on, as the last event said, and no longer wanted. */
    private static final long LOSS_MILLISECONDS = 250;
    private static Shim.Window lost;
    private static final Runnable lossDue = () -> {
        settleLoss(false);
        driveLock();
    };

    private static void settleLoss(boolean focusLost) {
        Shim.Window window = lost;
        if (window == null) {
            return;
        }
        ui.removeCallbacks(lossDue);
        lost = null;
        window.pointerLocked = false;
        push(window, POINTER_LOCK, false, focusLost || !window.hasWindowFocus() ? FOCUS_LOST : USER);
    }

    /** Whether the pointer is the window's, or about to be. */
    static boolean holds(Shim.Window window) {
        return window == holder;
    }

    private static void requestLock(Shim.Window window, boolean on) {
        if (on == window.lockWanted) {
            return;
        }
        if (on && window == lost) {
            /* The lock that ended is reported before the new request is answered. */
            settleLoss(false);
        }
        if (on && (window != Shim.topWindow() || !window.hasWindowFocus())) {
            push(window, POINTER_LOCK, false, REFUSED);
            return;
        }
        window.lockWanted = on;
        if (!on) {
            window.lockEndReason = REQUESTED;
        }
        driveLock();
    }

    private static void driveLock() {
        if (flight != NONE) {
            return;
        }
        if (holder != null) {
            if (!holder.lockWanted) {
                flight = RELEASE;
                holder.releasePointerCapture();
            }
            return;
        }
        Shim.Window window = Shim.topWindow();
        if (window == null || !window.lockWanted) {
            return;
        }
        if (!window.hasWindowFocus()) {
            window.lockWanted = false;
            push(window, POINTER_LOCK, false, REFUSED);
            return;
        }
        holder = window;
        flight = GRANT;
        abandoned = false;
        /* Captured events go to the focused view and the views it is in. */
        if (window.findFocus() == null) {
            window.requestFocus();
        }
        window.requestPointerCapture();
        ui.postDelayed(grantDue, ANSWER_MILLISECONDS);
    }

    private static void giveUpGrant(Shim.Window window) {
        ui.removeCallbacks(grantDue);
        abandoned = true;
        holder = null;
        flight = NONE;
        window.lockWanted = false;
        window.releasePointerCapture();
        push(window, POINTER_LOCK, false, REFUSED);
        driveLock();
    }

    private static void grantOverdue() {
        if (holder != null && flight == GRANT) {
            giveUpGrant(holder);
        }
    }

    /** Window.onPointerCaptureChange: the system's word on the native window's capture. Every window in it hears. */
    static void captureChanged(Shim.Window window, boolean captured) {
        if (captured) {
            if (window == holder && flight == GRANT) {
                ui.removeCallbacks(grantDue);
                flight = NONE;
                window.pointerLocked = true;
                window.heldButtons = 0;
                window.padFinger = -1;
                push(window, POINTER_LOCK, true, REQUESTED);
                driveLock();
            } else if (holder == null && abandoned) {
                /* The grant came after its request was given up. */
                abandoned = false;
                window.releasePointerCapture();
            }
            return;
        }
        if (window != holder || !window.pointerLocked) {
            return;
        }
        boolean asked = flight == RELEASE;
        holder = null;
        flight = NONE;
        if (!asked) {
            window.lockWanted = false;
            if (window.hasWindowFocus()) {
                settleLoss(false);
                lost = window;
                ui.postDelayed(lossDue, LOSS_MILLISECONDS);
                return;
            }
        }
        /* A release that was asked for leaves lockWanted as the program last set it: a request to lock again comes next. */
        window.pointerLocked = false;
        push(window, POINTER_LOCK, false, asked ? window.lockEndReason : FOCUS_LOST);
        driveLock();
    }

    /** Window.dispatchCapturedPointerEvent: what the held pointer does. */
    static boolean captured(Shim.Window window, MotionEvent event) {
        if (window != holder || !window.pointerLocked) {
            return false;
        }
        int state = Shim.modifiers(event.getMetaState());
        int action = event.getActionMasked();
        if (event.isFromSource(InputDevice.SOURCE_MOUSE_RELATIVE)) {
            /* A captured mouse's x and y are how far it moved (View.requestPointerCapture). */
            if (action == MotionEvent.ACTION_MOVE || action == MotionEvent.ACTION_HOVER_MOVE || action == MotionEvent.ACTION_DOWN || action == MotionEvent.ACTION_UP) {
                float x = event.getX();
                float y = event.getY();
                for (int sample = 0; sample < event.getHistorySize(); sample++) {
                    x += event.getHistoricalX(sample);
                    y += event.getHistoricalY(sample);
                }
                moved(window, (float) Shim.points(x), (float) Shim.points(y), state);
            }
        } else if (event.isFromSource(InputDevice.SOURCE_TOUCHPAD)) {
            finger(window, event, state);
        } else {
            return false;
        }
        buttons(window, event.getButtonState(), state);
        if (action == MotionEvent.ACTION_SCROLL) {
            Shim.push(Shim.MOUSE_WHEEL, window.id, 0, window.pointerX, window.pointerY, event.getAxisValue(MotionEvent.AXIS_HSCROLL), event.getAxisValue(MotionEvent.AXIS_VSCROLL), 0, 0, 0, 0, state, 0, 0, 0, 0.0, null);
        }
        return true;
    }

    private static void moved(Shim.Window window, float x, float y, int state) {
        if (x != 0 || y != 0) {
            Shim.push(Shim.POINTER_MOTION_RELATIVE, window.id, 0, x, y, 0, 0, 0, 0, 0, 0, state, 0, 0, 0, 0.0, null);
        }
    }

    /* A touchpad's events say where each finger is on the pad, in the pad's
     * own units: the pointer moves as far as one finger does. */
    private static void finger(Shim.Window window, MotionEvent event, int state) {
        int action = event.getActionMasked();
        if (action == MotionEvent.ACTION_UP || action == MotionEvent.ACTION_CANCEL) {
            window.padFinger = -1;
            return;
        }
        if (action != MotionEvent.ACTION_DOWN && action != MotionEvent.ACTION_MOVE && action != MotionEvent.ACTION_POINTER_DOWN && action != MotionEvent.ACTION_POINTER_UP) {
            return;
        }
        int index = window.padFinger < 0 ? -1 : event.findPointerIndex(window.padFinger);
        if (index >= 0 && action == MotionEvent.ACTION_MOVE) {
            moved(window, padPoints(event, MotionEvent.AXIS_X, event.getX(index) - window.padX), padPoints(event, MotionEvent.AXIS_Y, event.getY(index) - window.padY), state);
        }
        if (index < 0 || (action == MotionEvent.ACTION_POINTER_UP && index == event.getActionIndex())) {
            /* Follow the first finger that stays down. */
            index = action == MotionEvent.ACTION_POINTER_UP && event.getActionIndex() == 0 ? 1 : 0;
            window.padFinger = event.getPointerId(index);
        }
        window.padX = event.getX(index);
        window.padY = event.getY(index);
    }

    /* A distance on the pad in points. The device gives an axis's units per
     * millimetre, and a point (a dp) is 1/160 of an inch; a pad that does
     * not say is taken to count in pixels. */
    private static float padPoints(MotionEvent event, int axis, float units) {
        InputDevice device = event.getDevice();
        InputDevice.MotionRange range = device == null ? null : device.getMotionRange(axis, event.getSource());
        float perMillimetre = range == null ? 0 : range.getResolution();
        return perMillimetre > 0 ? units / perMillimetre * (160.0f / 25.4f) : (float) Shim.points(units);
    }

    /* Buttons arrive where the pointer was held. Every captured event says
     * which are down, so each change is one event whatever action carried it. */
    private static void buttons(Shim.Window window, int held, int state) {
        int changed = held ^ window.heldButtons;
        window.heldButtons = held;
        button(window, changed, held, MotionEvent.BUTTON_PRIMARY, 1, state);
        button(window, changed, held, MotionEvent.BUTTON_TERTIARY, 2, state);
        button(window, changed, held, MotionEvent.BUTTON_SECONDARY, 3, state);
    }

    private static void button(Shim.Window window, int changed, int held, int bit, int number, int state) {
        if ((changed & bit) != 0) {
            boolean down = (held & bit) != 0;
            Shim.push(down ? Shim.MOUSE_BUTTON_DOWN : Shim.MOUSE_BUTTON_UP, window.id, 0, window.pointerX, window.pointerY, 0, 0, number, 1, 0, 0, state, 0, 0, down ? 1 : 0, 0.0, null);
        }
    }
}
