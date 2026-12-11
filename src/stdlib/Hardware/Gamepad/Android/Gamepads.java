package dev.btrc.hardware;

import android.content.Context;
import android.hardware.BatteryState;
import android.hardware.input.InputManager;
import android.os.BatteryManager;
import android.os.Build;
import android.os.CombinedVibration;
import android.os.Handler;
import android.os.Looper;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.os.VibratorManager;
import android.view.InputDevice;
import android.view.KeyEvent;
import android.view.MotionEvent;

/**
 * The game controllers Android lists, for the program's GamepadHub. The host
 * activity calls install once and passes every key and joystick event to key
 * and motion. While a hub is open those two take a pad's events and return
 * true, so the activity does not also act on them: an unhandled B button
 * would otherwise become Back.
 */
public final class Gamepads implements InputManager.InputDeviceListener {
    /* GamepadButton numbers, in the order of KEYS. */
    private static final int[] KEYS = {
        KeyEvent.KEYCODE_BUTTON_A, KeyEvent.KEYCODE_BUTTON_B, KeyEvent.KEYCODE_BUTTON_X, KeyEvent.KEYCODE_BUTTON_Y,
        KeyEvent.KEYCODE_BUTTON_L1, KeyEvent.KEYCODE_BUTTON_R1, KeyEvent.KEYCODE_BUTTON_L2, KeyEvent.KEYCODE_BUTTON_R2,
        KeyEvent.KEYCODE_BUTTON_SELECT, KeyEvent.KEYCODE_BUTTON_START, KeyEvent.KEYCODE_BUTTON_MODE,
        KeyEvent.KEYCODE_BUTTON_THUMBL, KeyEvent.KEYCODE_BUTTON_THUMBR,
        KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_DPAD_DOWN, KeyEvent.KEYCODE_DPAD_LEFT, KeyEvent.KEYCODE_DPAD_RIGHT,
        KeyEvent.KEYCODE_MEDIA_RECORD,
    };
    private static final int LEFT_TRIGGER = 6;
    private static final int RIGHT_TRIGGER = 7;
    private static final int DPAD_UP = 13;
    private static final Gamepads listener = new Gamepads();
    private static volatile Context context;
    private static volatile boolean watching;

    private Gamepads() {}

    public static void install(Context owner) {
        context = owner.getApplicationContext();
        try {
            nativeInstall();
        } catch (UnsatisfiedLinkError absent) {
            // The activity can host a program that doesn't import Gamepad.
        }
    }

    private static native void nativeInstall();
    private static native void nativeAttach(int device, String name, int vendor, int product, long controls, int axes, boolean rumble);
    private static native void nativeDetach(int device);
    private static native void nativeButton(int device, int button, boolean down);
    private static native void nativeAxes(int device, float leftX, float leftY, float rightX, float rightY,
            float leftTrigger, float rightTrigger, float hatX, float hatY);

    private static InputManager manager() {
        Context owner = context;
        return owner == null ? null : (InputManager)owner.getSystemService(Context.INPUT_SERVICE);
    }

    private static boolean isPad(InputDevice device) {
        if (device == null || device.isVirtual()) return false;
        int sources = device.getSources();
        return (sources & InputDevice.SOURCE_GAMEPAD) == InputDevice.SOURCE_GAMEPAD
                || (sources & InputDevice.SOURCE_JOYSTICK) == InputDevice.SOURCE_JOYSTICK;
    }

    private static int button(int keyCode) {
        for (int index = 0; index < KEYS.length; index++) {
            if (KEYS[index] == keyCode) return index;
        }
        return -1;
    }

    private static boolean hasAxis(InputDevice device, int axis) {
        return device.getMotionRange(axis, InputDevice.SOURCE_JOYSTICK) != null;
    }

