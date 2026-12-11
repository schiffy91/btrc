package dev.btrc.power;

import android.Manifest;
import android.app.Activity;
import android.app.Application;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.os.BatteryManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.view.WindowManager;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;

/** The Java half of Library.System.Power on Android (Power.c is the other).
 *
 * A display lock is the keep-screen-on flag on the windows of the app's
 * activities, a system lock is a partial wake lock from PowerManager, the
 * battery is read from the sticky ACTION_BATTERY_CHANGED broadcast, and events
 * come from a broadcast receiver. All of these need the application's Context,
 * which native code cannot reach by itself: the host installs this class. */
public final class SystemPower {
    private static final Object state = new Object();
    private static final Handler main = new Handler(Looper.getMainLooper());
    private static final ArrayList<Activity> activities = new ArrayList<>();
    private static final Receiver receiver = new Receiver();
    private static Context application;
    private static int screenHolders;
    private static int watchers;
    private static int percent = -1;

    private SystemPower() {}

    /** Call from the host's activity, on the main thread, after loading the BTRC library. */
    public static void install(Context context) {
        synchronized (state) {
            if (application == null) {
                Context whole = context.getApplicationContext();
                application = whole != null ? whole : context;
                if (application instanceof Application) {
                    ((Application) application).registerActivityLifecycleCallbacks(new Activities());
                }
            }
            /* An activity that installs from its own onCreate was created before the callbacks were registered. */
            if (context instanceof Activity && !activities.contains(context)) {
                activities.add((Activity) context);
            }
        }
        try {
            nativeInstall();
        } catch (UnsatisfiedLinkError absent) {
            // The activity also hosts programs built without Library.System.Power.
        }
    }

    private static native void nativeInstall();

    private static native void nativeEvent(int kind, int percent);

    private static byte[] text(String message) {
        return message.getBytes(StandardCharsets.UTF_8);
    }

    /* --- The display --- */

    /** Whether there is an activity whose window can keep the screen on. */
    static boolean canHoldScreen() {
        synchronized (state) {
            return application != null && !activities.isEmpty();
        }
    }

    static boolean holdScreen() {
        synchronized (state) {
            if (application == null || activities.isEmpty()) {
                return false;
            }
            screenHolders++;
        }
        main.post(SystemPower::applyScreen);
        return true;
    }

    static void dropScreen() {
        synchronized (state) {
            if (screenHolders <= 0) {
                return;
            }
            screenHolders--;
        }
        main.post(SystemPower::applyScreen);
    }

    /* Main thread: a window's flags belong to it. */
    private static void applyScreen() {
        boolean on;
        Activity[] all;
        synchronized (state) {
            on = screenHolders > 0;
            all = activities.toArray(new Activity[0]);
        }
        for (Activity activity : all) {
            applyScreen(activity, on);
        }
    }

    private static void applyScreen(Activity activity, boolean on) {
        if (on) {
            activity.getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        } else {
            activity.getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        }
    }

    /* An activity made while a lock is held, such as after a rotation, keeps the screen on too. */
    private static final class Activities implements Application.ActivityLifecycleCallbacks {
        @Override
        public void onActivityCreated(Activity activity, Bundle saved) {
            boolean on;
            synchronized (state) {
                if (!activities.contains(activity)) {
                    activities.add(activity);
                }
                on = screenHolders > 0;
            }
            if (on) {
                applyScreen(activity, true);
            }
        }

        @Override
        public void onActivityDestroyed(Activity activity) {
            synchronized (state) {
                activities.remove(activity);
            }
        }

        @Override
        public void onActivityStarted(Activity activity) {}

        @Override
        public void onActivityResumed(Activity activity) {}

        @Override
        public void onActivityPaused(Activity activity) {}

        @Override
        public void onActivityStopped(Activity activity) {}

        @Override
        public void onActivitySaveInstanceState(Activity activity, Bundle saved) {}
    }

    /* --- The system --- */

    static boolean installed() {
        synchronized (state) {
            return application != null;
        }
    }

