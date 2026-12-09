import { appendFileSync, existsSync, mkdirSync, readdirSync, readFileSync, renameSync, statSync, unlinkSync, writeFileSync } from "node:fs";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { config, connect, disconnectCode, DisconnectReason, sleep } from "./wa.mjs";

const execFileAsync = promisify(execFile);
const HERE = path.dirname(fileURLToPath(import.meta.url));
const CFG = path.join(HERE, "..", "config.json");
const PY = process.env.LOKER_PY || "python3";

let cfg = {}, L = {}, NAMES = [], HOUR_MAX = 8, SENDER_HOUR_MAX = 2, REPLY_GAP = 4, GROUP_COOLDOWN = 15, ALLOW_ALL = false;
let ALLOW = new Set(), GROUPS = new Set(), tanda = 0, loadedOnce = false;
const lastGroupReply = new Map();

// Panel menulis config.json saat kamu menekan tombol; penyimak ikut baca ulang tanpa putus sambungan.
function muat() {
  const lama = ALLOW.size;
  const lamaAll = ALLOW_ALL;
  cfg = config();
  L = cfg.listen || {};
  NAMES = L.names?.length ? L.names : ["loker", "bot"];
  HOUR_MAX = Number.isFinite(L.maxPerHour) ? L.maxPerHour : 8;
  SENDER_HOUR_MAX = Number.isFinite(L.perSenderPerHour) ? L.perSenderPerHour : 2;
  GROUP_COOLDOWN = Number.isFinite(L.groupCooldownSec) ? L.groupCooldownSec : 15;
  ALLOW_ALL = Boolean(L.allowAll);
  ALLOW = new Set((L.allowSenders || []).map(norm));
  GROUPS = new Set([...(cfg.allowedJids || []), ...(cfg.testJids || [])]);
  REPLY_GAP = Number.isFinite(L.replyDelaySec) ? L.replyDelaySec : 4;
  if (loadedOnce && (ALLOW.size !== lama || ALLOW_ALL !== lamaAll)) {
    log(`IZIN\tmode=${ALLOW_ALL ? "semua-anggota" : ALLOW.size + "-orang"}`);
  }
  loadedOnce = true;
}

function segar() {
  try {
    const t = statSync(CFG).mtimeMs;
    if (t === tanda) return;
    tanda = t;
    muat();
  } catch {}
}

const LOG_DIR = path.join(HERE, "log");
const LOG = path.join(LOG_DIR, "listen.log");
const STATE = path.join(LOG_DIR, "listen.state.json");
const READY_FILE = path.join(LOG_DIR, "listen.ready");
const OUTBOX_DIR = path.join(HERE, "outbox");
const LOKER_PY = path.join(HERE, "..", "loker.py");
const ARGV = process.argv.slice(2);
const DRY = ARGV.includes("--dry");
const SIM = ARGV.includes("--sim") ? ARGV[ARGV.indexOf("--sim") + 1] || "" : "";
const seen = new Set();
const lewat = new Map();
const LEWAT_TTL_MS = 10 * 60 * 1000;
let active = null;
segar();
if (!loadedOnce) muat();

function ownSet(diri = {}) {
  const out = new Set();
  for (const v of [diri.id, diri.lid]) {
    if (!v) continue;
    out.add(norm(v));
    const angka = String(v).split("@")[0].split(":")[0];
    if (angka.length > 7) out.add(angka);
  }
  return out;
}

function norm(jid = "") {
  return String(jid).replace(/:[^@]*@/, "@");
}

function log(line) {
  console.log(line);
  try {
    mkdirSync(LOG_DIR, { recursive: true });
    appendFileSync(LOG, `${new Date().toISOString()} ${line}\n`);
  } catch {}
}

function isi(msg) {
  const x = msg?.message || msg || {};
  const w = x.ephemeralMessage?.message || x.viewOnceMessage?.message || x.viewOnceMessageV2?.message ||
    x.viewOnceMessageV2Extension?.message;
  return w ? isi({ message: w }) : x;
}

function textOf(msg) {
  const x = isi(msg);
  if (typeof x.conversation === "string") return x.conversation;
  for (const k of ["extendedTextMessage", "imageMessage", "videoMessage"]) {
    const v = x[k];
    if (v && typeof (v.text ?? v.caption) === "string") return v.text ?? v.caption;
  }
  return "";
}

function mentionsOf(msg) {
  const x = isi(msg);
  const out = [];
  for (const k of ["extendedTextMessage", "imageMessage", "videoMessage"]) {
    const ctx = x[k]?.contextInfo;
    if (!ctx) continue;
    for (const m of ctx.mentionedJid || ctx.mentions || []) {
      out.push(norm(m));
    }
  }
  return out;
}

