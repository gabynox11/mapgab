package fr.mapgab.mobile;

import android.annotation.SuppressLint;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothClass;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothManager;
import android.bluetooth.le.BluetoothLeScanner;
import android.bluetooth.le.ScanCallback;
import android.bluetooth.le.ScanResult;
import android.bluetooth.le.ScanSettings;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.hardware.usb.UsbManager;
import android.net.ConnectivityManager;
import android.net.LinkAddress;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.os.Build;
import android.os.ParcelUuid;

import com.hoho.android.usbserial.driver.UsbSerialDriver;
import com.hoho.android.usbserial.driver.UsbSerialProber;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.net.Inet4Address;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.regex.Pattern;

/** Trouve et ouvre les adaptateurs OBD, toutes marques. Appelé par MapGab (Python). */
@SuppressLint("MissingPermission")
public class Adaptateurs {
    // noms annoncés par les adaptateurs du commerce et leurs clones
    private static final Pattern NOM = Pattern.compile("obd|elm ?3|v-?link|vgate|icar|veepeak|viecar|konnwei|\\bkw9|carista|carly|"
            + "unicarscan|\\bucsi|bafx|thinkdiag|autel|\\bap200|topdon|\\bstn1|scantool|kiwi|plx|panlong|friencity|lelink|"
            + "vlinker|obdlink|automatic|mucar|car ?scan|e-?scan|diag|ecu", Pattern.CASE_INSENSITIVE);
    // adresse d'usine des adaptateurs Wi-Fi
    private static final String[][] WIFI = {{"192.168.0.10", "35000"}, {"192.168.4.1", "35000"}, {"192.168.1.10", "35000"}, {"192.168.0.10", "23"}};
    private static final Map<String, JSONObject> VUS = new LinkedHashMap<>();

    static BluetoothAdapter bluetooth() {
        BluetoothManager m = (BluetoothManager) App.contexte().getSystemService(Context.BLUETOOTH_SERVICE);
        return m == null ? null : m.getAdapter();
    }

    static boolean permis(String p) {
        return App.contexte().checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED;
    }

    static boolean permisBluetooth() {
        return Build.VERSION.SDK_INT < 31 || permis(android.Manifest.permission.BLUETOOTH_CONNECT);
    }

    static boolean permisRecherche() {
        return Build.VERSION.SDK_INT >= 31 ? permis(android.Manifest.permission.BLUETOOTH_SCAN)
                : permis(android.Manifest.permission.ACCESS_FINE_LOCATION);
    }

