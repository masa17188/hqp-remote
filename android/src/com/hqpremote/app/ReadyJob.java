package com.hqpremote.app;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.os.Build;

import org.json.JSONObject;

/**
 * After the quick-settings tile sent the power-on signal: wait for the PC, ask it to get
 * HQPlayer ready (/api/ready), and tell the result in a notification. Runs without the app open.
 */
public class ReadyJob extends JobService {
    private static final int JOB_ID = 7;
    private volatile boolean stopped;

    static void schedule(Context c) {
        JobScheduler js = c.getSystemService(JobScheduler.class);
        if (js == null) return;
        ComponentName cn = new ComponentName(c, ReadyJob.class);
        if (Build.VERSION.SDK_INT >= 31) {
            try {           // "expedited" starts right away
                if (js.schedule(new JobInfo.Builder(JOB_ID, cn).setExpedited(true)
                        .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).build()) == JobScheduler.RESULT_SUCCESS) return;
            } catch (Exception ignored) {
            }
        }
        js.schedule(new JobInfo.Builder(JOB_ID, cn).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).build());
    }

    @Override
    public boolean onStartJob(JobParameters p) {
        stopped = false;
        new Thread(() -> {
            run();
            jobFinished(p, false);
        }, "hqp-ready").start();
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters p) {
        stopped = true;
        return true;            // cut short by the system: run again later
    }

    private void say(int res, Object... args) {
        Notif.show(this, Notif.ID_POWER, Notif.CH_POWER, getString(R.string.tile_label), getString(res, args));
    }

    private static void nap(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException ignored) {
        }
    }

    private void run() {
        say(R.string.n_waiting);
        long end = System.currentTimeMillis() + 5 * 60_000;
        boolean up = false;
        while (!stopped && System.currentTimeMillis() < end) {
            if (Net.ping(this)) {
                up = true;
                break;
            }
            nap(4000);
        }
        if (stopped) return;
        if (!up) {
            say(R.string.n_timeout);
            return;
        }
        String action = "";
        try {
            action = new JSONObject(Net.call(this, "/api/ready", "{}", 20000)).optString("action");
        } catch (Exception ignored) {           // wrong PIN or an older PC side
        }
        if (action.isEmpty() || "none".equals(action)) {
            say(R.string.n_up);
            return;
        }
        long end2 = System.currentTimeMillis() + 150_000;
        while (!stopped && System.currentTimeMillis() < end2) {
            try {
                JSONObject s = new JSONObject(Net.call(this, "/api/status", null, 20000));
                if (s.optBoolean("ok")) {
                    say(R.string.n_ready, s.optString("active"));
                    return;
                }
                if (s.optBoolean("dac_wait")) {
                    say(R.string.n_dac);
                    return;
                }
                if (s.optBoolean("stuck")) {
                    say(R.string.n_stuck);
                    return;
                }
            } catch (Exception ignored) {
            }
            nap(4000);
        }
        if (!stopped) say(R.string.n_slow);
    }
}