function quotedParticipant(msg) {
  const x = isi(msg);
  for (const k of ["extendedTextMessage", "imageMessage", "videoMessage"]) {
    const p = x[k]?.contextInfo?.participant;
    if (p) return norm(p);
  }
  return "";
}

function isReplyToBot(msg, own) {
  const p = quotedParticipant(msg);
  if (!p) return false;
  if (own.has(p)) return true;
  const num = p.split("@")[0].split(":")[0];
  return Boolean(num && own.has(num));
}

function wanted(text, mentions, own, names, msg) {
  for (const m of mentions) if (own.has(norm(m))) return "disebut";
  for (const a of own) if (!a.includes("@") && text.includes("@" + a)) return "disebut angka";
  if (msg && isReplyToBot(msg, own) && mentions.length === 0) return "balas pesan bot";
  for (const n of names || NAMES) {
    if (!n) continue;
    if (new RegExp(`@${n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(\\b|[^0-9a-z])`, "i").test(text)) return "pemicu @" + n;
  }
  return "";
}

function loadState() {
  try {
    const s = JSON.parse(readFileSync(STATE, "utf8"));
    return { hits: s.hits || [], names: s.names || {} };
  } catch {
    return { hits: [], names: {} };
  }
}

function saveState(s) {
  try {
    mkdirSync(LOG_DIR, { recursive: true });
    const tmp = STATE + ".tmp";
    writeFileSync(tmp, JSON.stringify(s));
    renameSync(tmp, STATE);
  } catch {}
}

// Pencatat nomor pengirim: panel menampilkan daftar ini untuk tombol "Izinkan".
function noteSender(state, sender, name) {
  if (SIM || !sender || state.names[sender] === name) return;
  state.names[sender] = name;
  saveState(state);
  log(`SENDER\t${sender}\t${name}`);
}

const groupChains = new Map();
const groupPending = new Map();
const MAX_GROUP_QUEUE = 6;

function enqueueGroup(jid, name, task) {
  const qLen = groupPending.get(jid) || 0;
  if (qLen >= MAX_GROUP_QUEUE) {
    log(`SKIP\t${name}\tantrean balasan grup penuh (${qLen})`);
    return Promise.resolve();
  }
  groupPending.set(jid, qLen + 1);
  if (qLen > 0) log(`QUEUE\t${name}\tmasuk antrean balasan (#${qLen + 1})`);
  const prev = groupChains.get(jid) || Promise.resolve();
  const next = prev
    .catch(() => {})
    .then(task)
    .finally(() => {
      const rem = Math.max(0, (groupPending.get(jid) || 1) - 1);
      if (rem === 0) groupPending.delete(jid);
      else groupPending.set(jid, rem);
    });
  groupChains.set(jid, next);
  return next;
}

function checkBudget(state, jid, sender, now) {
  state.hits = (state.hits || []).filter((h) => now - h.t < 3600e3);
  const total = state.hits.length;
  const mine = state.hits.filter((h) => h.sender === sender).length;
  if (total >= HOUR_MAX) return `sudah ${total} permintaan dalam sejam (batas ${HOUR_MAX})`;
  if (mine >= SENDER_HOUR_MAX) return `pengirim ini sudah ${mine} kali dalam sejam (batas ${SENDER_HOUR_MAX})`;
  return "";
}

function recordHit(state, sender, now) {
  state.hits = (state.hits || []).filter((h) => now - h.t < 3600e3);
  state.hits.push({ t: now, sender });
  saveState(state);
}

async function ask(text, groupJid, sender, dry, noAi = false) {
  // Mode mesin pencari: pakai --group untuk rotasi pintar + --sender untuk memori konteks 15 menit, TANPA --mark agar stok broadcast tetap utuh.
  const argv = [path.join(HERE, "..", "loker.py"), "ask", "--json"];
  if (groupJid) argv.push("--group", groupJid);
  if (sender) argv.push("--sender", sender);
  if (dry) argv.push("--dry");
  if (noAi) argv.push("--no-ai");
  argv.push("--", text);
  const { stdout } = await execFileAsync(PY, argv, {
    encoding: "utf8",
    maxBuffer: 1 << 22,
    timeout: noAi ? 15000 : 25000,
  });
  return JSON.parse(stdout);
}

