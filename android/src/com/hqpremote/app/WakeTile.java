package com.hqpremote.app;

import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;

/**
 * "HQP power on" button in the quick-settings panel (pull down from the top of the screen).
 * PC off: sends the power-on signal; a background job then gets HQPlayer ready and
 * notifies. PC on: opens the app.
 */
public class WakeTile extends TileService {
    private final Handler ui = new Handler(Looper.getMainLooper());
    private volatile Boolean up = null;

    private void show(int state, int subtitle) {
        Tile t = getQsTile();
        if (t == null) return;
        t.setLabel(getString(R.string.tile_label));
        t.setState(state);
        if (Build.VERSION.SDK_INT >= 29) t.setSubtitle(getString(subtitle));
        t.updateTile();
    }

    @Override
    public void onStartListening() {
        up = null;
        show(Tile.STATE_INACTIVE, R.string.tile_checking);
        final Context app = getApplicationContext();
        new Thread(() -> {
            boolean u = Net.onLocalNetwork(app) && Net.ping(app);
            up = u;
            ui.post(() -> show(u ? Tile.STATE_ACTIVE : Tile.STATE_INACTIVE, u ? R.string.tile_on : R.string.tile_off));
        }).start();
    }

    @Override
    public void onClick() {
        if (Boolean.TRUE.equals(up)) {
            Intent i = new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            if (Build.VERSION.SDK_INT >= 34)
                startActivityAndCollapse(PendingIntent.getActivity(this, 1, i, PendingIntent.FLAG_IMMUTABLE));
            else
                startActivityAndCollapse(i);
            return;
        }
        show(Tile.STATE_ACTIVE, R.string.tile_waking);
        final Context app = getApplicationContext();
        new Thread(() -> {
            try {
                Net.sendWol(app);
                ReadyJob.schedule(app);
            } catch (Exception e) {
                Notif.show(app, Notif.ID_POWER, Notif.CH_POWER, app.getString(R.string.tile_label),
                        app.getString(R.string.send_failed) + e.getMessage());
            }
        }).start();
    }
}
