package fr.mapgab.mobile;

import android.app.Application;
import android.content.Context;
import android.os.Build;

import java.io.File;
import java.io.PrintWriter;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

public class App extends Application {
    private static Context ctx;

    @Override
    public void onCreate() {
        super.onCreate();
        ctx = this;
        // plantage : la cause est écrite dans un fichier, reçu par MapGab PC à la prochaine liaison
        Thread.UncaughtExceptionHandler avant = Thread.getDefaultUncaughtExceptionHandler();
        Thread.setDefaultUncaughtExceptionHandler((fil, e) -> {
            noter("plantage", e);
            if (avant != null) avant.uncaughtException(fil, e);
        });
    }

    static void noter(String quoi, Throwable e) {
        try {
            File d = new File(ctx.getFilesDir(), "MapGab/traces_mobile");
            d.mkdirs();
            String h = new SimpleDateFormat("yyyyMMdd_HHmmss", Locale.FRANCE).format(new Date());
            try (PrintWriter w = new PrintWriter(new File(d, h + "_" + quoi + ".txt"), "UTF-8")) {
                w.println("MapGab mobile " + BuildConfig.VERSION_NAME + ", Android " + Build.VERSION.RELEASE + ", " + Build.MANUFACTURER + " " + Build.MODEL);
                e.printStackTrace(w);
            }
        } catch (Throwable ignore) {
        }
    }

    public static Context contexte() {
        return ctx;
    }
}