    /* InputDevice.getVibrator is the only way to a pad's motor before Android 12. */
    @SuppressWarnings("deprecation")
    private static boolean hasVibrator(InputDevice device) {
        if (Build.VERSION.SDK_INT >= 31) return Motors.present(device);
        Vibrator vibrator = device.getVibrator();
        return vibrator != null && vibrator.hasVibrator();
    }

    private static void attach(InputDevice device) {
        if (!isPad(device)) return;
        boolean[] keys = device.hasKeys(KEYS);
        long controls = 0;
        for (int index = 0; index < KEYS.length; index++) {
            if (keys[index]) controls |= 1L << index;
        }
        boolean leftTrigger = hasAxis(device, MotionEvent.AXIS_LTRIGGER) || hasAxis(device, MotionEvent.AXIS_BRAKE);
        boolean rightTrigger = hasAxis(device, MotionEvent.AXIS_RTRIGGER) || hasAxis(device, MotionEvent.AXIS_GAS);
        int axes = 0;
        if (hasAxis(device, MotionEvent.AXIS_X)) axes |= 1;
        if (hasAxis(device, MotionEvent.AXIS_Y)) axes |= 2;
        if (hasAxis(device, MotionEvent.AXIS_Z)) axes |= 4;
        if (hasAxis(device, MotionEvent.AXIS_RZ)) axes |= 8;
        if (leftTrigger) axes |= 16;
        if (rightTrigger) axes |= 32;
        if (leftTrigger) controls |= 1L << LEFT_TRIGGER;
        if (rightTrigger) controls |= 1L << RIGHT_TRIGGER;
        if (hasAxis(device, MotionEvent.AXIS_HAT_X) && hasAxis(device, MotionEvent.AXIS_HAT_Y)) controls |= 15L << DPAD_UP;
        nativeAttach(device.getId(), device.getName(), device.getVendorId(), device.getProductId(), controls, axes,
                hasVibrator(device));
    }

    /* Called by the native side when the first hub opens. */
    private static boolean start() {
        InputManager input = manager();
        if (input == null) return false;
        input.registerInputDeviceListener(listener, new Handler(Looper.getMainLooper()));
        watching = true;
        for (int id : input.getInputDeviceIds()) attach(input.getInputDevice(id));
        return true;
    }

    /* Called by the native side when the last hub closes. */
    private static void stop() {
        watching = false;
        InputManager input = manager();
        if (input != null) input.unregisterInputDeviceListener(listener);
    }

    @Override
    public void onInputDeviceAdded(int id) {
        if (watching) attach(InputDevice.getDevice(id));
    }

    @Override
    public void onInputDeviceRemoved(int id) {
        if (watching) nativeDetach(id);
    }

    /* A device can gain its joystick source after it is added. */
    @Override
    public void onInputDeviceChanged(int id) {
        if (watching) attach(InputDevice.getDevice(id));
    }

    /** Takes a key event from the host activity; true when it was a pad's button and a hub is open. */
    public static boolean key(KeyEvent event) {
        if (!watching || !isPad(event.getDevice())) return false;
        int button = button(event.getKeyCode());
        if (button < 0) return false;
        if (event.getAction() == KeyEvent.ACTION_DOWN) {
            if (event.getRepeatCount() == 0) nativeButton(event.getDeviceId(), button, true);
        } else if (event.getAction() == KeyEvent.ACTION_UP) {
            nativeButton(event.getDeviceId(), button, false);
        }
        return true;
    }

    private static float centred(MotionEvent event, InputDevice device, int axis) {
        InputDevice.MotionRange range = device.getMotionRange(axis, event.getSource());
        float value = event.getAxisValue(axis);
        return range == null || Math.abs(value) <= range.getFlat() ? 0 : value;
    }

