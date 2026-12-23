"use strict";
/*
 * HQP Remote - Roon extension (optional).
 *
 * Lets server.py pause, play and seek the Roon zone that feeds HQPlayer, for the comparison
 * panel. server.py starts this program and talks to it over stdin/stdout, one JSON object per
 * line, so it opens no network port of its own. It exits when server.py goes away.
 *
 *   in : {"id":1,"cmd":"control","zone":"<zone_id>","arg":"pause"|"play"|"next"|"previous"}
 *        {"id":2,"cmd":"seek","zone":"<zone_id>","arg":<seconds>}
 *        {"id":3,"cmd":"watch","zone":"<zone_id>"}                       send the queue of this zone
 *        {"id":4,"cmd":"from_here","zone":"<zone_id>","arg":<queue item id>}
 *        {"id":5,"cmd":"settings","zone":"<zone_id>","arg":{"shuffle":true,"auto_radio":false,"loop":"loop"}}
 *        {"id":6,"cmd":"transfer","zone":"<zone_id>","arg":"<other zone_id>"}
 *        {"id":7,"cmd":"browse","zone":"<zone_id>","arg":{"hierarchy":"search","input":"...",...}}
 *        {"id":8,"cmd":"act","zone":"<zone_id>","arg":{"hierarchy":"albums","level":1,"item_key":"...","name":"play"}}
 *   out: {"t":"state","paired":true,"core":"...","zones":[...]}
 *        {"t":"seek","zone":"<zone_id>","seek":<seconds>}
 *        {"t":"queue","zone":"<zone_id>","items":[...]}
 *        {"t":"reply","id":1,"error":false|"...","data":{...}}
 *
 * Usage: node roon.js [core-host[:port]]   (without a host the core is found automatically)
 *
 * Author: Marcus17 (Toronto) - https://github.com/masa17188   License: MIT
 * Uses node-roon-api, node-roon-api-transport and node-roon-api-browse by Roon Labs (Apache-2.0).
 * Not affiliated with Roon Labs or Signalyst.
 */
const fs = require("fs");
const path = require("path");
const RoonApi = require("node-roon-api");
const RoonApiTransport = require("node-roon-api-transport");
let RoonApiBrowse = null;
try { RoonApiBrowse = require("node-roon-api-browse"); } catch (e) { /* the library pages are left out */ }

const STATE = path.join(__dirname, "roon_state.json");      // pairing token: private
const send = o => process.stdout.write(JSON.stringify(o) + "\n");

let core = null, transport = null, library = null, seen = false;          // seen: a core answered (it may not be enabled yet)

function zoneInfo(z) {
  const n = z.now_playing || {};
  return {
    id: z.zone_id, name: z.display_name, outputs: (z.outputs || []).map(o => o.display_name),
    state: z.state, can_seek: !!z.is_seek_allowed,
    can_play: !!z.is_play_allowed, can_pause: !!z.is_pause_allowed, can_next: !!z.is_next_allowed, can_prev: !!z.is_previous_allowed,
    seek: typeof n.seek_position === "number" ? n.seek_position : null,
    length: typeof n.length === "number" ? n.length : null,
    title: n.three_line ? n.three_line.line1 || "" : "", artist: n.three_line ? n.three_line.line2 || "" : "",
    album: n.three_line ? n.three_line.line3 || "" : "", image: n.image_key || "",
    settings: z.settings || {}, left: z.queue_items_remaining || 0,
  };
}
function sendState() {
  send({ t: "state", paired: !!core, seen, browse: !!library, core: core ? core.display_name : "",
         host: core ? core.moo.transport.host : "", port: core ? core.moo.transport.port : 0,   // for cover art
         zones: transport && transport._zones ? Object.values(transport._zones).map(zoneInfo) : [] });
}

const roon = new RoonApi({
  extension_id: "com.github.masa17188.hqp-remote",
  display_name: "HQP Remote",
  display_version: "1.0",
  publisher: "Marcus17",
  email: "none@example.invalid",
  website: "https://github.com/masa17188/hqplayer-remote",
  log_level: "none",                                          // stdout is the data channel
  get_persisted_state: () => { try { return JSON.parse(fs.readFileSync(STATE, "utf8")) || {}; } catch (e) { return {}; } },
  set_persisted_state: s => { try { fs.writeFileSync(STATE, JSON.stringify(s)); } catch (e) { console.error(String(e)); } },
  core_paired: c => {
    core = c; transport = c.services.RoonApiTransport; library = c.services.RoonApiBrowse || null; watch.zone = "";
    transport.subscribe_zones((response, msg) => {
      const onlySeek = response === "Changed" && msg && msg.zones_seek_changed
        && !msg.zones_changed && !msg.zones_added && !msg.zones_removed;
      if (onlySeek) for (const z of msg.zones_seek_changed) send({ t: "seek", zone: z.zone_id, seek: z.seek_position });
      else sendState();
    });
    sendState();
  },
  core_unpaired: () => { core = null; transport = null; library = null; watch.zone = ""; sendState(); },
});
roon.init_services({ required_services: [RoonApiTransport], optional_services: RoonApiBrowse ? [RoonApiBrowse] : [] });

