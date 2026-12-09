#!/usr/bin/env python3
"""Panel lokal bot loker: nyalakan/matiin jadwal, lihat antrean, kirim, log.

  python3 panel.py            # jalan di http://127.0.0.1:8765 (buka browser sendiri)
  sh panel.sh start|stop|status|open

Tanpa dependensi tambahan: stdlib saja. Halaman + API di 127.0.0.1, tidak terekspos jaringan.
"""
import datetime as dt, json, os, queue, re, shutil, signal, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import loker  # db(), block(), hours() dipakai ulang supaya pratinjau = isi pesan asli
import resume_ats

CONF, DBP = os.path.join(HERE, "config.json"), os.path.join(HERE, "loker.db")
QUEUE, WEB = os.path.join(HERE, "out", "queue.json"), os.path.join(HERE, "web")
BOT = os.path.join(HERE, "wabot")
STATE, BOTLOG = os.path.join(HERE, "panel.state.json"), os.path.join(BOT, "log", "bot.log")
LISTEN_JS, LISTEN_LOG = os.path.join(BOT, "listen.mjs"), os.path.join(BOT, "log", "listen.log")
LISTEN_PID, LISTEN_STATE = os.path.join(BOT, "log", "listen.pid"), os.path.join(BOT, "log", "listen.state.json")
LISTEN_READY = os.path.join(BOT, "log", "listen.ready")
OUTBOX_DIR = os.path.join(BOT, "outbox")
LISTEN_ERR = os.path.join(BOT, "log", "listen.err")
QR_PNG = os.path.join(WEB, "qr.png")
GROUP_RE = re.compile(r"^[0-9]{5,25}(?:-\d{1,10})?@g\.us$")
SENDER_RE = re.compile(r"^[0-9;\-]{5,}(:\d{2,4})?@(s\.whatsapp\.net|g\.us|lid)$")
BOARD_RE = re.compile(r"^(greenhouse|ashby|lever):[a-z0-9._\-]{2,60}$")
ALL_SOURCES = list(loker.HTTP_PULLERS.keys())
PY = sys.executable or "python3"

DEFAULT_CONF = {
    "allowedJids": [], "testJids": [], "maxPerRun": 3, "delayMinSec": 45, "delayMaxSec": 90,
    "browser": ["LokerShare", "chrome", "1.0"], "lang": "en", "query": "", "limit": 10,
    "minScore": 40, "maxAgeH": 336, "remoteOnly": False, "maxForeignPerRun": 2, "port": 8765,
    "enabledSources": list(loker.DEFAULT_SOURCES),
    "companyBoards": list(loker.DEFAULT_COMPANY_BOARDS),
    "blockedCompanies": [],
    "pullSchedule": {"enabled": False, "times": ["08:00", "13:00", "18:00"]},
    "schedule": {"enabled": False, "times": ["09:00", "13:00", "17:00"], "live": False},
    "listen": {"names": ["loker", "bot"], "allowSenders": [], "allowAll": False,
               "maxPerHour": 8, "perSenderPerHour": 2, "replyDelaySec": 4,
               "groupCooldownSec": 15, "askCooldownH": 4, "autostart": False},
    "ai": {"enabled": True, "model": "gemini-2.5-flash", "maxCallsPerHour": 40, "timeoutSec": 12,
           "style": loker.AI_DEFAULT["style"], "modelList": [], "modelSynced": 0},
}
INT_BOUNDS = {
    "maxPerRun": (1, 20),
    "delayMinSec": (0, 600),
    "delayMaxSec": (0, 1200),
    "limit": (1, 50),
    "minScore": (0, 200),
    "maxForeignPerRun": (0, 20),
    "maxAgeH": (1, 8760),
    "port": (1024, 65535),
}
LISTEN_INT = {
    "maxPerHour": (0, 60),
    "perSenderPerHour": (0, 60),
    "replyDelaySec": (0, 120),
    "groupCooldownSec": (0, 300),
    "askCooldownH": (1, 48),
}
AI_INT = {"maxCallsPerHour": (1, 500), "timeoutSec": (3, 60)}

jobs, jobs_lock = {}, threading.Lock()
run_lock = threading.Lock()
conf_lock = threading.RLock()
state_lock = threading.RLock()
listen_lock = threading.Lock()


def now():
    return dt.datetime.now()


def _to_int(v, lo, hi, fallback):
    try:
        n = int(float(v))
    except (ValueError, TypeError):
        return fallback, False
    return max(lo, min(hi, n)), True


def load_conf():
    cfg = dict(DEFAULT_CONF)
    try:
        raw = json.load(open(CONF, encoding="utf-8"))
        if isinstance(raw, dict):
            cfg.update(raw)
    except Exception:
        pass
    for sec in ("pullSchedule", "schedule", "listen", "ai"):
        merged = dict(DEFAULT_CONF[sec])
        if isinstance(cfg.get(sec), dict):
            merged.update(cfg[sec])
        cfg[sec] = merged
    return cfg


def save_conf(cfg):
    with conf_lock:
        # Tulis ke file baru lalu tukar: yang baca (loker.py / penyimak) tidak pernah melihat separuh.
        tmp = CONF + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
        os.replace(tmp, CONF)