async function handle(sock, msg, state, own, botName) {
  segar();
  const jid = norm(msg?.key?.remoteJid || "");
  if (!GROUPS.has(jid) || msg.key.fromMe) return;
  const id = msg.key.id || "";
  if (id && seen.has(id)) return;
  if (id) {
    seen.add(id);
    if (seen.size > 400) seen.delete(seen.values().next().value);
  }
  const sender = norm(msg.key.participant || msg.key.remoteJid || "");
  const text = textOf(msg).trim();
  if (!text) return;
  const name = msg.pushName || sender;
  noteSender(state, sender, name);
  const sebut = mentionsOf(msg);
  const names = botName ? [...NAMES, botName] : NAMES;
  const why = wanted(text, sebut, own, names, msg);
  if (!why) {
    const now = Date.now();
    const lastSkip = lewat.get(sender) || 0;
    if (text.includes("@") && now - lastSkip > LEWAT_TTL_MS) {
      lewat.set(sender, now);
      if (lewat.size > 200) lewat.clear();
      log(`LEWAT\t${name}\t@asli=${sebut.length}\t${text.slice(0, 80)}`);
    }
    return;
  }
  log(`REQ\t${sender}\t${name}\t${text.slice(0, 160)}\t(${why})`);
  if (!ALLOW_ALL) {
    if (!ALLOW.size) return log(`SKIP\t${name}\tdaftar izinkan kosong - buka panel, tekan Izinkan`);
    if (!ALLOW.has(sender)) return log(`SKIP\t${name}\tbelum diizinkan`);
  }
  return enqueueGroup(jid, name, async () => {
    segar();
    const over = checkBudget(state, jid, sender, Date.now());
    if (over) return log(`SKIP\t${name}\t${over}`);
    const tStart = Date.now();
    let res;
    try {
      res = await ask(text, jid, sender, DRY || Boolean(SIM));
    } catch (e) {
      log(`WARN\t${name}\tAI lambat/gagal, fallback cepat (--no-ai): ${String(e.stderr || e.message || e).trim().slice(0, 120)}`);
      try {
        res = await ask(text, jid, sender, DRY || Boolean(SIM), true);
      } catch (e2) {
        return log(`ERROR\t${name}\t${String(e2.stderr || e2.message || e2).trim().slice(0, 200)}`);
      }
    }
    const reply = (res.reply || "").trim();
    if (!reply) return log(`SKIP\t${name}\tjawaban kosong`);
    if (DRY || SIM) {
      log(`CALON\t${name}\t${res.chat ? "ngobrol" : `${res.found} loker`}`);
      return log(reply);
    }
    // Hormati jeda grup (groupCooldownSec) & replyDelaySec secara aman tanpa membuang pesan
    const nowMs = Date.now();
    const waitCooldown = Math.max(0, (lastGroupReply.get(jid) || 0) + GROUP_COOLDOWN * 1000 - nowMs);
    const waitReply = Math.max(0, Math.max(0, REPLY_GAP) * 1000 - (nowMs - tStart));
    const waitMs = Math.max(waitCooldown, waitReply);
    if (waitMs > 0) await sleep(waitMs);
    await sock.sendMessage(jid, { text: reply }, { quoted: msg });
    lastGroupReply.set(jid, Date.now());
    recordHit(state, sender, Date.now());
    const tag = res.chat ? "SENT-CHAT" : "SENT";
    log(`${tag}\t${name}\t${res.chat ? "balasan santai" : `${res.found} loker`}\t${(res.keys || []).join(",")}`);
  });
}

function setReady(on) {
  try {
    mkdirSync(LOG_DIR, { recursive: true });
    if (on) writeFileSync(READY_FILE, String(process.pid));
    else if (existsSync(READY_FILE)) unlinkSync(READY_FILE);
  } catch {}
}

async function processOutboxFile(sock, reqFile, isOpen) {
  const busyFile = reqFile.replace(/\.req\.json$/, ".busy.json");
  const logFile = reqFile.replace(/\.req\.json$/, ".log");
  const doneFile = reqFile.replace(/\.req\.json$/, ".done.json");
  const wlog = (line) => {
    try { appendFileSync(logFile, line + "\n"); } catch {}
  };
  try { renameSync(reqFile, busyFile); } catch { return; }
  let sent = 0;
  let code = 0;
  let errMsg = "";
  try {
    const job = JSON.parse(readFileSync(busyFile, "utf8"));
    const jids = (job.jids || []).filter((j) => /@g\.us$/.test(j));
    const items = job.items || [];
    const dMin = Math.max(0, Number(job.delayMinSec) || 0);
    const dMax = Math.max(dMin, Number(job.delayMaxSec) || dMin);
    wlog(`${items.length} pesan siap (lewat sesi aktif bot, tanpa jeda @pat pat) ke ${jids.length} grup:`);
    for (let i = 0; i < items.length; i++) {
      if (!isOpen()) throw new Error("koneksi WA terputus saat kirim outbox");
      const it = items[i];
      wlog(`[${i + 1}/${items.length}] ${it.title || it.key}`);
      for (let g = 0; g < jids.length; g++) {
        if (!isOpen()) throw new Error("koneksi WA terputus saat kirim outbox");
        await sock.sendMessage(jids[g], { text: it.text });
        wlog(`terkirim ke ${jids[g]}`);
        if (g < jids.length - 1) await sleep(2000 + Math.round(Math.random() * 2000));
      }
      if (it.key) {
        const margs = [LOKER_PY, "mark", it.key];
        if (jids.length) margs.push("--jids", jids.join(","));
        const { stdout } = await execFileAsync(PY, margs, { encoding: "utf8", timeout: 15000 });
        for (const ln of String(stdout || "").splitlines ? String(stdout).split(/\r?\n/) : String(stdout || "").split(/\r?\n/)) {
          if (ln.trim()) wlog(ln.trim());
        }
      }
      sent++;
      if (i < items.length - 1) {
        const waitSec = Math.round(dMin + Math.random() * (dMax - dMin));
        if (waitSec > 0) {
          wlog(`jeda ${waitSec} detik sebelum pesan berikutnya...`);
          for (let s = 0; s < waitSec && isOpen(); s++) await sleep(1000);
        }
      }
    }
    log(`OUTBOX\tselesai ${sent}/${items.length} loker ke ${jids.length} grup (bot tetap online)`);
  } catch (e) {
    code = 1;
    errMsg = String(e.message || e);
    wlog(`ERROR: ${errMsg}`);
    log(`OUTBOX-ERR\t${errMsg.slice(0, 140)}`);
  } finally {
    try {
      const tmp = doneFile + ".tmp";
      writeFileSync(tmp, JSON.stringify({ ok: code === 0, sent, code, error: errMsg }));
      renameSync(tmp, doneFile);
    } catch {}
    try { if (existsSync(busyFile)) unlinkSync(busyFile); } catch {}
  }
}

