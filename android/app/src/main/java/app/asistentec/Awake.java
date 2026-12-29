package app.asistentec;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;
import android.util.Log;

import java.util.LinkedHashSet;
import java.util.Set;

/** Mientras se inicia sesión en el navegador o hay un encargo en marcha, Android no duerme la app. */
public class Awake extends Service {
    private static final Set<String> reasons = new LinkedHashSet<>(); // solo se toca en el hilo principal
    private static Awake now;

    static void hold(Context context, String why, boolean on) {
        if (on ? !reasons.add(why) : !reasons.remove(why)) return;
        if (now != null) now.show();
        else if (on && reasons.size() == 1) {
            try {
                context.startForegroundService(new Intent(context, Awake.class));
            } catch (IllegalStateException e) { // la app ya no está a la vista: Android no deja empezar ahora
                Log.w("Asistentec", "Sin servicio", e);
            }
        }
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int id) {
        now = this;
        show();
        return START_NOT_STICKY;
    }

    private void show() {
        NotificationManager manager = getSystemService(NotificationManager.class);
        manager.createNotificationChannel(new NotificationChannel("en-marcha", "En marcha", NotificationManager.IMPORTANCE_LOW));
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
        boolean login = reasons.contains("login");
        Notification note = new Notification.Builder(this, "en-marcha")
                .setSmallIcon(R.drawable.aviso)
                .setContentTitle(login ? "Iniciando sesión" : "Haciendo tu encargo")
                .setContentText(login ? "Cuando termines en el navegador, toca aquí para volver." : "Toca aquí para ver cómo va.")
                .setContentIntent(open)
                .setOngoing(true)
                .build();
        // Siempre se enseña primero, aunque ya no haga falta: Android lo exige al arrancar el servicio.
        if (Build.VERSION.SDK_INT >= 29) startForeground(1_000_001, note, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        else startForeground(1_000_001, note);
        if (reasons.isEmpty()) end();
    }

    private void end() {
        now = null;
        stopForeground(STOP_FOREGROUND_REMOVE);
        stopSelf();
    }

    @Override
    public void onTimeout(int id, int type) {
        end();
    }

    @Override
    public void onDestroy() {
        if (now == this) now = null;
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
