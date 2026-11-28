package dev.btrc.hardware;

import android.bluetooth.*;
import android.os.Build;
import android.os.ParcelFileDescriptor;
import android.system.Os;
import android.system.OsConstants;
import java.io.*;
import java.util.concurrent.*;

public final class BluetoothLE {
    private final BluetoothServerSocket server;
    private final BluetoothSocket socket;
    private ParcelFileDescriptor app;
    private ParcelFileDescriptor pump;
    private boolean closed;

    static void install() {
        try { nativeInstall(); } catch (UnsatisfiedLinkError absent) {
            // Native LE support is linked only when the program imports it.
        }
    }
    private static native void nativeInstall();

    private BluetoothLE(BluetoothServerSocket server) { this.server = server; this.socket = null; }

    private BluetoothLE(BluetoothSocket socket) throws IOException {
        this.socket = socket; this.server = null;
        try {
            ParcelFileDescriptor[] pair = ParcelFileDescriptor.createSocketPair();
            app = pair[0]; pump = pair[1];
            start("btrc LE input", () -> {
                try {
                    copy(socket.getInputStream(), new FileOutputStream(pump.getFileDescriptor()), socket.getMaxReceivePacketSize());
                    Os.shutdown(pump.getFileDescriptor(), OsConstants.SHUT_WR);
                } catch (Exception failed) { close(); }
            });
            start("btrc LE output", () -> {
                try {
                    copy(new FileInputStream(pump.getFileDescriptor()), socket.getOutputStream(), socket.getMaxTransmitPacketSize());
                } catch (Exception failed) {
                    // Closing the socket and the pump wakes a blocked peer.
                } finally { close(); }
            });
        } catch (IOException | RuntimeException failure) { close(); throw failure; }
    }

    private static void start(String name, Runnable run) {
        Thread thread = new Thread(run, name);
        thread.setDaemon(true);
        thread.start();
    }

    private static void copy(InputStream in, OutputStream out, int mtu) throws IOException {
        byte[] bytes = new byte[Math.max(1, Math.min(65535, mtu))];
        for (;;) {
            int count = in.read(bytes);
            if (count < 0) return;
            if (count > 0) out.write(bytes, 0, count);
        }
    }

    private static boolean available() {
        return Build.VERSION.SDK_INT >= 29 && BluetoothRadio.lowEnergyAvailable() && BluetoothRadio.adapter() != null;
    }

    private static BluetoothLE connect(String peer, int psm, boolean secure, int timeout) throws Exception {
        BluetoothAdapter adapter = BluetoothRadio.adapter();
        if (Build.VERSION.SDK_INT < 29 || adapter == null) return null;
        BluetoothDevice remote = adapter.getRemoteDevice(peer);
        BluetoothSocket socket = secure ? remote.createL2capChannel(psm) : remote.createInsecureL2capChannel(psm);
        FutureTask<Void> connected = new FutureTask<>(() -> { socket.connect(); return null; });
        start("btrc LE connect", connected);
        try {
            connected.get(timeout, TimeUnit.MILLISECONDS);
            return new BluetoothLE(socket);
        } catch (Exception failure) {
            socket.close();
            connected.cancel(true);
            throw failure;
        }
    }

    private static BluetoothLE listen(boolean secure) throws IOException {
        BluetoothAdapter adapter = BluetoothRadio.adapter();
        if (Build.VERSION.SDK_INT < 29 || adapter == null) return null;
        return new BluetoothLE(secure ? adapter.listenUsingL2capChannel() : adapter.listenUsingInsecureL2capChannel());
    }

    private int psm() { return server.getPsm(); }
    private String peer() { return socket.getRemoteDevice().getAddress(); }

    private BluetoothLE accept(int timeout) throws IOException {
        BluetoothSocket client = server.accept(Math.max(1, timeout));
        return new BluetoothLE(client);
    }

    private synchronized int takeDescriptor() {
        if (app == null || closed) return -1;
        int fd = app.detachFd(); app = null;
        return fd;
    }

    private synchronized void close() {
        if (closed) return;
        closed = true;
        if (pump != null) {
            try { Os.shutdown(pump.getFileDescriptor(), OsConstants.SHUT_RDWR); } catch (Exception ignored) {}
        }
        for (Closeable fd : new Closeable[]{server, socket, pump, app}) {
            if (fd != null) try { fd.close(); } catch (IOException ignored) {}
        }
    }
}