    /** Takes a partial wake lock into held[0]. Returns null, or why not as UTF-8. */
    static byte[] holdSystem(byte[] reason, Object[] held) {
        Context context;
        synchronized (state) {
            context = application;
        }
        if (context == null) {
            return text("the app has not installed dev.btrc.power.SystemPower");
        }
        if (context.checkSelfPermission(Manifest.permission.WAKE_LOCK) != PackageManager.PERMISSION_GRANTED) {
            return text("the app's manifest does not request android.permission.WAKE_LOCK");
        }
        try {
            PowerManager manager = (PowerManager) context.getSystemService(Context.POWER_SERVICE);
            /* `adb shell dumpsys power` lists the lock under this tag. */
            String tag = context.getPackageName() + ":" + new String(reason, StandardCharsets.UTF_8);
            PowerManager.WakeLock lock = manager.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, tag);
            lock.setReferenceCounted(false);
            lock.acquire();
            held[0] = lock;
            return null;
        } catch (RuntimeException refused) {
            return text(refused.toString());
        }
    }

    static void dropSystem(Object held) {
        PowerManager.WakeLock lock = (PowerManager.WakeLock) held;
        if (lock.isHeld()) {
            lock.release();
        }
    }

    /* --- The battery --- */

    /* The last battery broadcast, which the system keeps; null when there is none. */
    private static Intent battery(Context context) {
        return context.registerReceiver(null, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
    }

    private static int percentOf(Intent status) {
        if (status == null || !status.getBooleanExtra(BatteryManager.EXTRA_PRESENT, true)) {
            return -1;
        }
        int level = status.getIntExtra(BatteryManager.EXTRA_LEVEL, -1);
        int scale = status.getIntExtra(BatteryManager.EXTRA_SCALE, -1);
        if (level < 0 || scale <= 0) {
            return -1;
        }
        return (int) Math.min(100L, (level * 100L + scale / 2) / scale);
    }

    /** 0 unknown, 1 external power, 2 the battery. */
    static int source() {
        Context context;
        synchronized (state) {
            context = application;
        }
        Intent status = context == null ? null : battery(context);
        int plugged = status == null ? -1 : status.getIntExtra(BatteryManager.EXTRA_PLUGGED, -1);
        if (plugged < 0) {
            return 0;
        }
        return plugged == 0 ? 2 : 1;
    }

    /** The charge, 0 to 100; -1 when the device has no battery or does not tell. */
    static int percent() {
        Context context;
        synchronized (state) {
            context = application;
        }
        return context == null ? -1 : percentOf(battery(context));
    }

    /* --- Events --- */

    /** Starts the receiver for the first monitor. False when nothing is installed. */
    static boolean watch() {
        synchronized (state) {
            if (application == null) {
                return false;
            }
            watchers++;
            if (watchers > 1) {
                return true;
            }
            percent = percentOf(battery(application));
            IntentFilter filter = new IntentFilter();
            filter.addAction(Intent.ACTION_BATTERY_CHANGED);
            filter.addAction(Intent.ACTION_POWER_CONNECTED);
            filter.addAction(Intent.ACTION_POWER_DISCONNECTED);
            filter.addAction(Intent.ACTION_SCREEN_ON);
            filter.addAction(Intent.ACTION_SCREEN_OFF);
            /* The system's own broadcasts reach a receiver that is not exported. */
            if (Build.VERSION.SDK_INT >= 33) {
                application.registerReceiver(receiver, filter, Context.RECEIVER_NOT_EXPORTED);
            } else {
                application.registerReceiver(receiver, filter);
            }
            return true;
        }
    }

    /** Stops the receiver with the last monitor. */
    static void unwatch() {
        synchronized (state) {
            if (watchers <= 0) {
                return;
            }
            watchers--;
            if (watchers == 0) {
                application.unregisterReceiver(receiver);
            }
        }
    }

    /* The kinds are PowerEventKind's values in Power.btrc. */
    private static final class Receiver extends BroadcastReceiver {
        @Override
        public void onReceive(Context context, Intent intent) {
            String action = intent.getAction();
            int charge;
            boolean chargeChanged = false;
            synchronized (state) {
                if (Intent.ACTION_BATTERY_CHANGED.equals(action)) {
                    int now = percentOf(intent);
                    chargeChanged = now != percent && now >= 0;
                    percent = now;
                }
                charge = percent;
            }
            if (Intent.ACTION_SCREEN_OFF.equals(action)) {
                nativeEvent(2, charge);
            } else if (Intent.ACTION_SCREEN_ON.equals(action)) {
                nativeEvent(3, charge);
            } else if (Intent.ACTION_POWER_DISCONNECTED.equals(action)) {
                nativeEvent(6, charge);
            } else if (Intent.ACTION_POWER_CONNECTED.equals(action)) {
                nativeEvent(7, charge);
            } else if (chargeChanged) {
                nativeEvent(8, charge);
            }
        }
    }
}
