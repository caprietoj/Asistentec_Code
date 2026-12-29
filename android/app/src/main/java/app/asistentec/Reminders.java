package app.asistentec;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Recordatorios que avisan aunque la app esté cerrada o el teléfono se haya reiniciado. */
public class Reminders extends BroadcastReceiver {
    private static final String CHANNEL = "recordatorios";

    private static SharedPreferences saved(Context context) {
        return context.getSharedPreferences("recordatorios", Context.MODE_PRIVATE);
    }

    private static PendingIntent alarm(Context context, int id, String title) {
        Intent intent = new Intent(context, Reminders.class).setAction("app.asistentec.AVISO").putExtra("id", id).putExtra("title", title);
        return PendingIntent.getBroadcast(context, id, intent, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    /** Cambia todas las alarmas por las de esta lista: [{id, title, at}]. */
    static void schedule(Context context, String list) throws JSONException {
        AlarmManager alarms = context.getSystemService(AlarmManager.class);
        JSONArray old = new JSONArray(saved(context).getString("list", "[]"));
        for (int i = 0; i < old.length(); i++) alarms.cancel(alarm(context, old.getJSONObject(i).getInt("id"), ""));
        JSONArray now = new JSONArray(list);
        for (int i = 0; i < now.length(); i++) {
            JSONObject task = now.getJSONObject(i);
            PendingIntent intent = alarm(context, task.getInt("id"), task.getString("title"));
            long at = task.getLong("at");
            if (Build.VERSION.SDK_INT < 31 || alarms.canScheduleExactAlarms()) alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, intent);
            else alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, intent);
        }
        saved(context).edit().putString("list", list).apply();
    }

    @Override
    public void onReceive(Context context, Intent intent) {
        if (!"app.asistentec.AVISO".equals(intent.getAction())) {
            // El teléfono se reinició o la app se actualizó: las alarmas se pierden y hay que volver a ponerlas.
            try {
                schedule(context, saved(context).getString("list", "[]"));
            } catch (JSONException ignored) {
                // Sin lista válida no hay nada que avisar.
            }
            return;
        }
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        manager.createNotificationChannel(new NotificationChannel(CHANNEL, "Recordatorios", NotificationManager.IMPORTANCE_HIGH));
        PendingIntent open = PendingIntent.getActivity(context, 0, new Intent(context, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
        manager.notify(intent.getIntExtra("id", 0), new Notification.Builder(context, CHANNEL)
                .setSmallIcon(R.drawable.aviso)
                .setContentTitle("Recordatorio")
                .setContentText(intent.getStringExtra("title"))
                .setContentIntent(open)
                .setAutoCancel(true)
                .build());
    }
}