async function loop() {
  const state = loadState();
  mkdirSync(OUTBOX_DIR, { recursive: true });
  for (;;) {
    setReady(false);
    let sock;
    try {
      sock = await connect({ waitMs: 180000 });
    } catch (e) {
      log("MATI\t" + e.message);
      process.exit(1);
    }
    active = sock;
    const diri = sock.authState?.creds?.me || {};
    const me = norm(diri.id || "");
    const own = ownSet(diri);
    const botName = diri.name || "";
    log(`AKTIF\t${me}\tidentitas=${own.size}\tnama=${botName || "?"}\tgrup=${GROUPS.size}\tizin=${ALLOW.size}\tjeda-balas=${REPLY_GAP}dtk${DRY ? "\t(KERING: tidak mengirim)" : ""}`);
    if (!GROUPS.size) log("WARN\tallowedJids kosong - tidak ada grup yang didengar");
    if (!me) log("WARN\tsesi belum jelas, coba tautkan ulang");
    let open = true;
    let loggedOut = false;
    let draining = false;
    setReady(true);
    sock.ev.on("messages.upsert", ({ messages = [], type }) => {
      if (type !== "notify") return;
      for (const m of messages) handle(sock, m, state, own, botName).catch((e) => log("ERROR\t" + e.message));
    });
    sock.ev.on("connection.update", (u) => {
      if (u.connection === "close") {
        if (disconnectCode(u) === DisconnectReason.loggedOut) loggedOut = true;
        open = false;
        setReady(false);
      }
    });
    while (open) {
      if (!draining && !DRY) {
        try {
          const files = readdirSync(OUTBOX_DIR).filter((f) => f.endsWith(".req.json")).sort();
          if (files.length) {
            draining = true;
            processOutboxFile(sock, path.join(OUTBOX_DIR, files[0]), () => open)
              .finally(() => { draining = false; });
          }
        } catch {}
      }
      await sleep(1500);
    }
    setReady(false);
    if (loggedOut) {
      log("MATI\tsesi tercabut dari ponsel, hentikan penyimak");
      process.exit(1);
    }
    log("PUTUS\tsambung ulang dalam 8 detik");
    await sleep(8000);
  }
}

for (const sig of ["SIGINT", "SIGTERM"]) {
  process.on(sig, () => {
    setReady(false);
    log("STOP");
    try { active?.end(undefined); } catch {}
    process.exit(0);
  });
}

if (SIM) {
  const state = loadState();
  const groups = [...GROUPS], allow = [...ALLOW];
  let diri = {};
  try { diri = JSON.parse(readFileSync(path.join(HERE, "auth", "creds.json"), "utf8")).me || {}; } catch {}
  const bot = diri.id || "sim@s.whatsapp.net";
  const raw = process.env.LOKER_SIM_RAW === "1";
  await handle(null, {
    key: { remoteJid: groups[0] || "sim@g.us", participant: allow[0] || "uji@s.whatsapp.net", fromMe: false, id: "SIM" },
    pushName: "Uji coba",
    message: { extendedTextMessage: { text: SIM, contextInfo: { mentionedJid: raw ? [] : [bot] } } },
  }, state, ownSet(diri), diri.name || "");
  process.exit(0);
}

loop().catch((e) => {
  log("MATI\t" + e.message);
  process.exit(1);
});
