package dev.btrc.hardware;

import android.app.PendingIntent;
import android.content.Context;
import android.content.pm.PackageManager;
import android.hardware.usb.*;
import android.os.Build;
import java.nio.ByteBuffer;
import java.util.HashMap;
import java.util.concurrent.TimeoutException;

/** A claimed USB connection. The host activity owns permission requests and their receivers. */
public final class USBHost {
    private static volatile Context context;
    private final UsbDevice device;
    private final UsbDeviceConnection connection;
    private final HashMap<Integer, UsbInterface> claimed = new HashMap<>();

    private USBHost(UsbDevice device, UsbDeviceConnection connection) {
        this.device = device;
        this.connection = connection;
    }

    public static void install(Context owner) {
        context = owner.getApplicationContext();
        try {
            nativeInstall();
        } catch (UnsatisfiedLinkError absent) {
            // The activity can host a program that doesn't import USBHost.
        }
    }

    private static native void nativeInstall();

    private static UsbManager manager() {
        Context owner = context;
        return owner == null ? null : (UsbManager)owner.getSystemService(Context.USB_SERVICE);
    }

    private static boolean available() {
        Context owner = context;
        return owner != null && owner.getPackageManager().hasSystemFeature(PackageManager.FEATURE_USB_HOST);
    }

    private static String find(int vendor, int product) {
        UsbManager usb = manager();
        if (usb == null) return null;
        String first = null;
        for (UsbDevice device : usb.getDeviceList().values()) {
            String name = device.getDeviceName();
            if (device.getVendorId() == vendor && device.getProductId() == product
                    && (first == null || first.compareTo(name) > 0)) first = name;
        }
        return first;
    }

    /** Returns false when no matching device is attached. Inspect EXTRA_PERMISSION_GRANTED in the receiver. */
    public static boolean requestPermission(int vendor, int product, PendingIntent result) {
        UsbManager usb = manager();
        String name = find(vendor, product);
        UsbDevice device = name == null || usb == null ? null : usb.getDeviceList().get(name);
        if (device == null) return false;
        usb.requestPermission(device, result);
        return true;
    }

    private static USBHost open(String location) {
        UsbManager usb = manager();
        UsbDevice device = usb == null ? null : usb.getDeviceList().get(location);
        if (device == null || !usb.hasPermission(device)) return null;
        UsbDeviceConnection connection = usb.openDevice(device);
        return connection == null ? null : new USBHost(device, connection);
    }

    private synchronized boolean claim(int number) {
        if (claimed.containsKey(number)) return false;
        for (int n = 0; n < device.getInterfaceCount(); ++n) {
            UsbInterface iface = device.getInterface(n);
            if (iface.getId() == number && iface.getAlternateSetting() == 0) {
                if (!connection.claimInterface(iface, true)) return false;
                claimed.put(number, iface);
                return true;
            }
        }
        return false;
    }

    private synchronized boolean unclaim(int number) {
        UsbInterface iface = claimed.get(number);
        if (iface == null || !connection.releaseInterface(iface)) return false;
        claimed.remove(number);
        return true;
    }

    private synchronized void close() {
        connection.close();
        claimed.clear();
    }

    private synchronized int control(int type, int request, int value, int index, byte[] buffer, int timeout) {
        return connection.controlTransfer(type, request, value, index, buffer, buffer.length, timeout);
    }

    private synchronized int transfer(int address, byte[] buffer, int timeout) {
        for (UsbInterface iface : claimed.values()) {
            for (int n = 0; n < iface.getEndpointCount(); ++n) {
                UsbEndpoint ep = iface.getEndpoint(n);
                if (ep.getAddress() != address) continue;
                if (ep.getType() == UsbConstants.USB_ENDPOINT_XFER_BULK)
                    return connection.bulkTransfer(ep, buffer, buffer.length, timeout);
                if (ep.getType() == UsbConstants.USB_ENDPOINT_XFER_INT) return interrupt(ep, buffer, timeout);
                return -22;
            }
        }
        return -2;
    }

    @SuppressWarnings("deprecation") // queue(buffer, length) supports Android 7 as well.
    private int interrupt(UsbEndpoint ep, byte[] bytes, int timeout) {
        boolean input = ep.getDirection() == UsbConstants.USB_DIR_IN;
        ByteBuffer buffer = ByteBuffer.allocateDirect(bytes.length);
        if (!input) { buffer.put(bytes); buffer.flip(); }
        UsbRequest request = new UsbRequest();
        try {
            if (!request.initialize(connection, ep) || !request.queue(buffer, bytes.length)) return -5;
            boolean expired = false;
            UsbRequest completed;
            if (timeout == 0) {
                completed = connection.requestWait();
            } else if (Build.VERSION.SDK_INT >= 26) {
                try {
                    completed = connection.requestWait(timeout);
                } catch (TimeoutException elapsed) {
                    request.cancel();
                    connection.requestWait();
                    return -110;
                }
            } else {
                /* requestWait(long) arrived in API 26. Cancel from a timer
                 * and reap before another request can use the connection. */
                java.util.concurrent.atomic.AtomicBoolean deadline = new java.util.concurrent.atomic.AtomicBoolean();
                java.util.Timer timer = new java.util.Timer(true);
                java.util.TimerTask alarm = new java.util.TimerTask() {
                    public void run() {
                        synchronized (deadline) {
                            if (deadline.get()) return;
                            deadline.set(true);
                            request.cancel();
                        }
                    }
                };
                try {
                    timer.schedule(alarm, timeout);
                    completed = connection.requestWait();
                } finally {
                    synchronized (deadline) {
                        expired = deadline.getAndSet(true);
                    }
                    timer.cancel();
                }
            }
            if (expired) return -110;
            if (completed != request) return -5;
            int count = buffer.position();
            if (input) { buffer.flip(); buffer.get(bytes, 0, count); }
            return count;
        } finally {
            request.close();
        }
    }
}
