package fr.mapgab.mobile;

import android.Manifest;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.TextView;
import android.widget.Toast;

import com.google.zxing.integration.android.IntentIntegrator;
import com.google.zxing.integration.android.IntentResult;

import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/** L'écran : l'interface de MapGab, servie par le moteur du téléphone. */
public class MainActivity extends Activity {
    static volatile Activity visible;                                   // pour les demandes d'accord d'Android
    private WebView web;
    private TextView attente;
    private ValueCallback<Uri[]> fichiers;
    private final Handler h = new Handler(Looper.getMainLooper());
    private String chargee;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        // pas de mise en veille tant que MapGab est à l'écran ; Android l'annule tout seul dès qu'on le quitte
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        FrameLayout f = new FrameLayout(this);
        f.setBackgroundColor(0xFF131B2B);
        web = new WebView(this);
        web.setBackgroundColor(0xFF0D1320);
        web.setVisibility(View.INVISIBLE);
        f.addView(web, new FrameLayout.LayoutParams(-1, -1));
        attente = new TextView(this);
        attente.setTextColor(Color.WHITE);
        attente.setTextSize(18);
        attente.setGravity(Gravity.CENTER);
        attente.setPadding(60, 0, 60, 0);
        attente.setText("MapGab démarre…\n\nLa première fois, une vingtaine de secondes.");
        attente.setBackgroundColor(0xFF0D1320);
        f.addView(attente, new FrameLayout.LayoutParams(-1, -1));
        setContentView(f);
        f.setOnApplyWindowInsetsListener((v, i) -> {                     // bords de l'écran, encoche et clavier
            if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets s = i.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                v.setPadding(s.left, s.top, s.right, s.bottom);
                return WindowInsets.CONSUMED;
            }
            v.setPadding(i.getSystemWindowInsetLeft(), i.getSystemWindowInsetTop(), i.getSystemWindowInsetRight(), i.getSystemWindowInsetBottom());
            return i.consumeSystemWindowInsets();
        });
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setSupportMultipleWindows(false);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setTextZoom(100);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                Uri u = r.getUrl();
                if ("mapgab".equals(u.getScheme())) {                    // bouton « Scanner » de MapGab
                    if (v.getUrl() != null && v.getUrl().startsWith("http://127.0.0.1:")) {
                        String quoi = u.getSchemeSpecificPart();
                        if ("scanner".equals(quoi)) scanner();
                        else if ("notifications".equals(quoi)) reglage(new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                                .putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName()));
                        else if ("rouvrir".equals(quoi)) reglage(new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:" + getPackageName())));
                    }
                    return true;
                }
                if ("127.0.0.1".equals(u.getHost()) && !u.getPath().endsWith(".apk")) return false;
                if ("https".equals(u.getScheme())) ouvrirDehors(u);      // Internet : dans le navigateur, jamais dans MapGab
                return true;
            }

            @Override
            public void onPageFinished(WebView v, String u) {
                attente.setVisibility(View.GONE);
                web.setVisibility(View.VISIBLE);
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> c, FileChooserParams p) {
                if (fichiers != null) fichiers.onReceiveValue(null);
                fichiers = c;
                Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*");
                // photos et vidéos grisées, tous les dossiers restent ouverts (« .mod » est vu comme du son par Android)
                i.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{"application/*", "text/*", "audio/*", "multipart/*", "model/*", "chemical/*", "x-world/*"});
                i.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, p.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE);
                try {
                    startActivityForResult(i, 7);
                } catch (ActivityNotFoundException e) {
                    fichiers = null;
                    return false;
                }
                return true;
            }
        });
        web.setDownloadListener((u, a, d, m, t) -> {
            if (u.startsWith("https://")) ouvrirDehors(Uri.parse(u));
        });
        demanderAccords();
        startForegroundService(new Intent(this, Moteur.class));
        guetter();
    }

    private void reglage(Intent i) {
        try {
            startActivity(i);
        } catch (Exception e) {
            App.noter("reglage", e);
        }
    }

    private void scanner() {
        try {
            new IntentIntegrator(this).setDesiredBarcodeFormats(IntentIntegrator.QR_CODE).setOrientationLocked(false).setBeepEnabled(false)
                    .setPrompt("Vise le QR code affiché par MapGab sur le PC").initiateScan();
        } catch (Throwable e) {
            App.noter("scanner", e);
            Toast.makeText(this, "L'appareil photo ne s'ouvre pas : utilise « Sans caméra »", Toast.LENGTH_LONG).show();
        }
    }

    private void ouvrirDehors(Uri u) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, u));
        } catch (ActivityNotFoundException ignore) {
        }
    }

    private void demanderAccords() {
        List<String> l = new ArrayList<>();
        if (Build.VERSION.SDK_INT >= 31) {
            l.add(Manifest.permission.BLUETOOTH_CONNECT);
            l.add(Manifest.permission.BLUETOOTH_SCAN);
        } else l.add(Manifest.permission.ACCESS_FINE_LOCATION);
        if (Build.VERSION.SDK_INT >= 33) l.add(Manifest.permission.POST_NOTIFICATIONS);
        List<String> manque = new ArrayList<>();
        for (String p : l) if (!Adaptateurs.permis(p)) manque.add(p);
        if (!manque.isEmpty()) requestPermissions(manque.toArray(new String[0]), 3);
        else demanderSansRestriction();
    }

    @Override
    public void onRequestPermissionsResult(int q, String[] p, int[] r) {
        super.onRequestPermissionsResult(q, p, r);
        if (q == 3) demanderSansRestriction();
    }

    /** Une seule question, une seule fois : sans cet accord, le téléphone endort MapGab dès qu'on passe sur une autre appli. */
    private void demanderSansRestriction() {
        PowerManager pm = getSystemService(PowerManager.class);
        SharedPreferences m = getSharedPreferences("mapgab", MODE_PRIVATE);
        if (pm.isIgnoringBatteryOptimizations(getPackageName()) || m.getBoolean("batterie", false)) return;
        m.edit().putBoolean("batterie", true).apply();
        try {
            startActivity(new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:" + getPackageName())));
        } catch (Exception e) {                                         // écran absent sur certains téléphones
            App.noter("batterie", e);
        }
    }

    private void guetter() {
        if (Moteur.adresse != null) {
            if (!Moteur.adresse.equals(chargee)) web.loadUrl(chargee = Moteur.adresse);
        } else if (Moteur.erreur != null) attente.setText("MapGab n'a pas pu démarrer.\n\n" + Moteur.erreur);
        else h.postDelayed(this::guetter, 200);
    }

    @Override
    protected void onActivityResult(int q, int r, Intent d) {
        super.onActivityResult(q, r, d);
        IntentResult lu = IntentIntegrator.parseActivityResult(q, r, d);
        if (lu != null) {
            web.evaluateJavascript("window.mobileScan && window.mobileScan(" + JSONObject.quote(lu.getContents() == null ? "" : lu.getContents()) + ")", null);
            return;
        }
        if (q != 7 || fichiers == null) return;
        Uri[] u = null;
        if (r == RESULT_OK && d != null) {
            ClipData c = d.getClipData();
            if (c != null) {
                u = new Uri[c.getItemCount()];
                for (int i = 0; i < u.length; i++) u[i] = c.getItemAt(i).getUri();
            } else if (d.getData() != null) u = new Uri[]{d.getData()};
        }
        fichiers.onReceiveValue(u);
        fichiers = null;
    }

    @Override
    public void onBackPressed() {                                        // retour : MapGab reste ouvert derrière
        web.evaluateJavascript("window.mobileRetour ? window.mobileRetour() : false", v -> {
            if (!"true".equals(v)) moveTaskToBack(true);
        });
    }

    @Override
    protected void onResume() {
        super.onResume();
        visible = this;
        Maj.rouvert(this);
    }

    @Override
    protected void onPause() {
        visible = null;
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        h.removeCallbacksAndMessages(null);
        web.destroy();
        super.onDestroy();
    }
}
