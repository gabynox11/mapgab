package fr.mapgab.mobile;

import android.annotation.SuppressLint;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothGatt;
import android.bluetooth.BluetoothGattCallback;
import android.bluetooth.BluetoothGattCharacteristic;
import android.bluetooth.BluetoothGattDescriptor;
import android.bluetooth.BluetoothGattService;
import android.bluetooth.BluetoothProfile;
import android.content.Context;

import java.io.IOException;
import java.util.Arrays;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;

/**
 * Bluetooth basse consommation. Chaque fabricant a ses propres numéros de service : les plus répandus sont essayés
 * d'abord, puis n'importe quel service capable d'envoyer et de recevoir.
 */
@SuppressLint("MissingPermission")
@SuppressWarnings("deprecation")
public class LienBle extends Lien {
    private static final UUID CCCD = court("2902");
    // {service, réception, envoi}
    private static final UUID[][] CONNUS = {
            {UUID.fromString("e7810a71-73ae-499d-8c15-faa9aef0c3f2"), UUID.fromString("bef8d6c9-9c21-4c9e-b632-bd58c1009f9f"),
                    UUID.fromString("bef8d6c9-9c21-4c9e-b632-bd58c1009f9f")},                          // Vgate, vLinker, iCar
            {court("18f0"), court("2af0"), court("2af1")},                                             // vLinker et clones récents
            {court("fff0"), court("fff1"), court("fff2")},                                             // Veepeak, OBDLink CX, Carista…
            {court("ffe0"), court("ffe1"), court("ffe1")},                                             // modules HM-10 (clones ELM327)
            {UUID.fromString("6e400001-b5a3-f393-e0a9-e50e24dcca9e"), UUID.fromString("6e400003-b5a3-f393-e0a9-e50e24dcca9e"),
                    UUID.fromString("6e400002-b5a3-f393-e0a9-e50e24dcca9e")},                          // Nordic UART
            {UUID.fromString("49535343-fe7d-4ae5-8fa9-9fafd205e455"), UUID.fromString("49535343-1e4d-4bd9-ba61-23c647249616"),
                    UUID.fromString("49535343-8841-43f4-a8d4-ecbe34729bb3")},                          // Microchip
    };

    private BluetoothGatt gatt;
    private BluetoothGattCharacteristic envoi;
    private final CountDownLatch pret = new CountDownLatch(1);
    private final Semaphore ecriture = new Semaphore(0);
    private volatile String echec = "pas de réponse";
    private volatile int bloc = 20;

    static UUID court(String h) {
        return UUID.fromString("0000" + h + "-0000-1000-8000-00805f9b34fb");
    }

    static boolean serviceConnu(UUID u) {
        for (UUID[] c : CONNUS) if (c[0].equals(u)) return true;
        return false;
    }

    public static LienBle ouvrir(Context c, BluetoothAdapter a, String adresse) throws IOException {
        LienBle l = new LienBle();
        BluetoothDevice d = a.getRemoteDevice(adresse);
        l.gatt = d.connectGatt(c, false, l.rappel, BluetoothDevice.TRANSPORT_LE);
        try {
            if (l.gatt == null || !l.pret.await(15, TimeUnit.SECONDS) || !l.ouvert) {
                l.couper();
                throw new IOException("l'adaptateur Bluetooth basse consommation ne répond pas (" + l.echec + ")");
            }
        } catch (InterruptedException e) {
            l.couper();
            throw new IOException("connexion interrompue");
        }
        return l;
    }

    private void rate(String m) {
        echec = m;
        pret.countDown();
    }

