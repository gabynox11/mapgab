package fr.mapgab.mobile;

import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.hardware.usb.UsbDevice;
import android.hardware.usb.UsbDeviceConnection;
import android.hardware.usb.UsbManager;
import android.os.Build;

import com.hoho.android.usbserial.driver.UsbSerialDriver;
import com.hoho.android.usbserial.driver.UsbSerialPort;
import com.hoho.android.usbserial.driver.UsbSerialProber;
import com.hoho.android.usbserial.util.SerialInputOutputManager;

import java.io.IOException;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/** Câble USB (prise OTG) : puces FTDI, CH340, CP210x, PL2303 et ports série standard. */
public class LienUsb extends Lien {
    private static final String ACCORD = "fr.mapgab.mobile.USB";
    private UsbSerialPort port;
    private SerialInputOutputManager lecteur;

    public static LienUsb ouvrir(Context c, String id, int bauds) throws IOException {
        UsbManager m = (UsbManager) c.getSystemService(Context.USB_SERVICE);
        UsbSerialDriver choisi = null;
        for (UsbSerialDriver d : UsbSerialProber.getDefaultProber().findAllDrivers(m))
            if (cle(d.getDevice()).equals(id)) choisi = d;
        if (choisi == null) throw new IOException("câble USB débranché");
        UsbDevice dev = choisi.getDevice();
        if (!m.hasPermission(dev) && !demander(c, m, dev)) throw new IOException("autorise l'accès au câble USB quand le téléphone le demande");
        UsbDeviceConnection cx = m.openDevice(dev);
        if (cx == null) throw new IOException("câble USB occupé par une autre appli");
        LienUsb l = new LienUsb();
        l.port = choisi.getPorts().get(0);
        l.port.open(cx);
        l.port.setParameters(bauds, 8, UsbSerialPort.STOPBITS_1, UsbSerialPort.PARITY_NONE);
        try {
            l.port.setDTR(true);
            l.port.setRTS(true);
        } catch (Exception ignore) {
        }
        l.ouvert = true;
        l.lecteur = new SerialInputOutputManager(l.port, new SerialInputOutputManager.Listener() {
            @Override
            public void onNewData(byte[] b) {
                l.recu(b, b.length);
            }

            @Override
            public void onRunError(Exception e) {
                l.perdu("câble USB débranché");
            }
        });
        l.lecteur.start();
        return l;
    }

    static String cle(UsbDevice d) {
        return d.getVendorId() + "-" + d.getProductId();
    }

    private static boolean demander(Context c, UsbManager m, UsbDevice d) {
        CountDownLatch fini = new CountDownLatch(1);
        BroadcastReceiver r = new BroadcastReceiver() {
            @Override
            public void onReceive(Context x, Intent i) {
                fini.countDown();
            }
        };
        IntentFilter f = new IntentFilter(ACCORD);
        if (Build.VERSION.SDK_INT >= 33) c.registerReceiver(r, f, Context.RECEIVER_NOT_EXPORTED);
        else c.registerReceiver(r, f);
        Intent i = new Intent(ACCORD).setPackage(c.getPackageName());
        m.requestPermission(d, PendingIntent.getBroadcast(c, 0, i, Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0));
        try {
            fini.await(30, TimeUnit.SECONDS);
        } catch (InterruptedException ignore) {
        }
        c.unregisterReceiver(r);
        return m.hasPermission(d);
    }

    @Override
    protected void envoyer(byte[] b) throws IOException {
        port.write(b, 2000);
    }

    @Override
    protected void couper() {
        try {
            if (lecteur != null) lecteur.stop();
            if (port != null) port.close();
        } catch (IOException ignore) {
        }
    }
}