    private static JSONObject fiche(String port, String nom, String type, boolean sur) {
        try {
            return new JSONObject().put("port", port).put("description", nom).put("type", type).put("sur", sur)
                    .put("bluetooth", type.startsWith("Bluetooth"));
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
    }

    /** Ce qui empêche le Bluetooth de marcher, en clair (vide : rien). */
    public static String probleme() {
        BluetoothAdapter a = bluetooth();
        if (a == null) return "Ce téléphone n'a pas de Bluetooth : utilise un adaptateur Wi-Fi ou un câble USB";
        if (!permisBluetooth()) return "Autorise « Appareils à proximité » pour MapGab dans les réglages du téléphone";
        if (!a.isEnabled()) return "Le Bluetooth du téléphone est coupé : allume-le";
        return "";
    }

    /** Adaptateurs déjà connus : associés en Bluetooth, vus à la dernière recherche, Wi-Fi, câble USB. */
    public static String lister() {
        Map<String, JSONObject> l = new LinkedHashMap<>();
        Context c = App.contexte();
        try {
            UsbManager m = (UsbManager) c.getSystemService(Context.USB_SERVICE);
            for (UsbSerialDriver d : UsbSerialProber.getDefaultProber().findAllDrivers(m)) {
                String n = d.getDevice().getProductName(), p = "usb:" + LienUsb.cle(d.getDevice());
                l.put(p, fiche(p, "Câble USB" + (n == null ? "" : " " + n), "USB", true));
            }
        } catch (Exception ignore) {
        }
        BluetoothAdapter a = bluetooth();
        if (a != null && permisBluetooth() && a.isEnabled()) {
            for (BluetoothDevice d : a.getBondedDevices()) {
                String n = d.getName() == null ? d.getAddress() : d.getName();
                boolean ble = d.getType() == BluetoothDevice.DEVICE_TYPE_LE;
                String p = (ble ? "ble:" : "spp:") + d.getAddress();
                BluetoothClass k = d.getBluetoothClass();
                int genre = k == null ? 0 : k.getMajorDeviceClass();
                if (genre == BluetoothClass.Device.Major.AUDIO_VIDEO || genre == BluetoothClass.Device.Major.PHONE
                        || genre == BluetoothClass.Device.Major.WEARABLE || genre == BluetoothClass.Device.Major.COMPUTER) continue;
                l.put(p, fiche(p, n, ble ? "Bluetooth basse consommation" : "Bluetooth", NOM.matcher(n).find()));
            }
        }
        synchronized (VUS) {
            for (Map.Entry<String, JSONObject> e : VUS.entrySet()) if (!l.containsKey(e.getKey())) l.put(e.getKey(), e.getValue());
        }
        String ip = ipWifi();
        if (ip != null) for (String[] w : WIFI) {
            if (ip.substring(0, ip.lastIndexOf('.')).equals(w[0].substring(0, w[0].lastIndexOf('.'))) && !ip.equals(w[0])) {
                String p = "tcp:" + w[0] + ":" + w[1];
                l.put(p, fiche(p, "Adaptateur Wi-Fi (" + w[0] + ")", "Wi-Fi", ip.startsWith("192.168.0.") || ip.startsWith("192.168.4.")));
            }
        }
        return new JSONArray(l.values()).toString();
    }

    private static Network reseauWifi() {
        ConnectivityManager cm = (ConnectivityManager) App.contexte().getSystemService(Context.CONNECTIVITY_SERVICE);
        for (Network r : cm.getAllNetworks()) {
            NetworkCapabilities k = cm.getNetworkCapabilities(r);
            if (k != null && k.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) return r;
        }
        return null;
    }

    private static String ipWifi() {
        try {
            Network r = reseauWifi();
            if (r == null) return null;
            ConnectivityManager cm = (ConnectivityManager) App.contexte().getSystemService(Context.CONNECTIVITY_SERVICE);
            LinkProperties p = cm.getLinkProperties(r);
            if (p != null) for (LinkAddress x : p.getLinkAddresses()) if (x.getAddress() instanceof Inet4Address) return x.getAddress().getHostAddress();
        } catch (Exception ignore) {
        }
        return null;
    }

    private static void vu(String port, String nom, String type, boolean sur) {
        synchronized (VUS) {
            VUS.put(port, fiche(port, nom, type, sur));
        }
    }

    /** Recherche autour du téléphone (adaptateurs jamais associés), pendant « secondes ». */
    public static String chercher(int secondes) {
        BluetoothAdapter a = bluetooth();
        if (a == null || !permisBluetooth() || !permisRecherche() || !a.isEnabled()) return lister();
        synchronized (VUS) {
            VUS.clear();
        }
        BroadcastReceiver r = new BroadcastReceiver() {
            @Override
            public void onReceive(Context x, Intent i) {
                BluetoothDevice d = i.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE);
                String n = i.getStringExtra(BluetoothDevice.EXTRA_NAME);
                if (n == null && d != null) n = d.getName();
                if (d != null && n != null && d.getType() != BluetoothDevice.DEVICE_TYPE_LE && NOM.matcher(n).find())
                    vu("spp:" + d.getAddress(), n, "Bluetooth", true);
            }
        };
        ScanCallback ble = new ScanCallback() {
            @Override
            public void onScanResult(int t, ScanResult s) {
                String n = s.getScanRecord() == null ? null : s.getScanRecord().getDeviceName();
                if (n == null) n = s.getDevice().getName();
                boolean connu = false;
                if (s.getScanRecord() != null && s.getScanRecord().getServiceUuids() != null)
                    for (ParcelUuid u : s.getScanRecord().getServiceUuids()) connu |= LienBle.serviceConnu(u.getUuid());
                boolean nom = n != null && NOM.matcher(n).find();
                if (nom || connu) vu("ble:" + s.getDevice().getAddress(), n == null ? "Adaptateur sans nom" : n, "Bluetooth basse consommation", nom);
            }
        };
        IntentFilter f = new IntentFilter(BluetoothDevice.ACTION_FOUND);
        Context c = App.contexte();
        if (Build.VERSION.SDK_INT >= 33) c.registerReceiver(r, f, Context.RECEIVER_EXPORTED);
        else c.registerReceiver(r, f);
        BluetoothLeScanner s = a.getBluetoothLeScanner();
        try {
            a.startDiscovery();
            if (s != null) s.startScan(null, new ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build(), ble);
            Thread.sleep(secondes * 1000L);
        } catch (Exception ignore) {
        } finally {
            try {
                if (s != null) s.stopScan(ble);
                a.cancelDiscovery();
            } catch (Exception ignore) {
            }
            c.unregisterReceiver(r);
        }
        return lister();
    }

    public static Lien ouvrir(String port, int bauds) throws IOException {
        String[] p = port.split(":", 2);
        if (p[0].equals("usb")) return LienUsb.ouvrir(App.contexte(), p[1], bauds);
        if (p[0].equals("tcp")) {
            int i = p[1].lastIndexOf(':');
            return LienFlux.wifi(reseauWifi(), p[1].substring(0, i), Integer.parseInt(p[1].substring(i + 1)));
        }
        String pb = probleme();
        if (!pb.isEmpty()) throw new IOException(pb);
        if (p[0].equals("ble")) return LienBle.ouvrir(App.contexte(), bluetooth(), p[1]);
        if (p[0].equals("spp")) return LienFlux.bluetooth(bluetooth(), p[1]);
        throw new IOException("type d'adaptateur inconnu");
    }
}