    private void chercherService() {
        BluetoothGattCharacteristic rx = null, tx = null;
        for (UUID[] c : CONNUS) {
            BluetoothGattService s = gatt.getService(c[0]);
            if (s == null) continue;
            BluetoothGattCharacteristic r = s.getCharacteristic(c[1]), t = s.getCharacteristic(c[2]);
            if (r != null && recoit(r) && t != null && envoie(t)) {
                rx = r;
                tx = t;
                break;
            }
        }
        if (rx == null) {                                               // fabricant inconnu
            for (BluetoothGattService s : gatt.getServices()) {
                if (s.getUuid().toString().startsWith("0000180") || s.getUuid().toString().startsWith("0000181")) continue;
                BluetoothGattCharacteristic r = null, t = null;
                for (BluetoothGattCharacteristic x : s.getCharacteristics()) {
                    if (r == null && recoit(x)) r = x;
                    if (envoie(x) && (t == null || t == r)) t = x;
                }
                if (r != null && t != null) {
                    rx = r;
                    tx = t;
                    break;
                }
            }
        }
        if (rx == null) {
            rate("ce n'est pas un adaptateur OBD connu");
            return;
        }
        envoi = tx;
        boolean sansReponse = (tx.getProperties() & BluetoothGattCharacteristic.PROPERTY_WRITE) == 0;
        envoi.setWriteType(sansReponse ? BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE : BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT);
        gatt.setCharacteristicNotification(rx, true);
        BluetoothGattDescriptor d = rx.getDescriptor(CCCD);
        if (d == null) {
            ouvert = true;
            pret.countDown();
            return;
        }
        boolean notif = (rx.getProperties() & BluetoothGattCharacteristic.PROPERTY_NOTIFY) != 0;
        d.setValue(notif ? BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE : BluetoothGattDescriptor.ENABLE_INDICATION_VALUE);
        if (!gatt.writeDescriptor(d)) rate("réception refusée");
    }

    private static boolean recoit(BluetoothGattCharacteristic c) {
        return (c.getProperties() & (BluetoothGattCharacteristic.PROPERTY_NOTIFY | BluetoothGattCharacteristic.PROPERTY_INDICATE)) != 0;
    }

    private static boolean envoie(BluetoothGattCharacteristic c) {
        return (c.getProperties() & (BluetoothGattCharacteristic.PROPERTY_WRITE | BluetoothGattCharacteristic.PROPERTY_WRITE_NO_RESPONSE)) != 0;
    }

    private final BluetoothGattCallback rappel = new BluetoothGattCallback() {
        @Override
        public void onConnectionStateChange(BluetoothGatt g, int statut, int etat) {
            gatt = g;
            if (etat == BluetoothProfile.STATE_CONNECTED) {
                g.requestConnectionPriority(BluetoothGatt.CONNECTION_PRIORITY_HIGH);
                if (!g.requestMtu(185)) g.discoverServices();
            } else if (etat == BluetoothProfile.STATE_DISCONNECTED) {
                perdu("liaison perdue avec l'adaptateur");
                rate("connexion refusée, code " + statut);
                ecriture.release();
            }
        }

        @Override
        public void onMtuChanged(BluetoothGatt g, int mtu, int statut) {
            if (statut == BluetoothGatt.GATT_SUCCESS && mtu > 23) bloc = mtu - 3;
            g.discoverServices();
        }

        @Override
        public void onServicesDiscovered(BluetoothGatt g, int statut) {
            if (statut == BluetoothGatt.GATT_SUCCESS) chercherService();
            else rate("services illisibles");
        }

        @Override
        public void onDescriptorWrite(BluetoothGatt g, BluetoothGattDescriptor d, int statut) {
            if (statut == BluetoothGatt.GATT_SUCCESS) {
                ouvert = true;
                pret.countDown();
            } else rate("réception refusée, code " + statut);
        }

        @Override
        public void onCharacteristicWrite(BluetoothGatt g, BluetoothGattCharacteristic c, int statut) {
            ecriture.release();
        }

        @Override
        public void onCharacteristicChanged(BluetoothGatt g, BluetoothGattCharacteristic c) {
            byte[] v = c.getValue();
            if (v != null) recu(v, v.length);
        }
    };

    @Override
    protected synchronized void envoyer(byte[] b) throws IOException {
        for (int i = 0; i < b.length; i += bloc) {
            ecriture.drainPermits();
            envoi.setValue(Arrays.copyOfRange(b, i, Math.min(b.length, i + bloc)));
            if (!gatt.writeCharacteristic(envoi)) throw new IOException("envoi refusé par le Bluetooth");
            try {
                if (!ecriture.tryAcquire(2, TimeUnit.SECONDS) || !ouvert) throw new IOException("l'adaptateur n'a pas reçu la commande");
            } catch (InterruptedException e) {
                throw new IOException("interrompu");
            }
        }
    }

    @Override
    protected void couper() {
        if (gatt != null) {
            gatt.disconnect();
            gatt.close();
        }
    }
}
