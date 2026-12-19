package com.hqpremote.app;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.text.InputType;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

/**
 * HQP Remote for Android.
 * - When the PC answers, shows the HQP Remote web page (all its functions).
 * - When it does not, shows a "power on" screen that sends a Wake-on-LAN magic packet,
 *   waits for the PC and asks it to start HQPlayer.
 * - Optionally keeps a small background service that shows problems as notifications.
 */
public class MainActivity extends Activity {
    private static final int WAKE_ROUNDS = 80;        // x 3 s = 4 minutes

    private final Handler ui = new Handler(Looper.getMainLooper());
    private WebView web;
    private LinearLayout offline;
    private TextView status;
    private Button wakeBtn;
    private boolean webLoaded = false;
    private boolean showingWeb = false;
    private boolean resumed = false;
    private int waking = 0;          // remaining poll rounds after a wake, 0 = not waking
    private int failures = 0;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        getWindow().setStatusBarColor(Color.parseColor("#111827"));
        getWindow().setNavigationBarColor(Color.parseColor("#111827"));
        Notif.channels(this);

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.parseColor("#111827"));

        web = new WebView(this);
        WebSettings ws = web.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setCacheMode(WebSettings.LOAD_DEFAULT);
        web.addJavascriptInterface(new Bridge(), "HQPApp");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedError(WebView v, WebResourceRequest req, WebResourceError err) {
                if (req.isForMainFrame()) {
                    webLoaded = false;
                    showOffline(getString(R.string.cant_reach));
                }
            }
        });
        root.addView(web, new FrameLayout.LayoutParams(-1, -1));

        offline = buildOfflineView();
        root.addView(offline, new FrameLayout.LayoutParams(-1, -1));
        setContentView(root);

        showOffline(getString(R.string.checking));
        wakeBtn.setEnabled(false);
        startNotifications();
        if (!Net.configured(this)) {           // first launch of the public build: ask for the PC's address
            showOffline(getString(R.string.setup_needed));
            openSettings();
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        resumed = true;
        failures = 0;
        if (waking == 0) check();
        ui.postDelayed(poll, 10000);
    }

    @Override
    protected void onPause() {
        super.onPause();
        resumed = false;
        ui.removeCallbacks(poll);
    }

    // Periodic check while the app is in front: notices the PC going to sleep or shutting down.
    private final Runnable poll = new Runnable() {
        @Override public void run() {
            if (!resumed) return;
            if (waking == 0) check();
            ui.postDelayed(this, 10000);
        }
    };

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_BACK && showingWeb && web.canGoBack()) {
            web.goBack();
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    // ------------------------------------------------------------------ notifications

    /** Ask for the notification permission (Android 13+) if needed, then start or stop the alert service. */
    private void startNotifications() {
        if (Net.notifyOn(this) && Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);
            return;
        }
        MonitorService.sync(this);
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] results) {
        MonitorService.sync(this);
    }

    // ------------------------------------------------------------------ UI

    private int dp(int v) { return (int) (v * getResources().getDisplayMetrics().density + 0.5f); }

    private Button button(String text, String color) {
        Button bt = new Button(this);
        bt.setText(text);
        bt.setAllCaps(false);
        bt.setTextColor(Color.WHITE);
        bt.setTextSize(17);
        GradientDrawable g = new GradientDrawable();
        g.setColor(Color.parseColor(color));
        g.setCornerRadius(dp(14));
        bt.setBackground(g);
        bt.setPadding(dp(16), dp(14), dp(16), dp(14));
        return bt;
    }

    private LinearLayout buildOfflineView() {
        LinearLayout l = new LinearLayout(this);
        l.setOrientation(LinearLayout.VERTICAL);
        l.setGravity(Gravity.CENTER);
        l.setPadding(dp(28), dp(28), dp(28), dp(28));
        l.setBackgroundColor(Color.parseColor("#111827"));

        TextView title = new TextView(this);
        title.setText(R.string.app_name);
        title.setTextColor(Color.WHITE);
        title.setTextSize(26);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setGravity(Gravity.CENTER);
        l.addView(title);

        status = new TextView(this);
        status.setTextColor(Color.parseColor("#cbd5e1"));
        status.setTextSize(15);
        status.setGravity(Gravity.CENTER);
        status.setPadding(0, dp(18), 0, dp(30));
        l.addView(status);

        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.bottomMargin = dp(14);

        wakeBtn = button(getString(R.string.wake), "#2563eb");
        wakeBtn.setTextSize(20);
        wakeBtn.setPadding(dp(16), dp(22), dp(16), dp(22));
        wakeBtn.setOnClickListener(v -> wake());
        l.addView(wakeBtn, lp);

        Button retry = button(getString(R.string.retry), "#374151");
        retry.setOnClickListener(v -> { status.setText(R.string.checking); check(); });
        l.addView(retry, lp);

        Button settings = button(getString(R.string.settings), "#374151");
        settings.setOnClickListener(v -> openSettings());
        l.addView(settings, lp);
        return l;
    }

    private void showOffline(String msg) {
        showingWeb = false;
        offline.setVisibility(View.VISIBLE);
        web.setVisibility(View.GONE);
        status.setText(msg);
        wakeBtn.setEnabled(waking == 0);
    }

    private void showWeb() {
        if (!webLoaded) {
            web.loadUrl("http://" + Net.host(this) + "/");
            webLoaded = true;
        }
        showingWeb = true;
        web.setVisibility(View.VISIBLE);
        offline.setVisibility(View.GONE);
    }

    private void openSettings() {
        LinearLayout l = new LinearLayout(this);
        l.setOrientation(LinearLayout.VERTICAL);
        l.setPadding(dp(20), dp(8), dp(20), 0);
        EditText h = field(l, getString(R.string.f_host), Net.host(this), InputType.TYPE_TEXT_VARIATION_URI);
        EditText m = field(l, getString(R.string.f_mac), Net.mac(this), InputType.TYPE_CLASS_TEXT);
        EditText bc = field(l, getString(R.string.f_bcast), Net.bcast(this), InputType.TYPE_TEXT_VARIATION_URI);
        EditText pin = field(l, getString(R.string.f_pin), Net.pin(this), InputType.TYPE_NUMBER_VARIATION_PASSWORD);
        TextView setupHint = new TextView(this);
        setupHint.setText(R.string.f_setup_hint);
        setupHint.setTextSize(12);
        setupHint.setPadding(0, dp(6), 0, 0);
        l.addView(setupHint);
        CheckBox notify = new CheckBox(this);
        notify.setText(R.string.f_notify);
        notify.setChecked(Net.notifyOn(this));
        notify.setPadding(0, dp(12), 0, 0);
        l.addView(notify);
        TextView hint = new TextView(this);
        hint.setText(R.string.f_notify_hint);
        hint.setTextSize(12);
        hint.setPadding(0, dp(4), 0, dp(8));
        l.addView(hint);
        new AlertDialog.Builder(this)
                .setTitle(R.string.settings)
                .setView(l)
                .setPositiveButton(R.string.save, (d, w) -> {
                    String hv = h.getText().toString().trim().replaceFirst("^https?://", "").replaceAll("/+$", "");
                    Net.prefs(this).edit().putString("host", hv)
                            .putString("mac", m.getText().toString().trim())
                            .putString("bcast", bc.getText().toString().trim())
                            .putString("pin", pin.getText().toString().trim())
                            .putBoolean("notify", notify.isChecked()).apply();
                    webLoaded = false;
                    status.setText(R.string.checking);
                    check();
                    startNotifications();
                })
                .setNeutralButton(R.string.app_perms, (d, w) -> {
                    try {
                        startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                                Uri.fromParts("package", getPackageName(), null)));
                    } catch (Exception ignored) {
                    }
                })
                .setNegativeButton(R.string.cancel, null)
                .show();
    }

    private EditText field(LinearLayout parent, String label, String value, int type) {
        TextView t = new TextView(this);
        t.setText(label);
        t.setPadding(0, dp(12), 0, 0);
        parent.addView(t);
        EditText e = new EditText(this);
        e.setSingleLine(true);
        e.setInputType(type == InputType.TYPE_NUMBER_VARIATION_PASSWORD
                ? InputType.TYPE_CLASS_NUMBER | type : InputType.TYPE_CLASS_TEXT | type);
        e.setText(value);
        parent.addView(e);
        return e;
    }

    // ------------------------------------------------------------------ network

    private void check() {
        if (!Net.configured(this)) { showOffline(getString(R.string.setup_needed)); return; }
        new Thread(() -> {
            boolean up = Net.ping(this);
            ui.post(() -> {
                if (waking > 0) return;
                if (up) {
                    failures = 0;
                    showWeb();
                } else if (!showingWeb || ++failures >= 2) {
                    failures = 0;
                    webLoaded = false;
                    showOffline(getString(R.string.pc_off) + "\n\n(" + Net.host(this) + " · " + Net.lastError + ")");
                }
            });
        }).start();
    }

    private void wake() {
        if (Net.parseMac(Net.mac(this)) == null) {
            status.setText(R.string.bad_mac);
            return;
        }
        waking = WAKE_ROUNDS;
        wakeBtn.setEnabled(false);
        status.setText(R.string.sending);
        new Thread(() -> {
            String err = null;
            try {
                Net.sendWol(this);
            } catch (Exception e) {
                err = e.getMessage();
            }
            final String fe = err;
            ui.post(() -> {
                if (fe != null) {
                    waking = 0;
                    showOffline(getString(R.string.send_failed) + fe);
                } else {
                    status.setText(R.string.waiting);
                    ui.postDelayed(waitUp, 3000);
                }
            });
        }).start();
    }

    private final Runnable waitUp = new Runnable() {
        @Override public void run() {
            new Thread(() -> {
                boolean up = Net.ping(MainActivity.this);
                if (up) {
                    // The PC is up: ask it to start HQPlayer (as set on the PC: profile, or not at all).
                    ui.post(() -> status.setText(R.string.readying));
                    try {
                        Net.call(MainActivity.this, "/api/ready", "{}", 20000);
                    } catch (Exception ignored) {          // wrong PIN or an older PC side: just open the page
                    }
                }
                ui.post(() -> {
                    if (up) {
                        waking = 0;
                        webLoaded = false;
                        showWeb();
                    } else if (--waking > 0) {
                        status.setText(getString(R.string.waiting) + "  " + ((WAKE_ROUNDS - waking) * 3) + " s");
                        ui.postDelayed(waitUp, 3000);
                    } else {
                        showOffline(getString(R.string.wake_timeout));
                    }
                });
            }).start();
        }
    };

    /** Lets the web page ask the app to wake the PC or open settings. */
    private class Bridge {
        @JavascriptInterface public void wake() { ui.post(MainActivity.this::wake); }
        @JavascriptInterface public void settings() { ui.post(MainActivity.this::openSettings); }
    }
}
