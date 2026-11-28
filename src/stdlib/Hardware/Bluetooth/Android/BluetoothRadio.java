package dev.btrc.hardware;

import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothManager;
import android.content.Context;
import android.content.pm.PackageManager;
import java.nio.charset.StandardCharsets;

/** Android owns power and pairing UI. Runtime Bluetooth permissions belong to the host app. */
public final class BluetoothRadio {
    private static volatile Context context;
    private final BluetoothAdapter radio;

    private BluetoothRadio(BluetoothAdapter radio) { this.radio = radio; }

    public static void install(Context owner) {
        context = owner.getApplicationContext();
        BluetoothLE.install();
        try { nativeInstall(); } catch (UnsatisfiedLinkError absent) {
            // The host may have been built without the radio provider.
        }
    }

    private static native void nativeInstall();

    static BluetoothAdapter adapter() {
        Context owner = context;
        if (owner == null) return null;
        BluetoothManager manager = (BluetoothManager)owner.getSystemService(Context.BLUETOOTH_SERVICE);
        return manager == null ? null : manager.getAdapter();
    }

    private static boolean available() { return adapter() != null; }

    private static BluetoothRadio open(String name) {
        if (!name.equals("default") && !name.equals("hci0")) return null;
        BluetoothAdapter adapter = adapter();
        return adapter == null ? null : new BluetoothRadio(adapter);
    }

    private String readText(String property) {
        if (property.equals("Alias")) return radio.getName();
        if (!property.equals("Address")) return null;
        try {
            String address = radio.getAddress();
            if (address != null && !address.equals("02:00:00:00:00:00")) return address;
        } catch (SecurityException hidden) {
            // LOCAL_MAC_ADDRESS is restricted to privileged apps.
        }
        return "00:00:00:00:00:00";
    }

    private byte[] text(String property) {
        String value = readText(property);
        return value == null ? null : value.getBytes(StandardCharsets.UTF_8);
    }

    private boolean flag(String property) {
        if (property.equals("Powered")) return radio.isEnabled();
        return property.equals("Discoverable") && radio.getScanMode() == BluetoothAdapter.SCAN_MODE_CONNECTABLE_DISCOVERABLE;
    }

    private boolean setText(String property, byte[] value) {
        return property.equals("Alias") && radio.setName(new String(value, StandardCharsets.UTF_8));
    }

    private boolean deviceFlag(String address, String property) {
        return property.equals("Bonded") && radio.getRemoteDevice(address).getBondState() == BluetoothDevice.BOND_BONDED;
    }

    static boolean lowEnergyAvailable() {
        return context != null && context.getPackageManager().hasSystemFeature(PackageManager.FEATURE_BLUETOOTH_LE);
    }
}