// The queue of one zone, kept up to date by Roon
const watch = { zone: "", sub: null, items: [] };
const queueItem = q => ({ id: q.queue_item_id, length: q.length || 0, image: q.image_key || "",
  title: q.three_line ? q.three_line.line1 || "" : "", artist: q.three_line ? q.three_line.line2 || "" : "", album: q.three_line ? q.three_line.line3 || "" : "" });
function watchQueue(zone) {
  if (watch.zone === zone) return send({ t: "queue", zone, items: watch.items });
  if (watch.sub && watch.sub.unsubscribe) try { watch.sub.unsubscribe(); } catch (e) {}
  watch.zone = zone; watch.items = [];
  watch.sub = transport.subscribe_queue(zone, 100, (response, msg) => {
    if (watch.zone !== zone || !msg) return;
    if (msg.items) watch.items = msg.items.map(queueItem);
    for (const c of msg.changes || []) {
      if (c.operation === "remove") watch.items.splice(c.index, c.count);
      else if (c.operation === "insert") watch.items.splice(c.index, 0, ...(c.items || []).map(queueItem));
    }
    send({ t: "queue", zone, items: watch.items });
  });
}
// One step in Roon's library, and the entries of the list it leads to.
const HIER = ["browse", "search", "albums", "artists", "composers", "genres", "playlists", "internet_radio"];
function browse(zone, a, done) {
  if (!library) return done("no_library");
  if (!a || !HIER.includes(a.hierarchy)) return done("bad_command");
  const base = { hierarchy: a.hierarchy, multi_session_key: String(a.session || "page") };
  if (a.letters) return letters(base, a.level, done);
  const load = list => library.load(Object.assign({ offset: a.offset || 0, count: 100, level: list ? list.level : a.level }, base), (err, b) =>
    done(err, err ? null : { list: b.list, offset: b.offset, items: (b.items || []).map(i => ({ title: i.title, subtitle: i.subtitle || "", image: i.image_key || "", key: i.item_key || "", hint: i.hint || "", ask: i.input_prompt ? i.input_prompt.prompt : "" })) }));
  if (a.more) return load(null);
  const o = Object.assign({ zone_or_output_id: zone }, base);
  for (const k of ["item_key", "input", "pop_all", "pop_levels"]) if (a[k] !== undefined && a[k] !== "") o[k] = a[k];
  toLevel(zone, base, a.pop_all ? undefined : a.level, bad => bad ? done(bad) : library.browse(o, (err, b) => {
    if (err) return done(err);
    if (b.action === "list") return load(b.list);
    done(b.action === "message" && b.is_error ? b.message || "error" : false, { done: b.action, message: b.message || "" });
  }));
}
// Roon keeps a stack of open lists per session. The page says which level its entry belongs to.
function toLevel(zone, base, level, next) {
  if (!Number.isInteger(level)) return next(false);
  library.load(Object.assign({ offset: 0, count: 1 }, base), (err, b) => {
    if (err) return next(err);
    const n = b.list.level - level;
    if (n < 0) return next("InvalidItemKey");
    if (!n) return next(false);
    library.browse(Object.assign({ zone_or_output_id: zone, pop_levels: n }, base), e => next(e || false));
  });
}
// "Play Now" and the like for one entry, without a trip through the page for every step
const ACTS = { play: "Play Now", shuffle: "Shuffle", next: "Add Next", queue: "Queue", radio: "Start Radio" };
function act(zone, a, done) {
  if (!library) return done("no_library");
  if (!a || !HIER.includes(a.hierarchy) || !ACTS[a.name] || !a.item_key) return done("bad_command");
  const base = { hierarchy: a.hierarchy, multi_session_key: String(a.session || "page") };
  const go = (key, next) => library.browse(Object.assign({ zone_or_output_id: zone, item_key: key }, base), next);
  const end = (err, b) => done(err || (b && b.action === "message" && b.is_error ? b.message || "error" : false), { done: true });
  const z = transport._zones && transport._zones[zone], shuffled = !!(z && z.settings && z.settings.shuffle);
  const order = (on, next) => on === shuffled ? next() : transport.change_settings(zone, { shuffle: on }, e => e ? done(e) : next());
  const step = (key, left) => go(key, (err, b) => {
    if (err || b.action !== "list") return end(err, b);
    library.load(Object.assign({ offset: 0, count: 20, level: b.list.level }, base), (e2, l) => {
      if (e2) return done(e2);
      const has = n => l.items.find(i => i.hint === "action" && i.title === n), hit = has(ACTS[a.name]);
      if (hit) return a.name === "play" && a.album ? order(false, () => go(hit.item_key, end)) : go(hit.item_key, end);
      const now = a.name === "shuffle" && has(ACTS.play);
      if (now) return order(true, () => go(now.item_key, end));
      const deeper = l.items.find(i => i.hint === "action_list");
      if (deeper && left) return step(deeper.item_key, left - 1);
      done("no_action");
    });
  });
  toLevel(zone, base, a.level, bad => bad ? done(bad) : step(a.item_key, 2));
}
// Where each letter starts in a long list. Roon sorts without "The"; a stray title does not count.
function letters(base, level, done) {
  const L = [], han = /^[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}]/u;
  const first = t => {
    t = t.normalize("NFD").replace(/\p{M}/gu, "").replace(/^[^\p{L}\p{N}]+/u, "").replace(/^the[^\p{L}\p{N}]+/iu, "");
    const c = t.charAt(0).toUpperCase(); return c >= "A" && c <= "Z" ? c : han.test(t) ? "\u4e2d" : "#";
  };
  const read = off => library.load(Object.assign({ offset: off, count: 100, level }, base), (err, b) => {
    if (err) return done(err);
    for (const i of b.items || []) L.push(first(i.title));
    if ((b.items || []).length && L.length < b.list.count) return read(L.length);
    const out = [["#", 0]]; let from = 0;
    for (const c of "ABCDEFGHIJKLMNOPQRSTUVWXYZ\u4e2d") {
      let i = from;
      for (; i < L.length; i++) if (L[i] === c && L.slice(i, i + 5).filter(x => x === c).length >= 3) break;
      if (i === L.length) i = L.indexOf(c, from) >= 0 && L.indexOf(c, from) - from < 300 ? L.indexOf(c, from) : -1;
      if (i >= 0) { out.push([c, i]); from = i; }
    }
    done(false, { letters: out });
  });
  read(0);
}