def patch_conf(body):
    """Baca-modifikasi-tulis dalam satu gembok: dua simpanan berbarengan tidak saling menimpa."""
    buang = []
    with conf_lock:
        cfg = load_conf()
        for k, v in (body or {}).items():
            if k == "pullSchedule" and isinstance(v, dict):
                ps = dict(cfg["pullSchedule"])
                if "enabled" in v:
                    ps["enabled"] = bool(v["enabled"])
                if "times" in v:
                    jam = []
                    for t in (v["times"] or []):
                        m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", str(t))
                        if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
                            jam.append("%02d:%02d" % (int(m.group(1)), int(m.group(2))))
                        else:
                            buang.append("jam tidak sah, pakai 08:00: " + str(t)[:20])
                    ps["times"] = sorted(set(jam))
                cfg["pullSchedule"] = ps
            elif k == "schedule" and isinstance(v, dict):
                sc = dict(cfg["schedule"])
                if "enabled" in v:
                    sc["enabled"] = bool(v["enabled"])
                if "live" in v:
                    sc["live"] = bool(v["live"])
                if "times" in v:
                    jam = []
                    for t in (v["times"] or []):
                        m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", str(t))
                        if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
                            jam.append("%02d:%02d" % (int(m.group(1)), int(m.group(2))))
                        else:
                            buang.append("jam tidak sah, pakai 07:00: " + str(t)[:20])
                    sc["times"] = sorted(set(jam))
                cfg["schedule"] = sc
            elif k == "allowedJids":
                isi = [str(x).strip() for x in (v or []) if str(x).strip()]
                cfg["allowedJids"] = sorted({x for x in isi if GROUP_RE.match(x)})
                for x in isi:
                    if not GROUP_RE.match(x):
                        buang.append("alamat grup diabaikan (harus ...@g.us): " + x[:40])
            elif k == "testJids":
                isi = [str(x).strip() for x in (v or []) if str(x).strip()]
                cfg["testJids"] = sorted({x for x in isi if GROUP_RE.match(x)})
                for x in isi:
                    if not GROUP_RE.match(x):
                        buang.append("alamat grup test diabaikan (harus ...@g.us): " + x[:40])
            elif k == "listen" and isinstance(v, dict):
                lc = dict(cfg["listen"])
                if "autostart" in v:
                    lc["autostart"] = bool(v["autostart"])
                if "allowAll" in v:
                    lc["allowAll"] = bool(v["allowAll"])
                for kk, (lo, hi) in LISTEN_INT.items():
                    if kk in v:
                        val, ok = _to_int(v[kk], lo, hi, lc.get(kk, DEFAULT_CONF["listen"][kk]))
                        if ok:
                            lc[kk] = val
                        else:
                            buang.append(f"{kk} harus berupa angka")
                if "names" in v:
                    raw_names = v["names"]
                    if isinstance(raw_names, list):
                        raw_names = ",".join(str(x) for x in raw_names)
                    words = [str(x).strip().lstrip("@").lower() for x in re.split(r"[,\s]+", str(raw_names))]
                    valid = sorted({w for w in words if re.fullmatch(r"[a-z0-9._\-]{2,20}", w)})[:6]
                    if valid:
                        lc["names"] = valid
                    else:
                        buang.append("kata pemicu minimal 1 kata valid (2-20 huruf)")
                    for w in words:
                        if w and w not in valid:
                            buang.append("pemicu dibuang (2-20 huruf, tanpa karakter aneh): @" + w[:20])
                if "allowSenders" in v:
                    isi = [str(x).strip() for x in (v["allowSenders"] or [])]
                    lc["allowSenders"] = sorted({x for x in isi if SENDER_RE.match(x)})
                    for x in isi:
                        if x and not SENDER_RE.match(x):
                            buang.append("alamat pengirim tidak dikenali: " + x[:40])
                cfg["listen"] = lc
            elif k == "ai" and isinstance(v, dict):
                ai = dict(cfg["ai"])
                if "enabled" in v:
                    ai["enabled"] = bool(v["enabled"])
                if "model" in v:
                    ai["model"] = re.sub(r"[^a-z0-9.\-_]", "", str(v["model"]).lower())[:40] or DEFAULT_CONF["ai"]["model"]
                if "style" in v:
                    ai["style"] = re.sub(r"\s+", " ", str(v["style"])).strip()[:240] or loker.AI_DEFAULT["style"]
                for kk, (lo, hi) in AI_INT.items():
                    if kk in v:
                        val, ok = _to_int(v[kk], lo, hi, ai.get(kk, DEFAULT_CONF["ai"][kk]))
                        if ok:
                            ai[kk] = val
                        else:
                            buang.append(f"{kk} harus berupa angka")
                cfg["ai"] = ai
            elif k == "lang":
                lv = str(v or "").strip().lower()
                if lv in ("en", "id"):
                    cfg["lang"] = lv
            elif k == "query":
                cfg["query"] = str(v).strip()[:80]
            elif k == "remoteOnly":
                cfg["remoteOnly"] = bool(v)
            elif k == "enabledSources":
                valid = [str(x).strip().lower() for x in (v or []) if str(x).strip().lower() in ALL_SOURCES]
                if valid:
                    cfg["enabledSources"] = sorted(set(valid), key=lambda x: ALL_SOURCES.index(x))
                else:
                    buang.append("minimal 1 sumber loker harus aktif")
            elif k == "companyBoards":
                isi = [str(x).strip().lower() for x in (v or []) if str(x).strip()]
                valid = []
                for x in isi:
                    if BOARD_RE.match(x):
                        if x not in valid:
                            valid.append(x)
                    else:
                        buang.append("format board harus greenhouse:slug, ashby:slug, atau lever:slug: " + x[:40])
                cfg["companyBoards"] = valid[:60]
            elif k == "blockedCompanies":
                isi = [re.sub(r"\s+", " ", str(x)).strip()[:60] for x in (v or []) if str(x).strip()]
                seen_b, out_b = set(), []
                for x in isi:
                    lx = x.lower()
                    if lx not in seen_b:
                        seen_b.add(lx)
                        out_b.append(x)
                cfg["blockedCompanies"] = out_b[:100]
            elif k in INT_BOUNDS:
                lo, hi = INT_BOUNDS[k]
                val, ok = _to_int(v, lo, hi, cfg.get(k, DEFAULT_CONF[k]))
                if ok:
                    cfg[k] = val
                else:
                    buang.append(f"{k} harus berupa angka ({lo}-{hi})")
        if cfg["delayMaxSec"] < cfg["delayMinSec"]:
            cfg["delayMaxSec"] = cfg["delayMinSec"]
            buang.append(f"jeda maksimal disamakan dengan jeda minimal ({cfg['delayMinSec']} dtk)")
        save_conf(cfg)
    return cfg, buang


def load_state():
    try:
        st = json.load(open(STATE, encoding="utf-8"))
    except Exception:
        st = {}
    cutoff = time.time() - 86400
    st["runs"] = {k: v for k, v in (st.get("runs") or {}).items() if v > cutoff}
    st["groups"] = st.get("groups") or []
    return st


def save_state(st):
    with state_lock:
        tmp = STATE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, indent=1, sort_keys=True)
        os.replace(tmp, STATE)


# ---------------------------------------------------------------- penyimak grup


def listen_cfg(cfg):
    lc = dict(DEFAULT_CONF["listen"])
    lc.update(cfg.get("listen") or {})
    cfg["listen"] = lc
    return lc


def listen_pid():
    """PID penyimak kalau prosesnya masih hidup dan memang listen.mjs (bukan zombie)."""
    try:
        pid = int(open(LISTEN_PID).read().strip())
    except Exception:
        return 0
    try:
        res = subprocess.run(["ps", "-p", str(pid), "-o", "stat=,command="], capture_output=True, text=True, timeout=3)
        out = res.stdout.strip()
    except Exception:
        return 0
    if not out or out.startswith("Z") or "listen.mjs" not in out:
        try:
            os.remove(LISTEN_PID)
        except OSError:
            pass
        return 0
    return pid


def _reap(proc):
    try:
        proc.wait()
    except Exception:
        pass


def listen_start():
    with listen_lock:
        pid = listen_pid()
        if pid:
            return pid, ""
        cfg = load_conf()
        if not find_node():
            return 0, "node tidak ada di PATH"
        if not os.path.exists(os.path.join(BOT, "node_modules", "baileys")):
            return 0, "dependensi bot belum terpasang (tab Kontrol > Pasang)"
        if not os.path.exists(os.path.join(BOT, "auth", "creds.json")):
            return 0, "nomor WhatsApp belum ditautkan (tab Kontrol > Tautkan)"
        if not (cfg.get("allowedJids") or cfg.get("testJids")):
            return 0, "grup tujuan belum dipilih (tab Jadwal & Grup > Deteksi)"
        os.makedirs(os.path.join(BOT, "log"), exist_ok=True)
        env = _tool_env()
        try:
            with open(LISTEN_ERR, "a", encoding="utf-8") as ef:
                p = subprocess.Popen([NODE(), LISTEN_JS], cwd=BOT, env=env,
                                     stdout=subprocess.DEVNULL, stderr=ef, text=True)
        except Exception as ex:
            return 0, f"gagal mulai: {type(ex).__name__} {ex}"
        # Tunggu sebentar untuk memastikan tidak langsung crash
        time.sleep(0.35)
        if p.poll() is not None:
            errs = [l for l in tail(LISTEN_ERR, 5) if l.strip()]
            logs = [l for l in tail(LISTEN_LOG, 3) if l.strip()]
            msg = (errs[-1] if errs else (logs[-1] if logs else f"keluar kode {p.returncode}"))
            return 0, "penyimak langsung berhenti: " + msg[:180]
        threading.Thread(target=_reap, args=(p,), daemon=True).start()
        tmp = LISTEN_PID + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(str(p.pid))
        os.replace(tmp, LISTEN_PID)
    return p.pid, ""


