package fr.mapgab.mobile;

import android.speech.tts.TextToSpeech;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/** Annonces parlées (« Tester ma carto », logs guidés) avec la voix du téléphone, hors ligne. */
public class Voix {
    private static TextToSpeech t;
    private static boolean pret = false;
    private static final List<String> ATTENTE = new ArrayList<>();

    public static synchronized void dire(String texte, float vitesse) {
        if (t == null) {
            ATTENTE.add(texte);
            t = new TextToSpeech(App.contexte(), etat -> {
                synchronized (Voix.class) {
                    if (etat == TextToSpeech.SUCCESS) {
                        t.setLanguage(Locale.FRANCE);
                        pret = true;
                        for (String x : ATTENTE) t.speak(x, TextToSpeech.QUEUE_ADD, null, "mapgab");
                    }
                    ATTENTE.clear();
                }
            });
            return;
        }
        if (!pret) {
            ATTENTE.add(texte);
            return;
        }
        t.setSpeechRate(vitesse);
        t.speak(texte, TextToSpeech.QUEUE_ADD, null, "mapgab");
    }
}