const target = process.argv[2] || "";
if (target) {
  const [host, port] = target.split(":");
  const connect = () => {
    const moo = roon.ws_connect({ host, port: Number(port) || 9330, onclose: () => { setSeen(false); setTimeout(connect, 5000); } });
    const open = moo.transport.onopen;
    moo.transport.onopen = () => { setSeen(true); open(); };
  };
  connect();
} else {
  roon.start_discovery();
  setInterval(() => setSeen(Object.keys(roon._sood_conns || {}).length > 0), 2000);
}
function setSeen(v) { if (v !== seen) { seen = v; sendState(); } }

let buf = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", d => {
  buf += d;
  for (let i; (i = buf.indexOf("\n")) >= 0; buf = buf.slice(i + 1)) {
    let m; try { m = JSON.parse(buf.slice(0, i)); } catch (e) { continue; }
    const done = (err, data) => send({ t: "reply", id: m.id, error: err || false, data: data || null });
    if (!transport) { done("not_paired"); continue; }
    if (m.cmd === "control" && ["pause", "play", "next", "previous"].includes(m.arg)) transport.control(m.zone, m.arg, e => done(e));
    else if (m.cmd === "seek" && Number.isFinite(m.arg)) transport.seek(m.zone, "absolute", Math.max(0, Math.round(m.arg)), e => done(e));
    else if (m.cmd === "watch") { watchQueue(m.zone); done(false); }
    else if (m.cmd === "from_here") transport.play_from_here(m.zone, m.arg, msg => done(msg && msg.name === "Success" ? false : msg ? msg.name : "NetworkError"));
    else if (m.cmd === "settings") transport.change_settings(m.zone, m.arg || {}, done);
    else if (m.cmd === "transfer") transport.transfer_zone(m.zone, m.arg, done);
    else if (m.cmd === "browse") browse(m.zone, m.arg, done);
    else if (m.cmd === "act") act(m.zone, m.arg, done);
    else done("bad_command");
  }
});
process.stdin.on("end", () => process.exit(0));
process.on("uncaughtException", e => { console.error(e && e.stack || String(e)); process.exit(1); });
sendState();