def listen_stop():
    with listen_lock:
        pid = listen_pid()
    if not pid:
        return ""
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return ""
    except Exception as ex:
        return f"gagal menghentikan: {ex}"
    for _ in range(30):
        if not listen_pid():
            break
        time.sleep(0.2)
    else:
        try:
            os.kill(pid, signal.SIGKILL)
        except Exception:
            pass
    try:
        os.remove(LISTEN_PID)
    except OSError:
        pass
    return ""


def listen_view():
    cfg = load_conf()
    lc = listen_cfg(cfg)
    pid = listen_pid()
    allow = {str(x) for x in (lc.get("allowSenders") or [])}
    names = {}
    for line in tail(LISTEN_LOG, 4000):
        m = re.match(r"^\S+\s+SENDER\t(\S+)\t(.*)$", line)
        if m:
            names[m.group(1)] = m.group(2)
    try:
        names.update((json.load(open(LISTEN_STATE, encoding="utf-8")) or {}).get("names") or {})
    except Exception:
        pass
    # Pastikan pengirim yang sudah ada di allowSenders tetap muncul meski belum tercatat di log
    for a in allow:
        names.setdefault(a, "")
    marks = "|".join(["AKTIF", "REQ", "SENT", "SKIP", "CALON", "PUTUS", "STOP", "MATI", "ERROR", "IZIN", "LEWAT"])
    recent = [l for l in tail(LISTEN_LOG, 300) if re.match(r"^\S+\s+(" + marks + r")\t", l)][-10:]
    all_grp = set(cfg.get("allowedJids") or []) | set(cfg.get("testJids") or [])
    return {"running": bool(pid), "pid": pid, "autostart": bool(lc.get("autostart")),
            "allowAll": bool(lc.get("allowAll")),
            "names": lc.get("names") or [], "allowSenders": sorted(allow),
            "maxPerHour": lc.get("maxPerHour"), "perSenderPerHour": lc.get("perSenderPerHour"),
            "replyDelaySec": lc.get("replyDelaySec"),
            "groupCooldownSec": lc.get("groupCooldownSec", 15),
            "askCooldownH": lc.get("askCooldownH", 4),
            "groups": len(all_grp),
            "senders": [{"jid": j, "name": names.get(j) or "", "allowed": j in allow}
                        for j in sorted(names, key=lambda k: (0 if k in allow else 1, (names.get(k) or k).lower()))],
            "log": recent, "err": [l for l in tail(LISTEN_ERR, 400) if l.strip()][-2:]}


def ai_view():
    cfg = load_conf()
    a = dict(loker.AI_DEFAULT)
    a.update(cfg.get("ai") or {})
    used, cache, ping = 0, {}, []
    try:
        conn = loker.db()
        try:
            used = conn.execute("SELECT COUNT(*) c FROM aicall WHERE ts>?", (int(time.time()) - 3600,)).fetchone()["c"]
            cache = {r["kind"]: r["n"] for r in conn.execute("SELECT kind, COUNT(*) n FROM aicache GROUP BY kind")}
            ping = loker.ai_ping_last(conn)
        finally:
            conn.close()
    except Exception:
        pass
    return {"enabled": bool(a["enabled"]), "model": a["model"],
            "key": loker.ai_key_where(), "keyFile": os.path.exists(loker.KEYFILE),
            "style": loker.style_hint(a), "stylePreset": loker.STYLE_PRESET,
            "modelList": a.get("modelList") or [], "modelSynced": int(a.get("modelSynced") or 0),
            "ping": ping,
            "maxCallsPerHour": a["maxCallsPerHour"], "timeoutSec": a["timeoutSec"],
            "used": used, "cache": cache}


def ai_sync():
    """Ambil daftar model yang bisa dipakai kunci ini, simpan biar UI bisa jadi pilihan."""
    cfg = load_conf()
    a = dict(loker.AI_DEFAULT)
    a.update(cfg.get("ai") or {})
    ms, err = loker.ai_models_info(a, loker.ai_key())
    if ms:
        with conf_lock:
            cfg = load_conf()
            ai = dict(cfg.get("ai") or {})
            if ai.get("model") and ai["model"] not in ms:
                ms = [ai["model"]] + ms
            ai["modelList"], ai["modelSynced"] = ms[:60], int(time.time())
            if not ai.get("model"):
                ai["model"] = ms[0]
            cfg["ai"] = ai
            save_conf(cfg)
    return ms, err


def ai_admin(body):
    act = body.get("action")
    if act in ("key", "keydrop"):
        # Nilai kunci tidak pernah dikembalikan, dicatat, atau masuk config.
        ok, msg = loker.ai_key_set(body.get("value")) if act == "key" else loker.ai_key_drop()
        ms, err = (ai_sync() if ok and act == "key" else ([], ""))
        if act == "keydrop":
            with conf_lock:
                cfg = load_conf()
                ai = dict(cfg.get("ai") or {})
                ai["modelList"], ai["modelSynced"] = [], 0
                cfg["ai"] = ai
                save_conf(cfg)
        return {"ok": ok, "pesan": msg, "key": loker.ai_key_where(), "keyFile": os.path.exists(loker.KEYFILE),
                "modelList": ms, "syncError": err, "modelSynced": int(time.time()) if ms else 0}
    if act == "sync":
        ms, err = ai_sync()
        return {"ok": bool(ms), "pesan": (str(len(ms)) + " model tersinkron") if ms else err,
                "modelList": ms, "syncError": err, "key": loker.ai_key_where(),
                "modelSynced": int(time.time()) if ms else 0}
    if act == "reset":
        # Hitungan lokal saja: kuota Google yang sebenarnya tidak ikut terisi.
        try:
            conn = loker.db()
            try:
                n = conn.execute("DELETE FROM aicall").rowcount
                conn.commit()
            finally:
                conn.close()
        except Exception as ex:
            return {"ok": False, "pesan": "hitungan gagal dibersihkan: " + type(ex).__name__}
        return {"ok": True, "used": 0, "pesan": "hitungan dibersihkan (" + str(n) + " panggilan), jatah balasan penuh lagi"}
    if act == "clearcache":
        try:
            conn = loker.db()
            try:
                n = conn.execute("DELETE FROM aicache").rowcount
                conn.commit()
            finally:
                conn.close()
        except Exception as ex:
            return {"ok": False, "pesan": "cache gagal dibersihkan: " + type(ex).__name__}
        return {"ok": True, "pesan": f"cache AI dibersihkan ({n} entri dihapus)"}
    argv = [PY, os.path.join(HERE, "loker.py"), "ai"]
    if act == "check":
        argv.append("--models")
    elif act == "ping":
        argv.append("--ping")
    elif act == "preview":
        argv.append("--contoh")
    elif act == "intent":
        argv.append(str(body.get("text") or "")[:400])
    else:
        return {"error": "aksi tidak dikenal"}
    batas = 200 if act == "ping" else 70
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=batas)
    except subprocess.TimeoutExpired:
        return {"error": "Gemini tidak menjawab dalam " + str(batas) + " detik"}
    if p.returncode != 0:
        return {"error": ((p.stderr or "") + (p.stdout or "")).strip()[-300:]}
    try:
        return json.loads(p.stdout)
    except Exception:
        return {"error": "keluaran tidak terbaca: " + p.stdout[:200]}


