package com.hqpremote.app;

import android.content.Context;
import android.content.SharedPreferences;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Locale;

/** Settings and network calls shared by the app screen, the quick-settings tile and the background parts. */
final class Net {
    // Defaults come from Defaults.java, which build.ps1 generates (empty in the public build:
    // the app then asks for the PC's address on first launch).
    static final String DEF_HOST = Defaults.HOST;
    static final String DEF_MAC = Defaults.MAC;
    static final String DEF_BCAST = Defaults.BCAST;

    private Net() {}

    static SharedPreferences prefs(Context c) { return c.getSharedPreferences("cfg", Context.MODE_PRIVATE); }
    static String host(Context c) { return prefs(c).getString("host", DEF_HOST); }
    static String mac(Context c) { return prefs(c).getString("mac", DEF_MAC); }
    static String bcast(Context c) { return prefs(c).getString("bcast", DEF_BCAST); }
    static String pin(Context c) { return prefs(c).getString("pin", ""); }
    static boolean configured(Context c) { return !host(c).trim().isEmpty(); }
    static boolean notifyOn(Context c) { return prefs(c).getBoolean("notify", true); }
    static boolean zh() { return Locale.getDefault().getLanguage().startsWith("zh"); }

    static volatile String lastError = "";

    /** True when the HQP Remote server answers. Any HTTP reply (even 401 with a PIN) means the PC is up. */
    static boolean ping(Context c) {
        if (!configured(c)) { lastError = "no address"; return false; }
        HttpURLConnection h = null;
        try {
            h = (HttpURLConnection) new URL("http://" + host(c) + "/api/ping").openConnection();
            h.setConnectTimeout(3000);
            h.setReadTimeout(8000);
            h.setUseCaches(false);
            int code = h.getResponseCode();
            lastError = "HTTP " + code;
            return code > 0 && code < 500;
        } catch (Exception e) {
            lastError = e.getClass().getSimpleName() + (e.getMessage() != null ? ": " + e.getMessage() : "");
            return false;
        } finally {
            if (h != null) h.disconnect();
        }
    }

    /** GET (body == null) or POST a JSON body; returns the reply, throws on network or HTTP errors. */
    static String call(Context c, String path, String body, int readTimeoutMs) throws Exception {
        HttpURLConnection h = (HttpURLConnection) new URL("http://" + host(c) + path).openConnection();
        try {
            h.setConnectTimeout(3000);
            h.setReadTimeout(readTimeoutMs);
            h.setUseCaches(false);
            h.setRequestProperty("X-PIN", pin(c));
            if (body != null) {
                byte[] b = body.getBytes(StandardCharsets.UTF_8);
                h.setRequestMethod("POST");
                h.setDoOutput(true);
                h.setRequestProperty("Content-Type", "application/json");
                h.setFixedLengthStreamingMode(b.length);
                OutputStream o = h.getOutputStream();
                o.write(b);
                o.close();
            }
            int code = h.getResponseCode();
            InputStream in = code < 400 ? h.getInputStream() : h.getErrorStream();
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            if (in != null) {
                byte[] buf = new byte[4096];
                int n;
                while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
                in.close();
            }
            if (code >= 400) throw new Exception("HTTP " + code);
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        } finally {
            h.disconnect();
        }
    }

    /** Wake-on-LAN magic packet, a few times, to the home subnet and to the global broadcast. */
    static void sendWol(Context c) throws Exception {
        byte[] mac = parseMac(mac(c));
        if (mac == null) throw new IllegalArgumentException("MAC");
        byte[] pkt = new byte[6 + 16 * 6];
        for (int i = 0; i < 6; i++) pkt[i] = (byte) 0xFF;
        for (int i = 0; i < 16; i++) System.arraycopy(mac, 0, pkt, 6 + i * 6, 6);
        DatagramSocket s = new DatagramSocket();
        try {
            s.setBroadcast(true);
            String[] targets = {bcast(c), "255.255.255.255"};
            for (int round = 0; round < 3; round++) {
                for (String t : targets) {
                    if (t == null || t.isEmpty()) continue;
                    InetAddress a = InetAddress.getByName(t);
                    s.send(new DatagramPacket(pkt, pkt.length, a, 9));
                    s.send(new DatagramPacket(pkt, pkt.length, a, 7));
                }
                Thread.sleep(300);
            }
        } finally {
            s.close();
        }
    }

    static byte[] parseMac(String s) {
        String hex = s == null ? "" : s.replaceAll("[^0-9A-Fa-f]", "");
        if (hex.length() != 12) return null;
        byte[] b = new byte[6];
        for (int i = 0; i < 6; i++) b[i] = (byte) Integer.parseInt(hex.substring(i * 2, i * 2 + 2), 16);
        return b;
    }

    /** On Wi-Fi or Ethernet: the PC can only be reached on the home network. */
    static boolean onLocalNetwork(Context c) {
        ConnectivityManager cm = (ConnectivityManager) c.getSystemService(Context.CONNECTIVITY_SERVICE);
        if (cm == null) return true;
        Network n = cm.getActiveNetwork();
        NetworkCapabilities nc = n == null ? null : cm.getNetworkCapabilities(n);
        return nc != null && (nc.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
                || nc.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET));
    }
}
