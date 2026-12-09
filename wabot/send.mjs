import { readFileSync, existsSync } from "node:fs";
import { execFileSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { config, connect, sleep } from "./wa.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PY = process.env.LOKER_PY || "python3";
const LOKER_PY = path.join(HERE, "..", "loker.py");
const cfg = config();
const argv = process.argv.slice(2);
const jidFlagIdx = argv.indexOf("--jids");
const overrideJids = jidFlagIdx >= 0
  ? String(argv[jidFlagIdx + 1] || "")
      .split(",")
      .map((s) => s.trim())
      .filter((s) => /@g\.us$/.test(s))
  : [];
const targetJids = overrideJids.length ? overrideJids : (cfg.allowedJids || []);
const mode = argv[0] || "--dry";

const jitter = () => {
  const lo = Math.max(0, Number(cfg.delayMinSec) || 0);
  const hi = Math.max(lo, Number(cfg.delayMaxSec) || lo);
  return Math.round((lo + Math.random() * (hi - lo)) * 1000);
};
const groupGap = () => 2000 + Math.round(Math.random() * 2500);

function readQueue() {
  const f = path.join(HERE, "..", "out", "queue.json");
  if (!existsSync(f)) {
    console.error("Antrean kosong. Jalankan: python3 ../loker.py queue --query developer");
    process.exit(1);
  }
  return JSON.parse(readFileSync(f, "utf8"));
}

function unsharedKeys(keys) {
  if (!keys.length) return new Set();
  const args = [LOKER_PY, "pending", keys.join(",")];
  if (targetJids.length) args.push("--jids", targetJids.join(","));
  const out = execFileSync(PY, args, { encoding: "utf8" });
  return new Set(JSON.parse(out));
}

function markKey(key) {
  const args = [LOKER_PY, "mark", key];
  if (targetJids.length) args.push("--jids", targetJids.join(","));
  execFileSync(PY, args, { stdio: "inherit" });
}

function queue() {
  const all = readQueue();
  if (!all.length) return [];
  const pending = unsharedKeys(all.map((x) => x.key));
  const skipped = all.filter((x) => !pending.has(x.key));
  for (const s of skipped) {
    console.log(`dilewati (sudah pernah dishare): ${s.title}`);
  }
  const max = Math.max(1, Number(cfg.maxPerRun) || 3);
  return all.filter((x) => pending.has(x.key)).slice(0, max);
}

function needGroups() {
  if (!targetJids.length) {
    console.error("Grup tujuan masih kosong. Centang minimal 1 grup di panel atau atur allowedJids.");
    process.exit(1);
  }
}

async function openConn() {
  const holder = { sock: null, closed: true };
  holder.ensure = async () => {
    if (holder.sock && !holder.closed) return holder.sock;
    if (holder.sock) {
      try { holder.sock.end(undefined); } catch {}
    }
    const sock = await connect();
    holder.sock = sock;
    holder.closed = false;
    sock.ev.on("connection.update", (u) => {
      if (u.connection === "close") holder.closed = true;
    });
    return sock;
  };
  holder.close = () => {
    holder.closed = true;
    if (holder.sock) {
      try { holder.sock.end(undefined); } catch {}
      holder.sock = null;
    }
  };
  await holder.ensure();
  return holder;
}

async function sendTo(conn, text) {
  for (const [n, jid] of targetJids.entries()) {
    let sent = false;
    for (let attempt = 1; attempt <= 2; attempt++) {
      try {
        const sock = await conn.ensure();
        await sock.sendMessage(jid, { text });
        sent = true;
        break;
      } catch (e) {
        console.log(`koneksi WA terputus saat kirim ke ${jid} (percobaan ${attempt}): ${e.message}`);
        conn.closed = true;
        if (attempt === 2) throw e;
        await sleep(2500);
      }
    }
    if (sent) console.log(`terkirim ke ${jid}`);
    if (n < targetJids.length - 1) await sleep(groupGap());
  }
}

async function main() {
  if (mode === "--groups") {
    const sock = await connect();
    const list = Object.entries(await sock.groupFetchAllParticipating());
    if (!list.length) console.log("NOGROUP nomor ini belum jadi anggota grup mana pun. Masukkan dulu ke grup, lalu tekan Deteksi lagi.");
    for (const [jid, g] of list) {
      console.log(`GROUP\t${jid}\t${g.participants?.length || 0}\t${g.subject}`);
      console.log(`  ${g.subject} | ${g.participants?.length || 0} anggota | ${jid}`);
    }
    console.log(`(${list.length} grup)`);
    sock.end(undefined);
    process.exit(0);
  }

  if (mode === "--pair") {
    const sock = await connect({ waitMs: 150000 });
    console.log("Terhubung sebagai", sock.authState?.creds?.me?.id, "- sesi tersimpan di auth/");
    await sleep(1500);
    sock.end(undefined);
    process.exit(0);
  }

  if (mode === "--one") {
    const key = process.argv[3] || "";
    if (!/^[0-9a-f]{8,40}$/.test(key)) {
      console.error("Kunci loker tidak valid.");
      process.exit(1);
    }
    const it = readQueue().find((x) => x.key === key);
    if (!it) {
      console.error("Kunci itu tidak ada di antrean. Susun ulang antrean lalu coba lagi.");
      process.exit(1);
    }
    const pending = unsharedKeys([key]);
    if (!pending.has(key)) {
      console.log(`Dilewati: "${it.title}" sudah pernah ditandai terkirim.`);
      process.exit(0);
    }
    needGroups();
    console.log(`1 pesan siap (kirim satuan) ke ${targetJids.length} grup:\n` + it.text);
    const conn = await openConn();
    await sendTo(conn, it.text);
    markKey(it.key);
    await sleep(800);
    conn.close();
    process.exit(0);
  }

  needGroups();
  const items = queue();
  if (!items.length) {
    console.log("Tidak ada pesan baru yang belum terkirim di antrean. Tekan Susun ulang untuk mengambil loker baru.");
    process.exit(0);
  }
  const lo = Math.max(0, Number(cfg.delayMinSec) || 0);
  const hi = Math.max(lo, Number(cfg.delayMaxSec) || lo);
  console.log(`${items.length} pesan siap. Grup: ${targetJids.join(", ")} | jeda antar loker ${lo}-${hi} dtk`);
  if (mode !== "--live") {
    for (const it of items) console.log("\n---- (dry run, tidak dikirim) ----\n" + it.text);
    console.log(`\nTambahkan --live untuk benar-benar mengirim.`);
    process.exit(0);
  }

  const conn = await openConn();
  for (const [i, it] of items.entries()) {
    console.log(`[${i + 1}/${items.length}] ${it.title}`);
    await sendTo(conn, it.text);
    markKey(it.key);
    if (i < items.length - 1) await sleep(jitter());
  }
  await sleep(800);
  conn.close();
  process.exit(0);
}

main().catch((e) => {
  console.error("Berhenti:", e.message);
  process.exit(1);
});
