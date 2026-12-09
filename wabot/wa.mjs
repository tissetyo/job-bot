import makeWASocket, { useMultiFileAuthState, fetchLatestBaileysVersion, DisconnectReason } from "baileys";
import QR from "qrcode";
import pino from "pino";
import { readFileSync, existsSync, rmSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));

export function config() {
  return JSON.parse(readFileSync(path.join(HERE, "..", "config.json"), "utf8"));
}

export function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

export function disconnectCode(u) {
  const err = u?.lastDisconnect?.error;
  return err?.output?.statusCode ?? err?.statusCode ?? err?.[0]?.data?.statusCode ?? 0;
}

export { DisconnectReason };

// Tautkan sesi auth/ lalu tunggu sampai terbuka. QR ditulis ke file kalau LOKER_QR_PNG diisi.
// Menangani restartRequired (515) yang biasa terjadi tepat setelah scan QR di Baileys.
export async function connect({ waitMs = 60000 } = {}) {
  const cfg = config();
  const { version } = await fetchLatestBaileysVersion();
  const qrPng = process.env.LOKER_QR_PNG;
  const deadline = Date.now() + waitMs;
  let qrShown = 0;

  for (let attempt = 0; attempt < 3; attempt++) {
    const left = Math.max(5000, deadline - Date.now());
    const { state, saveCreds } = await useMultiFileAuthState(path.join(HERE, "auth"));
    const sock = makeWASocket({
      version,
      auth: state,
      printQRInTerminal: false,
      logger: pino({ level: process.env.LOKER_DEBUG ? "info" : "error" }),
      browser: cfg.browser || ["LokerShare", "chrome", "1.0"],
    });
    sock.ev.on("creds.update", saveCreds);

    const outcome = await new Promise((resolve, reject) => {
      let done = false;
      const finish = (fn, val) => {
        if (done) return;
        done = true;
        clearTimeout(timer);
        fn(val);
      };
      const timer = setTimeout(
        () => finish(reject, new Error(`belum terhubung dalam ${Math.round(waitMs / 1000)} detik`)),
        left
      );
      sock.ev.on("connection.update", async (u) => {
        if (u.connection === "open") {
          return finish(resolve, "open");
        }
        if (u.qr && qrShown < 6) {
          qrShown++;
          console.log(`Pindai dengan nomor bot (sisa ${6 - qrShown} kode, ${Math.round(left / 1000)} detik): WhatsApp > Perangkat Tertaut > Tautkan Perangkat`);
          try {
            if (qrPng) await QR.toFile(qrPng, u.qr, { width: 460, margin: 2 });
            else console.log(await QR.toString(u.qr, { type: "terminal", small: true }));
          } catch (e) {
            console.error("Gagal menulis QR:", e.message);
          }
        }
        if (u.connection === "close") {
          const code = disconnectCode(u);
          if (code === DisconnectReason.loggedOut) {
            return finish(reject, new Error("sesi tercabut dari ponsel. Hapus wabot/auth lalu tautkan lagi."));
          }
          if (code === DisconnectReason.restartRequired) {
            console.log("Pairing diterima, menyambung ulang sesi...");
            return finish(resolve, "restart");
          }
          const msg = u.lastDisconnect?.error?.message || `koneksi ditutup (kode ${code || "?"})`;
          return finish(reject, new Error(msg));
        }
      });
    }).catch((err) => {
      try { sock.end(undefined); } catch {}
      throw err;
    });

    if (outcome === "open") {
      if (qrPng && existsSync(qrPng)) rmSync(qrPng);
      return sock;
    }
    try { sock.end(undefined); } catch {}
    await sleep(1000);
  }
  throw new Error("gagal menyambung setelah beberapa kali restart sesi");
}
