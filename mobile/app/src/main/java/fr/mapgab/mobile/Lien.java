package fr.mapgab.mobile;

import java.io.IOException;
import java.util.Arrays;

/**
 * Une liaison ouverte avec un adaptateur OBD, quel que soit son type (Bluetooth, basse consommation, Wi-Fi, câble).
 * Les octets reçus remplissent un tampon ; MapGab (Python) les lit avec un vrai délai d'attente.
 */
public abstract class Lien {
    private byte[] tampon = new byte[4096];
    private int n = 0;
    private final Object verrou = new Object();
    protected volatile boolean ouvert = false;
    private volatile String erreur = null;

    protected abstract void envoyer(byte[] b) throws IOException;

    protected abstract void couper();

    protected void recu(byte[] b, int taille) {
        synchronized (verrou) {
            if (n + taille > tampon.length) {
                if (n + taille > 1 << 20) n = 0;                       // personne ne lit : on ne garde pas tout
                tampon = Arrays.copyOf(tampon, Math.max(tampon.length * 2, n + taille));
            }
            System.arraycopy(b, 0, tampon, n, taille);
            n += taille;
            verrou.notifyAll();
        }
    }

    protected void perdu(String pourquoi) {
        if (ouvert) erreur = pourquoi;
        ouvert = false;
        synchronized (verrou) {
            verrou.notifyAll();
        }
    }

    public boolean estOuvert() {
        return ouvert;
    }

    public int disponible() {
        synchronized (verrou) {
            return n;
        }
    }

    public void vider() {
        synchronized (verrou) {
            n = 0;
        }
    }

    /** Au plus « max » octets ; attend au plus « ms ». Tableau vide si rien n'est arrivé. */
    public byte[] lire(int max, int ms) throws IOException {
        long fin = System.currentTimeMillis() + ms;
        synchronized (verrou) {
            while (n == 0) {
                if (!ouvert) throw new IOException(erreur != null ? erreur : "adaptateur déconnecté");
                long reste = fin - System.currentTimeMillis();
                if (reste <= 0) return new byte[0];
                try {
                    verrou.wait(reste);
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                    return new byte[0];
                }
            }
            int k = Math.min(max, n);
            byte[] r = Arrays.copyOf(tampon, k);
            System.arraycopy(tampon, k, tampon, 0, n - k);
            n -= k;
            return r;
        }
    }

    public void ecrire(byte[] b) throws IOException {
        if (!ouvert) throw new IOException(erreur != null ? erreur : "adaptateur déconnecté");
        envoyer(b);
    }

    public void fermer() {
        ouvert = false;
        couper();
        synchronized (verrou) {
            verrou.notifyAll();
        }
    }
}
