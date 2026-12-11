package dev.btrc.theme;

import android.content.Context;
import android.content.res.Configuration;
import android.os.Build;
import android.view.accessibility.AccessibilityManager;
import java.lang.reflect.Method;
import java.util.concurrent.Executor;
import java.util.function.Consumer;

/**
 * The Android half of Library.UI.Theme's appearance monitor. The host activity installs it and
 * passes it every configuration change. It keeps the latest configuration for the program's
 * readings and counts the changes, with Android 16's high-contrast text notices, for the
 * program's poll to find. The activity must declare uiMode in android:configChanges, or Android
 * restarts it for a night-mode switch instead of reporting one.
 */
public final class Appearance {
    private static volatile Context context;
    private static volatile Configuration configuration;
    private static volatile boolean installed;
    private static Consumer<Boolean> contrastListener;

    private Appearance() {
    }

    public static void install(Context owner) {
        context = owner.getApplicationContext();
        configuration = new Configuration(owner.getResources().getConfiguration());
        try {
            nativeInstall();
        } catch (UnsatisfiedLinkError absent) {
            // The activity can host a program that doesn't import Library.UI.Theme.
            return;
        }
        installed = true;
        watchContrast();
    }

    /** Called by the activity's onConfigurationChanged. */
    public static void configurationChanged(Configuration changed) {
        configuration = new Configuration(changed);
        changed();
    }

    private static void changed() {
        if (installed) nativeChanged();
    }

    private static native void nativeInstall();

    private static native void nativeChanged();

    /** Night mode is on in the latest configuration. */
    static boolean dark() {
        Configuration latest = configuration;
        return latest != null && (latest.uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
    }

    /** The Material You accent (system_accent1_500) as 0xRRGGBBAA; 0 before Android 12, which has none. */
    static int accent() {
        Context owner = context;
        if (owner == null || Build.VERSION.SDK_INT < 31) return 0;
        int color = owner.getColor(android.R.color.system_accent1_500);
        return (color << 8) | 0xFF;
    }

    /** High-contrast text is on: public from Android 16, a hidden method before it. */
    static boolean highContrast() {
        AccessibilityManager manager = accessibility();
        if (manager == null) return false;
        for (String name : new String[] {"isHighContrastTextEnabled", "isHighTextContrastEnabled"}) {
            try {
                Method method = AccessibilityManager.class.getMethod(name);
                return Boolean.TRUE.equals(method.invoke(manager));
            } catch (ReflectiveOperationException | RuntimeException absent) {
                // Try the older name; a device with neither reports none.
            }
        }
        return false;
    }

    private static AccessibilityManager accessibility() {
        Context owner = context;
        return owner == null ? null : (AccessibilityManager)owner.getSystemService(Context.ACCESSIBILITY_SERVICE);
    }

    /** Android 16 tells listeners when high-contrast text changes; older systems say nothing. */
    private static synchronized void watchContrast() {
        AccessibilityManager manager = accessibility();
        Context owner = context;
        if (manager == null || owner == null || contrastListener != null) return;
        Consumer<Boolean> listener = new Consumer<Boolean>() {
            @Override
            public void accept(Boolean enabled) {
                changed();
            }
        };
        try {
            Method add = AccessibilityManager.class.getMethod(
                    "addHighContrastTextStateChangeListener", Executor.class, Consumer.class);
            add.invoke(manager, owner.getMainExecutor(), listener);
            contrastListener = listener;
        } catch (ReflectiveOperationException | RuntimeException absent) {
            // Before Android 16 a change is seen with the next reading.
        }
    }
}