    /** Takes a generic motion event from the host activity; true when it was a pad's sticks and a hub is open. */
    public static boolean motion(MotionEvent event) {
        if (!watching || event.getAction() != MotionEvent.ACTION_MOVE
                || (event.getSource() & InputDevice.SOURCE_JOYSTICK) != InputDevice.SOURCE_JOYSTICK) return false;
        InputDevice device = event.getDevice();
        if (!isPad(device)) return false;
        /* Android's stick y grows downward; the hub's grows upward. */
        nativeAxes(event.getDeviceId(),
                centred(event, device, MotionEvent.AXIS_X), -centred(event, device, MotionEvent.AXIS_Y),
                centred(event, device, MotionEvent.AXIS_Z), -centred(event, device, MotionEvent.AXIS_RZ),
                Math.max(event.getAxisValue(MotionEvent.AXIS_LTRIGGER), event.getAxisValue(MotionEvent.AXIS_BRAKE)),
                Math.max(event.getAxisValue(MotionEvent.AXIS_RTRIGGER), event.getAxisValue(MotionEvent.AXIS_GAS)),
                event.getAxisValue(MotionEvent.AXIS_HAT_X), event.getAxisValue(MotionEvent.AXIS_HAT_Y));
        return true;
    }

    /* Strengths are 0 to 255. Zero strengths or a zero duration stop the motors. */
    @SuppressWarnings("deprecation")
    private static boolean rumble(int id, int low, int high, int milliseconds) {
        InputDevice device = InputDevice.getDevice(id);
        if (device == null) return false;
        boolean stop = milliseconds <= 0 || (low <= 0 && high <= 0);
        if (Build.VERSION.SDK_INT >= 31) return Motors.run(device, low, high, milliseconds, stop);
        Vibrator vibrator = device.getVibrator();
        if (vibrator == null || !vibrator.hasVibrator()) return false;
        if (stop) {
            vibrator.cancel();
        } else {
            vibrator.vibrate(VibrationEffect.createOneShot(milliseconds, Math.min(255, Math.max(low, high))));
        }
        return true;
    }

    /* The charge in percent in the low byte and a GamepadBatteryStatus above it; -1 when Android tells none. */
    private static int battery(int id) {
        InputDevice device = InputDevice.getDevice(id);
        return device == null || Build.VERSION.SDK_INT < 31 ? -1 : Motors.battery(device);
    }

    /* What needs Android 12, kept in a class of its own so older systems never load it. */
    private static final class Motors {
        static boolean present(InputDevice device) {
            return device.getVibratorManager().getVibratorIds().length > 0;
        }

        static boolean run(InputDevice device, int low, int high, int milliseconds, boolean stop) {
            VibratorManager motors = device.getVibratorManager();
            int[] ids = motors.getVibratorIds();
            if (ids.length == 0) return false;
            if (stop) {
                motors.cancel();
                return true;
            }
            if (ids.length >= 2) {
                /* A pad with two motors lists the heavy one first. */
                CombinedVibration.ParallelCombination both = CombinedVibration.startParallel();
                if (low > 0) both.addVibrator(ids[0], VibrationEffect.createOneShot(milliseconds, Math.min(255, low)));
                if (high > 0) both.addVibrator(ids[1], VibrationEffect.createOneShot(milliseconds, Math.min(255, high)));
                motors.vibrate(both.combine());
            } else {
                motors.vibrate(CombinedVibration.createParallel(
                        VibrationEffect.createOneShot(milliseconds, Math.min(255, Math.max(low, high)))));
            }
            return true;
        }

        static int battery(InputDevice device) {
            BatteryState state = device.getBatteryState();
            float capacity = state.getCapacity();
            if (!state.isPresent() || Float.isNaN(capacity)) return -1;
            int status = state.getStatus();
            int reading = status == BatteryManager.BATTERY_STATUS_CHARGING ? 2
                    : (status == BatteryManager.BATTERY_STATUS_FULL ? 3
                    : (status == BatteryManager.BATTERY_STATUS_DISCHARGING || status == BatteryManager.BATTERY_STATUS_NOT_CHARGING ? 1 : 0));
            return Math.max(0, Math.min(100, Math.round(capacity * 100))) | (reading << 8);
        }
    }
}
