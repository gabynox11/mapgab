package fr.mapgab.mobile;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

/** Le moteur de MapGab (Python). Reste en marche écran éteint : un log ne doit pas se couper dans la voiture. */
public class Moteur extends Service {
    public static final String FERMER = "fermer";
    static volatile String adresse = null, erreur = null;
    private static boolean lance = false;
    private WifiManager.MulticastLock ecoute;
    private PowerManager.WakeLock eveil;
    private WifiManager.WifiLock wifi;

    @Override
    public IBinder onBind(Intent i) {
        return null;
    }

    @Override
    public int onStartCommand(Intent i, int drapeaux, int id) {
        if (i != null && FERMER.equals(i.getAction())) {
            arreter();
            return START_NOT_STICKY;
        }
        NotificationManager nm = getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel("moteur", "MapGab en marche", NotificationManager.IMPORTANCE_LOW));
        PendingIntent ouvrir = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
        PendingIntent fermer = PendingIntent.getService(this, 1, new Intent(this, Moteur.class).setAction(FERMER), PendingIntent.FLAG_IMMUTABLE);
        Notification n = new Notification.Builder(this, "moteur").setContentTitle("MapGab est en marche")
                .setContentText("Les logs continuent écran éteint").setSmallIcon(android.R.drawable.stat_sys_data_bluetooth)
                .setContentIntent(ouvrir).setOngoing(true)
                .addAction(new Notification.Action.Builder(null, "Fermer MapGab", fermer).build()).build();
        if (Build.VERSION.SDK_INT >= 29) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE);
        else startForeground(1, n);
        if (ecoute == null) {
            WifiManager w = (WifiManager) getApplicationContext().getSystemService(Context.WIFI_SERVICE);
            ecoute = w.createMulticastLock("mapgab");                    // pour entendre MapGab PC sur le réseau
            ecoute.acquire();
            wifi = w.createWifiLock(Build.VERSION.SDK_INT >= 29 ? WifiManager.WIFI_MODE_FULL_LOW_LATENCY : WifiManager.WIFI_MODE_FULL_HIGH_PERF, "mapgab:lien");
            wifi.acquire();                                              // le Wi-Fi ne s'endort pas pendant un échange
            eveil = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "mapgab:log");
            eveil.acquire(6 * 3600 * 1000L);
        }
        if (!lance) {
            lance = true;
            new Thread(this::demarrer, "mapgab").start();
        }
        return START_NOT_STICKY;
    }

    private void demarrer() {
        try {
            if (!Python.isStarted()) Python.start(new AndroidPlatform(getApplicationContext()));
            PyObject m = Python.getInstance().getModule("demarrage");
            adresse = m.callAttr("demarrer", getFilesDir().getAbsolutePath(), Build.MANUFACTURER + " " + Build.MODEL,
                    BuildConfig.VERSION_NAME, BuildConfig.VERSION_CODE).toString();
        } catch (Throwable e) {
            android.util.Log.e("MapGab", "démarrage", e);
            erreur = String.valueOf(e.getMessage());
        }
    }

    private boolean occupe() {
        try {
            return adresse != null && Python.getInstance().getModule("demarrage").callAttr("occupe").toBoolean();
        } catch (Throwable e) {
            return false;
        }
    }

    /** Appli balayée hors de l'écran : tout s'arrête, sauf si un log est en cours. */
    @Override
    public void onTaskRemoved(Intent i) {
        if (!occupe()) arreter();
    }

    private void arreter() {
        new Thread(() -> {
            try {
                if (adresse != null) Python.getInstance().getModule("demarrage").callAttr("arreter");
            } catch (Throwable e) {
                android.util.Log.e("MapGab", "arrêt", e);
            }
            stopForeground(STOP_FOREGROUND_REMOVE);
            stopSelf();
            android.os.Process.killProcess(android.os.Process.myPid());
        }).start();
    }

    @Override
    public void onDestroy() {
        if (ecoute != null && ecoute.isHeld()) ecoute.release();
        if (eveil != null && eveil.isHeld()) eveil.release();
        if (wifi != null && wifi.isHeld()) wifi.release();
        super.onDestroy();
    }
}
