package fr.mapgab.mobile;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.Process;

/** Dans un processus à part : attend que MapGab soit fermé, puis le rouvre. Comme il reste à l'écran, Android l'autorise. */
public class Relance extends Activity {
    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        Process.killProcess(getIntent().getIntExtra("pid", 0));
        new Handler(Looper.getMainLooper()).postDelayed(() -> {
            startActivity(new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK));
            finish();
            new Handler(Looper.getMainLooper()).postDelayed(() -> Process.killProcess(Process.myPid()), 1500);
        }, 700);
    }
}