def test_ask(text):
    cfg = load_conf()
    timeout_s = max(45, int((cfg.get("ai") or {}).get("timeoutSec") or 15) * 3)
    try:
        p = subprocess.run([PY, os.path.join(HERE, "loker.py"), "ask", "--json", "--", str(text)[:400]],
                           capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return {"error": f"Uji perintah terlalu lama (>{timeout_s} detik). Coba cek koneksi AI atau turunkan batas tunggu."}
    if p.returncode != 0:
        return {"error": ((p.stderr or "") + " " + (p.stdout or "")).strip()[-300:]}
    try:
        return json.loads(p.stdout)
    except Exception:
        return {"error": "jawaban tidak terbaca"}


# ---------------------------------------------------------------- pekerjaan


def prune_jobs():
    cutoff = time.time() - 86400
    with jobs_lock:
        for jid in list(jobs.keys()):
            j = jobs[jid]
            if j["status"] not in ("jalan", "antre") and j.get("_ts", 0) < cutoff:
                jobs.pop(jid, None)
        if len(jobs) > 30:
            done = sorted((k for k, v in jobs.items() if v["status"] not in ("jalan", "antre")),
                          key=lambda k: jobs[k].get("_ts", 0))
            for k in done[:-25]:
                jobs.pop(k, None)


def log_bot(line):
    try:
        os.makedirs(os.path.dirname(BOTLOG), exist_ok=True)
        with open(BOTLOG, "a", encoding="utf-8") as f:
            f.write(f"{now().strftime('%Y-%m-%d %H:%M:%S')} {line}\n")
    except Exception:
        pass


def spawn(jid, argv, cwd=HERE, env=None, keep_open=False, mirror_botlog=False):
    e = _tool_env(env)
    with jobs_lock:
        job = jobs[jid]
        job["status"] = "jalan"
        if not job.get("started"):
            job["started"] = now().isoformat(timespec="seconds")
    try:
        p = subprocess.Popen(argv, cwd=cwd, env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, bufsize=1)
    except Exception as ex:
        finish(jid, f"gagal mulai: {type(ex).__name__} {ex}", 1)
        return 1
    for line in p.stdout:
        line = line.rstrip()
        if not line:
            continue
        with jobs_lock:
            jobs[jid]["lines"].append(line)
            del jobs[jid]["lines"][:-200]
        if mirror_botlog:
            log_bot(line)
        m = re.match(r"^GROUP\t(\S+)\t(\d+)\t(.*)$", line)
        if m:
            with state_lock:
                st = load_state()
                g = {"jid": m.group(1), "subject": m.group(3), "members": int(m.group(2))}
                st["groups"] = [x for x in st["groups"] if x["jid"] != g["jid"]] + [g]
                save_state(st)
    code = p.wait()
    if not keep_open or code != 0:
        finish(jid, "", code)
    return code


def finish(jid, extra, code):
    with jobs_lock:
        job = jobs[jid]
        if extra:
            job["lines"].append(extra)
        job.update(status="selesai" if code == 0 else "gagal", code=code,
                   ended=now().isoformat(timespec="seconds"), _ts=time.time())


job_queue = queue.Queue()


def listen_ready():
    pid = listen_pid()
    if not pid or not os.path.exists(LISTEN_READY):
        return False
    try:
        return int(open(LISTEN_READY, encoding="utf-8").read().strip()) == pid
    except Exception:
        return False


def _prepare_live_items(cfg, target_jids, one_key=""):
    if one_key:
        rows = read_db("SELECT * FROM listings WHERE key=?", (one_key,))
        if not rows:
            return [], "loker tidak ditemukan di DB"
        r = rows[0]
        return [{"key": r["key"], "title": r["title"], "text": loker.block(r)}], ""
    if not os.path.exists(QUEUE):
        return [], "antrean kosong"
    try:
        all_q = json.load(open(QUEUE, encoding="utf-8"))
    except Exception:
        return [], "gagal baca queue.json"
    if not all_q:
        return [], ""
    keys = [x["key"] for x in all_q if x.get("key")]
    if not keys:
        return [], ""
    cmd = [PY, "loker.py", "pending", ",".join(keys)]
    if target_jids:
        cmd += ["--jids", ",".join(target_jids)]
    out = subprocess.check_output(cmd, cwd=HERE, env=_tool_env(), text=True)
    alive = set(json.loads(out))
    lim = max(1, int(cfg.get("maxPerRun") or 3))
    items = [x for x in all_q if x.get("key") in alive][:lim]
    return items, ""


def send_via_outbox(jid, cfg, target_jids, one_key=""):
    """Kirim lewat outbox listen.mjs yang sedang online — bot @pat pat TIDAK dijeda sedetik pun!"""
    items, err = _prepare_live_items(cfg, target_jids, one_key=one_key)
    if err:
        add(jid, err)
        return 1
    if not items:
        add(jid, "tidak ada loker baru yang perlu dikirim")
        return 0
    os.makedirs(OUTBOX_DIR, exist_ok=True)
    base = os.path.join(OUTBOX_DIR, jid)
    req_f, tmp_f, log_f, done_f = base + ".req.json", base + ".tmp.json", base + ".log", base + ".done.json"
    payload = {
        "id": jid,
        "jids": target_jids,
        "items": [{"key": x["key"], "title": x.get("title", ""), "text": x["text"]} for x in items],
        "delayMinSec": int(cfg.get("delayMinSec") or 45),
        "delayMaxSec": int(cfg.get("delayMaxSec") or 90),
    }
    with open(tmp_f, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    os.replace(tmp_f, req_f)
    add(jid, f"mengirim {len(items)} loker lewat sesi aktif @pat pat (tanpa jeda bot)...")
    # Streaming log dari outbox sampai selesai (batas waktu longgar sesuai jumlah pesan)
    max_wait = max(120, len(items) * (int(cfg.get("delayMaxSec") or 90) + 45))
    deadline = time.time() + max_wait
    pos = 0
    rc = 1
    try:
        while time.time() < deadline:
            if os.path.exists(log_f):
                try:
                    with open(log_f, encoding="utf-8", errors="replace") as f:
                        f.seek(pos)
                        chunk = f.read()
                        pos = f.tell()
                    for ln in chunk.splitlines():
                        if ln.strip():
                            add(jid, ln)
                            log_bot(ln)
                except OSError:
                    pass
            if os.path.exists(done_f):
                try:
                    res = json.load(open(done_f, encoding="utf-8"))
                    rc = int(res.get("code", 0 if res.get("ok") else 1))
                except Exception:
                    rc = 0
                break
            if not listen_pid():
                add(jid, "sesi penyimak berhenti saat kirim outbox")
                rc = 1
                break
            time.sleep(0.7)
        else:
            add(jid, "waktu kirim outbox habis")
            rc = 1
    finally:
        for p in (req_f, tmp_f, log_f, done_f):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except OSError:
                pass
    return rc


def send_live_with_fallback(jid, cfg, target_jids, jid_args, one_key=""):
    """Utamakan kirim tanpa jeda lewat outbox listen.mjs; jika penyimak sedang mati, fallback ke send.mjs."""
    if listen_ready():
        return send_via_outbox(jid, cfg, target_jids, one_key=one_key)
    resumed = False
    try:
        if listen_pid():
            add(jid, "penyimak belum siap outbox, dijeda sebentar khusus saat kirim WA")
            listen_stop()
            time.sleep(1.2)
            resumed = True
        cmd = [NODE(), "send.mjs", "--one", one_key] + jid_args if one_key else [NODE(), "send.mjs", "--live"] + jid_args
        return spawn(jid, cmd, cwd=BOT, keep_open=True, mirror_botlog=True)
    finally:
        if resumed:
            pid, err = listen_start()
            if err:
                add(jid, "peringatan: penyimak gagal dinyalakan ulang - " + err)


def start_job(name, live=False, key="", jids=None, query=""):
    prune_jobs()
    st = load_state()
    clean_jids = []
    if isinstance(jids, list):
        known = set(load_conf().get("allowedJids") or []) | {g.get("jid") for g in (st.get("groups") or []) if g.get("jid")}
        for x in jids:
            s = str(x or "").strip()
            if s.endswith("@g.us") and (not known or s in known) and s not in clean_jids:
                clean_jids.append(s)
    jid = f"{int(time.time()*1000)%10**10}-{name}"
    with jobs_lock:
        # Cegah duplikasi tugas yang sama persis, tapi izinkan tugas BERBEDA antre FIFO!
        for j in list(jobs.values()):
            if j["status"] in ("jalan", "antre") and j["name"] == name and (j.get("key") or "") == (key or ""):
                return None, "sudah ada di antrean: " + j["label"]
        jobs[jid] = {"id": jid, "name": name, "label": LABELS.get(name, name), "status": "antre",
                     "started": now().isoformat(timespec="seconds"), "_ts": time.time(),
                     "lines": [], "live": live, "key": key, "jids": clean_jids,
                     "query": str(query or "").strip()[:120]}
    job_queue.put((jid, name, live, st))
    return jid, ""


def job_worker():
    """Worker FIFO tunggal: jalankan tugas dari job_queue satu per satu secara berurutan tanpa saling tolak."""
    while True:
        jid, name, live, st = job_queue.get()
        try:
            _guarded(jid, name, live, st)
        except Exception as ex:
            finish(jid, f"berhenti: {type(ex).__name__} {ex}", 1)
        finally:
            job_queue.task_done()


def _guarded(jid, name, live, st):
    run_lock.acquire()
    resumed = False
    try:
        with jobs_lock:
            if jid in jobs and jobs[jid]["status"] == "antre":
                jobs[jid]["status"] = "jalan"
        # Hanya 'pair' dan 'groups' yang masih butuh pause penyimak; kirim WA ('live', 'one', 'schedule')
        # sekarang lewat outbox sesi aktif listen.mjs sehingga bot @pat pat tetap online!
        needs_wa = name in ("pair", "groups")
        if needs_wa and listen_pid():
            add(jid, "penyimak grup dijeda sebentar, lanjut lagi setelah selesai")
            listen_stop()
            time.sleep(1.2)
            resumed = True
        run_job(jid, name, live, st)
    except Exception as ex:
        finish(jid, f"berhenti: {type(ex).__name__} {ex}", 1)
    finally:
        run_lock.release()
        if resumed:
            pid, err = listen_start()
            if err:
                add(jid, "peringatan: penyimak gagal dinyalakan ulang - " + err)


def add(jid, text):
    with jobs_lock:
        jobs[jid]["lines"].extend(t for t in text.splitlines() if t)


def run_job(jid, name, live, st):
    cfg = load_conf()
    with jobs_lock:
        sel_jids = list(jobs[jid].get("jids") or [])
    target_jids = sel_jids or list(cfg.get("allowedJids") or [])
    jid_args = ["--jids", ",".join(target_jids)] if sel_jids else []
    if name == "one":
        with jobs_lock:
            key = str(jobs[jid].get("key") or "")
        if not re.fullmatch(r"[0-9a-f]{8,40}", key):
            return finish(jid, "kunci loker tidak valid", 1)
        if not target_jids:
            return finish(jid, "dilewati: grup belum dipilih (centang grup di panel atau tab Pengaturan)", 1)
        add(jid, "kirim satuan ke " + ", ".join(target_jids))
        log_bot("[kirim-satuan] " + ", ".join(target_jids))
        rc = send_live_with_fallback(jid, cfg, target_jids, jid_args, one_key=key)
        if rc == 0:
            refill_queue_if_empty(jid, cfg, target_jids)
        return finish(jid, "", rc)
    if name == "pair":
        if os.path.exists(QR_PNG):
            try:
                os.remove(QR_PNG)
            except OSError:
                pass
        return spawn(jid, [NODE(), "send.mjs", "--pair"], cwd=BOT, env={"LOKER_QR_PNG": QR_PNG})
    if name == "groups":
        return spawn(jid, [NODE(), "send.mjs", "--groups"], cwd=BOT)
    if name == "deps":
        return spawn(jid, ["npm", "install", "baileys", "qrcode"], cwd=BOT)
    if name == "pull":
        with jobs_lock:
            pq = str(jobs[jid].get("query") or "").strip()
        cmd = [PY, "loker.py", "pull"]
        if pq:
            cmd += ["--query", pq]
            add(jid, f"tarik loker baru dari internet (kata kunci: {pq})")
        return spawn(jid, cmd)
    if name == "pull_schedule":
        log_bot("[jadwal-db] mulai tarik loker baru dari internet ke DB")
        rc = spawn(jid, [PY, "loker.py", "pull"], keep_open=True)
        log_bot("[jadwal-db] selesai update DB" if rc == 0 else "[jadwal-db] gagal update DB")
        return finish(jid, "", rc)
    if name == "rejudge":
        return spawn(jid, [PY, "loker.py", "rejudge"])
    if name == "verify":
        return spawn(jid, [PY, "loker.py", "verify", "--limit", "15"])
    if name == "queue":
        return spawn(jid, queue_cmd(cfg, jids=sel_jids))
    if name in ("dry", "live"):
        if name == "live" and not target_jids:
            return finish(jid, "dilewati: grup belum dipilih", 1)
        is_live = (name == "live")
        add(jid, f"{'KIRIM SUNGGUHAN ke ' + ', '.join(target_jids) if is_live else 'pratinjau, tidak ada yang terkirim'}")
        if is_live:
            log_bot("[kirim-semua] " + ", ".join(target_jids))
            rc = send_live_with_fallback(jid, cfg, target_jids, jid_args)
            if rc == 0:
                refill_queue_if_empty(jid, cfg, target_jids)
            return finish(jid, "", rc)
        return spawn(jid, [NODE(), "send.mjs", "--dry"] + jid_args, cwd=BOT)
    if name == "run":
        if spawn_pull_queue(jid, cfg, jids=sel_jids) != 0:
            return
        return send_step(jid, cfg, live=live, jids=sel_jids)
    if name == "schedule":
        sched_jids = loker.prod_jids(cfg=cfg)
        ready_items, _ = _prepare_live_items(cfg, sched_jids)
        if not ready_items:
            log_bot("[jadwal-kirim] antrean kosong/sudah terkirim semua, menyusun ulang dari DB...")
            add(jid, "== antrean kosong, menyusun ulang dari DB ==")
            if spawn(jid, queue_cmd(cfg, jids=sched_jids), keep_open=True) != 0:
                log_bot("[jadwal-kirim] gagal menyusun antrean dari DB")
                return
            ready_items, _ = _prepare_live_items(cfg, sched_jids)
            if not ready_items:
                log_bot("[jadwal-kirim] tidak ada loker lolos filter DB, kirim WA dilewati")
                return finish(jid, "tidak ada loker baru yang lolos filter DB", 0)
        else:
            log_bot(f"[jadwal-kirim] mengirim dari antrean yang sudah ada ({len(ready_items)} loker siap)")
        return send_step(jid, cfg, live=True, jids=sched_jids)
    finish(jid, "perintah tidak dikenal", 1)


def find_node():
    p = shutil.which("node")
    if p:
        return p
    for cand in ("/opt/homebrew/bin/node", "/usr/local/bin/node"):
        if os.path.exists(cand) and os.access(cand, os.X_OK):
            return cand
    return ""


def NODE():
    return find_node() or "node"


def _tool_env(extra=None):
    e = dict(os.environ, PYTHONUNBUFFERED="1", LOKER_PY=PY)
    nd = find_node()
    if nd:
        ndir = os.path.dirname(nd)
        cur_path = e.get("PATH", "")
        if ndir not in cur_path.split(os.pathsep):
            e["PATH"] = ndir + os.pathsep + cur_path
    if extra:
        e.update(extra)
    return e


def queue_cmd(cfg, jids=None):
    cmd = [PY, "loker.py", "queue", "--query", cfg["query"], "--limit", str(cfg["limit"]),
           "--min-score", str(cfg["minScore"]), "--max-age-h", str(cfg["maxAgeH"]),
           "--max-foreign", str(cfg.get("maxForeignPerRun", loker.MAX_ASING_DEFAULT))]
    srcs = list(cfg.get("enabledSources") or [])
    if srcs:
        if "company" in srcs and "hiringcafe" not in srcs:
            srcs.append("hiringcafe")
        cmd += ["--sources", ",".join(srcs)]
    if jids:
        cmd += ["--jids", ",".join(jids)]
    if cfg.get("remoteOnly"):
        cmd.append("--remote-only")
    return cmd


def spawn_pull_queue(jid, cfg, jids=None):
    add(jid, "== mengambil loker ==")
    if spawn(jid, [PY, "loker.py", "pull"], keep_open=True) != 0:
        return 1
    add(jid, "== menyusun antrean ==")
    return spawn(jid, queue_cmd(cfg, jids=jids), keep_open=True)


def refill_queue_if_empty(jid, cfg, target_jids):
    """Jika seluruh antrean sudah habis terkirim, otomatis isi ulang antrean berikutnya dari DB."""
    pj = loker.prod_jids(target_jids, cfg=cfg)
    if not pj:
        return
    ready_items, _ = _prepare_live_items(cfg, pj)
    if not ready_items:
        add(jid, "== antrean habis, menyusun antrean berikutnya ==")
        spawn(jid, queue_cmd(cfg, jids=pj), keep_open=True)


def send_step(jid, cfg, live, jids=None):
    target_jids = list(jids or []) or loker.prod_jids(cfg=cfg) or list(cfg.get("allowedJids") or [])
    if not target_jids:
        return finish(jid, "dilewati: grup belum dipilih (tab Jadwal & Grup > Deteksi)", 1)
    add(jid, "== " + ("mengirim" if live else "pratinjau") + " ==")
    jid_args = ["--jids", ",".join(target_jids)] if jids else []
    if live:
        rc = send_live_with_fallback(jid, cfg, target_jids, jid_args)
        if rc == 0:
            refill_queue_if_empty(jid, cfg, target_jids)
        return finish(jid, "", rc)
    return spawn(jid, [NODE(), "send.mjs", "--dry"] + jid_args, cwd=BOT)


# ---------------------------------------------------------------- jadwal


def _claim_slot(key):
    with state_lock:
        st = load_state()
        runs = st.setdefault("runs", {})
        if key in runs:
            return False
        now_ts = time.time()
        # Pangkas catatan jadwal lama (> 7 hari) agar panel.state.json tetap ramping
        cut = now_ts - 7 * 86400
        for rk in [k for k, v in runs.items() if isinstance(v, (int, float)) and v < cut]:
            runs.pop(rk, None)
        runs[key] = now_ts
        save_state(st)
        return True


def _unclaim_slot(key):
    with state_lock:
        st = load_state()
        st.setdefault("runs", {}).pop(key, None)
        save_state(st)


def scheduler():
    # Antrean tunggu singkat (maks 10 mnt): jika 2 jadwal tabrakan menitnya, yang kedua jalan otomatis begitu yang pertama selesai.
    pending = {}
    while True:
        try:
            cfg = load_conf()
            slot = now().strftime("%H:%M")
            day = now().strftime("%Y-%m-%d")
            ts_now = time.time()
            ps = cfg.get("pullSchedule") or {}
            if ps.get("enabled") and slot in (ps.get("times") or []):
                key = f"pull {day} {slot}"
                if _claim_slot(key):
                    pending[key] = ("pull_schedule", ts_now)
            sc = cfg.get("schedule") or {}
            if sc.get("enabled") and slot in (sc.get("times") or []):
                key = f"send {day} {slot}"
                if _claim_slot(key):
                    pending[key] = ("schedule", ts_now)
            for key in list(pending):
                job_name, queued_at = pending[key]
                if ts_now - queued_at > 600:
                    pending.pop(key, None)
                    log_bot(f"[jadwal] {key} kedaluwarsa (>10 mnt menunggu pekerjaan lain)")
                    continue
                _, err = start_job(job_name)
                if not err:
                    pending.pop(key, None)
                else:
                    # Pekerjaan lain sedang jalan -> tunggu di iterasi 10 detik berikutnya
                    break
        except Exception as ex:
            log_bot(f"[scheduler-err] {type(ex).__name__}: {ex}")
        time.sleep(10)


def idle_verifier():
    """Saat sistem sedang idle, otomatis cek & reverse-search halaman karir/ATS resmi untuk 3 loker terbaru yang belum terverifikasi."""
    time.sleep(90)
    while True:
        try:
            # Jangan tahan run_lock supaya tombol manual user (Susun Antrean / Cek Karir / Kirim) tidak pernah terblokir!
            if not run_lock.locked():
                subprocess.run(
                    [PY, "loker.py", "verify", "--limit", "3"],
                    cwd=HERE, env=_tool_env(),
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    timeout=120,
                )
        except Exception:
            pass
        time.sleep(300)


# ---------------------------------------------------------------- data


def read_db(sql, par=()):
    conn = loker.db()
    try:
        return [dict(r) for r in conn.execute(sql, par).fetchall()]
    finally:
        conn.close()


def tail(path, n=120):
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read().splitlines()[-n:]


def queue_view():
    try:
        items = json.load(open(QUEUE, encoding="utf-8"))
    except Exception:
        return []
    keys = [i["key"] for i in items]
    rows = {}
    if keys:
        conn = loker.db()
        try:
            ph = ",".join("?" * len(keys))
            for r in conn.execute(f"SELECT * FROM listings WHERE key IN ({ph})", keys):
                rows[r["key"]] = dict(r)
        finally:
            conn.close()
    alive = []
    for i in items:
        r = rows.get(i["key"])
        if not r or r.get("shared_ts"):
            # Loker sudah dikirim atau dihapus dari DB -> tidak ditampilkan lagi di Antrean Kirim
            continue
        i["age"] = loker.hours(r)
        all_f = [f for f in (r.get("flags") or "").split(",") if f]
        r_clean = {k: v for k, v in r.items() if k != "flags"}
        i.update(r_clean)
        i["text"] = loker.block(r)
        i["flags"] = [f for f in all_f if f not in loker.POSITIVE]
        i["pos"] = [f for f in all_f if f in loker.POSITIVE]
        i["shared"] = bool(r["shared_ts"])
        alive.append(i)
    return alive


def remove_from_queue(keys):
    key_set = set(keys)
    if not key_set or not os.path.exists(QUEUE):
        return
    try:
        items = json.load(open(QUEUE, encoding="utf-8"))
        kept = [i for i in items if i.get("key") not in key_set]
        if len(kept) != len(items):
            tmp = QUEUE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(kept, f, ensure_ascii=False, indent=1)
            os.replace(tmp, QUEUE)
    except Exception:
        pass


def listings(q, minscore, only_new, source="", limit=100, remote_only=False, max_age_h=0, sort="newest"):
    where = "WHERE 1=1"
    par = []
    qraw = (q or "").strip().lower()
    if qraw:
        terms = [t.strip() for t in qraw.split(",") if t.strip()]
        if terms:
            clauses = []
            for t in terms:
                clauses.append("(LOWER(title) LIKE ? OR LOWER(company) LIKE ? OR LOWER(location) LIKE ?)")
                par += [f"%{t}%"] * 3
            where += " AND (" + " OR ".join(clauses) + ")"
    if minscore:
        where += " AND score >= ?"
        par.append(minscore)
    if only_new:
        where += " AND shared_ts IS NULL"
    if max_age_h and max_age_h > 0:
        where += " AND posted_ts IS NOT NULL AND posted_ts >= ?"
        par.append(int(time.time()) - int(max_age_h) * 3600)
    if remote_only:
        where += " AND (LOWER(arrangement) LIKE '%remote%' OR LOWER(title) LIKE '%remote%' OR LOWER(location) LIKE '%remote%' OR LOWER(location) LIKE '%worldwide%' OR LOWER(location) LIKE '%anywhere%')"
    srcs = [s.strip().lower() for s in str(source or "").split(",") if s.strip()]
    if srcs:
        where += " AND source IN (" + ",".join("?" * len(srcs)) + ")"
        par += srcs
    order = {
        "newest": "posted_ts DESC, score DESC",
        "fetched": "first_seen DESC, posted_ts DESC",
        "score": "score DESC, posted_ts DESC",
    }.get(sort or "newest", "posted_ts DESC, score DESC")
    conn = loker.db()
    try:
        total = conn.execute(f"SELECT COUNT(*) c FROM listings {where}", par).fetchone()["c"]
        sources = [r["source"] for r in conn.execute("SELECT DISTINCT source FROM listings WHERE source<>'' ORDER BY source")]
        rows = conn.execute(f"SELECT * FROM listings {where} ORDER BY {order} LIMIT ?", par + [limit]).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        all_f = [f for f in (r["flags"] or "").split(",") if f]
        neg = [f for f in all_f if f not in loker.POSITIVE]
        pos = [f for f in all_f if f in loker.POSITIVE]
        out.append({"key": r["key"], "title": r["title"], "company": r["company"], "location": r["location"],
                    "url": r["url"], "direct_url": r["direct_url"] or "", "career_url": r["career_url"] or "",
                    "company_web": r["company_web"] or "", "source": r["source"], "salary": r["salary"],
                    "score": r["score"], "flags": neg, "pos": pos, "age": loker.hours(r),
                    "posted_ts": r["posted_ts"] or 0, "first_seen": r["first_seen"] or 0,
                    "shared": bool(r["shared_ts"]), "seen": r["seen_count"], "arrangement": r["arrangement"]})
    return {"rows": out, "total": total, "sources": sources}


def prune_old_listings(older_than_h, dry=True, keep_shared=True):
    hrs, ok = _to_int(older_than_h, 1, 8760, 3)
    if not ok:
        return {"error": "umur jam harus angka (1-8760)"}
    cutoff = int(time.time()) - hrs * 3600
    where = "(posted_ts IS NULL OR posted_ts < ?)"
    if keep_shared:
        where += " AND shared_ts IS NULL"
    conn = loker.db()
    try:
        rows = conn.execute(f"SELECT key FROM listings WHERE {where}", (cutoff,)).fetchall()
        keys = [r["key"] for r in rows]
        if not dry and keys:
            conn.execute(f"DELETE FROM listings WHERE {where}", (cutoff,))
            conn.commit()
            remove_from_queue(keys)
        rem = conn.execute("SELECT COUNT(*) c FROM listings").fetchone()["c"]
    finally:
        conn.close()
    return {"ok": True, "dry": bool(dry), "hours": hrs, "count": len(keys), "remaining": rem}


def calc_next_slot(sec, st, prefix):
    if not (sec or {}).get("enabled"):
        return None
    times = sorted(set((sec or {}).get("times") or []))
    if not times:
        return None
    cur_dt = now()
    runs = st.get("runs") or {}
    cands = []
    for t in times:
        m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(t).strip())
        if not m:
            continue
        hh, mm = int(m.group(1)), int(m.group(2))
        if hh >= 24 or mm >= 60:
            continue
        target = cur_dt.replace(hour=hh, minute=mm, second=0, microsecond=0)
        slot_str = "%02d:%02d" % (hh, mm)
        today_plain = cur_dt.strftime("%Y-%m-%d") + " " + slot_str
        today_pref = f"{prefix} {today_plain}"
        if target <= cur_dt or today_pref in runs or (prefix == "send" and today_plain in runs):
            target += dt.timedelta(days=1)
        cands.append(target)
    return min(cands).isoformat(timespec="minutes") if cands else None


def calc_next_run(cfg, st):
    return calc_next_slot(cfg.get("schedule"), st, "send")


def status():
    prune_jobs()
    cfg = load_conf()
    st = load_state()
    authdir = os.path.join(HERE, "wabot", "auth")
    tot = read_db("SELECT COUNT(*) c, SUM(shared_ts IS NULL) u, MAX(last_seen) lp FROM listings")
    counts = {"c": (tot[0]["c"] or 0), "u": (tot[0]["u"] or 0), "last_pull": int(tot[0]["lp"] or 0)} if tot else {"c": 0, "u": 0, "last_pull": 0}
    node_ok = bool(find_node())
    deps_ok = os.path.exists(os.path.join(HERE, "wabot", "node_modules", "baileys"))
    paired = os.path.exists(os.path.join(authdir, "creds.json"))
    qitems = queue_view()
    pending_q = sum(1 for x in qitems if not x.get("shared"))
    with jobs_lock:
        job_list = [{k: v for k, v in j.items() if not k.startswith("_")}
                    for j in sorted(jobs.values(), key=lambda j: j.get("_ts") or 0, reverse=True)[:15]]
    return {"config": cfg, "state": {"groups": st["groups"], "runs": st["runs"]},
            "next_run": calc_next_run(cfg, st),
            "next_pull": calc_next_slot(cfg.get("pullSchedule"), st, "pull"),
            "counts": counts,
            "queue": qitems, "listen": listen_view(), "ai": ai_view(),
            "sources": [{"id": s, "label": loker.SRC_LABEL.get(s, s)} for s in ALL_SOURCES],
            "env": {"node": node_ok, "deps": deps_ok, "paired": paired,
                    "queue": len(qitems), "queue_pending": pending_q,
                    "qr_ready": os.path.exists(QR_PNG)},
            "jobs": job_list,
            "db": os.path.getsize(DBP) if os.path.exists(DBP) else 0, "pid": os.getpid()}


# ---------------------------------------------------------------- http


def local_host(headers):
    """Hanya layani permintaan yang dialamatkan ke 127.0.0.1/localhost (cegah DNS rebinding)."""
    return bool(re.match(r"^(127\.0\.0\.1|localhost)(:\d+)?$", headers.get("Host") or ""))


class H(BaseHTTPRequestHandler):
    server_version = "LokerPanel/1.1"

    def log_message(self, fmt, *a):
        pass

    def _ok(self, data, ctype="application/json; charset=utf-8", status_code=200):
        body = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status_code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u, q = urlparse(self.path), parse_qs(urlparse(self.path).query)
        if not local_host(self.headers):
            return self._ok({"error": "hanya boleh dibuka di mesin ini"}, status_code=403)
        try:
            if u.path in ("/", "/index.html"):
                return self._ok(open(os.path.join(WEB, "index.html"), "rb").read(), "text/html; charset=utf-8")
            if u.path == "/api/state":
                return self._ok(status())
            if u.path == "/api/analytics":
                conn = loker.db()
                try:
                    return self._ok(resume_ats.market_analytics(conn, loker))
                finally:
                    conn.close()
            if u.path == "/api/listings":
                min_s, _ = _to_int(q.get("min", ["0"])[0], 0, 200, 0)
                lim, _ = _to_int(q.get("limit", ["100"])[0], 1, 300, 100)
                age_h, _ = _to_int(q.get("age", ["0"])[0], 0, 8760, 0)
                srt = q.get("sort", ["newest"])[0].strip()
                return self._ok(listings(q.get("q", [""])[0], min_s,
                                         q.get("new", ["1"])[0] == "1",
                                         q.get("src", [""])[0].strip(), lim,
                                         q.get("remote", ["0"])[0] == "1",
                                         max_age_h=age_h, sort=srt))
            if u.path == "/api/queue":
                return self._ok({"items": queue_view()})
            if u.path == "/api/block":
                row = read_db("SELECT * FROM listings WHERE key=?", (q.get("key", [""])[0],))
                if not row:
                    return self._ok({"error": "loker tidak ditemukan"})
                return self._ok({"text": loker.block(row[0])})
            if u.path == "/api/log":
                f = LISTEN_LOG if q.get("src", ["bot"])[0] == "listen" else BOTLOG
                return self._ok({"lines": tail(f, 400)})
            if u.path == "/qr.png":
                if not os.path.exists(QR_PNG):
                    return self._ok({"error": "belum ada kode QR"}, status_code=404)
                return self._ok(open(QR_PNG, "rb").read(), "image/png")
        except Exception as ex:
            return self._ok({"error": f"{type(ex).__name__}: {ex}"})
        self._ok({"error": "tidak ada"}, status_code=404)

    def do_POST(self):
        u = urlparse(self.path)
        if not local_host(self.headers):
            return self._ok({"error": "hanya boleh dibuka di mesin ini"}, status_code=403)
        n = min(5_242_880, max(0, int(self.headers.get("Content-Length") or 0)))
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            body = {}
        try:
            if u.path == "/api/job":
                name = body.get("name")
                if name not in LABELS:
                    return self._ok({"error": "perintah tidak dikenal"})
                if name in ("live", "one") and body.get("confirm") != "kirim":
                    return self._ok({"error": "perlu konfirmasi"})
                jid, err = start_job(name, live=bool(body.get("live")), key=str(body.get("key") or ""),
                                     jids=body.get("jids") if isinstance(body.get("jids"), list) else None,
                                     query=str(body.get("query") or ""))
                return self._ok({"job": jid, "error": err})
            if u.path == "/api/config":
                cfg, buang = patch_conf(body or {})
                return self._ok({"ok": True, "config": cfg, "buang": buang})
            if u.path == "/api/listen":
                act = body.get("action")
                if act == "on":
                    pid, err = listen_start()
                    return self._ok({"pid": pid, "error": err})
                if act == "off":
                    return self._ok({"ok": True, "error": listen_stop()})
                return self._ok({"error": "aksi tidak dikenal"})
            if u.path == "/api/test":
                return self._ok(test_ask(body.get("text") or ""))
            if u.path == "/api/ai":
                return self._ok(ai_admin(body))
            if u.path == "/api/verify":
                key = str(body.get("key") or "").strip()
                if not re.fullmatch(r"[0-9a-f]{8,40}", key):
                    return self._ok({"error": "kunci loker tidak valid"})
                conn = loker.db()
                try:
                    row = conn.execute("SELECT * FROM listings WHERE key=?", (key,)).fetchone()
                    if not row:
                        return self._ok({"error": "loker tidak ditemukan"})
                    vr = loker.verify_listing(conn, row, force=bool(body.get("force")))
                    return self._ok({
                        "ok": True, "key": key,
                        "rejected": vr.get("_rejected") or "",
                        "direct_url": vr.get("direct_url") or "",
                        "career_url": vr.get("career_url") or "",
                        "company_web": vr.get("company_web") or "",
                        "text": "" if vr.get("_rejected") else loker.block(vr),
                    })
                finally:
                    conn.close()
            if u.path == "/api/mark":
                keys = [str(k) for k in body.get("keys", []) if k]
                shared = bool(body.get("shared", True))
                if keys:
                    conn = loker.db()
                    try:
                        loker.mark_keys(conn, keys, shared=shared)
                        if shared:
                            loker.topup_queue(conn, remove_keys=keys)
                    finally:
                        conn.close()
                return self._ok({"ok": True, "marked": len(keys), "shared": shared})
            if u.path == "/api/prune":
                return self._ok(prune_old_listings(
                    body.get("hours", 3),
                    dry=bool(body.get("dry", True)),
                    keep_shared=bool(body.get("keep_shared", True)),
                ))
            if u.path == "/api/resume/parse_docx":
                txt = resume_ats.extract_docx_text(body.get("data") or "")
                return self._ok({"ok": True, "text": txt})
            if u.path == "/api/resume/analyze":
                conn = loker.db()
                try:
                    return self._ok(resume_ats.analyze_resume(
                        conn, loker, body.get("text") or "",
                        filename=str(body.get("filename") or ""),
                        pages=int(body.get("pages") or 1),
                        jd_text=str(body.get("jd") or ""),
                        use_ai=bool(body.get("useAi")),
                        lang=str(body.get("lang") or "en"),
                        ai_profile=body.get("aiProfile") if isinstance(body.get("aiProfile"), dict) else None,
                    ))
                finally:
                    conn.close()
            if u.path == "/api/resume/ai":
                conn = loker.db()
                try:
                    return self._ok(resume_ats.ai_resume_review(
                        conn, loker, body.get("text") or "",
                        int(body.get("atsScore") or 0),
                        list(body.get("missingSkills") or []),
                        lang=str(body.get("lang") or "en"),
                    ))
                finally:
                    conn.close()
            if u.path == "/api/quit":
                listen_stop()
                threading.Thread(target=lambda: (print("panel ditutup dari UI", flush=True),
                                                 self.server.shutdown()), daemon=True).start()
                return self._ok({"ok": True})
        except Exception as ex:
            return self._ok({"error": f"{type(ex).__name__}: {ex}"})
        self._ok({"error": "tidak ada"}, status_code=404)


LABELS = {"pull": "Ambil loker baru", "pull_schedule": "Jadwal Update DB", "verify": "Cari halaman karir resmi",
          "rejudge": "Bersihkan & nilai ulang DB", "queue": "Susun antrean",
          "dry": "Pratinjau pengiriman", "live": "Kirim ke grup", "one": "Kirim satu loker",
          "run": "Ambil, susun, pratinjau", "schedule": "Jadwal kirim otomatis",
          "pair": "Tautkan nomor WhatsApp", "groups": "Deteksi grup", "deps": "Pasang dependensi bot"}


def main():
    os.makedirs(WEB, exist_ok=True)
    os.makedirs(os.path.dirname(QUEUE), exist_ok=True)
    if not os.path.exists(CONF):
        save_conf(DEFAULT_CONF)
    cfg = load_conf()
    port = int(cfg.get("port") or 8765)
    if os.path.exists(QR_PNG):
        try:
            os.remove(QR_PNG)
        except OSError:
            pass
    threading.Thread(target=job_worker, daemon=True).start()
    threading.Thread(target=scheduler, daemon=True).start()
    threading.Thread(target=idle_verifier, daemon=True).start()
    if listen_cfg(cfg).get("autostart"):
        pid, err = listen_start()
        print("penyimak grup: " + (f"pid {pid}" if pid else "gagal - " + err), flush=True)
    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    open(os.path.join(HERE, "panel.pid"), "w").write(str(os.getpid()))
    url = f"http://127.0.0.1:{port}"
    print(f"panel loker: {url}", flush=True)
    if "--no-browser" not in sys.argv:
        subprocess.Popen(["open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            os.remove(os.path.join(HERE, "panel.pid"))
        except OSError:
            pass


if __name__ == "__main__":
    main()
