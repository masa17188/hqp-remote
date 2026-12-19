package com.hqpremote.app;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;

/** Notification channels and helpers. */
final class Notif {
    static final String CH_ALERT = "alerts", CH_POWER = "power", CH_MONITOR = "monitor";
    static final int ID_MONITOR = 1, ID_POWER = 2;

    private Notif() {}

    static void channels(Context c) {
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        if (nm == null) return;
        nm.createNotificationChannel(new NotificationChannel(CH_ALERT, c.getString(R.string.ch_alerts),
                NotificationManager.IMPORTANCE_HIGH));
        nm.createNotificationChannel(new NotificationChannel(CH_POWER, c.getString(R.string.ch_power),
                NotificationManager.IMPORTANCE_DEFAULT));
        NotificationChannel m = new NotificationChannel(CH_MONITOR, c.getString(R.string.ch_monitor),
                NotificationManager.IMPORTANCE_MIN);
        m.setShowBadge(false);
        nm.createNotificationChannel(m);
    }

    static PendingIntent openApp(Context c) {
        Intent i = new Intent(c, MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        return PendingIntent.getActivity(c, 0, i, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    static Notification build(Context c, String channel, String title, String text, boolean ongoing) {
        return new Notification.Builder(c, channel)
                .setSmallIcon(R.drawable.ic_power)
                .setContentTitle(title)
                .setContentText(text)
                .setStyle(new Notification.BigTextStyle().bigText(text))
                .setContentIntent(openApp(c))
                .setAutoCancel(!ongoing)
                .setOngoing(ongoing)
                .setShowWhen(!ongoing)
                .build();
    }

    static void show(Context c, int id, String channel, String title, String text) {
        channels(c);
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        try {
            if (nm != null) nm.notify(id, build(c, channel, title, text, false));
        } catch (SecurityException ignored) {          // notifications not allowed
        }
    }
}
