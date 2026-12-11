package dev.btrc.media;

import android.content.Context;
import android.content.pm.PackageManager;
import android.media.midi.MidiDevice;
import android.media.midi.MidiDeviceInfo;
import android.media.midi.MidiManager;
import android.os.Bundle;
import android.os.Handler;
import android.os.HandlerThread;
import java.io.IOException;
import java.util.ArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/**
 * The MidiManager half of Library.Media.MIDI. It lists the devices, opens one for the native AMidi
 * code and reports devices arriving and leaving. The host activity installs it.
 */
public final class MidiBridge {
    private static volatile Context context;
    private static HandlerThread thread;
    private static Handler handler;
    private static MidiManager.DeviceCallback callback;

    private MidiBridge() {
    }

    public static void install(Context owner) {
        context = owner.getApplicationContext();
        try {
            nativeInstall();
        } catch (UnsatisfiedLinkError absent) {
            // The activity can host a program that doesn't import Library.Media.MIDI.
        }
    }

    private static native void nativeInstall();

    private static native void nativeChanged();

    private static MidiManager manager() {
        Context owner = context;
        if (owner == null || !owner.getPackageManager().hasSystemFeature(PackageManager.FEATURE_MIDI)) return null;
        return (MidiManager)owner.getSystemService(Context.MIDI_SERVICE);
    }

    /** The service answers on this thread, so a caller on the main thread can wait for it. */
    private static synchronized Handler handler() {
        if (thread == null) {
            thread = new HandlerThread("btrc MIDI");
            thread.start();
            handler = new Handler(thread.getLooper());
        }
        return handler;
    }

    /** Starts device notifications. False when the device has no MIDI service. */
    @SuppressWarnings("deprecation") // The Handler form serves API 29 to 32 as well.
    private static synchronized boolean start() {
        MidiManager midi = manager();
        if (midi == null) return false;
        if (callback == null) {
            callback = new MidiManager.DeviceCallback() {
                @Override
                public void onDeviceAdded(MidiDeviceInfo device) {
                    nativeChanged();
                }

                @Override
                public void onDeviceRemoved(MidiDeviceInfo device) {
                    nativeChanged();
                }
            };
            midi.registerDeviceCallback(callback, handler());
        }
        return true;
    }

    private static synchronized void stop() {
        MidiManager midi = manager();
        if (midi != null && callback != null) midi.unregisterDeviceCallback(callback);
        callback = null;
        if (thread != null) {
            thread.quitSafely();
            thread = null;
            handler = null;
        }
    }

    private static String text(Bundle properties, String key) {
        String value = properties == null ? null : properties.getString(key);
        return value == null ? "" : value;
    }

    /** Five strings for each port: its id, name and maker, "in" or "out", and "1" when virtual. */
    @SuppressWarnings("deprecation") // getDevices() serves API 29 to 32 as well.
    private static String[] list() {
        MidiManager midi = manager();
        if (midi == null) return null;
        ArrayList<String> rows = new ArrayList<>();
        for (MidiDeviceInfo device : midi.getDevices()) {
            Bundle properties = device.getProperties();
            String name = text(properties, MidiDeviceInfo.PROPERTY_NAME);
            if (name.isEmpty()) name = text(properties, MidiDeviceInfo.PROPERTY_PRODUCT);
            String maker = text(properties, MidiDeviceInfo.PROPERTY_MANUFACTURER);
            for (MidiDeviceInfo.PortInfo port : device.getPorts()) {
                // A device's output port is the one a program reads.
                boolean input = port.getType() == MidiDeviceInfo.PortInfo.TYPE_OUTPUT;
                String label = port.getName();
                rows.add("android:" + device.getId() + (input ? ":in:" : ":out:") + port.getPortNumber());
                rows.add(label == null || label.isEmpty() ? name : name + " " + label);
                rows.add(maker);
                rows.add(input ? "in" : "out");
                rows.add(device.getType() == MidiDeviceInfo.TYPE_VIRTUAL ? "1" : "0");
            }
        }
        return rows.toArray(new String[0]);
    }

    /** Opens the device with this id, waiting up to five seconds for the service. Null when it cannot. */
    @SuppressWarnings("deprecation") // getDevices() serves API 29 to 32 as well.
    private static MidiDevice open(int id) {
        MidiManager midi = manager();
        if (midi == null) return null;
        for (MidiDeviceInfo device : midi.getDevices()) {
            if (device.getId() != id) continue;
            final MidiDevice[] opened = new MidiDevice[1];
            final boolean[] abandoned = new boolean[1];
            final CountDownLatch answered = new CountDownLatch(1);
            midi.openDevice(device, new MidiManager.OnDeviceOpenedListener() {
                @Override
                public void onDeviceOpened(MidiDevice result) {
                    synchronized (opened) {
                        if (abandoned[0]) {
                            if (result != null) close(result);
                        } else {
                            opened[0] = result;
                        }
                    }
                    answered.countDown();
                }
            }, handler());
            boolean inTime = false;
            try {
                inTime = answered.await(5, TimeUnit.SECONDS);
            } catch (InterruptedException interrupted) {
                Thread.currentThread().interrupt();
            }
            synchronized (opened) {
                if (!inTime && opened[0] == null) abandoned[0] = true;
                return opened[0];
            }
        }
        return null;
    }

    private static void close(MidiDevice device) {
        try {
            device.close();
        } catch (IOException ignored) {
            // Nothing is left to release.
        }
    }
}
