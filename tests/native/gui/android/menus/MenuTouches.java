package dev.btrc.shim;

import android.os.SystemClock;
import android.view.InputDevice;
import android.view.KeyEvent;
import android.view.Menu;
import android.view.MotionEvent;
import android.widget.PopupMenu;

/** Exercise the activity entry points from its UI thread, as the input dispatcher does. */
public final class MenuTouches {
    private MenuTouches() {}

    public static boolean input() {
        return Shim.onUi(() -> {
            ShimActivity activity = (ShimActivity)Shim.context();
            PopupMenu model = new PopupMenu(activity, activity.frame());
            if (!activity.onCreateOptionsMenu(model.getMenu())) return false;
            Menu options = model.getMenu();
            if (options.findItem(80) == null || !options.findItem(80).isChecked() ||
                options.findItem(81) == null || options.findItem(81).isEnabled()) return false;

            long time = SystemClock.uptimeMillis();
            activity.dispatchKeyEvent(new KeyEvent(time, time, KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_PAGE_DOWN,
                    0, KeyEvent.META_CTRL_ON, 0, 0));
            int[] origin = new int[2];
            activity.frame().getLocationInWindow(origin);
            for (int action : new int[]{MotionEvent.ACTION_DOWN, MotionEvent.ACTION_POINTER_DOWN | (1 << MotionEvent.ACTION_POINTER_INDEX_SHIFT),
                                        MotionEvent.ACTION_MOVE, MotionEvent.ACTION_POINTER_UP | (1 << MotionEvent.ACTION_POINTER_INDEX_SHIFT),
                                        MotionEvent.ACTION_UP}) {
                int count = action == MotionEvent.ACTION_DOWN || action == MotionEvent.ACTION_UP ? 1 : 2;
                MotionEvent.PointerProperties[] ids = new MotionEvent.PointerProperties[count];
                MotionEvent.PointerCoords[] xy = new MotionEvent.PointerCoords[count];
                for (int i = 0; i < count; i++) {
                    ids[i] = new MotionEvent.PointerProperties(); ids[i].id = 4+i; ids[i].toolType = MotionEvent.TOOL_TYPE_FINGER;
                    xy[i] = new MotionEvent.PointerCoords();
                    xy[i].x = origin[0] + 35+i*20; xy[i].y = origin[1] + 42; xy[i].pressure = 1;
                }
                MotionEvent event = MotionEvent.obtain(time, SystemClock.uptimeMillis(), action, count, ids, xy,
                        0, 0, 1, 1, 1, 0, InputDevice.SOURCE_TOUCHSCREEN, 0);
                try { activity.dispatchTouchEvent(event); } finally { event.recycle(); }
            }
            return true;
        });
    }
}
