package com.hqpremote.app;

import android.app.Notification;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.net.Uri;
import android.os.Build;
import android.os.IBinder;

import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Runs in the background while "notifications" is on: asks the PC every 20 seconds (only on
 * Wi-Fi) for new alerts (clipping, processing too slow, DAC disconnected, a timer that failed)
 * and shows each one as a notification.
 */
public class MonitorService extends Service {
    private volatile boolean running;
    private Thread worker;
    private long since = -1;          // -1: first ask only where the PC's list is, don't repeat old alerts
    private String boot = "";

    /** Start or stop the service to match the setting. */
    static void sync(Context c) {
        Intent i = new Intent(c, MonitorService.class);
        try {
            if (Net.notifyOn(c)) c.startForegroundService(i);
            else c.stopService(i);
        } catch (Exception ignored) {     // not allowed to start from the background right now
        }
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        Notif.channels(this);
        Notification n = Notif.build(this, Notif.CH_MONITOR, getString(R.string.mon_title),
                getString(R.string.mon_text), true);
        try {
            if (Build.VERSION.SDK_INT >= 34) startForeground(Notif.ID_MONITOR, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
            else startForeground(Notif.ID_MONITOR, n);
        } catch (Exception e) {           // Android did not allow it right now; the app starts it again when opened
            stopSelf();
            return START_NOT_STICKY;
        }
        if (!Net.notifyOn(this)) {
            stopSelf();
            return START_NOT_STICKY;
        }
        if (worker == null || !worker.isAlive()) {
            running = true;
            worker = new Thread(this::loop, "hqp-monitor");
            worker.start();
        }
        return START_STICKY;
    }

    private void loop() {
        while (running) {
            long wait = 60000;
            if (Net.onLocalNetwork(this)) {
                try {
                    poll();
                    wait = 20000;
                } catch (Exception e) {
                    wait = 60000;          // PC off or away from home: ask less often
                }
            }
            try {
                Thread.sleep(wait);
            } catch (InterruptedException e) {
                return;
            }
        }
    }

    private void poll() throws Exception {
        JSONObject j = new JSONObject(Net.call(this, "/api/alerts?since=" + since + "&boot=" + Uri.encode(boot), null, 8000));
        JSONArray a = j.optJSONArray("alerts");
        if (since >= 0 && a != null) {
            for (int i = 0; i < a.length(); i++) {
                JSONObject o = a.getJSONObject(i);
                String text = Net.zh() ? o.optString("zh") : o.optString("en");
                Notif.show(this, 100 + (int) (o.optLong("id") % 50), Notif.CH_ALERT, title(o.optString("kind")), text);
            }
        }
        since = j.optLong("last", 0);
        boot = j.optString("boot", "");
    }

    private String title(String kind) {
        switch (kind) {
            case "clip": return getString(R.string.k_clip);
            case "slow": return getString(R.string.k_slow);
            case "output": return getString(R.string.k_output);
            case "dac": return getString(R.string.k_dac);
            case "schedule": return getString(R.string.k_schedule);
            case "ready": return getString(R.string.k_ready);
            default: return getString(R.string.app_name);
        }
    }

    @Override
    public void onDestroy() {
        running = false;
        if (worker != null) worker.interrupt();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) { return null; }
}
