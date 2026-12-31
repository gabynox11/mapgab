package fr.mapgab.mobile;

import android.annotation.SuppressLint;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothSocket;
import android.net.Network;

import java.io.Closeable;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.lang.reflect.Method;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.util.UUID;

/** Bluetooth classique (SPP) et Wi-Fi : deux flux ordinaires. */
public class LienFlux extends Lien {
    private static final UUID SPP = UUID.fromString("00001101-0000-1000-8000-00805F9B34FB");
    private Closeable prise;
    private OutputStream sortie;

    @SuppressLint("MissingPermission")
    public static LienFlux bluetooth(BluetoothAdapter a, String adresse) throws IOException {
        BluetoothDevice d = a.getRemoteDevice(adresse);
        try {
            a.cancelDiscovery();
        } catch (Exception ignore) {
        }
        Exception derniere = null;
        for (int essai = 0; essai < 3; essai++) {                      // des clones n'acceptent que la dernière façon
            BluetoothSocket s = null;
            try {
                if (essai == 0) s = d.createRfcommSocketToServiceRecord(SPP);
                else if (essai == 1) s = d.createInsecureRfcommSocketToServiceRecord(SPP);
                else {
                    Method m = d.getClass().getMethod("createRfcommSocket", int.class);
                    s = (BluetoothSocket) m.invoke(d, 1);
                }
                s.connect();
                LienFlux l = new LienFlux();
                l.demarrer(s, s.getInputStream(), s.getOutputStream());
                return l;
            } catch (Exception e) {
                derniere = e;
                try {
                    if (s != null) s.close();
                } catch (IOException ignore) {
                }
            }
        }
        throw new IOException("l'adaptateur Bluetooth ne répond pas (" + (derniere == null ? "?" : derniere.getMessage()) + ")");
    }

    public static LienFlux wifi(Network reseau, String hote, int port) throws IOException {
        Socket s = reseau != null ? reseau.getSocketFactory().createSocket() : new Socket();
        try {
            s.connect(new InetSocketAddress(hote, port), 4000);
            s.setTcpNoDelay(true);
        } catch (IOException e) {
            s.close();
            throw new IOException("l'adaptateur Wi-Fi ne répond pas sur " + hote + ":" + port);
        }
        LienFlux l = new LienFlux();
        l.demarrer(s, s.getInputStream(), s.getOutputStream());
        return l;
    }

    private void demarrer(Closeable p, final InputStream entree, OutputStream s) {
        prise = p;
        sortie = s;
        ouvert = true;
        Thread t = new Thread(() -> {
            byte[] b = new byte[1024];
            try {
                while (ouvert) {
                    int k = entree.read(b);
                    if (k < 0) throw new IOException("liaison fermée par l'adaptateur");
                    if (k > 0) recu(b, k);
                }
            } catch (IOException e) {
                perdu("liaison perdue avec l'adaptateur");
            }
        }, "adaptateur");
        t.setDaemon(true);
        t.start();
    }

    @Override
    protected void envoyer(byte[] b) throws IOException {
        sortie.write(b);
        sortie.flush();
    }

    @Override
    protected void couper() {
        try {
            if (prise != null) prise.close();
        } catch (IOException ignore) {
        }
    }
}
