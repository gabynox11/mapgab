package fr.mapgab.mobile;

import android.app.Activity;
import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInstaller;
import android.os.Build;
import android.os.SystemClock;
import android.provider.Settings;

import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;

/**
 * Installe la nouvelle version de MapGab par-dessus celle-ci. Android vérifie qu'elle est signée par la même clé, et refuse sinon.
 * La première fois, il demande l'accord ; ensuite (Android 12 et plus), la mise à jour se fait sans question.
 */
public class Maj extends BroadcastReceiver {
    private static final String SUITE = "fr.mapgab.mobile.MAJ", RAPPEL = "fr.mapgab.mobile.RAPPEL";
    private static final int[] RAPPELS = {8, 25, 75};                    // secondes après le lancement de l'installation

    public static void installer(String chemin) throws IOException {
        Context c = App.contexte();
        PackageInstaller pi = c.getPackageManager().getPackageInstaller();
        PackageInstaller.SessionParams p = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        p.setAppPackageName(c.getPackageName());
        if (Build.VERSION.SDK_INT >= 31) p.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED);
        File f = new File(chemin);
        int id = pi.createSession(p);
        try (PackageInstaller.Session s = pi.openSession(id)) {
            try (InputStream e = new FileInputStream(f); OutputStream o = s.openWrite("mapgab", 0, f.length())) {
                byte[] b = new byte[1 << 16];
                for (int n; (n = e.read(b)) > 0; ) o.write(b, 0, n);
                s.fsync(o);
            }
            avant(c);
            Intent i = new Intent(c, Maj.class).setAction(SUITE);
            s.commit(PendingIntent.getBroadcast(c, 5, i, PendingIntent.FLAG_UPDATE_CURRENT
                    | (Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0)).getIntentSender());
        } catch (IOException | RuntimeException e) {
            pi.abandonSession(id);
            throw e;
        }
    }

    private static SharedPreferences memoire(Context c) {
        return c.getSharedPreferences("mapgab", Context.MODE_PRIVATE);
    }

    private static PendingIntent rappel(Context c, int n) {
        return PendingIntent.getBroadcast(c, 20 + n, new Intent(c, Maj.class).setAction(RAPPEL),
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    /**
     * Android ferme l'appli pour la remplacer, et certains téléphones n'avertissent pas la nouvelle version qu'elle est installée.
     * Des rappels sont donc posés avant : ils survivent à la mise à jour et font apparaître la notification quoi qu'il arrive.
     */
    private static void avant(Context c) {
        memoire(c).edit().putInt("maj_depuis", BuildConfig.VERSION_CODE).commit();
        AlarmManager am = c.getSystemService(AlarmManager.class);
        boolean precis = Build.VERSION.SDK_INT < 31 || am.canScheduleExactAlarms();
        for (int n = 0; n < RAPPELS.length; n++) {
            long t = SystemClock.elapsedRealtime() + RAPPELS[n] * 1000L;
            if (precis) am.setExactAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, t, rappel(c, n));
            else am.setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, t, rappel(c, n));
        }
    }

    /** MapGab est rouvert : plus rien à rappeler. */
    static void rouvert(Context c) {
        c.getSystemService(NotificationManager.class).cancel(2);
        if (memoire(c).getInt("maj_depuis", 0) == 0) return;
        memoire(c).edit().remove("maj_depuis").apply();
        for (int n = 0; n < RAPPELS.length; n++) c.getSystemService(AlarmManager.class).cancel(rappel(c, n));
    }

    /** Nouvelle version en place : MapGab se rouvre s'il en a le droit, et la notification est affichée dans tous les cas. */
    private static void installee(Context c, boolean certain) {
        int depuis = memoire(c).getInt("maj_depuis", 0);
        if (MainActivity.visible != null || (!certain && (depuis == 0 || BuildConfig.VERSION_CODE <= depuis))) return;
        Intent ouvrir = new Intent(c, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        prevenir(c, "MapGab est à jour (" + BuildConfig.VERSION_NAME + ")", "Touche ici pour le rouvrir", ouvrir);
        if (Settings.canDrawOverlays(c)) {
            try {
                c.startActivity(ouvrir);
            } catch (RuntimeException e) {
                App.noter("reouverture", e);
            }
        }
    }

    public static boolean visible() {
        return MainActivity.visible != null;
    }

    /** Redémarre MapGab pour prendre son nouveau code, sans réinstaller l'appli. */
    public static void relancer() {
        Activity a = MainActivity.visible;
        if (a == null) return;
        a.runOnUiThread(() -> a.startActivity(new Intent(a, Relance.class).putExtra("pid", android.os.Process.myPid())
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_NO_ANIMATION)));
    }

    public static String droits() {
        Context c = App.contexte();
        return "{\"notifications\": " + c.getSystemService(NotificationManager.class).areNotificationsEnabled()
                + ", \"rouvrir\": " + Settings.canDrawOverlays(c) + "}";
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onReceive(Context c, Intent i) {
        boolean remplacee = Intent.ACTION_MY_PACKAGE_REPLACED.equals(i.getAction());
        if (remplacee || RAPPEL.equals(i.getAction())) {
            if (memoire(c).getInt("signal_note", 0) != BuildConfig.VERSION_CODE) {      // pour savoir ce que ce téléphone laisse passer
                memoire(c).edit().putInt("signal_note", BuildConfig.VERSION_CODE).apply();
                App.noter("signal_maj", new IOException((remplacee ? "signal d'Android" : "rappel programmé") + " reçu ; droits : " + droits()));
            }
            installee(c, remplacee);
            return;
        }
        if (!SUITE.equals(i.getAction())) return;
        int etat = i.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
        if (etat == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            Intent accord = i.getParcelableExtra(Intent.EXTRA_INTENT);
            if (accord == null) return;
            Activity a = MainActivity.visible;
            if (a != null) a.startActivity(accord);
            else prevenir(c, "Mise à jour de MapGab prête", "Touche ici pour l'installer", accord.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        } else if (etat != PackageInstaller.STATUS_SUCCESS) {
            String m = i.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE);
            App.noter("mise_a_jour", new IOException("installation refusée, code " + etat + " : " + m));
        }
    }

    private static void prevenir(Context c, String titre, String texte, Intent i) {
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel("maj", "Mises à jour de MapGab", NotificationManager.IMPORTANCE_HIGH));
        nm.notify(2, new Notification.Builder(c, "maj").setContentTitle(titre).setContentText(texte).setAutoCancel(true)
                .setSmallIcon(android.R.drawable.stat_sys_download_done)
                .setContentIntent(PendingIntent.getActivity(c, 6, i, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE)).build());
    }
}
