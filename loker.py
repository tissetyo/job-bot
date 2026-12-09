#!/usr/bin/env python3
"""Tarik loker, nilai mutunya, simpan biar tidak share dua kali, cetak blok WA.

  python3 loker.py pull                 # sumber HTTP (Arbeitnow, RemoteOK, Remotive, LinkedIn guest, JobStreet)
  python3 loker.py ingest data.json     # hasil scrape browser (Glints/Karirhub/HiringCafe)
  python3 loker.py wa --query it        # blok siap copas
  python3 loker.py wa --query it --mark # cetak + tandai sudah dishare
  python3 loker.py stats
"""
import argparse, datetime as dt, email.utils, hashlib, json, os, re, socket, sys, time, uuid, sqlite3, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from html import unescape

# Utamakan IPv4 lebih dulu: di banyak ISP Indonesia alamat IPv6 Google/portal timeout beruntun (8x timeout) sebelum jatuh ke IPv4.
_orig_getaddrinfo = socket.getaddrinfo
def _ipv4_first_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    res = _orig_getaddrinfo(host, port, family, type, proto, flags)
    v4 = [r for r in res if r[0] == socket.AF_INET]
    return (v4 + [r for r in res if r[0] != socket.AF_INET]) if v4 else res
socket.getaddrinfo = _ipv4_first_getaddrinfo

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "loker.db")
HERE = os.path.dirname(os.path.abspath(__file__))
CONF = os.path.join(HERE, "config.json")
KEYFILE = os.path.join(HERE, "ai.key")
AI_DEFAULT = {"enabled": True, "model": "gemini-2.5-flash",
              "endpoint": "https://generativelanguage.googleapis.com/v1beta/models",
              "timeoutSec": 12, "maxCallsPerHour": 40, "frameTtlH": 72,
              "style": "santai seperti teman di grup, ringkas, tanpa basa-basi"}
DEFAULT_SOURCES = ["company", "himalayas", "wwr", "linkedin", "linkedin_sea", "jobstreet", "jobstreet_sea", "kalibrr_sea", "jobicy", "remoteok", "remotive", "workingnomads", "hn", "pythonjobs", "indeed", "kalibrr", "cake", "ycombinator"]
DEFAULT_COMPANY_BOARDS = [
    "ashby:supabase", "ashby:posthog", "ashby:zapier", "ashby:railway",
    "ashby:linear", "ashby:resend", "ashby:elevenlabs",
    "greenhouse:xendit", "greenhouse:gitlab", "greenhouse:canonical",
    "greenhouse:grafanalabs", "greenhouse:vercel", "greenhouse:elastic",
    "greenhouse:cloudflare", "greenhouse:sourcegraph91", "greenhouse:wikimedia",
    "greenhouse:mozilla", "greenhouse:binance",
]
# Gaya bahasa = satu kalimat instruksi yang disuntik ke prompt perangkai kalimat, bukan aturan di kode.
STYLE_PRESET = {
    "santai": "santai seperti teman di grup, ringkas, tanpa basa-basi",
    "formal": "formal dan sopan, bahasa Indonesia baku, tanpa singkatan",
    "singkat": "sangat singkat, maksimal 6 kata, langsung ke inti",
    "ramah": "ramah dan hangat, boleh menyapa, tidak lebay",
    "iseng": "santai dan sedikit humor, tapi jangan maksa",
}
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
NOW = dt.datetime.now(dt.timezone.utc)

IT = re.compile(
    r"(front[- ]?end|back[- ]?end|full[- ]?stack|soft[- ]?ware|web dev|mobile dev|android|ios\b|flutter|react|vue|angular|next\.?js|node\.?js|golang|\bgo\b|python|java\b|php|laravel|kotlin|swift|rust|typescript|\.net|dotnet|c#|c\+\+|"
    r"devops|devsecops|sre\b|qa\b|quality assurance|test engineer|tester|ui[- /]?ux|product design|web design|"
    r"data engineer|data scien|data analyst|business intelligence|\bbi\b|analyt|machine learning|ai engineer|gen\s*ai|llm|mlops|"
    r"cloud|cyber|security|infosec|network engineer|sysadmin|system admin|system analyst|database|dba\b|erp|sap\b|odoo|it support|"
    r"product manager|technical project|scrum master|pre-?sales|solutions? architect|solutions? engineer|programmer|coder|\bswe\b|engineer|developer)", re.I,
)
NON_IT_NOISE = re.compile(
    r"\b(cnc|plc|welder|forklift|operator mesin|teknisi listrik|mechanic|mechanical|civil|electrical|hvac|mep\b|"
    r"construction|drafter|autocad|quantity surveyor|site supervisor|building|villa|property management|"
    r"maintenance admin|project maintenance|content creator|social media|copywriter|video editor|photographer|videographer|host live|kol\b|"
    r"driver|courier|kurir|housekeeping|barista|waiter|cashier|kasir|sales counter|telemarketing|insurance agent|"
    r"accounting|accountant|tax\b|audit|payroll|legal|paralegal|receptionist|customer service|call center|warehouse|logistic|supply chain|procurement|"
    r"hr\b|human resource|talent acquisition|recruiter|people ops|office boy|cleaning|security guard|satpam|mandarin teacher|guru|tutor|dosen|dokter|perawat|nurse|apoteker)\b", re.I,
)
# Redditor: "kerjaan ditulis MT padahal cuma agen sales asuransi"
AGENCY = re.compile(r"(michael page|robert walters|hays|randstad|random resources|daya5|manpower|outsourc|recruitment consult|staffing|intrias|abishar|sigmatech|asiatek|prudential|allianz|generali|sequis|executive search)", re.I)
# Pola yang berulang dibicarakan di r/indonesia dan r/remotework
SCAM = re.compile(r"(deposit|uang muka|bayar di muka|modal awal|trading\s+(?:modal|deposit|tanpa|cukup)|\bforex\b|\bfutures\b|crypto|like\s*&?\s*subscribe|input data|packing|ketik(?! data)|tugas ringan|cukup dari hp|tanpa interview|langsung terima|weekend job|commission only tanpa|money handling|terima paket)", re.I)
BRAND = {"bca": "bca.co.id", "bri": "bri.co.id", "bni": "bni.co.id", "mandiri": "mandiri.co.id",
         "telkom": "telkom.co.id", "pln": "pln.co.id", "kai": "kai.id", "gojek": "gojek.com",
         "gopay": "gopay.co.id", "grab": "grab.com", "shopee": "shopee.co.id", "tokopedia": "tokopedia.com"}
PORTALS = re.compile(r"(jobstreet|glints|kalibrr|dealls|karirhub|kemnaker|techinasia|tech in asia|linkedin|indeed|hiringcafe|arbeitnow|remoteok|remotive|himalayas|weworkremotely|talentics|cake\.me|workatastartup|wellfound|glassdoor|nodeflair)", re.I)
ATS_DIRECT = re.compile(r"(greenhouse\.io|ashbyhq\.com|lever\.co|workable\.com|bamboohr\.com|smartrecruiters\.com|jobs\.|careers\.)", re.I)
LOW_SALARY_FLOOR = 2_000_000  # jauh di bawah UMR wilayah manapun
POSITIVE = {"RESMI-PEMERINTAH", "LOKIR-KE-SITUS-PERUSAHAAN", "KARIR-PERUSAHAAN", "TERVERIFIKASI-KARIR", "REMOTE-GLOBAL", "REMOTE-ID", "VISA-SPONSOR", "LUAR-VISA", "ID-LOKAL"}
# Berapa banyak loker luar negeri non-remote yang boleh memenuhi satu kali kirim. Sisa slot
# dibiarkan kosong daripada antrean berubah jadi daftar penempatan Eropa seperti kiriman 20:00.
MAX_ASING_DEFAULT = 2
# Satu perusahaan paling banyak mengisi sekian slot dalam satu kali kirim. Papan seperti Jobicy
# bisa menyumbang enam loker Canonical berturut-turut, yang di grup terbaca seperti spam.
MAX_SAMA_PERUSAHAAN = 2

ID_NATIVE_SOURCES = {"jobstreet", "linkedin", "indeed", "kalibrr", "cake", "glints"}
# Sumber yang datanya tidak boleh dipercaya sendiri: harus sudah ketemu loker yang sama di
# halaman karir/ATS perusahaan (direct_url diisi `verify`) sebelum ikut disusun & dikirim.
WAJIB_KONFIRMASI = {"wwr"}
ID_LOC_RE = re.compile(
    r"\b(indonesia|jakarta|bandung|surabaya|yogyakarta|jogja|semarang|medan|bali|denpasar|"
    r"bekasi|depok|tangerang|bogor|malang|makassar|batam|palembang|pekanbaru|solo|surakarta|"
    r"cikarang|banten|jawa barat|jawa tengah|jawa timur|sleman|bantul|lombok|gambir|menteng|"
    r"kalideres|pasuruan|subang|cirebon|kalimantan|sulawesi|sumatra|sumatera|papua|aceh|"
    r"lampung|riau|karawang|bsd|serpong|bintaro|cikupa|jakarta raya|dki jakarta|wib)\b", re.I
)
GLOBAL_OK_RE = re.compile(
    r"\b(worldwide|world-wide|anywhere|everywhere|global|all countries|apac|asia[- ]pacific|"
    r"asia|southeast asia|south[- ]?east asia|sea|asean|utc\s*\+?\s*7|gmt\s*\+?\s*7|wib)\b", re.I
)
# Bukti bahwa pelamar dari luar negeri boleh ikut. Aturan grup: loker luar negeri hanya dikirim
# kalau ada bukti ini, jadi yang dicari kata yang benar-benar MENAWARKAN, bukan sekadar menyebut
# visa. Frasa "provide your valid visa" sengaja tidak cocok di sini dan ditangani VISA_NO_RE.
# Bukti bahwa pelamar dari luar negeri boleh ikut. Aturan grup: loker luar negeri hanya dikirim
# kalau ada bukti ini, jadi yang dicari kata yang benar-benar MENAWARKAN, bukan sekadar menyebut
# visa. Kata benda di depan "visa/relocation" wajib ada (sponsorship, assistance, package): tanpa
# itu, "provide your valid visa" atau "KVM virtualization" ikut terbaca sebagai tawaran sponsor.
VISA_OK_RE = re.compile(
    r"(visa\s+(?:sponsor\w*|support|assistance|arrangement|fees?\s+(?:covered|paid|reimbursed))|"
    r"work\s+(?:visa|permit|pass)\s+(?:provided|sponsor\w*|support|arranged|renewal|fees?)|"
    r"(?:visa\s+)?sponsorship\s*(?:is|will\s+be)?\s*(?:available|provided|offered|supported|possible|welcome|covered)|"
    r"(?:we|our\s+team|the\s+company|company)[^.;]{0,40}\s+(?:will|can|are\s+(?:able|happy|ready)\s+to)\s+(?:sponsor|relocate)\b|"
    r"(?:offer|provide|sponsor|arrange|cover|reimburse|include|assist\s+with|help\s+(?:you\s+)?with)\s+(?:you\s+)?(?:a\s+|an\s+|the\s+|our\s+|with\s+)?(?:visa|relocation|work\s+(?:visa|permit))\s*(?:sponsor\w*|assistance|support|package|allowance|bonus|costs?|expenses?|fees?|reimbursement|services|program|process)|"
    r"relocation\s+(?:assistance|support|package|allowance|bonus|help|reimbursement|is\s+provided)|"
    r"(?:open|welcome|looking)\s+to\s+(?:candidates?\s+)?(?:abroad|internationally|overseas|international\s+(?:candidates?|applicants?))|"
    r"overseas\s+candidates?|(?:apply|candidates?|applicants?)\s+from\s+(?:anywhere|all\s+countries|the\s+world)|global\s+(?:mobility|relocation)|"
    r"sponsor\s+visa|bantu(?:an)?\s+relokasi|biaya\s+(?:pindah|relokasi)|visa\s+disponsori)", re.I)
# Larangan eksplisit mengalahkan tawaran: satu kalimat "no visa sponsorship" membatalkan klaim lain,
# termasuk "Visa sponsorship: Not available" dan "we are unable to provide visa sponsorship".
VISA_NO_RE = re.compile(
    r"(no\s+(?:visa\s+)?sponsor\w*|without\s+(?:visa\s+)?sponsor\w*|(?:being\s+)?unable\s+to\b[^.]{0,44}?sponsor\w*|"
    r"(?:cannot|can'?t|won['’]?t|n[^a-z]{1,3}t\s+able\s+to|not\s+able\s+to)\b(?![^.]{0,60}?(?:every|all|most)\s+(?:role|candidate|position))[^.]{0,44}?sponsor\w*|(?:do|does|we|they)\s+not\s+(?:currently\s+)?(?:offer|provide|sponsor|support|cover|include)\b[^.]{0,28}(?:visa|sponsor\w*|relocation)|"
    r"(?:visa\s+)?sponsorship\s*[:,.\-]?\s*(?:is|was|will\s+be|now)?\s*(?:currently\s+)?not\s+(?:available|provided|offered|supported|possible|included|offered)|"
    r"not\s+eligible\s+for\s+(?:visa\s+)?(?:sponsor\w*|relocation)|we\s+are\s+not\s+(?:able\s+to\s+)?(?:provide|offer)\s+(?:visa|relocation)|"
    r"(?:relocation|visa|housing)\s*(?:assistance|support|package|sponsor\w*|allowance|fees?|costs?)?\s*[:,.\-]?\s*(?:is|are|will\s+be|now)?\s*not\s+(?:available|offered|provided|supported|covered|included|reimbursed|provided)|"
    r"(?:must|should|required\s+to)\s+(?:already\s+)?(?:be\s+(?:legally\s+)?(?:authorized|eligible\s+to\s+work)|have\s+(?:the\s+|a\s+|your\s+)?(?:right|work\s+(?:authorization|permit|visa))|possess\w*\s+(?:the\s+|a\s+|your\s+|valid\s+)?(?:right|work\s+(?:authorization|permit|visa)|visa)|hold\s+(?:a\s+|the\s+|valid\s+)?(?:work\s+(?:authorization|permit|visa)|visa|citizenship))|"
    r"(?:sponsorship\s+for\s+|)(?:us\s+)?employment\s+authorization\s+is\s+not\s+(?:available|provided)|"
    r"(?:current|valid|own|your\s+own)\s+(?:us|u\.s\.|uk|eu|canadian|australian|singaporean|schengen)?\s*(?:work\s+)?(?:authorization|visa|permit|status)\s*(?:proof|evidence|documentation|required)?|"
    r"(?:visa|work\s+(?:permit|authorization))\s+(?:proof|evidence|documentation|on\s+your\s+own|required\s+(?:to\s+be|for))|"
    r"(?:only|just)\s+local\s+(?:candidates?|applicants?|residents?)|local\s+(?:candidates?|applicants?|residents?)\s+only|"
    r"(?:candidates?|applicants?)\s+(?:based|located|residing|hire\w*)\s+(?:in|within|from)\s+[^.,;]{2,30}\s+only|"
    r"(?:role|position|job)\s+(?:is\s+)?(?:only\s+)?(?:open|available|restricted)\s+(?:to|for)\s+(?:candidates?\s+)?(?:located|based|residing|within)|"
    r"(?:we\s+)?(?:only\s+)?(?:hire|recruit)\s+(?:candidates?\s+)?(?:in|from|within)\s+(?:the\s+)?(?:us|u\.s\.|usa|uk|canada|eu|europe|singapore|australia))", re.I)
# "USA Only" / "Europe only" / "EMEA": pernyataan sebaran pelamar dari pengiklan sendiri. Kalimat
# relokasi di badan iklan tidak membatalkannya, jadi loker begini tetap ditahan.
LOCK_KAKU_RE = re.compile(
    r"\b(?:us|u\.s\.|usa|uk|eu|europe|european|canada|japan|singapore|australia|germany|france|india|china|south\s+korea|"
    r"americas|north\s+america)\s*-?\s*only\b|\b(?:only\s+(?:candidates|applicants)|candidates?\s+must\s+be\w*\s+(?:located|based))\b|"
    r"\b(?:emea|latam|namer|anz)\b", re.I)
FOREIGN_LOCK_RE = re.compile(
    r"\b(us only|usa only|u\.s\. only|uk only|canada only|eu only|europe only|emea|latam|"
    r"latin america|north america|south america|americas|namer|anz|australia|new zealand|"
    r"united states|usa|u\.s\.a\.|united kingdom|great britain|england|scotland|ireland|"
    r"germany|deutschland|france|spain|italy|netherlands|switzerland|austria|belgium|poland|"
    r"sweden|norway|finland|denmark|portugal|czech|romania|ukraine|brazil|mexico|argentina|"
    r"colombia|chile|canada|japan|south korea|korea|china|taiwan|hong kong|india|vietnam|"
    r"thailand|philippines|malaysia|singapore|berlin|munich|hamburg|london|cambridge|"
    r"manchester|amsterdam|paris|zurich|zürich|vienna|barcelona|madrid|dublin|toronto|"
    r"vancouver|new york|san francisco|los angeles|seattle|austin|chicago|boston|miami|"
    r"dallas|memphis|cleveland|sydney|melbourne)\b", re.I
)
EU_GENDER_RE = re.compile(r"\(\s*[mwdxf]\s*/\s*[mwdxf](?:\s*/\s*[mwdxf])?\s*\)", re.I)
TITLE_FOREIGN_RE = re.compile(
    r"(?:\b(west coast|east coast|us only|usa only|usa|u\.s\.|us/ca|usa/ca|us-ca|us federal|federal|government cloud|fedramp|"
    r"us-based|uk-based|dach|benelux|nordics|anz|emea|latam|namer|north america|americas|europe|uk only|uk|"
    r"united kingdom|united states|canada|germany|france|spain|italy|poland|netherlands|ireland|brazil|mexico|japan|australia|"
    r"bulgaria|romania|czechia|czech republic|hungary|portugal|sweden|norway|denmark|finland|switzerland|austria|belgium|colombia|argentina|chile|"
    r"bay area|san francisco|silicon valley|new york|nyc|atlanta|philadelphia|honolulu|austin|seattle|boston|"
    r"chicago|denver|dallas|houston|miami|los angeles|texas|california|florida|virginia|washington dc|"
    r"london|toronto|vancouver|montreal|sydney|melbourne|zurich|berlin|munich|paris|amsterdam|dublin)\b|"
    r"(?:,\s*|\s+[-–]\s+)(?:west|east|central|midwest|northeast|southeast|southwest|german|french|spanish|dutch|italian|portuguese|swedish|polish|japanese|korean)\b)", re.I,
)
NON_TECH_FOREIGN_RE = re.compile(
    r"\b(registered nurse|nurse practitioner|clinical nurse|licensed practical nurse|physician|therapist|"
    r"pharmacist|dental hygienist|fair lending|mortgage loan|insurance underwriter|claims adjuster|"
    r"truck driver|cdl driver|warehouse worker|real estate agent|internal controls|compliance analyst|indirect tax|"
    r"document review|chemistry researcher|biology researcher|account executive|regional sales|sales development)\b", re.I,
)
FOREIGN_LANG_RE = re.compile(
    r"\b(engenheiro|desenvolvedor|analista|sênior|pleno|júnior|remoto|benef[íi]cios|"
    r"profissional|arquitetura|gerente|coordenador|especialista|"
    r"ingeniero|desarrollador|entwickler|d[ée]veloppeur|ingegnere|stagi[aá]rio|est[aá]gio)\b", re.I,
)
FOREIGN_EXEC_RE = re.compile(
    r"\b(vp of|vice president|chief [a-z]+ officer|\b(?:ceo|cto|cfo|coo|cmo|cpo)\b|"
    r"director|head of|distinguished|fellow|postdoc|masters/phds|\bphd\b)\b", re.I,
)
FOREIGN_TZ_RE = re.compile(
    r"\b(us hours only|us time\s*zone|americas time\s*zone|european time\s*zone|"
    r"(?:est|pst|cst|mst|cet|cest)\s*(?:only|hours|overlap required))\b", re.I,
)
DESC_BLOCK_RE = re.compile(
    r"(must be (?:legally )?authorized to work in (?:the )?(?:us|u\.s\.|united states|uk|united kingdom|eu|european union|canada|australia)|"
    r"must (?:be )?(?:located|reside|based|live) in (?:the )?(?:us|u\.s\.|united states|uk|united kingdom|eu|europe|canada|north america|emea|latam)|"
    r"(?:us|u\.s\.|uk|eu|canadian|australian) (?:citizens?|residents?|work authorization) only|"
    r"\bw-?2 only\b|"
    r"only (?:open to|accepting|hiring) (?:candidates|applicants) (?:in|from) (?:the )?(?:us|usa|uk|eu|europe|canada|north america|emea|latam)|"
    r"no (?:international|overseas) (?:candidates|applicants))", re.I
)
DESC_GLOBAL_RE = re.compile(
    r"\b(work from anywhere|worldwide|hire globally|globally distributed|anywhere in the world|"
    r"open to (?:candidates )?(?:globally|worldwide)|apac|southeast asia|indonesia)\b", re.I
)

SCHEMA = """CREATE TABLE IF NOT EXISTS listings(
 key TEXT PRIMARY KEY, source TEXT, title TEXT, company TEXT, location TEXT,
 salary TEXT, arrangement TEXT, url TEXT, posted_ts INTEGER, first_seen INTEGER,
 last_seen INTEGER, seen_count INTEGER DEFAULT 1, shared_ts INTEGER,
 flags TEXT, score INTEGER, reason TEXT,
 direct_url TEXT DEFAULT '', career_url TEXT DEFAULT '', company_web TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS companies(
 name_key TEXT PRIMARY KEY, name TEXT, website TEXT, career_url TEXT,
 ats TEXT, checked_ts INTEGER);
CREATE TABLE IF NOT EXISTS aicache(
 k TEXT PRIMARY KEY, kind TEXT, val TEXT, rot INTEGER DEFAULT 0, hits INTEGER DEFAULT 1, ts INTEGER);
CREATE TABLE IF NOT EXISTS aicall(ts INTEGER);
CREATE TABLE IF NOT EXISTS aiping(
 model TEXT PRIMARY KEY, ms INTEGER, ok INTEGER, msg TEXT, ts INTEGER);
CREATE TABLE IF NOT EXISTS shared_groups(
 key TEXT, jid TEXT, ts INTEGER, PRIMARY KEY(key, jid));
CREATE TABLE IF NOT EXISTS ask_history(
 jid TEXT, key TEXT, ts INTEGER, PRIMARY KEY(jid, key));
CREATE TABLE IF NOT EXISTS ask_context(
 jid TEXT, sender TEXT, req_json TEXT, ts INTEGER, PRIMARY KEY(jid, sender));"""


def now_utc():
    return dt.datetime.now(dt.timezone.utc)


def app_conf():
    try:
        return json.load(open(CONF, encoding="utf-8"))
    except Exception:
        return {}


def test_jids_set(cfg=None):
    c = cfg if cfg is not None else app_conf()
    return {str(x).strip() for x in (c.get("testJids") or []) if str(x).strip()}


def prod_jids(jids=None, cfg=None):
    """Daftar JID grup non-test yang dipakai untuk pencatatan riwayat kirim per grup."""
    c = cfg if cfg is not None else app_conf()
    tests = test_jids_set(c)
    raw = jids if jids is not None else (c.get("allowedJids") or [])
    if isinstance(raw, str):
        raw = [x.strip() for x in raw.split(",") if x.strip()]
    return [x for x in raw if x and x not in tests]


def strip_html(s):
    return clean(unescape(re.sub(r"<[^>]+>", " ", str(s or ""))))


def db():
    c = sqlite3.connect(DB, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=5000")
    c.executescript(SCHEMA)
    cols = {r["name"] for r in c.execute("PRAGMA table_info(listings)")}
    for col in ("direct_url", "career_url", "company_web"):
        if col not in cols:
            c.execute(f"ALTER TABLE listings ADD COLUMN {col} TEXT DEFAULT ''")
    # Migrasi sekali saja: pindahkan shared_ts lama ke shared_groups untuk grup utama (non-test)
    if c.execute("SELECT COUNT(*) n FROM shared_groups").fetchone()["n"] == 0:
        pj = prod_jids()
        if pj:
            old = c.execute("SELECT key, shared_ts FROM listings WHERE shared_ts IS NOT NULL").fetchall()
            if old:
                for r in old:
                    for j in pj:
                        c.execute("INSERT OR IGNORE INTO shared_groups(key, jid, ts) VALUES(?,?,?)",
                                  (r["key"], j, int(r["shared_ts"] or 0)))
                c.commit()
    return c


def http(url, headers=None):
    return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=headers or UA), timeout=40).read().decode("utf-8", "replace"))


def clean(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def host(u):
    m = re.match(r"https?://([^/]+)", u or "")
    return (m.group(1) if m else "").lower()


def parse_salary(text):
    t = clean(text)
    if not t:
        return None
    jt = [float(x.replace(",", ".")) for x in re.findall(r"(\d+(?:[.,]\d+)?)\s*(?:jt|juta)\b", t, re.I)]
    if jt:
        return int(min(jt) * 1_000_000)
    fx = bool(re.search(r"(\$|€|£|\b(?:usd|eur|gbp|sgd|aud|myr)\b)", t, re.I))
    vals = []
    for n in re.findall(r"\d[\d.,]*[kK]?|\d", t):
        mult = 1
        if n[-1:] in ("k", "K"):
            mult = 1000
            n = n[:-1]
        if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", n):
            n = re.sub(r"[.,]", "", n)
        elif re.fullmatch(r"\d{1,3}[.,]\d{1,2}", n):
            if mult == 1000:
                vals.append(int(float(n.replace(",", ".")) * 1000))
            continue
        if n.isdigit():
            v = int(n) * mult
            floor = 1_000 if fx else LOW_SALARY_FLOOR // 4
            if floor <= v <= 2_000_000_000:
                vals.append(v)
    return min(vals) if vals else None


def key_of(source, company, title, location):
    base = "|".join([re.sub(r"[^a-z0-9]+", "", clean(x).lower()) for x in (company, title)])
    return hashlib.sha1((base + "|" + host(source if source.startswith("http") else "")).encode()).hexdigest()[:16]


def _is_remote(row):
    arr = (row.get("arrangement") or "").lower()
    loc = (row.get("location") or "").lower()
    title = (row.get("title") or "").lower()
    return (
        "remote" in arr
        or "wfh" in arr
        or "home based" in loc
        or bool(re.search(r"\b(remote|wfh|work from home|anywhere|worldwide)\b", title + " " + loc, re.I))
    )


def visa_status(row):
    """'ya' | 'tidak' | '' — bukti dukungan visa/relokasi dari teks papan atau halaman ATS.

    Baris hasil baca DB tidak menyimpan deskripsi (tabel listings memang tidak punya kolom itu),
    jadi untuk baris begitu jawabannya diambil dari bendera yang dulu ditulis saat teksnya masih
    ada. Tanpa ini, setiap `rejudge` menghapus bukti visa dan loker luar negeri tiba-tiba 'kosong'."""
    desc = str(row.get("description") or "").strip()
    if not desc:
        lama = {f.strip() for f in str(row.get("flags") or "").split(",")}
        if "VISA-SPONSOR" in lama:
            return "ya"
        if "VISA-TIDAK" in lama:
            return "tidak"
        return ""
    blob = desc + " " + str(row.get("title") or "")
    if VISA_NO_RE.search(blob):
        return "tidak"
    return "ya" if VISA_OK_RE.search(blob) else ""


def kalimat_visa(teks):
    """Potongan teks yang memuat bukti visa/relokasi, diambil dari teks penuh.

    Jendela di sekitar kata yang cocok, bukan kalimat utuh: badan iklan papan jarak jauh sering
    menulis syarat kerja dalam satu kalimat panjang (>300 karakter) yang kalau dibuang seluruhnya
    justru menghilangkan bukti yang dicari."""
    out, end = [], -1
    ketemu = sorted(list(VISA_NO_RE.finditer(teks or "")) + list(VISA_OK_RE.finditer(teks or "")),
                    key=lambda m: m.start())
    for m in ketemu:
        if m.start() < end:
            continue
        a, b = max(0, m.start() - 170), min(len(teks), m.end() + 130)
        cuplik = " ".join(teks[a:b].split())
        out.append(cuplik)
        end = m.end() + 60
        if sum(len(x) for x in out) > 460:
            break
    return " / ".join(out)


def pangkas_bukti(teks, batas):
    """Potong deskripsi sepanjang batas, tapi kalimat visa/relokasi yang jatuh di luar potongan
    diselamatkan ke ekor. Deskripsi papan kerja jarak jauh rata-rata 9.000 karakter dan kalimat
    "we offer visa sponsorship" sering ada di bagian bawah: dipotong buta membuatnya terlihat
    like loker tanpa keterangan, lalu ditahan padahal perusahaannya menanggung visa."""
    teks = teks or ""
    if len(teks) <= batas:
        return teks
    bukti = kalimat_visa(teks[batas:])
    return (teks[:batas] + (" Visa/relokasi: " + bukti if bukti else ""))[:batas + 500]


def check_id_eligibility(row):
    """Pastikan loker bisa dilamar dari Indonesia: lokal ID, Remote luar negeri yang eksplisit
    menerima ID/APAC/Worldwide, atau loker luar negeri yang terang-terangan menanggung visa/relokasi."""
    src = (row.get("source") or "").lower()
    loc = clean(row.get("location"))
    title = clean(row.get("title"))
    desc = str(row.get("description") or "")
    remote = _is_remote(row)
    visa = visa_status(row)
    kunci_kaku = bool(LOCK_KAKU_RE.search(loc + " " + title + " " + desc[:600]))
    loc_rest = row.get("location_restrictions")
    tz_rest = row.get("timezone_restrictions")

    # 1. Sumber Indonesia asli (JobStreet ID / LinkedIn Indonesia) — tetap tolak kalau lokasinya eksplisit negara luar
    if src in ID_NATIVE_SOURCES:
        if loc and FOREIGN_LOCK_RE.search(loc) and not (ID_LOC_RE.search(loc) or GLOBAL_OK_RE.search(loc)):
            return False, "", "lokasi di luar Indonesia: " + loc[:45]
        return True, ("REMOTE-ID" if remote else "ID-LOKAL"), ""

    # 2. Lokasi secara eksplisit menyebut Indonesia / kota di Indonesia
    if loc and ID_LOC_RE.search(loc):
        return True, ("REMOTE-ID" if remote else "ID-LOKAL"), ""

    # 3. Mulai di sini adalah loker luar negeri / remote global:
    # On-site / Hybrid di luar Indonesia ditolak, KECUALI perusahaannya menyebut visa/relokasi:
    # kalimat itulah konfirmasi bahwa pelamar asing memang boleh pindah ke sana.
    if not remote:
        if visa == "ya" and not kunci_kaku:
            return True, "LUAR-VISA", ""
        return False, "", "on-site/hibrid di luar Indonesia: " + (loc or "tidak jelas")[:40]

    # Judul bertanda loker Jerman/Eropa (m/w/d) atau menyebut wilayah luar negeri (West Coast, EMEA, US Federal, dll.)
    if EU_GENDER_RE.search(title):
        return False, "", "loker khusus Eropa/Jerman (m/w/d)"
    if TITLE_FOREIGN_RE.search(title) and not (ID_LOC_RE.search(title) or GLOBAL_OK_RE.search(title)):
        if visa == "ya" and not kunci_kaku:
            return True, "LUAR-VISA", ""
        return False, "", "judul mengarah ke wilayah non-Indonesia: " + TITLE_FOREIGN_RE.search(title).group(0)
    if NON_TECH_FOREIGN_RE.search(title):
        return False, "", "loker luar negeri non-IT/terikat lisensi lokal: " + NON_TECH_FOREIGN_RE.search(title).group(0)
    if FOREIGN_LANG_RE.search(title):
        return False, "", "judul berbahasa asing non-Inggris/ID: " + FOREIGN_LANG_RE.search(title).group(0)
    if FOREIGN_EXEC_RE.search(title):
        return False, "", "level eksekutif/akademik luar negeri terlalu niche: " + FOREIGN_EXEC_RE.search(title).group(0)
    if not IT.search(title):
        return False, "", "loker luar negeri non-IT inti: " + title[:40]
    if desc and FOREIGN_TZ_RE.search(desc):
        return False, "", "zona waktu khusus US/Eropa: " + FOREIGN_TZ_RE.search(desc).group(0)

    # Klausul pemblokir domisili/izin kerja non-Indonesia di deskripsi
    if desc and DESC_BLOCK_RE.search(desc):
        return False, "", "deskripsi mewajibkan domisili/izin kerja luar negeri"

    # Cek batasan zona waktu terstruktur (mis. Himalayas: Indonesia = UTC+7, +8, +9)
    if isinstance(tz_rest, list) and tz_rest:
        ok_tz = False
        for tz in tz_rest:
            try:
                if int(tz) in (7, 8, 9):
                    ok_tz = True
                    break
            except (ValueError, TypeError):
                pass
        if not ok_tz:
            return False, "", f"zona waktu tidak cocok dengan Indonesia ({tz_rest[:4]})"

    # Cek daftar batasan lokasi terstruktur (mis. Himalayas locationRestrictions)
    if isinstance(loc_rest, list):
        if not loc_rest:
            return True, "REMOTE-GLOBAL", ""
        joined = ", ".join(str(x) for x in loc_rest)
        if any(str(x).strip().upper() == "ID" for x in loc_rest) or ID_LOC_RE.search(joined) or GLOBAL_OK_RE.search(joined):
            return True, ("REMOTE-ID" if ID_LOC_RE.search(joined) else "REMOTE-GLOBAL"), ""
        return False, "", "wilayah terkunci: " + joined[:50]

    # Lokasi teks bebas menyebut Worldwide / Anywhere / Global / APAC / Asia / SEA
    if loc and GLOBAL_OK_RE.search(loc):
        return True, "REMOTE-GLOBAL", ""

    # Lokasi teks bebas mengunci negara/wilayah non-Indonesia (US Only, Europe, Berlin, EMEA, dll.)
    if loc and FOREIGN_LOCK_RE.search(loc):
        # Kota luar negeri + perusahaan menyebut dukungan visa/relokasi = boleh; "USA Only" = tetap kunci.
        if visa == "ya" and not kunci_kaku:
            return True, "LUAR-VISA", ""
        return False, "", "wilayah terkunci di luar Indonesia: " + loc[:45]

    # Lokasi kosong atau cuma "Remote": wajib ada sinyal global/APAC/ID di deskripsi
    if desc and DESC_GLOBAL_RE.search(desc):
        return True, "REMOTE-GLOBAL", ""

    # Sinyal terakhir: perusahaan sendiri yang mengatakan menanggung visa/relokasi untuk pelamar asing.
    if visa == "ya" and not kunci_kaku:
        return True, "LUAR-VISA", ""

    return False, "", "luar Indonesia tanpa bukti visa/relokasi: " + (loc or "wilayah tidak jelas")[:40]


def judge(row):
    """Return (score, flags, reject_reason). Prioritas: remote, langsung dari karir perusahaan, dan pasti terima Indonesia."""
    blob = " ".join([row.get(k) or "" for k in ("title", "company", "description")])
    url, flags, score = row.get("url") or "", [], 0
    title = clean(row.get("title"))
    company = clean(row.get("company"))
    age_h = (now_utc() - dt.datetime.fromtimestamp(row["posted_ts"], dt.timezone.utc)).total_seconds() / 3600 if row.get("posted_ts") else None

    if SCAM.search(blob):
        return 0, ["SKAM"], "pola penipuan: " + SCAM.search(blob).group(0)
    if not company or re.search(r"(anonim|anonymous|confidential)", company, re.I):
        return 0, ["TANPA-NAMA"], "perusahaan tidak disebutkan"
    blocked = [str(x).strip().lower() for x in (app_conf().get("blockedCompanies") or []) if str(x).strip()]
    if blocked and any(b in company.lower() for b in blocked):
        return 0, ["BLOKIR-PERUSAHAAN"], "perusahaan ada di daftar blokir: " + company
    if re.search(r"(wa\.me/|api\.whatsapp|t\.me/|telegram)", url, re.I):
        return 0, ["KONTAK-WA"], "hanya kontak WA/Telegram pribadi (redditor: kemungkinan scam tinggi)"
    for brand, official in BRAND.items():
        if re.search(r"\b" + brand + r"\b", blob, re.I) and official not in host(url) and not PORTALS.search(host(url)):
            return 0, ["MENJELMA-MERK"], f"menyebut {brand.upper()} tapi tautan bukan {official}"
    if NON_IT_NOISE.search(title):
        return 0, ["NON-IT"], "bukan bidang IT/digital: " + NON_IT_NOISE.search(title).group(0)
    if not IT.search(title):
        return 0, ["NON-IT"], "judul tidak mencerminkan posisi IT/digital: " + title[:45]

    elig_ok, elig_tag, elig_reason = check_id_eligibility(row)
    if not elig_ok:
        return 0, ["KHUSUS-LUAR"], elig_reason

    # Bukti visa/relokasi adalah satu-satunya dasar loker luar negeri dikirim, dan tabel listings
    # tidak menyimpan deskripsi — jadi hasilnya harus ikut tersimpan sebagai bendera.
    visa = visa_status(row)
    if visa == "ya":
        flags.append("VISA-SPONSOR")
    elif visa == "tidak":
        flags.append("VISA-TIDAK")

    if age_h is None:
        # Papan seperti Jobicy tidak pernah mengirim tanggal. Nilai tengahnya saja (bukan 0):
        # dengan 0, skor mentok di bawah minScore dan loker remote asli hilang tanpa pernah
        # terlihat, padahal yang tidak diketahui cuma tanggalnya.
        flags.append("TANGGAL-TIDAK-JELAS")
        score += 12
    elif age_h <= 24:
        score += 30
    elif age_h <= 72:
        score += 18
    elif age_h <= 168:
        score += 6
    elif age_h <= 720:
        flags.append("TAYANG-LAMA")
        score -= 25
    else:
        return 0, ["TUA"], f"tayang {age_h/24:.0f} hari"

    h = host(url)
    src = (row.get("source") or "").lower()
    if h.endswith(".go.id"):
        score += 25
        flags.append("RESMI-PEMERINTAH")
    if src == "company" or ATS_DIRECT.search(h) or (h and not PORTALS.search(h)):
        score += 16
        flags.append("KARIR-PERUSAHAAN")
    elif "hiringcafe" in h:
        score += 14
        flags.append("LOKIR-KE-SITUS-PERUSAHAAN")
    elif PORTALS.search(h):
        score += 4
    if parse_salary(row.get("salary")):
        score += 12
    else:
        flags.append("GAJI-TIDAK-DI-BUKA")
    if AGENCY.search(blob):
        flags.append("AGEN/OUTSOURCING")
        score -= 8
    if IT.search(title) and not NON_IT_NOISE.search(title):
        score += 10
    if elig_tag == "REMOTE-ID":
        score += 22
        flags.append(elig_tag)
    elif elig_tag == "ID-LOKAL":
        # Benderanya ikut disimpan juga: penyusun antrean cuma bisa membaca DB, tidak ada deskripsi.
        score += 8
        flags.append(elig_tag)
    elif elig_tag == "REMOTE-GLOBAL":
        score += 16
        flags.append(elig_tag)
    elif elig_tag == "LUAR-VISA":
        # Boleh dilamar, tapi harus pindah atau mengurus izin: lebih berat daripada remote dunia.
        # Benderanya ikut disimpan supaya `pick()` bisa membatasi jumlahnya tanpa membaca ulang teks.
        score += 4
        flags.append(elig_tag)
    if row.get("seen_count", 1) >= 3 and age_h and age_h > 504:
        flags.append("RISIKO-GHOST-JOB")
        score -= 20
    neg = [f for f in flags if f not in POSITIVE]
    if not neg or (len(neg) == 1 and neg[0] == "GAJI-TIDAK-DI-BUKA"):
        score += 10
    return score, flags, ""


def upsert(conn, rows):
    inserted, updated, dropped = 0, 0, []
    ts_now = int(now_utc().timestamp())
    for raw in rows:
        r = {k: clean(v) for k, v in raw.items() if not isinstance(v, (list, dict))}
        r["description"] = raw.get("description") or ""
        r["posted_ts"] = int(raw["posted_ts"]) if raw.get("posted_ts") else None
        if "location_restrictions" in raw:
            r["location_restrictions"] = raw["location_restrictions"]
        if "timezone_restrictions" in raw:
            r["timezone_restrictions"] = raw["timezone_restrictions"]
        key = key_of(r.get("source") or host(r.get("url")), r.get("company"), r.get("title"), r.get("location"))
        old = conn.execute("SELECT key,seen_count,first_seen,shared_ts,salary,location,arrangement,posted_ts FROM listings WHERE key=?", (key,)).fetchone()
        if old:
            r["seen_count"] = (old["seen_count"] or 1) + 1
            if not r.get("salary") and old["salary"]:
                r["salary"] = old["salary"]
            if not r.get("location") and old["location"]:
                r["location"] = old["location"]
            if not r.get("arrangement") and old["arrangement"]:
                r["arrangement"] = old["arrangement"]
            if not r.get("posted_ts") and old["posted_ts"]:
                r["posted_ts"] = old["posted_ts"]
        try:
            score, flags, reason = judge(r)
        except Exception as e:
            print(f"  baris ditolak ({type(e).__name__}: {e}): {r.get('title')}", file=sys.stderr)
            continue
        if reason:
            dropped.append((reason, r.get("title"), r.get("company")))
            continue
        if old:
            conn.execute("UPDATE listings SET last_seen=?,seen_count=seen_count+1,salary=?,location=?,arrangement=?,score=?,flags=? WHERE key=?",
                         (ts_now, r.get("salary"), r.get("location"), r.get("arrangement"), score, ",".join(flags), key))
            updated += 1
        else:
            conn.execute("INSERT INTO listings(key,source,title,company,location,salary,arrangement,url,posted_ts,first_seen,last_seen,seen_count,flags,score,reason)"
                         " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (key, r.get("source"), r.get("title"), r.get("company"), r.get("location"), r.get("salary"),
                          r.get("arrangement"), r.get("url"), r["posted_ts"], ts_now, ts_now, 1,
                          ",".join(flags), score, ""))
            inserted += 1
    conn.commit()
    return inserted, updated, dropped


# ---------------- sumber langsung dari halaman karir perusahaan (ATS resmi) ----------------


def _parse_iso_ts(val):
    if not val:
        return None
    if isinstance(val, (int, float)):
        return int(val / 1000) if val > 10**11 else int(val)
    s = str(val).strip().replace("Z", "+00:00")
    try:
        return int(dt.datetime.fromisoformat(s).timestamp())
    except Exception:
        return None


def _pull_greenhouse(slug):
    data = http(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")
    out = []
    for j in data.get("jobs") or []:
        loc = ((j.get("location") or {}).get("name") or "").strip()
        title = clean(j.get("title"))
        company = clean(j.get("company_name")) or slug.replace("-", " ").title()
        is_rem = bool(re.search(r"\b(remote|home based|anywhere|worldwide)\b", loc + " " + title, re.I))
        arr = "Remote" if is_rem else ("Hibrid" if "hybrid" in loc.lower() else "On-site")
        # Saring cepat sebelum mengambil detail/menyimpan
        cand = dict(
            source="company", title=title, company=company, location=loc,
            salary="", arrangement=arr, url=j.get("absolute_url") or "",
            posted_ts=_parse_iso_ts(j.get("first_published") or j.get("updated_at")),
            description="",
        )
        ok, _, _ = check_id_eligibility(cand)
        if not ok and loc.lower() in ("remote", ""):
            # Lokasi cuma "Remote": ambil deskripsi detail satu job ini untuk pastikan terima Indonesia
            try:
                detail = http(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{j['id']}")
                cand["description"] = pangkas_bukti(strip_html(detail.get("content")), 3000)
            except Exception:
                pass
        out.append(cand)
    return out


def _pull_ashby(slug):
    data = http(f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true")
    company = slug.replace("-", " ").title()
    out = []
    for j in data.get("jobs") or []:
        if j.get("isListed") is False:
            continue
        loc = clean(j.get("location") or "")
        wp = str(j.get("workplaceType") or "").lower()
        is_rem = bool(j.get("isRemote")) or wp == "remote" or "remote" in loc.lower() or "global" in loc.lower()
        arr = "Remote" if is_rem else ("Hibrid" if wp == "hybrid" or "hybrid" in loc.lower() else "On-site")
        comp = j.get("compensation") or {}
        sal = clean(comp.get("compensationTierSummary") or "")
        desc = pangkas_bukti(clean(j.get("descriptionPlain") or strip_html(j.get("descriptionHtml"))), 3000)
        out.append(dict(
            source="company", title=j.get("title"), company=company, location=loc or ("Remote" if is_rem else ""),
            salary=sal, arrangement=arr, url=j.get("jobUrl") or j.get("applyUrl") or "",
            posted_ts=_parse_iso_ts(j.get("publishedAt")), description=desc,
        ))
    return out


def _pull_lever(slug):
    data = http(f"https://api.lever.co/v0/postings/{slug}?mode=json")
    company = slug.replace("-", " ").title()
    out = []
    for j in (data if isinstance(data, list) else []):
        cat = j.get("categories") or {}
        loc = clean(cat.get("location") or "")
        wp = str(j.get("workplaceType") or "").lower()
        is_rem = wp == "remote" or "remote" in loc.lower()
        arr = "Remote" if is_rem else ("Hibrid" if wp == "hybrid" else "On-site")
        desc = pangkas_bukti(clean(j.get("descriptionPlain") or strip_html(j.get("description"))), 3000)
        out.append(dict(
            source="company", title=j.get("text"), company=company, location=loc or ("Remote" if is_rem else ""),
            salary="", arrangement=arr, url=j.get("hostedUrl") or j.get("applyUrl") or "",
            posted_ts=_parse_iso_ts(j.get("createdAt")), description=desc,
        ))
    return out


def pull_company():
    boards = app_conf().get("companyBoards")
    if not isinstance(boards, list) or not boards:
        boards = DEFAULT_COMPANY_BOARDS
    out = []
    for spec in boards:
        s = str(spec or "").strip().lower()
        if ":" not in s:
            continue
        kind, slug = s.split(":", 1)
        slug = re.sub(r"[^a-z0-9._\-]", "", slug)
        if not slug:
            continue
        try:
            if kind == "greenhouse":
                rows = _pull_greenhouse(slug)
            elif kind == "ashby":
                rows = _pull_ashby(slug)
            elif kind == "lever":
                rows = _pull_lever(slug)
            else:
                continue
        except Exception as e:
            print(f"  [company/{kind}:{slug}] gagal: {type(e).__name__}", file=sys.stderr)
            continue
        elig = [r for r in rows if check_id_eligibility(r)[0]]
        print(f"  [company/{kind}:{slug}] {len(rows)} posisi -> {len(elig)} terima Indonesia")
        out.extend(elig)
        time.sleep(0.4)
    return out


# ---------------- sumber HTTP remote global & portal ----------------


def pull_himalayas():
    out = []
    for offset in (0, 50):
        data = http(f"https://himalayas.app/jobs/api?limit=50&offset={offset}")
        for j in data.get("jobs") or []:
            lo, hi = j.get("minSalary"), j.get("maxSalary")
            cur = j.get("currency") or "USD"
            per = {"YEARLY": "per tahun", "MONTHLY": "per bulan", "HOURLY": "per jam"}.get(str(j.get("salaryPeriod") or "").upper(), "")
            if lo and hi and hi != lo:
                sal = f"{cur} {int(lo):,}-{int(hi):,} {per}".replace(",", ".").strip()
            elif lo:
                sal = f"{cur} {int(lo):,} {per}".replace(",", ".").strip()
            else:
                sal = ""
            loc_r = j.get("locationRestrictions") if isinstance(j.get("locationRestrictions"), list) else []
            tz_r = j.get("timezoneRestrictions") if isinstance(j.get("timezoneRestrictions"), list) else []
            loc_txt = ", ".join(str(x) for x in loc_r) if loc_r else "Worldwide"
            desc = pangkas_bukti(strip_html(j.get("description") or j.get("excerpt") or ""), 3000)
            out.append(dict(
                source="himalayas", title=j.get("title"), company=j.get("companyName"),
                location=loc_txt, salary=sal, arrangement="Remote",
                url=j.get("applicationLink") or j.get("guid") or "",
                posted_ts=_parse_iso_ts(j.get("pubDate")),
                description=desc, location_restrictions=loc_r, timezone_restrictions=tz_r,
            ))
        time.sleep(0.5)
    return out


WWR_DUNIA = re.compile(r"anywhere in the world|worldwide|global|everywhere", re.I)
BENDERA = re.compile(r"[\U0001F1E6-\U0001F1FF]\s*")


def wwr_wilayah(region, country=""):
    """Region WWR adalah pernyataan SEBARAN PELAMAR, bukan kota: "USA Only", "Europe Only",
    "Anywhere in the World". Kata aslinya dipertahankan karena penyaring lokasi membacanya,
    tapi klaim "Anywhere in the World" diganti "Worldwide" supaya baris lokasi tidak berisi
    kalimat pemasaran (dan tidak dobel dengan keterangan Remote)."""
    r = clean(region) or BENDERA.sub("", clean(country)).strip()
    if not r or WWR_DUNIA.search(r):
        return "Worldwide"
    return r


def wwr_pintu(desc):
    """Ambil pintu karir yang ditulis pengiklan di badan iklan: satu-satunya petunjuk
    tujuan tombol Apply, karena halaman WWR sendiri 403 untuk skrip dan URL apply-nya
    baru disisipkan JavaScript."""
    for h in re.findall(r'href="([^"]+)"', desc or ""):
        if not h.startswith("http") or "weworkremotely.com" in h:
            continue
        if re.search(r"(twitter|facebook|instagram|youtube|linkedin|glassdoor|indeed)\.com|eeoc\.gov|"
                     r"privacy|mailto:|policies|imgix|\.(gif|png|jpg|pdf)$", h, re.I):
            continue
        if re.search(r"career|jobs?|apply|hiring|talent|recruit", h, re.I):
            return h
    return ""


def pull_wwr():
    raw = get_html("https://weworkremotely.com/remote-jobs.rss", UA)
    root = ET.fromstring(raw)
    out = []
    for it in root.findall(".//item"):
        full_title = clean(it.findtext("title") or "")
        if ":" in full_title:
            company, title = [clean(x) for x in full_title.split(":", 1)]
        else:
            company, title = "", full_title
        region = clean(it.findtext("region") or "")
        country = clean(it.findtext("country") or "")
        loc = wwr_wilayah(region, country)
        pub = it.findtext("pubDate") or ""
        try:
            ts = int(email.utils.parsedate_to_datetime(pub).timestamp()) if pub else None
        except Exception:
            ts = None
        mentah = it.findtext("description") or ""
        pintu = wwr_pintu(mentah)
        desc = pangkas_bukti(strip_html(mentah), 2600)
        # Deklarasi papan + pintu karir ditulis ulang ke deskripsi supaya langkah verifikasi
        # punya bahan, dan kita tidak mengiklankan sesuatu yang tidak pernah ditulis perusahaannya.
        desc = " ".join(x for x in [desc, f"Deklarasi papan: {region}." if region else "",
                                    f"Situs karir di badan iklan: {pintu}" if pintu else ""])[:3600]
        tautan = re.sub(r"[?&]utm_[^=]*=[^&#]*", "", clean(it.findtext("link") or "")).rstrip("?&")
        out.append(dict(
            source="wwr", title=title, company=company, location=loc,
            salary="", arrangement="Remote", url=tautan,
            posted_ts=ts, description=desc,
        ))
    return out


def pull_arbeitnow():
    out = []
    for j in http("https://www.arbeitnow.com/api/job-board-api").get("data", []):
        out.append(dict(source="arbeitnow", title=j.get("title"), company=j.get("company_name"),
                        location=j.get("location"), salary=j.get("salary") or "",
                        arrangement="Remote" if j.get("remote") else "On-site",
                        url=j.get("url"), posted_ts=j.get("created_at"),
                        description=pangkas_bukti(strip_html(j.get("description") or ""), 2500)))
    return out


def pull_remoteok():
    out = []
    for j in http("https://remoteok.com/api"):
        if not isinstance(j, dict) or not j.get("position"):
            continue
        try:
            ts = int(dt.datetime.strptime(j["date"], "%Y-%m-%dT%H:%M:%S%z").timestamp())
        except Exception:
            continue
        lo, hi = j.get("salary_min") or 0, j.get("salary_max") or 0
        if lo and hi and hi != lo:
            sal = f"USD {lo:,}-{hi:,} per tahun".replace(",", ".")
        elif lo:
            sal = f"USD {lo:,} per tahun".replace(",", ".")
        else:
            sal = ""
        desc = pangkas_bukti(" ".join(j.get("tags") or []) + " " + strip_html(j.get("description") or ""), 3000)
        out.append(dict(source="remoteok", title=j["position"], company=j.get("company"), location=j.get("location") or "Remote",
                        salary=sal, arrangement="Remote", url="https://remoteok.com" + (j.get("url") or ""), posted_ts=ts,
                        description=desc))
    return out


def pull_remotive():
    out = []
    for cat in ("software-dev", "devops", "data-engineer", "desktop-ui-design"):
        for j in http(f"https://remotive.com/api/remote-jobs?category={cat}&limit=100").get("jobs", []):
            try:
                ts = int(dt.datetime.strptime(j["publication_date"].replace("Z", "+00:00"), "%Y-%m-%dT%H:%M:%S%z").timestamp())
            except Exception:
                ts = int(dt.datetime.strptime(j["publication_date"], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp())
            desc = pangkas_bukti(" ".join(j.get("tags") or []) + " " + strip_html(j.get("description") or ""), 3000)
            out.append(dict(source="remotive", title=j.get("title"), company=j.get("company_name"),
                            location=j.get("candidate_required_location"), salary=j.get("salary") or "",
                            arrangement="Remote", url=j.get("url"), posted_ts=ts, description=desc))
    return out


HTTP_PULLERS = {
    "company": pull_company,
    "himalayas": pull_himalayas,
    "wwr": pull_wwr,
    "remoteok": pull_remoteok,
    "remotive": pull_remotive,
    "arbeitnow": pull_arbeitnow,
}


# ---------------- LinkedIn (halaman publik, tanpa login, tanpa kunci API) ----------------

LI_UA = dict(UA, Accept="text/html", **{"Accept-Language": "id-ID,id;q=0.9,en;q=0.8"})
LI_GAP = 8  # detik antar permintaan; LinkedIn balas 429 kalau terlalu cepat
LI_FRESH = "r604800"  # hanya kartu berumur <= 7 hari, dipaksa di sisi LinkedIn
# Prioritas Remote (f_WT=2) untuk peran utama, plus beberapa pencarian umum Indonesia
LI_QUERIES = [
    ("software engineer", "2"), ("frontend developer", "2"), ("backend developer", "2"),
    ("fullstack developer", "2"), ("mobile developer", "2"), ("data engineer", "2"),
    ("devops engineer", "2"), ("ui ux designer", "2"), ("qa engineer", "2"),
    ("software engineer", ""), ("frontend developer", ""), ("backend developer", ""),
]


def get_html(url, headers=None, tries=3):
    for k in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=headers or UA), timeout=30).read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503) or k == tries - 1:
                raise
            time.sleep(int(e.headers.get("Retry-After") or 0) or 12 + 20 * k)
        except OSError:
            if k == tries - 1:
                raise
            time.sleep(6)


def li_field(card, cls):
    m = re.search(r'class="[^"]*' + cls + r'[^"]*"[^>]*>(.*?)</', card, re.S)
    return unescape(re.sub(r"<[^>]+>", " ", m.group(1))).strip() if m else ""


def pull_linkedin(extra_queries=None, negara="Indonesia", sumber="linkedin", daftar=None):
    out, ids = [], set()
    if extra_queries:
        queries = [(q, "2") for q in extra_queries] + [(q, "") for q in extra_queries]
    else:
        queries = daftar or LI_QUERIES
    for q, wt in queries:
        url = ("https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?keywords="
               + urllib.parse.quote(q) + "&location=" + urllib.parse.quote(negara) + "&start=0&f_TPR=" + LI_FRESH
               + (f"&f_WT={wt}" if wt else ""))
        try:
            html = get_html(url, LI_UA)
        except Exception as e:
            print(f"  [{sumber}] berhenti di '{q}': {type(e).__name__}", file=sys.stderr)
            break
        got = 0
        for card in re.split(r"<li>", html)[1:]:
            card = card.split("</li>")[0]
            title, company = li_field(card, "base-search-card__title"), li_field(card, "hidden-nested-link")
            href = re.search(r'base-card__full-link[^"]*"\s+href="([^"]+)"', card)
            stamp = re.search(r'datetime="(\d{4}-\d{2}-\d{2})"', card)
            jid = re.search(r'jobPosting:(\d+)', card)
            if not (title and company and href and jid) or jid.group(1) in ids:
                continue
            ids.add(jid.group(1))
            got += 1
            loc_txt = li_field(card, "job-search-card__location") or negara
            is_rem = bool(re.search(r"\b(remote|wfh|work from home|anywhere)\b", title + " " + loc_txt, re.I))
            # JANGAN percaya f_WT=2 mentah-mentah: LinkedIn sering menyelipkan loker onsite/hybrid ke hasil f_WT=2!
            out.append(dict(source=sumber, title=title, company=company,
                            location=loc_txt,
                            salary=li_field(card, "job-search-card__metadata"),
                            arrangement="Remote" if is_rem else "",
                            url=href.group(1).split("?")[0].replace("&amp;", "&"),
                            posted_ts=int(dt.datetime.strptime(stamp.group(1), "%Y-%m-%d").replace(tzinfo=dt.timezone.utc).timestamp()) if stamp else None,
                            description=" ".join([company, loc_txt]),
                            _li_wt=wt))
        print(f"  [{sumber}] '{q}'{' (remote)' if wt else ''} -> {got} kartu")
        time.sleep(LI_GAP)
    # Baca isi halaman asli untuk kartu teratas (dibatasi agar tidak kena 429) untuk memastikan Remote/Hybrid/Onsite & deteksi tutup
    li_checked = 0
    filtered = []
    for r in out:
        wt_flag = r.pop("_li_wt", "")
        if sumber == "linkedin" and li_checked < 8 and (wt_flag == "2" or not r["arrangement"]):
            det = li_detail(r["url"])
            li_checked += 1
            if det.get("rate_limited"):
                li_checked = 999
            elif det.get("closed"):
                continue
            else:
                if det.get("arrangement"):
                    r["arrangement"] = det["arrangement"]
                if det.get("description"):
                    r["description"] = " ".join([r["company"], r["location"], det["description"]])[:3000]
                if det.get("posted_ts"):
                    r["posted_ts"] = det["posted_ts"]
            time.sleep(2.5)
        filtered.append(r)
    return filtered


# Asia tetangga lewat LinkedIn guest: papan khas Asia (JobsDB Thailand, NodeFlair, GaijinPot) semua
# diblokir Cloudflare atau hanya mengembalikan cangkang JavaScript, tapi lokasi pencarian guest
# menerima negara mana pun. Satu kata kunci per negara — pool Indonesia punya 12 permintaan sendiri.
LI_SEA_NEGARA = ("Singapore", "Malaysia", "Thailand", "Vietnam", "Japan", "Philippines")
LI_SEA_QUERIES = (
    ("frontend OR backend OR fullstack developer", "2"),
    ("frontend OR backend OR software engineer visa sponsorship", ""),
)
# Kartu LinkedIn hanya berisi judul, perusahaan, dan kota, padahal aturan visa menuntut badan
# iklan. Baca hingga 5 kartu IT teratas per negara; berhenti otomatis kalau LinkedIn mulai balas 429.
LI_SEA_BACA = 5
LI_HALAMAN_RE = re.compile(r"description__text[^>]*>(.*?)</section>", re.S)


def li_detail(url):
    """Baca halaman iklan LinkedIn asli (JSON-LD + isi deskripsi): deteksi ditutup, tanggal tayang presisi, dan sistem kerja asli (Remote/Hibrid/Onsite)."""
    try:
        page = get_html(url, LI_UA, tries=1)
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            return {"closed": True}
        if e.code == 429:
            return {"rate_limited": True}
        return {}
    except Exception:
        return {}
    if re.search(r"No longer accepting applications|tidak lagi menerima lamaran|closed-job", page, re.I):
        return {"closed": True}
    arr, pts, desc_ld = "", None, ""
    for m in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            d = json.loads(m.strip())
        except Exception:
            continue
        if not isinstance(d, dict) or str(d.get("@type") or "").lower() != "jobposting":
            continue
        if str(d.get("jobLocationType") or "").upper() == "TELECOMMUTE":
            arr = "Remote"
        if d.get("datePosted"):
            pts = ts_iso(d.get("datePosted"))
        if d.get("description"):
            desc_ld = strip_html(d.get("description"))
        break
    m_html = LI_HALAMAN_RE.search(page)
    desc_html = strip_html(m_html.group(1)) if m_html else ""
    desc = pangkas_bukti(desc_html or desc_ld, 3000) if "pangkas_bukti" in globals() else (desc_html or desc_ld)[:3000]
    if not arr and desc:
        if re.search(r"\b(hybrid|hibrid)\b", desc, re.I):
            arr = "Hibrid"
        elif re.search(r"\b(on-?site|wfo|work from office|in-?office|di kantor|r&d center in|office in)\b", desc, re.I):
            arr = "Onsite"
        elif re.search(r"\b(fully remote|100% remote|work from anywhere|remote-first|wfh)\b", desc, re.I):
            arr = "Remote"
        else:
            # LinkedIn hanya menaruh jobLocationType=TELECOMMUTE untuk posisi remote; jika tidak ada & deskripsi tak menyebut remote -> Onsite
            arr = "Onsite"
    return {"description": desc, "arrangement": arr, "posted_ts": pts}


def li_deskripsi(url):
    """Isi iklan LinkedIn dari halaman lamarannya; '' kalau diblokir atau teksnya tidak ada."""
    return li_detail(url).get("description") or ""


def pull_linkedin_sea(extra_queries=None):
    """Loker Asia Tenggara + Jepang dari LinkedIn: fokus frontend/backend/fullstack (Remote & Visa Sponsorship), baca isi halaman asli."""
    daftar = [(q, "2") for q in extra_queries[:2]] if extra_queries else list(LI_SEA_QUERIES)
    out = []
    rate_hit = False
    for ng in LI_SEA_NEGARA:
        kartu = pull_linkedin(negara=ng, sumber="linkedin_sea", daftar=daftar)
        checked = 0
        if kartu and not rate_hit:
            time.sleep(6)  # jeda pendingin agar halaman detail LinkedIn tidak langsung balas 429
        for r in kartu:
            if rate_hit or checked >= LI_SEA_BACA:
                break
            # Lewati judul berbahasa Jepang/Mandarin/Thailand agar kuota baca detail dipakai untuk lowongan berbahasa Inggris saja
            if re.search(r"[\u3040-\u30ff\u4e00-\u9fff\u0e00-\u0e7f]", r["title"]):
                continue
            if NON_IT_NOISE.search(r["title"]) or not IT.search(r["title"]):
                continue
            det = li_detail(r["url"])
            checked += 1
            if det.get("rate_limited"):
                rate_hit = True
                break
            if det.get("closed"):
                r["_drop"] = True
            else:
                if det.get("arrangement"):
                    r["arrangement"] = det["arrangement"]
                if det.get("description"):
                    r["description"] = " ".join([r["company"], r["location"], det["description"]])
                if det.get("posted_ts"):
                    r["posted_ts"] = det["posted_ts"]
            time.sleep(3)
        out += [r for r in kartu if not r.get("_drop")]
    return out


HTTP_PULLERS["linkedin"] = pull_linkedin
HTTP_PULLERS["linkedin_sea"] = pull_linkedin_sea


# JobStreet (id.jobstreet.com) hanya menyajikan pencarian lewat GraphQL di host yang sama.
JS_URL = "https://id.jobstreet.com/graphql"
JS_HEADERS = dict(UA, **{"Content-Type": "application/json", "Accept": "application/graphql-response+json, application/json",
                         "Origin": "https://id.jobstreet.com", "Referer": "https://id.jobstreet.com/id/developer-jobs"})
JS_QUERY = """query JS($params: JobSearchV7QueryInput!) {
  jobSearchV7(params: $params) { results { jobs {
    id title abstract
    advertiser { name }
    location { displayName { text } }
    listedAt { dateTimeUtc }
    salary { period min max currency }
    cjs { salary { displayValue hideSalary } }
    workArrangements { label { text } }
  } } } }"""
JS_QUERIES = ["remote developer", "remote engineer", "developer", "frontend engineer", "backend developer", "data engineer", "desainer ui"]
JS_FRESH_DAYS = 7
JS_GAP = 5


def js_iso(text):
    for fmt in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return int(dt.datetime.strptime(text, fmt).replace(tzinfo=dt.timezone.utc).timestamp())
        except (ValueError, TypeError):
            pass
    return None


def js_post(text, page=1, tries=3):
    payload = json.dumps({"operationName": "JS", "query": JS_QUERY, "variables": {"params": {
        "searchIntent": {"country": "ID", "locale": "id-ID", "text": text, "where": None, "whereId": None,
                         "distanceKms": None, "sort": None,
                         "filter": {"newSince": int(now_utc().timestamp()) - JS_FRESH_DAYS * 86400}},
        "searchContext": {"brand": "jobstreet", "channel": "web", "intent": "SEARCH", "source": "FE_SERP"},
        "responseConfig": {"results": ["jobs"], "representations": ["uiV1"], "page": page, "pageSize": 20},
        "sessionId": str(uuid.uuid4())}}}).encode()
    for k in range(tries):
        try:
            return json.loads(urllib.request.urlopen(urllib.request.Request(JS_URL, data=payload,
                                                                            headers=JS_HEADERS), timeout=30).read())
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503) or k == tries - 1:
                raise
            time.sleep(int(e.headers.get("Retry-After") or 0) or 15 + 25 * k)
        except OSError:
            if k == tries - 1:
                raise
            time.sleep(8)


def js_salary(j):
    """Hanya tampilkan gaji yang memang dibuka perusahaan di kartu lowongan."""
    cjs = (j.get("cjs") or {}).get("salary") or {}
    if cjs.get("hideSalary"):
        return ""
    if cjs.get("displayValue"):
        return cjs["displayValue"]
    s = j.get("salary") or {}
    if not s.get("min"):
        return ""
    lo = f"Rp {s['min']:,.0f}".replace(",", ".")
    hi = f" – Rp {s['max']:,.0f}".replace(",", ".") if s.get("max") and s["max"] != s["min"] else ""
    unit = {"monthly": "per bulan", "annual": "per tahun", "daily": "per hari", "hourly": "per jam"}.get(s.get("period"), "")
    return (lo + hi + (" " + unit if unit else "")).strip()


def js_arrangement(j):
    txt = " ".join((w.get("label") or {}).get("text") or "" for w in (j.get("workArrangements") or []))
    return "Remote" if "remote" in txt.lower() else ("Hibrid" if "hibrid" in txt.lower() else "")


def pull_jobstreet(extra_queries=None):
    out, ids = [], set()
    queries = extra_queries if extra_queries else JS_QUERIES
    for q in queries:
        try:
            data = js_post(q)
        except Exception as e:
            print(f"  [jobstreet] berhenti di '{q}': {type(e).__name__}", file=sys.stderr)
            break
        jobs = ((data.get("data") or {}).get("jobSearchV7") or {}).get("results", {}).get("jobs") or []
        got = 0
        for j in jobs:
            jid = str(j.get("id") or "")
            if not (jid and j.get("title")) or jid in ids:
                continue
            ids.add(jid)
            got += 1
            loc = ((j.get("location") or {}).get("displayName") or {}).get("text") or ""
            out.append(dict(source="jobstreet", title=j["title"],
                            company=(j.get("advertiser") or {}).get("name") or "",
                            location=loc, salary=js_salary(j), arrangement=js_arrangement(j),
                            url=f"https://id.jobstreet.com/id/job/{jid}",
                            posted_ts=js_iso((j.get("listedAt") or {}).get("dateTimeUtc")),
                            description=" ".join([j.get("abstract") or "", loc])))
        print(f"  [jobstreet] '{q}' -> {got} kartu baru ({len(jobs)} total)")
        time.sleep(JS_GAP)
    return out


HTTP_PULLERS["jobstreet"] = pull_jobstreet


def pull_workingnomads():
    """Working Nomads public JSON API (remote tech/design/data)."""
    out = []
    cats = {"development", "design", "data", "system administration", "product", "engineering"}
    for j in http("https://www.workingnomads.com/api/exposed_jobs/")[:120]:
        cat = str(j.get("category_name") or "").lower()
        if cat and not any(c in cat for c in cats):
            continue
        title = clean(j.get("title") or "")
        company = clean(j.get("company_name") or "")
        url = str(j.get("url") or "").strip()
        if not (title and company and url):
            continue
        loc = clean(j.get("location") or "Anywhere")
        out.append(dict(
            source="workingnomads", title=title, company=company, location=loc,
            salary="", arrangement="Remote", url=url,
            posted_ts=js_iso(j.get("pub_date")),
            description=pangkas_bukti(strip_html(j.get("description") or ""), 900),
        ))
    return out


def pull_hn():
    """Hacker News 'Who is hiring?' via Algolia HN public API."""
    out = []
    stories = http("https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&query=Who+is+hiring&hitsPerPage=1").get("hits") or []
    if not stories:
        return out
    sid = stories[0].get("objectID")
    if not sid:
        return out
    comments = http(f"https://hn.algolia.com/api/v1/search_by_date?tags=comment,story_{sid}&hitsPerPage=60").get("hits") or []
    for c in comments:
        raw = str(c.get("comment_text") or "")
        if not raw:
            continue
        first_line = strip_html(re.split(r"<p>|\n", raw)[0])
        parts = [clean(p) for p in first_line.split("|") if clean(p)]
        if len(parts) < 2:
            continue
        company = parts[0][:60]
        title = parts[1][:90]
        meta = " | ".join(parts[2:])
        full_txt = strip_html(raw)
        if not re.search(r"\b(remote|worldwide|global|anywhere|apac|indonesia)\b", first_line, re.I):
            continue
        m_url = re.search(r'https?://[^\s"\'<>)]+', raw)
        url = unescape(m_url.group(0)).rstrip(".,);") if m_url else f"https://news.ycombinator.com/item?id={c.get('objectID')}"
        loc = meta[:60] if meta else "Remote"
        out.append(dict(
            source="hn", title=title, company=company, location=loc,
            salary="", arrangement="Remote", url=url,
            posted_ts=int(c.get("created_at_i") or 0) or None,
            description=full_txt[:900],
        ))
    return out


def pull_pythonjobs():
    """Python.org Official Job Board RSS."""
    out = []
    xml_txt = get_html("https://www.python.org/jobs/feed/rss/", UA)
    root = ET.fromstring(xml_txt)
    for item in root.findall(".//item")[:40]:
        raw_t = clean(item.findtext("title") or "")
        url = clean(item.findtext("link") or "")
        desc = strip_html(item.findtext("description") or "")
        pub = clean(item.findtext("pubDate") or "")
        if not (raw_t and url):
            continue
        # Format umum Python.org: "Role, Company"
        if "," in raw_t:
            t_part, c_part = raw_t.rsplit(",", 1)
            title, company = clean(t_part), clean(c_part)
        else:
            title, company = raw_t, "Python.org Employer"
        ts = None
        if pub:
            try:
                ts = int(parsedate_to_datetime(pub).timestamp())
            except Exception:
                pass
        is_rem = bool(re.search(r"\b(remote|worldwide|anywhere|global)\b", raw_t + " " + desc[:300], re.I))
        out.append(dict(
            source="pythonjobs", title=title, company=company,
            location="Remote" if is_rem else "",
            salary="", arrangement="Remote" if is_rem else "",
            url=url, posted_ts=ts, description=desc[:900],
        ))
    return out


def pull_jobicy():
    """Jobicy public JSON API v2 (APAC & Anywhere remote jobs)."""
    out, seen_u = [], set()
    for geo in ("anywhere", "apac"):
        try:
            jobs = http(f"https://jobicy.com/api/v2/remote-jobs?count=30&geo={geo}").get("jobs") or []
        except Exception as e:
            print(f"  [jobicy] geo={geo} gagal: {type(e).__name__}", file=sys.stderr)
            continue
        for j in jobs:
            url = clean(j.get("url") or "")
            title = clean(j.get("jobTitle") or "")
            company = clean(j.get("companyName") or "")
            if not (url and title and company) or url in seen_u:
                continue
            seen_u.add(url)
            loc = clean(j.get("jobGeo") or ("Anywhere" if geo == "anywhere" else "APAC"))
            s_min, s_max, cur = j.get("annualSalaryMin"), j.get("annualSalaryMax"), j.get("salaryCurrency") or "USD"
            sal = f"{cur} {s_min}-{s_max}/yr" if s_min and s_max else (f"{cur} {s_min}/yr" if s_min else "")
            out.append(dict(
                source="jobicy", title=title, company=company, location=loc,
                salary=sal, arrangement="Remote", url=url,
                posted_ts=js_iso(j.get("pubDate")),
                description=pangkas_bukti(strip_html(j.get("jobExcerpt") or j.get("jobDescription") or ""), 900),
            ))
    return out


SEA_LOCAL_ONLY_RE = re.compile(
    r"\b(singaporeans?\s+(?:only|preferred)|singapore\s+pr\s+(?:only|preferred)|sc/pr|pr\s+(?:only|preferred)|"
    r"malaysians?\s+(?:only|preferred)|malaysian\s+citizens?|bumiputera|no\s+visa\s+sponsorship|"
    r"local\s+candidates?\s+only|remote\s+(?:sg|my|singapore|malaysia)\b|based\s+in\s+(?:singapore|malaysia)|"
    r"reside\s+in\s+(?:singapore|malaysia)|ai\s+train(?:er|ing\s+project)|mechanical\s+design|cad/cae|rtl\s*&\s*fpga)\b", re.I,
)
# Yang dianggap "terbuka untuk pelamar Indonesia/Asia" oleh papan Asia Tenggara. Aturan lamanya
# cukup kata "indonesia" atau "worldwide" muncul, akibatnya iklan Apple "build for customers
# worldwide" disalin ke grup sebagai loker yang kabarnya menerima WNI — padahal kata itu
# menggambarkan produk, bukan siapa yang boleh melamar. Jadi yang dicari kalimat yang menunjuk
# pelamar atau wilayah kerja, bukan kata benda di mana pun di badan iklan.
SEA_TERBUKA_RE = re.compile(
    r"(?:open|welcome|looking|hire\w*)\s+(?:to\s+|for\s+)?(?:candidates?\s+|applicants?\s+)?(?:from\s+)?(?:indonesia|indonesian|asean|southeast\s+asia|apac|the\s+region|overseas)|"
    r"(?:indonesia|indonesian|asean|southeast\s+asia|apac)\s+(?:candidates?|applicants?|nationals?|expats?|based|residents?)|"
    r"(?:candidates?|applicants?)\s+(?:based|located|residing|hired)\s+in\s+(?:indonesia|asean|southeast\s+asia|apac)|"
    r"(?:remote|work(?:ing)?|located)\s+from\s+(?:anywhere|home|indonesia|southeast\s+asia|asean|apac)|"
    r"anywhere\s+in\s+the\s+world|work\s+from\s+anywhere|"
    r"(?:covering|across|market(?:ing)?|scope|region)\s*[:\-]?\s*(?:\w+\s+){0,3}(?:asean|southeast\s+asia|apac)", re.I)
JS_SEA_FRESH = 21 * 86400  # loker relokasi Asia dipasang lebih lama daripada loker lokal


def pull_jobstreet_sea(extra_queries=None):
    """JobStreet Singapura & Malaysia (SEEK GraphQL) — KETAT: hanya yang iklannya menawarkan visa/relokasi
    atau yang remote dan menunjuk Indonesia/ASEAN/APAC sebagai wilayah kerja."""
    out, ids = [], set()
    queries = list(extra_queries[:4]) if extra_queries else [
        "software engineer visa sponsorship", "software developer relocation assistance",
        "remote software engineer worldwide", "backend engineer indonesia",
        "data engineer apac", "it support southeast asia",
    ]
    for cc, loc_code, domain in (("SG", "en-SG", "sg.jobstreet.com"), ("MY", "en-MY", "my.jobstreet.com")):
        for q in queries:
            payload = json.dumps({"operationName": "JS", "query": JS_QUERY, "variables": {"params": {
                "searchIntent": {"country": cc, "locale": loc_code, "text": q, "where": None, "whereId": None,
                                 "distanceKms": None, "sort": None,
                                 "filter": {"newSince": int(now_utc().timestamp()) - JS_SEA_FRESH}},
                "searchContext": {"brand": "jobstreet", "channel": "web", "intent": "SEARCH", "source": "FE_SERP"},
                "responseConfig": {"results": ["jobs"], "representations": ["uiV1"], "page": 1, "pageSize": 25},
                "sessionId": str(uuid.uuid4())}}}).encode()
            hdrs = dict(JS_HEADERS, Origin=f"https://{domain}", Referer=f"https://{domain}/")
            try:
                data = json.loads(urllib.request.urlopen(urllib.request.Request(f"https://{domain}/graphql", data=payload, headers=hdrs), timeout=25).read())
            except Exception as e:
                print(f"  [jobstreet_sea] {cc} berhenti di '{q}': {type(e).__name__}", file=sys.stderr)
                break
            jobs = ((data.get("data") or {}).get("jobSearchV7") or {}).get("results", {}).get("jobs") or []
            for j in jobs:
                jid = f"{cc}-{j.get('id') or ''}"
                title = clean(j.get("title") or "")
                company = clean((j.get("advertiser") or {}).get("name") or "")
                if not (j.get("id") and title and company) or jid in ids:
                    continue
                arr = js_arrangement(j)
                abstr = clean(j.get("abstract") or "")
                blob = f"{title} {abstr}"
                if SEA_LOCAL_ONLY_RE.search(blob):
                    continue
                is_rem = (arr.lower() == "remote")
                # SEEK tidak mengirim badan iklan lengkap di search (halaman job-nya 403 untuk pengambil
                # tanpa cookie), jadi hanya dua kalimat pengiklan yang bisa dipercaya: tawaran
                # visa/relokasi, atau iklan remote yang menunjuk wilayah pelamarnya.
                tawaran = bool(VISA_OK_RE.search(blob))
                wilayah = is_rem and bool(SEA_TERBUKA_RE.search(blob))
                if not (tawaran or wilayah):
                    continue
                ids.add(jid)
                raw_loc = clean(((j.get("location") or {}).get("displayName") or {}).get("text") or cc)
                loc = f"{raw_loc} ({'Remote untuk Asia' if wilayah else 'Dukungan visa/relokasi'})"
                out.append(dict(
                    source="jobstreet_sea", title=title, company=company, location=loc,
                    salary=js_salary(j), arrangement="Remote" if is_rem else arr,
                    url=f"https://{domain}/job/{j['id']}",
                    posted_ts=js_iso((j.get("listedAt") or {}).get("dateTimeUtc")),
                    description=pangkas_bukti(abstr, 1200),
                ))
            time.sleep(1.0)
    print(f"  [jobstreet_sea] {len(out)} kartu lolos bukti")
    return out


HTTP_PULLERS["workingnomads"] = pull_workingnomads
HTTP_PULLERS["hn"] = pull_hn
HTTP_PULLERS["pythonjobs"] = pull_pythonjobs
HTTP_PULLERS["jobicy"] = pull_jobicy
HTTP_PULLERS["jobstreet_sea"] = pull_jobstreet_sea


# ---------------- Indeed (situs webnya menolak bot, API pencariannya tidak) ----------------

INDEED_ARAH = os.path.join(HERE, "incoming")
INDEED_PAKAI = os.path.join(INDEED_ARAH, "paket")
INDEED_CARABACA = ('buka https://id.indeed.com/jobs?q=developer&l=Jakarta&fromage=3 (filter Tanggal '
                   'penting biar umur loker terbaca), simpan halaman (Cmd+S -> "Hanya HTML") ke '
                   'incoming/indeed.html, lalu tekan Update DB')

# Pintu pencarian yang dipakai aplikasi HP Indeed. Konstantanya publik (ikut tersebar di proyek
# sumber terbuka seperti JobSpy) — ini bukan kunci milikmu dan tidak ada data pribadimu yang kirim.
INDEED_GQL = "https://apis.indeed.com/graphql"
INDEED_PILI = {
    "content-type": "application/json", "accept": "application/json",
    "indeed-api-key": "161092c2017b5bbab13edb12461a62d5a833871e7cad6d9d475304573de67ac8",
    "indeed-co": "ID", "indeed-locale": "id-ID", "accept-language": "id-ID,id;q=0.9",
    "user-agent": ("Mozilla/5.0 (iPhone; CPU iPhone OS 16_6_1 like Mac OS X) AppleWebKit/605.1.15 "
                   "(KHTML, like Gecko) Mobile/15E148 Indeed App 193.1"),
    "indeed-app-info": "appv=193.1; appid=com.indeed.jobsearch; osv=16.6.1; os=ios; dtype=phone",
}
INDEED_KE = """query GetJobData {{ jobSearch(what: {apa} {dimana} limit: {batas} sort: DATE filters: [{usia}]) {{
  pageInfo {{ nextCursor }}
  results {{ job {{
    key title sourceEmployerName dateOnIndeed
    description {{ html }}
    location {{ countryCode admin1Code city formatted {{ long }} }}
    compensation {{ currencyCode baseSalary {{ unitOfWork range {{
      ... on Range {{ min max }} ... on AtLeast {{ min }} ... on AtMost {{ max }} ... on Exactly {{ value }} }} }} }}
    attributes {{ key label }}
    recruit {{ viewJobUrl }}
  }} }} }} }}"""
INDEED_TANYA = ["backend developer", "frontend developer", "full stack developer",
                "mobile developer", "data engineer", "QA engineer"]
INDEED_WILAYAH = "Indonesia"
INDEED_USIA_JAM = 72
INDEED_GAP = 5
INDEED_ANGIN = {"DSQF7": "Remote", "PAXZC": "Hibrid"}
INDEED_MATA = {"IDR": "Rp", "USD": "US$", "SGD": "S$", "EUR": "€", "GBP": "£", "MYR": "RM", "AUD": "A$"}
INDEED_UNIT = {"MONTH": "per bulan", "YEAR": "per tahun", "WEEK": "per minggu", "DAY": "per hari", "HOUR": "per jam"}
INDEED_NEGARA = {"SG": "Singapura", "MY": "Malaysia", "AU": "Australia", "NZ": "Selandia Baru",
                 "IN": "India", "US": "Amerika Serikat", "GB": "Inggris", "DE": "Jerman", "ID": "Indonesia",
                 "VN": "Vietnam", "TH": "Thailand", "HK": "Hong Kong", "CN": "China", "KR": "Korea Selatan",
                 "CA": "Kanada", "ES": "Spanyol", "IT": "Italia", "SE": "Swedia", "BR": "Brasil",
                 "MX": "Meksiko", "NG": "Nigeria", "KE": "Kenya", "PK": "Pakistan", "BD": "Bangladesh",
                 "LK": "Sri Lanka", "NP": "Nepal", "ZA": "Afrika Selatan", "NL": "Belanda",
                 "FR": "Prancis", "AE": "Uni Emirat Arab", "PH": "Filipina", "TW": "Taiwan", "JP": "Jepang"}
# Tautan yang cuma sampai pintu "careers" belum pasti halaman lowongannya — lebih baik pakai viewjob.
INDEED_PINTU = re.compile(r"^(?:/(?:corporate/)?(?:careers?|career|karir|karier|jobs?|lowongan)s?)+/?$")


def indeed_gql(apa, dimana=INDEED_WILAYAH, jam=INDEED_USIA_JAM, batas=50):
    """Satu pencarian lewat endpoint aplikasi HP Indeed."""
    query = INDEED_KE.format(
        apa=json.dumps(apa, ensure_ascii=False),
        batas=batas,
        usia='{ date: { field: "dateOnIndeed", start: "%dh" } }' % int(jam),
        dimana=(f'location: {{where: {json.dumps(dimana, ensure_ascii=False)}, radius: 500, radiusUnit: MILES}}'
                if dimana else ""),
    )
    req = urllib.request.Request(INDEED_GQL, data=json.dumps({"query": query}).encode(), headers=INDEED_PILI)
    return json.loads(urllib.request.urlopen(req, timeout=30).read())


def indeed_gaji(komp):
    """Gaji yang memang dibuka perusahaan. Taksiran Indeed sengaja tidak dipakai — itu bukan fakta mereka."""
    komp = komp or {}
    kode = (komp.get("currencyCode") or "").upper()
    uang, unit = INDEED_MATA.get(kode, ""), INDEED_UNIT.get(((komp.get("baseSalary") or {}).get("unitOfWork") or "").upper(), "")
    r = ((komp.get("baseSalary") or {}).get("range") or {})
    bawah, atas = r.get("min"), r.get("max")
    if not (uang and unit):
        return ""
    if bawah is None and atas is None:
        return ""
    angka = [x for x in (bawah, atas) if isinstance(x, (int, float))]
    if kode == "IDR" and max(angka) < 1_000_000:
        # Gaji rupiah di bawah sejuta hampir pasti tersimpan dalam satuan ribu — terlalu mudah salah lapor.
        return ""

    def rum(s):
        return f"{uang} {s:,.0f}".replace(",", ".")

    if bawah is not None and atas is not None and bawah != atas:
        inti = f"{rum(bawah)} - {rum(atas)}"
    elif bawah is not None:
        inti = f"mulai {rum(bawah)}"
    else:
        inti = f"sampai {rum(atas)}"
    return f"{inti} {unit}"


def indeed_rows_api(data):
    """Hasil GraphQL Indeed -> baris loker (kartu yang tidak jelas dibuang diam-diam)."""
    out = []
    for res in ((data.get("data") or {}).get("jobSearch") or {}).get("results") or []:
        j = res.get("job") or {}
        jk = str(j.get("key") or "")
        judul = clean(j.get("title"))
        if not (jk and judul):
            continue
        loc = j.get("location") or {}
        kode = (loc.get("countryCode") or "").upper()
        kota = clean((loc.get("formatted") or {}).get("long") or loc.get("city") or "")
        if kode and kode != "ID":
            nama = INDEED_NEGARA.get(kode, kode)
            kota = clean(kota + " " + nama) if kota else nama
        at = j.get("attributes") or []
        susun = next((INDEED_ANGIN.get((a.get("key") or "").upper()) for a in at
                      if (a.get("key") or "").upper() in INDEED_ANGIN), "")
        if not susun:
            label = " ".join(a.get("label") or "" for a in at)
            susun = "Remote" if re.search(r"\b(remote|jarak jauh)\b", label, re.I) else (
                "Hibrid" if re.search(r"hybrid|hibrid", label, re.I) else "")
        luar = clean(next((a.get("label") or "" for a in at if a.get("key") not in INDEED_ANGIN), ""))
        url = clean((j.get("recruit") or {}).get("viewJobUrl") or "")
        jalur = urllib.parse.urlsplit(url if "//" in url else "https://" + url).path if url else ""
        if not url or ".indeed." in ("." + host(url)) or url.endswith("#") or INDEED_PINTU.match(jalur):
            url = f"https://id.indeed.com/viewjob?jk={jk}"
        out.append(dict(
            source="indeed", title=judul,
            company=clean((j.get("employer") or {}).get("name") or j.get("sourceEmployerName") or ""),
            location=kota, salary=indeed_gaji(j.get("compensation")), arrangement=susun, url=url,
            posted_ts=int((j.get("dateOnIndeed") or 0) / 1000) or None,
            description=(strip_html((j.get("description") or {}).get("html") or "") + " " + luar)[:500],
        ))
    return out


def indeed_api(queries=None):
    rows = []
    for q in (queries or INDEED_TANYA)[:6]:
        try:
            baru = indeed_rows_api(indeed_gql(q))
        except urllib.error.HTTPError as e:
            print(f"  [indeed] API menolak '{q}': HTTP {e.code}", file=sys.stderr)
            break
        except Exception as e:
            print(f"  [indeed] '{q}' gagal: {type(e).__name__}", file=sys.stderr)
            break
        rows += baru
        print(f"  [indeed] '{q}' -> {len(baru)} kartu")
        time.sleep(INDEED_GAP)
    return rows


def pull_indeed(extra_queries=None):
    """Indeed lewat API pencariannya. Halaman simpananmu dibaca terpisah (lihat saved_html_rows)."""
    rows = indeed_api(extra_queries)
    if not rows:
        print("  [indeed] nol loker dari API — " + INDEED_CARABACA, file=sys.stderr)
    return rows


HTTP_PULLERS["indeed"] = pull_indeed



def indeed_rows(html):
    """Baca kartu loker dari HTML halaman pencarian Indeed."""
    html = str(html or "")
    # Indeed tidak menempel tanggal di kartunya. Kalau halamannya dibuka dengan filter
    # "Tanggal" (fromage=N), semua kartu pasti berumur <= N hari — itu batas atas yang sah.
    bat = [int(x) for x in re.findall(r"fromage=(\d+)", html)]
    atap = int((now_utc() - dt.timedelta(days=min(bat))).timestamp()) if bat else None
    out = []
    for blok in re.split(r'class="job_seen_beacon"', html)[1:]:
        jk = re.search(r'data-jk="([0-9a-f]{8,24})"', blok)
        judul = (re.search(r'<span title="([^"]{4,})"', blok)
                 or re.search(r'class="jcs-JobTitle[^>]*>(?:<span[^>]*>)?([^<]{4,})', blok))
        if not (jk and judul):
            continue
        co = re.search(r'data-testid="company-name"[^>]*>\s*([^<]+)', blok)
        lo = re.search(r'data-testid="text-location"[^>]*>\s*([^<]+)', blok)
        tanggal = re.search(r'class="date[^"]*"[^>]*>\s*(?:Diposting\s*)?([^<]+)', blok)
        potongan = [strip_html(x) for x in
                    re.findall(r'data-testid="attribute_snippet_testid[^"]*"[^>]*>(.*?)</li>', blok, re.S)]
        gaji = next((natural(x) for x in potongan if re.search(r"(Rp|IDR|[€$£]|\bUSD\b)", x or "")), "")
        tipe = next((x for x in potongan if x and x != gaji), "")
        kota = clean(lo.group(1)) if lo else ""
        remote = bool(re.search(r"remote", kota + " " + tipe, re.I))
        ts = None
        if tanggal:
            m = re.search(r"(\d+)\s*(menit|minute|min|jam|hour|hari|day|minggu|week)", tanggal.group(1), re.I)
            if m:
                hari = {"menit": 1 / 1440, "minute": 1 / 1440, "min": 1 / 1440, "jam": 1 / 24, "hour": 1 / 24,
                        "hari": 1, "day": 1, "minggu": 7, "week": 7}[m.group(2).lower()]
                ts = int((now_utc() - dt.timedelta(days=int(m.group(1)) * hari)).timestamp())
        out.append(dict(
            source="indeed", title=clean(judul.group(1)), company=clean(co.group(1)) if co else "",
            location=kota or ("Remote" if remote else ""), salary=gaji,
            arrangement="Remote" if remote else "",
            url="https://id.indeed.com/viewjob?jk=" + jk.group(1), posted_ts=ts or atap,
            description=tipe[:200],
        ))
    return out


# ---------------- Kalibrr, Cake, Y Combinator (tiga yang bisa diambil langsung) ----------------

MATA = {"IDR": "Rp ", "USD": "US$ ", "SGD": "S$ ", "EUR": "€ ", "GBP": "£ ", "MYR": "RM ",
        "AUD": "A$ ", "TWD": "NT$ ", "PHP": "₱ ", "VND": "₫ ", "THB": "฿ ", "INR": "Rs ", "HKD": "HK$ "}
SATUAN = {"month": "per bulan", "year": "per tahun", "week": "per minggu", "day": "per hari", "hour": "per jam"}


def ts_iso(teks):
    """Cap waktu ISO 8601 dari API -> detik epoch. Python 3.9 belum kenal akhiran 'Z'."""
    s = clean(teks).replace("Z", "+00:00")
    if not s:
        return None
    if "T" not in s:
        s = s.replace(" ", "T", 1)
    try:
        d = dt.datetime.fromisoformat(s)
    except ValueError:
        return None
    return int(d.replace(tzinfo=dt.timezone.utc).timestamp()) if d.tzinfo is None else int(d.timestamp())


def gaji_teks(mata, satuan, rndah, tinggi):
    """Angka gaji dari perusahaan -> kalimat. Rupiah di bawah sejuta per bulan hampir pasti
    tersimpan dalam satuan ribu, jadi tidak ditulis daripada menyesatkan."""
    try:
        lo, hi = float(rndah or 0), float(tinggi or 0)
    except (TypeError, ValueError):
        lo = hi = 0.0
    nyata = [x for x in (lo, hi) if x]
    if not nyata:
        return ""
    kode = str(mata or "").upper()
    if kode == "IDR" and min(nyata) < 1_000_000:
        return ""
    depan = MATA.get(kode, (kode + " ") if kode else "")

    def k(x):
        return f"{depan}{int(x):,}".replace(",", ".")

    if lo and hi and hi != lo:
        teks = f"{k(lo)} - {k(hi)}"
    elif lo and hi:
        teks = k(lo)
    elif lo:
        teks = "mulai " + k(lo)
    else:
        teks = "sampai " + k(hi)
    return (teks + " " + SATUAN.get(str(satuan or "").lower().replace("per_", ""), "")).strip()


KALIBRR_API = "https://www.kalibrr.com/api/job_board/search"
KALIBRR_PILI = dict(UA, Accept="application/json", Referer="https://www.kalibrr.com/job-board/i/it-and-software/1")
KALIBRR_FUNGSI = ("IT and Software",)
KALIBRR_BATAS = 100
KALIBRR_HAL = 3
KALIBRR_GAP = 4
KALIBRR_NEGERI = ("Indonesia",)  # API-nya mencampur kartu Indonesia dan Filipina dalam satu function
# Kartu Asia Tenggara dikumpulkan sebagai sumber sendiri, bukan dibuang: aturan visa/relokasi yang
# memutuskan boleh dikirim atau tidak, dan selama barisnya tidak pernah masuk DB, tidak ada yang
# bisa memeriksa kenapa ia ditahan.
KALIBRR_SEA = ("Philippines", "Malaysia", "Singapore", "Thailand", "Vietnam", "Brunei", "Cambodia", "Myanmar")
# Yang ditanya ke API: Kalibrr hanya memasang papan kerja di tiga negara ini (Thailand/Vietnam kosong).
KALIBRR_SEA_MAKAN = ("Philippines", "Malaysia", "Singapore")


def kalibrr_rows(items):
    out = []
    for j in items or []:
        judul, co = clean(j.get("name")), clean(j.get("company_name") or (j.get("company_info") or {}).get("name"))
        if not (judul and co):
            continue
        geo = (j.get("google_location") or {}).get("address_components") or {}
        negeri = clean(geo.get("country"))
        sea = negeri in KALIBRR_SEA
        if negeri and not sea and negeri not in KALIBRR_NEGERI:
            continue  # bukan Indonesia dan bukan Asia Tenggara: di luar grup ini
        kota = ", ".join(x for x in (clean(geo.get("city")), clean(geo.get("region"))) if x)
        kode = clean((j.get("company_info") or {}).get("code"))
        wfh, hib = bool(j.get("is_work_from_home")), bool(j.get("is_hybrid"))
        desc = pangkas_bukti(strip_html(" ".join([clean(j.get("description") or ""), clean(j.get("qualifications") or ""),
                                     "dibuka untuk fresh graduate" if j.get("is_open_to_fresh_grads") else ""])), 3000)
        out.append(dict(
            source="kalibrr_sea" if sea else "kalibrr", title=judul, company=co,
            location=("Remote" if wfh else (", ".join(x for x in (kota, negeri) if x) if sea
                                           else (kota or negeri))),
            salary=gaji_teks(j.get("salary_currency"), j.get("salary_interval"), j.get("base_salary"), j.get("maximum_salary")),
            arrangement="Remote" if wfh else ("Hibrid" if hib else "WFO"),
            url=f"https://www.kalibrr.com/c/{kode}/jobs/{j.get('id')}/{j.get('slug') or 'lowongan'}" if kode and j.get("id") else "",
            posted_ts=ts_iso(j.get("activation_date") or j.get("created_at")),
            description=desc,
        ))
    return out


def pull_kalibrr():
    """Kalibrr: halamannya butuh JavaScript, tapi API pencariannya membalas JSON polos."""
    out = []
    for fn in KALIBRR_FUNGSI:
        kartu = []
        for hal in range(KALIBRR_HAL):
            q = urllib.parse.urlencode({"function": fn, "country": "Indonesia",
                                        "limit": KALIBRR_BATAS, "offset": hal * KALIBRR_BATAS})
            try:
                lebih = (http(KALIBRR_API + "?" + q, KALIBRR_PILI).get("jobs") or [])
            except Exception as e:
                print(f"  [kalibrr] '{fn}' berhenti di halaman {hal + 1}: {type(e).__name__}", file=sys.stderr)
                break
            kartu += lebih
            if len(lebih) < KALIBRR_BATAS:
                break
            time.sleep(KALIBRR_GAP)
        rows = kalibrr_rows(kartu)
        print(f"  [kalibrr] '{fn}' -> {len(kartu)} kartu")
        out += rows
        time.sleep(KALIBRR_GAP)
    return out


HTTP_PULLERS["kalibrr"] = pull_kalibrr


def pull_kalibrr_sea():
    """Kalibrr Asia Tenggara: parameter `country` yang sama, diisi negara tetangga. Satu halaman
    per negara — grup ini cuma butuh yang benar-benar menyatakan menerima pelamar Indonesia atau
    menanggung visa/relokasi, dan itu sudah diputuskan `check_id_eligibility` nanti."""
    out = []
    for negara in KALIBRR_SEA_MAKAN:
        q = urllib.parse.urlencode({"function": KALIBRR_FUNGSI[0], "country": negara,
                                    "limit": KALIBRR_BATAS, "offset": 0})
        try:
            kartu = http(KALIBRR_API + "?" + q, KALIBRR_PILI).get("jobs") or []
        except Exception as e:
            print(f"  [kalibrr_sea] {negara} gagal: {type(e).__name__}", file=sys.stderr)
            continue
        rows = kalibrr_rows(kartu)
        out += [r for r in rows if r["source"] == "kalibrr_sea"]
        print(f"  [kalibrr_sea] {negara}: {len(kartu)} kartu -> {len([r for r in rows if r['source'] == 'kalibrr_sea'])} layak dinilai")
        time.sleep(KALIBRR_GAP)
    return out


HTTP_PULLERS["kalibrr_sea"] = pull_kalibrr_sea


CAKE_HALAMAN = "https://www.cake.me/jobs?locations=Indonesia"
CAKE_PILI = dict(UA, Accept="text/html,application/xhtml+xml", **{"Accept-Language": "id-ID,id;q=0.9,en;q=0.8"})


def cake_rows(data):
    js = (((data.get("props") or {}).get("pageProps") or {}).get("initialState") or {}).get("jobSearch") or {}
    out = []
    for ent in (js.get("entityByPathId") or {}).values():
        judul = clean(ent.get("title"))
        peru = ent.get("page") or {}
        co, slug = clean(peru.get("name")), clean(peru.get("path"))
        path = clean(ent.get("path"))
        if not (judul and co and path):
            continue
        geo = peru.get("geo") or {}
        wilayah = ", ".join(clean(x) for x in (ent.get("locations") or []) if clean(x))
        kota = ", ".join(x for x in (clean(geo.get("city")), clean(geo.get("stateName"))) if x)
        g = ent.get("salary") or {}
        out.append(dict(
            source="cake", title=judul, company=co, location=kota or wilayah,
            salary=gaji_teks(g.get("currency"), g.get("type"), g.get("min"), g.get("max")),
            arrangement="Remote" if _is_remote({"location": wilayah, "title": judul}) else "",
            url=f"https://www.cake.me/companies/{slug}/jobs/{path}" if slug else f"https://www.cake.me/jobs/{path}",
            posted_ts=ts_iso(ent.get("contentUpdatedAt")),
            description=strip_html(" ".join([(ent.get("description") or "")[:2500], " ".join(ent.get("tags") or [])]))[:3000],
        ))
    return out


def pull_cake():
    out = []
    try:
        html = get_html(CAKE_HALAMAN, CAKE_PILI, tries=1)
    except Exception as e:
        print(f"  [cake] halamannya menutup diri ({type(e).__name__}) — simpan lewat browser ke incoming/cake.html",
              file=sys.stderr)
        return out
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        print("  [cake] tidak menemukan data loker di halamannya", file=sys.stderr)
        return out
    try:
        out = cake_rows(json.loads(m.group(1)))
    except ValueError:
        print("  [cake] data halaman tidak kebaca sebagai JSON", file=sys.stderr)
    print(f"  [cake] {len(out)} kartu")
    return out


HTTP_PULLERS["cake"] = pull_cake


WAAS_HALAMAN = "https://www.workatastartup.com/jobs"
WAAS_PILI = dict(UA, Accept="text/html, application/xhtml+xml", **{"Accept-Language": "en-US,en;q=0.9"})


def waas_rows(html):
    """Laman YC aplikasi Inertia: daftar loker terbaru sudah ada di atribut data-page."""
    m = re.search(r'data-page="(.*?)"></div>', html, re.S) or re.search(r'data-page="([^"]*)"', html, re.S)
    if not m:
        return []
    try:
        props = json.JSONDecoder().raw_decode(unescape(m.group(1)))[0].get("props") or {}
    except ValueError:
        return []
    out = []
    for j in props.get("jobs") or []:
        judul, co, slug = clean(j.get("title")), clean(j.get("companyName")), clean(j.get("companySlug"))
        if not (judul and co):
            continue
        lokasi = clean(j.get("location"))
        out.append(dict(
            source="ycombinator", title=judul, company=co, location=lokasi,
            salary=clean(j.get("salary")),
            arrangement="Remote" if _is_remote({"location": lokasi, "title": judul}) else "",
            url=f"https://www.workatastartup.com/companies/{slug}" if slug else "",
            posted_ts=None,
            description=" ".join(x for x in (co, clean(j.get("companyOneLiner")), lokasi, clean(j.get("jobType")),
                                             clean(j.get("roleType"))) if x)[:600],
        ))
    return out


def pull_ycombinator():
    """Work at a Startup: 29 loker terbaru dari YC. Sebagian besar AS — filter lokasi yang menyaring."""
    try:
        rows = waas_rows(get_html(WAAS_HALAMAN, WAAS_PILI, tries=1))
    except Exception as e:
        print(f"  [ycombinator] gagal: {type(e).__name__}", file=sys.stderr)
        return []
    print(f"  [ycombinator] {len(rows)} kartu")
    return rows


HTTP_PULLERS["ycombinator"] = pull_ycombinator


# ---------------- Lima pintu yang cuma buka lewat browser ----------------
# Glints (firewall sendiri), NodeFlair & Glassdoor (Cloudflare), Wellfound (daftar isinya
# JavaScript, dan robots.txt melarang /search), Tech in Asia (sama). Yang bisa dilakukan:
# simpan halamannya dari browser (Cmd+S -> "Hanya HTML") ke incoming/<nama>.html, lalu
# tekan Update DB. Pembacanya skema.org JobPosting, yang dipakai kelimanya.

NAMA_HTML = {"indeed": "indeed", "glints": "glints", "kalibrr": "kalibrr", "glassdoor": "glassdoor",
             "nodeflair": "nodeflair", "wellfound": "wellfound", "angellist": "wellfound",
             "techinasia": "techinasia", "tech-in-asia": "techinasia", "cake": "cake",
             "workatastartup": "ycombinator", "ycombinator": "ycombinator"}


def ld_jobposting(obj):
    """Kumpulkan semua objek @type JobPosting dari JSON-LD (bisa di dalam @graph atau daftar)."""
    ketemu, stack = [], [obj]
    while stack:
        o = stack.pop()
        if isinstance(o, list):
            stack.extend(o)
        elif isinstance(o, dict):
            tipe = o.get("@type")
            if str(tipe or "").lower() == "jobposting":
                ketemu.append(o)
            stack.extend(v for v in o.values() if isinstance(v, (dict, list)))
    return ketemu


def jsonld_rows(html, sumber):
    out = []
    for blok in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', html or "", re.S | re.I):
        try:
            data = json.loads(blok.strip())
        except ValueError:
            continue
        for j in ld_jobposting(data):
            judul = clean(j.get("title"))
            org = j.get("hiringOrganization")
            co = clean(org.get("name") if isinstance(org, dict) else org)
            if not (judul and co):
                continue
            alamat = ((j.get("jobLocation") or {}).get("address") or {}) if isinstance(j.get("jobLocation"), dict) else {}
            # Kode ISO dua huruf ("PH") dilebarkan jadi nama negeri: penyaring lokasi hanya
            # mengenal nama, dan pesan WhatsApp tidak boleh berakhir dengan ", PH".
            lapang = [clean(alamat.get(k)) for k in ("addressLocality", "addressRegion", "addressCountry")]
            lapang = [INDEED_NEGARA.get(x.upper(), x) if re.fullmatch(r"[A-Za-z]{2}", x or "") else x for x in lapang]
            wilayah = ", ".join(x for x in lapang if x)
            gaji = j.get("baseSalary") or {}
            nilai = gaji.get("value") if isinstance(gaji, dict) else {}
            if isinstance(nilai, dict):
                uang = gaji_teks(gaji.get("currency") if isinstance(gaji, dict) else "", nilai.get("unitText"),
                                 nilai.get("minValue") or nilai.get("value"), nilai.get("maxValue"))
            else:
                uang = clean(nilai) if not isinstance(nilai, (dict, list)) else ""
            eta = " ".join(x for x in ([j.get("employmentType")] if isinstance(j.get("employmentType"), str)
                                       else (j.get("employmentType") or []) if isinstance(j.get("employmentType"), list) else []) if x)
            # "TELECOMMUTE" + applicantLocationRequirements adalah cara Indeed/Wellfound/Glints
            # menandai loker remote; wilayah yang boleh melamar ikut ke description supaya
            # penyaring "terima Indonesia" punya bahan.
            langsung = clean(j.get("url"))
            boleh = j.get("applicantLocationRequirements") or []
            if isinstance(boleh, dict):
                boleh = [boleh]
            negeri = ", ".join(clean(b.get("name")) for b in boleh if isinstance(b, dict) and clean(b.get("name") or ""))
            remote = bool(re.search(r"remote|telecommute|work from home|anywhere",
                                    clean(j.get("jobLocationType")) + " " + wilayah + " " + judul, re.I))
            out.append(dict(
                source=sumber, title=judul, company=co, location=wilayah or (negeri if remote else ""),
                salary=uang,
                arrangement="Remote" if remote else "",
                url=langsung,
                posted_ts=ts_iso(j.get("validFrom") or j.get("datePosted")),
                description=strip_html(" ".join([clean(j.get("description")), eta,
                                                  f"terima pelamar dari {negeri}" if negeri else ""]))[:3000],
            ))
    return out


def saved_html_rows():
    """Baca semua halaman simpanan di incoming/; file terpakai dipindah ke incoming/paket/."""
    try:
        daftar = sorted((f for f in os.listdir(INDEED_ARAH) if f.lower().endswith((".html", ".htm"))),
                        key=lambda f: os.path.getmtime(os.path.join(INDEED_ARAH, f)))
    except OSError:
        return []
    out = []
    for f in daftar:
        p = os.path.join(INDEED_ARAH, f)
        sumber = next((v for k, v in NAMA_HTML.items() if k in f.lower()), "")
        if not sumber:
            print(f"  [file] {f}: nama file tidak menyebut platform "
                  "(pakai incoming/indeed.html, glints.html, glassdoor.html, nodeflair.html, "
                  "wellfound.html, techinasia.html, cake.html, ycombinator.html)", file=sys.stderr)
            continue
        try:
            isi = open(p, encoding="utf-8", errors="ignore").read()
            if sumber == "indeed":
                rows = indeed_rows(isi) or jsonld_rows(isi, sumber)
            elif sumber == "cake":
                m_nd = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', isi, re.S)
                rows = (cake_rows(json.loads(m_nd.group(1))) if m_nd else []) or jsonld_rows(isi, sumber)
            elif sumber == "ycombinator":
                rows = waas_rows(isi) or jsonld_rows(isi, sumber)
            else:
                rows = jsonld_rows(isi, sumber)
        except Exception as e:
            print(f"  [{sumber}] {f} gagal dibaca: {type(e).__name__}", file=sys.stderr)
            continue
        if not rows:
            print(f"  [{sumber}] {f} tidak mengandung loker (halamannya mungkin belum selesai dimuat "
                  "di browser — scroll sampai daftar muncul, baru simpan)", file=sys.stderr)
            continue
        out += rows
        # Pindahkan, bukan hapus: kalau file yang sama dibaca dua kali, seen_count melonjak dan
        # loker sehat ikut kena flag RISIKO-GHOST-JOB.
        os.makedirs(INDEED_PAKAI, exist_ok=True)
        tujuan = os.path.join(INDEED_PAKAI, dt.datetime.now().strftime("%Y%m%d-%H%M%S-") + f)
        os.replace(p, tujuan)
        print(f"  [{sumber}] {f} -> {len(rows)} kartu (arsip: {os.path.relpath(tujuan, HERE)})")
    return out


def pull_all(which=None, conn=None, extra_query=""):
    own_conn = conn is None
    if own_conn:
        conn = db()
    if not which:
        cfg_src = app_conf().get("enabledSources")
        which = cfg_src if isinstance(cfg_src, list) and cfg_src else DEFAULT_SOURCES
    qlist = [x.strip() for x in str(extra_query or "").split(",") if x.strip()][:6]
    ins, upd, dropped = 0, 0, []
    try:
        # Halaman simpanan dulu: loker dari file tidak bergantung pada situs mana pun yang lagi menolak.
        i, u, x = upsert(conn, saved_html_rows())
        ins += i
        upd += u
        dropped += x
        for name, fn in HTTP_PULLERS.items():
            if which and name not in which:
                continue
            try:
                if qlist and name in ("linkedin", "linkedin_sea", "jobstreet", "jobstreet_sea", "indeed"):
                    rows = fn(qlist)
                else:
                    rows = fn()
            except Exception as e:
                print(f"  [{name}] gagal: {type(e).__name__} {e}", file=sys.stderr)
                continue
            i, u, x = upsert(conn, rows)
            print(f"  [{name}] {len(rows)} diambil -> {i} entri baru, {u} sudah pernah ada, {len(x)} dibuang filter mutu/lokasi")
            ins += i
            upd += u
            dropped += x
    finally:
        if own_conn:
            conn.close()
    return conn, ins, upd, dropped


def rejudge_db(conn):
    """Nilai ulang seluruh loker tersimpan memakai aturan kelayakan Indonesia & skor terbaru. Loker belum dishare yang tidak layak dihapus."""
    rows = conn.execute("SELECT * FROM listings").fetchall()
    kept, removed = 0, 0
    for r in rows:
        d = dict(r)
        score, flags, reason = judge(d)
        if reason and not r["shared_ts"]:
            conn.execute("DELETE FROM listings WHERE key=?", (r["key"],))
            removed += 1
        else:
            conn.execute("UPDATE listings SET score=?, flags=?, reason=? WHERE key=?",
                         (score, ",".join(flags), reason or "", r["key"]))
            kept += 1
    conn.commit()
    return kept, removed


# ---------------- pencari halaman karir resmi dari nama perusahaan ----------------

STOP_CO = {
    "pt", "cv", "tbk", "inc", "ltd", "limited", "llc", "corp", "corporation", "co",
    "gmbh", "pte", "sdn", "bhd", "plc", "indonesia", "group", "holdings", "holding",
    "technologies", "technology", "solutions", "services", "digital", "global", "nusantara",
}
NON_OFFICIAL_HOSTS = (
    "linkedin.com", "jobstreet", "glints", "kalibrr", "dealls", "indeed", "glassdoor",
    "facebook.com", "instagram.com", "twitter.com", "x.com", "youtube.com", "tiktok.com",
    "wikipedia.org", "weworkremotely.com", "remoteok.com", "remotive.com", "himalayas.app",
    "arbeitnow.com", "hiringcafe.com", "crunchbase.com", "bloomberg.com", "zoominfo.com",
    "dnb.com", "opencorporates.com", "kompas.com", "detik.com", "google.com",
)
CAREER_PATH_RE = re.compile(
    r"(/careers?|/karir|/karier|/jobs|/join-?us|/work-with-us|/lowongan|"
    r"greenhouse\.io|ashbyhq\.com|lever\.co|myworkdayjobs|bamboohr|smartrecruiters|workable\.com|recruitee\.com|icims\.com)",
    re.I,
)
CAREER_TEXT_RE = re.compile(
    r"^\s*(careers?|karir|karier|jobs|open roles|open positions|we['’]?re hiring|join us|join our team|work with us|lowongan(\s+kerja)?)\s*$",
    re.I,
)


def _fetch_page(url, timeout=7, max_bytes=None):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(max_bytes) if max_bytes else r.read()
        return r.geturl(), r.status, raw.decode("utf-8", "replace")


def company_key(name):
    return re.sub(r"[^a-z0-9]+", "", clean(name).lower())


def _company_tokens(name):
    words = re.sub(r"[^a-z0-9\s]", " ", clean(name).lower()).split()
    core = [w for w in words if w not in STOP_CO and len(w) >= 3]
    return core or [w for w in words if len(w) >= 3]


def _company_slugs(name):
    words = re.sub(r"[^a-z0-9\s]", " ", clean(name).lower()).split()
    core = [w for w in words if w not in STOP_CO]
    out = []
    for grp in (core, words):
        if not grp:
            continue
        for sep in ("", "-"):
            v = sep.join(grp)
            if len(v) >= 3 and v not in out:
                out.append(v)
    return out[:4]


TITLE_STOP = {
    "senior", "junior", "staff", "lead", "principal", "intern", "remote", "hybrid", "onsite",
    "indonesia", "jakarta", "global", "worldwide", "apac", "full", "time", "part", "and",
    "the", "for", "with", "of", "in", "at", "to", "a", "an",
}
GENERIC_CAREER_PATH_RE = re.compile(
    r"^/(?:[a-z]{2}(?:-[a-z]{2})?/)?(?:careers?|karir|karier|jobs?|join-?us|work-with-us|lowongan|open-positions|opportunities|about/careers?)?/?$",
    re.I,
)
EMBED_ATS_RE = re.compile(
    r"(?:(?:job-)?boards\.greenhouse\.io/(?:embed/job_board\?for=)?([a-z0-9._\-]+)|"
    r"jobs\.ashbyhq\.com/([a-z0-9._\-]+)|"
    r"jobs\.lever\.co/([a-z0-9._\-]+))",
    re.I,
)


def _title_words(title):
    ws = [w for w in re.findall(r"[a-z0-9]{2,}", clean(title).lower()) if w not in TITLE_STOP]
    return set(ws) or set(re.findall(r"[a-z0-9]{2,}", clean(title).lower()))


def _is_specific_job_url(url):
    """Tolak homepage atau halaman /careers umum; wajib mengarah ke halaman lowongan spesifik."""
    if not url or not url.startswith(("http://", "https://")) or not _is_official_host(url):
        return False
    p = urllib.parse.urlparse(url)
    path = (p.path or "/").strip()
    qs = urllib.parse.parse_qs(p.query or "")
    has_job_qs = any(k.lower() in ("gh_jid", "job", "jobid", "job_id", "id", "req", "reqid", "position", "vacancy", "jid", "ashby_jid") for k in qs)
    if has_job_qs:
        return True
    if GENERIC_CAREER_PATH_RE.match(path):
        return False
    segs = [s for s in path.split("/") if s]
    # Board root seperti job-boards.greenhouse.io/xendit (cuma 1 segmen) = masih daftar umum, bukan job spesifik
    if ATS_DIRECT.search(p.netloc) and len(segs) < 2:
        return False
    return len(segs) >= 2 or bool(re.search(r"(\d{4,}|[0-9a-f]{8}-[0-9a-f]{4})", path, re.I))


def _verify_specific_job_url(url, company, title):
    if not _is_specific_job_url(url):
        return None
    try:
        furl, st, html = _fetch_page(url, timeout=7, max_bytes=200000)
        if st != 200 or not _is_specific_job_url(furl):
            return None
        plain = strip_html(html[:120000])
        text_low = (plain + " " + furl).lower()
        want = _title_words(title)
        if not want:
            return None
        matched = sum(1 for w in want if w in text_low)
        if matched / len(want) < 0.55:
            return None
        tokens = _company_tokens(company)
        if tokens and not ATS_DIRECT.search(host(furl)) and not any(tok in text_low for tok in tokens[:2]):
            return None
        return {"url": furl, "location": "", "arrangement": "", "salary": "", "description": pangkas_bukti(plain, 4000)}
    except Exception:
        return None


def _ats_job_meta(j, kind, slug=""):
    u = j.get("absolute_url") or j.get("jobUrl") or j.get("applyUrl") or j.get("hostedUrl") or ""
    if kind == "greenhouse":
        loc = clean((j.get("location") or {}).get("name") or "")
        desc = pangkas_bukti(strip_html(j.get("content") or ""), 4000)
        if not desc and slug and j.get("id"):
            try:
                _, st, body = _fetch_page(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{j['id']}", timeout=6)
                if st == 200:
                    det = json.loads(body)
                    loc = clean((det.get("location") or {}).get("name") or loc)
                    desc = pangkas_bukti(strip_html(det.get("content") or ""), 4000)
            except Exception:
                pass
        is_rem = bool(re.search(r"\b(remote|home based|anywhere|worldwide)\b", loc + " " + clean(j.get("title")), re.I))
        arr = "Remote" if is_rem else ("Hibrid" if "hybrid" in loc.lower() else "On-site")
        return {"url": u, "location": loc, "arrangement": arr, "salary": "", "description": desc}
    if kind == "ashby":
        loc = clean(j.get("location") or "")
        wp = str(j.get("workplaceType") or "").lower()
        is_rem = bool(j.get("isRemote")) or wp == "remote" or "remote" in loc.lower() or "global" in loc.lower()
        arr = "Remote" if is_rem else ("Hibrid" if wp == "hybrid" or "hybrid" in loc.lower() else "On-site")
        sal = clean((j.get("compensation") or {}).get("compensationTierSummary") or "")
        desc = pangkas_bukti(clean(j.get("descriptionPlain") or strip_html(j.get("descriptionHtml"))), 4000)
        return {"url": u, "location": loc, "arrangement": arr, "salary": sal, "description": desc}
    # lever
    cat = j.get("categories") or {}
    loc = clean(cat.get("location") or "")
    wp = str(j.get("workplaceType") or "").lower()
    is_rem = wp == "remote" or "remote" in loc.lower()
    arr = "Remote" if is_rem else ("Hibrid" if wp == "hybrid" else "On-site")
    desc = pangkas_bukti(clean(j.get("descriptionPlain") or strip_html(j.get("description"))), 4000)
    return {"url": u, "location": loc, "arrangement": arr, "salary": "", "description": desc}


def _match_ats_job(title, jobs, kind, slug=""):
    if not title or not jobs:
        return None
    want = _title_words(title)
    if not want:
        return None
    best_score, best_job = 0.0, None
    for j in jobs:
        jt = clean(j.get("title") or j.get("text") or "")
        u = j.get("absolute_url") or j.get("jobUrl") or j.get("applyUrl") or j.get("hostedUrl") or ""
        if not (jt and u) or not _is_specific_job_url(u):
            continue
        got = _title_words(jt)
        if not got:
            continue
        overlap = len(want & got) / max(1, min(len(want), len(got)))
        if overlap > best_score:
            best_score, best_job = overlap, j
    return _ats_job_meta(best_job, kind, slug=slug) if (best_job and best_score >= 0.72) else None


def _find_job_link_on_career_page(career_url, company, title):
    """Cek HTML halaman karir resmi perusahaan: deteksi ATS tertanam atau link langsung ke posisi spesifik."""
    if not career_url or not _is_official_host(career_url):
        return "", None
    try:
        furl, st, html = _fetch_page(career_url, timeout=7, max_bytes=250000)
        if st != 200:
            return "", None
    except Exception:
        return "", None
    # 1. Cek apakah halaman karir perusahaan menanam ATS (Greenhouse/Ashby/Lever)
    seen_ats = set()
    for m in EMBED_ATS_RE.finditer(html):
        kind, slug = (("greenhouse", m.group(1)) if m.group(1) else ("ashby", m.group(2)) if m.group(2) else ("lever", m.group(3)))
        slug = (slug or "").lower().strip()
        if not slug or slug in ("embed", "jobs") or (kind, slug) in seen_ats:
            continue
        seen_ats.add((kind, slug))
        pub, jobs = _probe_ats_board(kind, slug)
        if pub:
            meta = _match_ats_job(title, jobs, kind, slug=slug)
            if meta:
                return f"{kind}:{slug}", meta
    # 2. Cari <a href> langsung pada halaman karir yang cocok dengan judul loker
    want = _title_words(title)
    if not want:
        return "", None
    cands = []
    for m in re.finditer(r'<a\s[^>]*href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', html, re.I | re.S):
        href = unescape(m.group(1)).strip()
        txt = clean(unescape(re.sub(r"<[^>]+>", " ", m.group(2))))
        if not href or href.startswith(("mailto:", "tel:", "javascript:")):
            continue
        full = urllib.parse.urljoin(furl, href)
        if not _is_specific_job_url(full):
            continue
        got = _title_words(txt + " " + urllib.parse.urlparse(full).path)
        if not got:
            continue
        ov = len(want & got) / max(1, len(want))
        if ov >= 0.65:
            cands.append((ov, full))
    cands.sort(key=lambda x: -x[0])
    for _, cand_url in cands[:3]:
        meta = _verify_specific_job_url(cand_url, company, title)
        if meta:
            return "", meta
    return "", None


def _find_exact_job_via_ai_search(company, title, website="", career_url=""):
    """Cari URL lowongan SPESIFIK di situs karir resmi perusahaan via Gemini Google Search Grounding, lalu wajib verifikasi HTTP 200."""
    cfg, key = ai_conf(), ai_key()
    if not (cfg.get("enabled") and key):
        return None
    hint = f" (situs/karir perusahaan: {career_url or website})" if (career_url or website) else ""
    prompt = (
        f"Cari URL halaman lowongan SPESIFIK untuk posisi \"{title}\" di perusahaan \"{company}\"{hint} "
        "langsung di situs karir resmi perusahaan atau ATS resminya (Greenhouse, Ashby, Lever, Workday, SmartRecruiters, BambooHR, Workable, careers.<perusahaan>).\n"
        "JANGAN kembalikan homepage atau halaman /careers umum tanpa detail lowongan spesifik tersebut. "
        "JANGAN gunakan LinkedIn, JobStreet, Glints, Remotive, RemoteOK, WeWorkRemotely, Himalayas, HiringCafe, atau portal agregator lain.\n"
        "Jawab JSON saja: {\"job_url\": \"https://...\"}. Jika tidak menemukan URL spesifik lowongan itu di situs resmi perusahaan, isi string kosong."
    )
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "tools": [{"google_search": {}}],
        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 400},
    }
    try:
        model = str(cfg.get("model") or "gemini-2.5-flash").replace("models/", "").strip()
        j = ai_http(model + ":generateContent", body, cfg, key)
        cand = (j.get("candidates") or [{}])[0]
        parts = (cand.get("content") or {}).get("parts") or []
        d = json_slice(" ".join(str(p.get("text", "")) for p in parts))
        urls = []
        if isinstance(d, dict) and d.get("job_url"):
            urls.append(clean(d["job_url"]))
        gm = cand.get("groundingMetadata") or {}
        for ch in gm.get("groundingChunks") or []:
            u = ((ch.get("web") or {}).get("uri") or "").strip()
            if u and u not in urls:
                urls.append(u)
        for u in urls[:4]:
            meta = _verify_specific_job_url(u, company, title)
            if meta:
                return meta
    except Exception:
        pass
    return None


def _probe_ats_board(kind, slug):
    urls = {
        "greenhouse": (f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", f"https://job-boards.greenhouse.io/{slug}"),
        "ashby": (f"https://api.ashbyhq.com/posting-api/job-board/{slug}", f"https://jobs.ashbyhq.com/{slug}"),
        "lever": (f"https://api.lever.co/v0/postings/{slug}?mode=json", f"https://jobs.lever.co/{slug}"),
    }
    if kind not in urls:
        return "", []
    api_url, pub_url = urls[kind]
    try:
        _, st, body = _fetch_page(api_url, timeout=7)
        if st != 200:
            return "", []
        d = json.loads(body)
        jobs = d if isinstance(d, list) else (d.get("jobs") or [])
        return (pub_url, jobs) if jobs else ("", [])
    except Exception:
        return "", []


def _find_ats_by_company(company, title=""):
    for slug in _company_slugs(company):
        for kind in ("greenhouse", "ashby", "lever"):
            pub_url, jobs = _probe_ats_board(kind, slug)
            if pub_url:
                meta = _match_ats_job(title, jobs, kind, slug=slug)
                return f"{kind}:{slug}", pub_url, meta
    return "", "", None


def _html_title(html):
    m = re.search(r"<title[^>]*>(.*?)</title>", html or "", re.I | re.S)
    return clean(unescape(m.group(1))) if m else ""


def _is_official_host(u):
    h = host(u)
    return bool(h) and not any(bad in h for bad in NON_OFFICIAL_HOSTS)


def _find_career_on_site(home_url, html):
    cands = []
    for m in re.finditer(r'<a\s[^>]*href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', html or "", re.I | re.S):
        href = unescape(m.group(1)).strip()
        text = clean(unescape(re.sub(r"<[^>]+>", " ", m.group(2))))
        if not href or href.startswith(("mailto:", "tel:", "javascript:")):
            continue
        full = urllib.parse.urljoin(home_url, href)
        if not full.startswith(("http://", "https://")):
            continue
        low = full.lower()
        if any(bad in low for bad in ("facebook.com", "instagram.com", "twitter.com", "x.com", "youtube.com", "tiktok.com", "linkedin.com")):
            continue
        score = 0
        if CAREER_PATH_RE.search(full):
            score += 4
        if CAREER_TEXT_RE.match(text):
            score += 5
        if score >= 4:
            cands.append((score, len(full), full))
    if cands:
        cands.sort(key=lambda x: (-x[0], x[1]))
        return cands[0][2]
    parsed = urllib.parse.urlparse(home_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    for p in ("/careers", "/career", "/karir", "/jobs"):
        try:
            furl, st, body = _fetch_page(origin + p, timeout=5, max_bytes=90000)
            if st == 200 and furl.rstrip("/") != home_url.rstrip("/"):
                if re.search(r"\b(career|careers|karir|karier|open positions|open roles|join our team|lowongan)\b", body, re.I):
                    return furl
        except Exception:
            pass
    return ""


def _verify_company_url(url, tokens):
    if not url or not url.startswith(("http://", "https://")) or not _is_official_host(url):
        return "", ""
    try:
        final_url, st, html = _fetch_page(url, timeout=6, max_bytes=180000)
        if st != 200 or not _is_official_host(final_url):
            return "", ""
        ttl = _html_title(html)
        if not ttl:
            return "", ""
        hay = (ttl + " " + final_url).lower()
        if tokens and not any(tok in hay for tok in tokens[:2]):
            return "", ""
        career = _find_career_on_site(final_url, html)
        return final_url, career
    except Exception:
        return "", ""


def _find_site_by_domain(company):
    tokens = _company_tokens(company)
    if not tokens:
        return "", ""
    is_id = bool(re.search(r"\b(pt|cv|tbk|indonesia)\b", company, re.I))
    tlds = (".co.id", ".id", ".com") if is_id else (".com", ".io", ".ai", ".co")
    tried = set()
    for slug in _company_slugs(company)[:2]:
        for tld in tlds:
            url = f"https://{slug}{tld}"
            if url in tried:
                continue
            tried.add(url)
            web, career = _verify_company_url(url, tokens)
            if web:
                return web, career
    return "", ""


def _find_site_via_ai_search(company):
    """Fallback opsional pakai Gemini Google Search Grounding; URL tetap diverifikasi HTTP 200 & judul halaman."""
    cfg, key = ai_conf(), ai_key()
    if not (cfg.get("enabled") and key):
        return "", ""
    tokens = _company_tokens(company)
    prompt = (
        f"Cari website resmi dan halaman karir resmi (careers/karir) dari perusahaan: {company}.\n"
        "Jawab JSON saja: {\"website\": \"https://...\", \"career_url\": \"https://...\"}. "
        "Jangan gunakan LinkedIn, JobStreet, Glints, atau portal lowongan lain. Kalau tidak yakin, kosongkan."
    )
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "tools": [{"google_search": {}}],
        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 400},
    }
    try:
        model = str(cfg.get("model") or "gemini-2.5-flash").replace("models/", "").strip()
        j = ai_http(model + ":generateContent", body, cfg, key)
        parts = ((j.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
        d = json_slice(" ".join(str(p.get("text", "")) for p in parts))
        if not isinstance(d, dict):
            return "", ""
    except Exception:
        return "", ""
    web = clean(d.get("website") or "")
    car = clean(d.get("career_url") or "")
    ver_web, found_car = _verify_company_url(web, tokens) if web else ("", "")
    ver_car = ""
    if car and car.startswith(("http://", "https://")) and _is_official_host(car):
        try:
            furl, st, body_html = _fetch_page(car, timeout=6, max_bytes=120000)
            if st == 200 and _is_official_host(furl):
                ttl = _html_title(body_html)
                if ttl and (not tokens or any(tok in (ttl + " " + furl).lower() for tok in tokens[:2]) or ATS_DIRECT.search(host(furl))):
                    ver_car = furl
        except Exception:
            pass
    return ver_web, (ver_car or found_car)


def resolve_company(conn, company, title="", force=False):
    """Cari URL & fakta asli lowongan SPESIFIK di halaman karir resmi perusahaan (Source of Truth)."""
    co = clean(company)
    if not co:
        return {"website": "", "career_url": "", "direct_url": "", "ats": "", "official": None}
    ck = company_key(co)
    ts_now = int(now_utc().timestamp())
    website, career_url, ats, official = "", "", "", None
    cached = None
    if not force:
        row = conn.execute("SELECT * FROM companies WHERE name_key=?", (ck,)).fetchone()
        if row and ts_now - (row["checked_ts"] or 0) < 14 * 86400:
            cached = dict(row)
            website = cached.get("website") or ""
            career_url = cached.get("career_url") or ""
            ats = cached.get("ats") or ""

    if cached is None:
        ats, career_url, official = _find_ats_by_company(co, title)
        if not career_url:
            website, career_url = _find_site_by_domain(co)
        if not (career_url or website):
            website, career_url = _find_site_via_ai_search(co)
    elif ats and ":" in ats and title:
        kind, slug = ats.split(":", 1)
        _, jobs = _probe_ats_board(kind, slug)
        official = _match_ats_job(title, jobs, kind, slug=slug)

    # Jika ketemu halaman karir perusahaan tapi belum dapat URL job spesifik, telusuri link/ATS di halaman karirnya
    if not official and title and career_url:
        emb_ats, official = _find_job_link_on_career_page(career_url, co, title)
        if emb_ats and not ats:
            ats = emb_ats

    # Fallback: cari URL lowongan spesifik lewat Gemini Search Grounding (tetap wajib verifikasi HTTP 200 & cocok judul!)
    if not official and title:
        official = _find_exact_job_via_ai_search(co, title, website=website, career_url=career_url)

    conn.execute(
        "INSERT OR REPLACE INTO companies(name_key,name,website,career_url,ats,checked_ts) VALUES(?,?,?,?,?,?)",
        (ck, co, website, career_url, ats, ts_now),
    )
    conn.commit()
    return {
        "website": website,
        "career_url": career_url,
        "direct_url": (official or {}).get("url") or "",
        "ats": ats,
        "official": official,
    }


FOREIGN_AGG_SOURCES = ("wwr", "himalayas", "remoteok", "remotive", "jobicy", "workingnomads", "ycombinator")


def _follow_apply_redirect(url):
    """Ikuti HTTP redirect (301/302) dari link apply agregator untuk menangkap URL ATS/karir asli & deteksi 404."""
    if not url or not url.startswith(("http://", "https://")):
        return url, 0
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=8) as resp:
            return resp.geturl() or url, int(getattr(resp, "status", 200) or 200)
    except urllib.error.HTTPError as e:
        return getattr(e, "url", None) or url, int(e.code)
    except Exception:
        return url, 0


def _ats_arrangement(text, is_remote=None):
    t = str(text or "").lower()
    if is_remote is True or re.search(r"\b(remote|work from anywhere|worldwide)\b", t):
        return "Remote"
    if re.search(r"\b(hybrid|hibrid)\b", t):
        return "Hybrid"
    if is_remote is False or re.search(r"\b(on-?site|in-?office|in-?person)\b", t):
        return "Onsite"
    return ""


def verify_ats_url(url, title=""):
    """Cek langsung URL/redirect ke API JSON publik Greenhouse/Lever/Ashby (anti-Cloudflare): ambil lokasi/tanggal asli & deteksi 404 tutup."""
    if not url or not url.startswith(("http://", "https://")):
        return {}
    cand_urls = [url]
    # Jika masih domain agregator/redirector, coba ikuti redirect HTTP dulu untuk mendarat di ATS asli
    if any(h in host(url) for h in ("himalayas.app", "remoteok.com", "remotive.com", "jobicy.com", "workingnomads.com")):
        furl, st = _follow_apply_redirect(url)
        if st in (404, 410):
            return {"closed": True, "reason": f"link apply sudah tutup (HTTP {st})"}
        if furl and furl != url:
            cand_urls.insert(0, furl)

    for u in cand_urls:
        # 1. Greenhouse API publik: boards-api.greenhouse.io/v1/boards/{board}/jobs/{id}
        m_gh = re.search(r"(?:job-)?boards\.greenhouse\.io/([a-zA-Z0-9._\-]+)/jobs/(\d+)", u, re.I)
        if m_gh:
            board, jid = m_gh.group(1), m_gh.group(2)
            api_u = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{jid}"
            try:
                j = http(api_u)
                loc = clean((j.get("location") or {}).get("name") or "")
                desc = pangkas_bukti(strip_html(j.get("content") or ""), 3000)
                arr = _ats_arrangement(f"{loc} {j.get('title') or ''} {desc[:400]}")
                return {
                    "direct_url": clean(j.get("absolute_url") or u),
                    "career_url": f"https://boards.greenhouse.io/{board}",
                    "official": {
                        "url": clean(j.get("absolute_url") or u),
                        "location": loc,
                        "arrangement": arr,
                        "description": desc,
                        "posted_ts": _parse_iso_ts(j.get("updated_at") or j.get("first_published")),
                    },
                }
            except urllib.error.HTTPError as e:
                if e.code in (404, 410):
                    return {"closed": True, "reason": f"lowongan sudah ditutup (404 di Greenhouse/{board})"}
            except Exception:
                pass

        # 2. Lever API publik: api.lever.co/v0/postings/{board}/{pid}
        m_lv = re.search(r"jobs\.lever\.co/([a-zA-Z0-9._\-]+)/([0-9a-f\-]{8,})", u, re.I)
        if m_lv:
            board, pid = m_lv.group(1), m_lv.group(2)
            api_u = f"https://api.lever.co/v0/postings/{board}/{pid}"
            try:
                j = http(api_u)
                cats = j.get("categories") or {}
                loc = clean(cats.get("location") or "")
                wt = str(j.get("workplaceType") or "")
                desc = pangkas_bukti(clean(j.get("descriptionPlain") or strip_html(j.get("description") or "")), 3000)
                arr = _ats_arrangement(f"{wt} {loc}", is_remote=(wt.lower() == "remote" if wt else None))
                ts_ms = j.get("createdAt")
                return {
                    "direct_url": clean(j.get("hostedUrl") or u),
                    "career_url": f"https://jobs.lever.co/{board}",
                    "official": {
                        "url": clean(j.get("hostedUrl") or u),
                        "location": loc,
                        "arrangement": arr,
                        "description": desc,
                        "posted_ts": int(ts_ms / 1000) if isinstance(ts_ms, (int, float)) and ts_ms > 1e11 else None,
                    },
                }
            except urllib.error.HTTPError as e:
                if e.code in (404, 410):
                    return {"closed": True, "reason": f"lowongan sudah ditutup (404 di Lever/{board})"}
            except Exception:
                pass

        # 3. Ashby API publik: api.ashbyhq.com/posting-api/job-board/{board}
        m_ab = re.search(r"jobs\.ashbyhq\.com/([a-zA-Z0-9._\-]+)/([0-9a-f\-]{8,})", u, re.I)
        if m_ab:
            board, aid = m_ab.group(1), m_ab.group(2).lower()
            api_u = f"https://api.ashbyhq.com/posting-api/job-board/{board}"
            try:
                d = http(api_u)
                jobs = d.get("jobs") or []
                hit = next((x for x in jobs if str(x.get("id") or "").lower() == aid or aid in str(x.get("jobUrl") or "").lower()), None)
                if hit is None:
                    return {"closed": True, "reason": f"lowongan sudah ditutup (tidak aktif lagi di Ashby/{board})"}
                loc = clean(hit.get("location") or "")
                wt = str(hit.get("workplaceType") or "")
                desc = pangkas_bukti(clean(hit.get("descriptionPlain") or strip_html(hit.get("descriptionHtml") or "")), 3000)
                arr = _ats_arrangement(f"{wt} {loc}", is_remote=hit.get("isRemote"))
                return {
                    "direct_url": clean(hit.get("jobUrl") or u),
                    "career_url": f"https://jobs.ashbyhq.com/{board}",
                    "official": {
                        "url": clean(hit.get("jobUrl") or u),
                        "location": loc,
                        "arrangement": arr,
                        "description": desc,
                        "posted_ts": _parse_iso_ts(hit.get("publishedAt")),
                    },
                }
            except urllib.error.HTTPError as e:
                if e.code in (404, 410):
                    return {"closed": True, "reason": f"lowongan sudah ditutup (404 di Ashby/{board})"}
            except Exception:
                pass

        # Jika redirect mendarat di domain resmi perusahaan / ATS lain (Workable, Workday, Recruitee, Teamtailor, careers.*)
        if u != url and not any(h in host(u) for h in PORTAL_HOSTS):
            return {"direct_url": u, "career_url": "", "official": None}
    return {}


def verify_listing(conn, row, force=False):
    """Jadikan halaman karir asli perusahaan sebagai sumber kebenaran: timpa lokasi/sistem kerja & tolak otomatis jika 404 atau tidak terima Indonesia."""
    r = dict(row)
    if not force and r.get("direct_url"):
        return r
    official = None
    direct, career, web = "", "", ""
    # Langkah 1 (tercepat & anti-Cloudflare): cek langsung URL/redirect ke API resmi Greenhouse/Lever/Ashby
    ats_hit = verify_ats_url(r.get("url") or "", r.get("title") or "")
    if ats_hit.get("closed"):
        r["_rejected"] = ats_hit.get("reason") or "lowongan sudah ditutup (404)"
        if not r.get("shared_ts"):
            conn.execute("DELETE FROM listings WHERE key=?", (r["key"],))
            conn.commit()
        return r
    if ats_hit.get("official") or ats_hit.get("direct_url"):
        direct = ats_hit.get("direct_url") or ""
        career = ats_hit.get("career_url") or ""
        official = ats_hit.get("official")
    # Langkah 1b: khusus LinkedIn, baca halaman iklan aslinya untuk pastikan status buka/tutup + Remote/Hibrid/Onsite yang benar
    if not official and (r.get("source") or "").lower().startswith("linkedin") and "linkedin.com/jobs/view/" in (r.get("url") or ""):
        det = li_detail(r["url"])
        if det.get("closed"):
            r["_rejected"] = "lowongan LinkedIn sudah ditutup (No longer accepting applications / 404)"
            if not r.get("shared_ts"):
                conn.execute("DELETE FROM listings WHERE key=?", (r["key"],))
                conn.commit()
            return r
        if det.get("arrangement"):
            r["arrangement"] = det["arrangement"]
        if det.get("description"):
            r["description"] = det["description"]
        if det.get("posted_ts"):
            r["posted_ts"] = det["posted_ts"]

    if not official and (r.get("source") or "").lower() == "company" and r.get("url"):
        parsed = urllib.parse.urlparse(r["url"])
        parts = [p for p in parsed.path.split("/") if p]
        board_url = f"{parsed.scheme}://{parsed.netloc}/{parts[0]}" if parts else r["url"]
        direct, career, web = r["url"], board_url, ""
    elif not official:
        res = resolve_company(conn, r.get("company") or "", r.get("title") or "", force=force)
        direct = direct or res["direct_url"]
        career = career or res["career_url"]
        web = res["website"]
        official = res.get("official")
        if not direct:
            ai_res = ai_reverse_find_ats(conn, r)
            if ai_res:
                if ai_res.get("id_ok") is False and (r.get("source") or "").lower() not in ID_NATIVE_SOURCES:
                    r["_rejected"] = "hasil reverse-search karir resmi: wilayah non-Indonesia"
                    if not r.get("shared_ts"):
                        conn.execute("DELETE FROM listings WHERE key=?", (r["key"],))
                        conn.commit()
                    return r
                if ai_res.get("direct_url"):
                    direct = ai_res["direct_url"]
                if ai_res.get("career_url") and not career:
                    career = ai_res["career_url"]
                if ai_res.get("location"):
                    r["location"] = ai_res["location"]
                if ai_res.get("arrangement"):
                    r["arrangement"] = ai_res["arrangement"]
                if ai_res.get("company") and len(ai_res["company"]) >= 2:
                    r["company"] = ai_res["company"]

    if official:
        # Fakta dari web asli perusahaan menimpa klaim portal yang sering meleset (mis. WWR "Anywhere" padahal aslinya "Remote - US")
        if official.get("location"):
            r["location"] = official["location"]
        if official.get("arrangement"):
            r["arrangement"] = official["arrangement"]
        if official.get("salary") and not r.get("salary"):
            r["salary"] = official["salary"]
        if official.get("description"):
            r["description"] = official["description"]
        if official.get("posted_ts"):
            r["posted_ts"] = int(official["posted_ts"])
        # Nilai ulang memakai data asli perusahaan (source dianggap "company" agar tidak lolos cuma karena portal)
        check_row = dict(r, url=direct or r.get("url") or "")
        if (r.get("source") or "").lower() not in ID_NATIVE_SOURCES:
            check_row["source"] = "company"
        score, new_flags, reason = judge(check_row)
        if reason:
            r["_rejected"] = reason
            if not r.get("shared_ts"):
                conn.execute("DELETE FROM listings WHERE key=?", (r["key"],))
                conn.commit()
            return r
        if direct and "TERVERIFIKASI-KARIR" not in new_flags:
            new_flags.append("TERVERIFIKASI-KARIR")
        r["score"], r["flags"] = score, ",".join(new_flags)
    else:
        flags = [f for f in (r.get("flags") or "").split(",") if f]
        if direct and "TERVERIFIKASI-KARIR" not in flags:
            flags.append("TERVERIFIKASI-KARIR")
        if "AI-CEK" not in flags:
            flags.append("AI-CEK")
        r["flags"] = ",".join(flags)

    conn.execute(
        "UPDATE listings SET company=?, location=?, arrangement=?, salary=?, posted_ts=?, score=?, flags=?, direct_url=?, career_url=?, company_web=? WHERE key=?",
        (r.get("company") or "", r.get("location") or "", r.get("arrangement") or "", r.get("salary") or "",
         r.get("posted_ts"), r.get("score") or 0, r.get("flags") or "", direct, career, web, r["key"]),
    )
    conn.commit()
    r["direct_url"], r["career_url"], r["company_web"] = direct, career, web
    return r


def cmd_verify(conn, args):
    if getattr(args, "key", ""):
        rows = conn.execute("SELECT * FROM listings WHERE key=?", (args.key,)).fetchall()
    else:
        lim = max(1, min(50, getattr(args, "limit", 10) or 10))
        extra = "" if getattr(args, "force", False) else " AND COALESCE(flags,'') NOT LIKE '%AI-CEK%'"
        # Prioritaskan agregator luar negeri (WWR/Himalayas/RemoteOK/Remotive/Jobicy) dulu agar loker lokasi palsu / 404 tersaring sebelum dikirim!
        ph = ",".join(f"'{s}'" for s in FOREIGN_AGG_SOURCES)
        rows = conn.execute(
            "SELECT * FROM listings WHERE shared_ts IS NULL AND (direct_url='' OR direct_url IS NULL)"
            + extra
            + f" ORDER BY CASE WHEN LOWER(source) IN ({ph}) THEN 0 ELSE 1 END, COALESCE(posted_ts, first_seen, 0) DESC, score DESC LIMIT ?",
            (lim,),
        ).fetchall()
    if not rows:
        print("Tidak ada loker yang perlu dicari link karir spesifiknya.")
        return
    found, rejected = 0, 0
    for r in rows:
        vr = verify_listing(conn, r, force=bool(getattr(args, "force", False)))
        if vr.get("_rejected"):
            rejected += 1
            print(f"  [DITOLAK-ASLI] {vr['company']} - {vr['title'][:36]} -> {vr['_rejected']}")
        elif vr.get("direct_url"):
            found += 1
            print(f"  [JOB-RESMI]    {vr['company']} - {vr['title'][:36]} ({vr['location']}) -> {vr['direct_url']}")
        else:
            print(f"  [BELUM]        {vr['company']} - {vr['title'][:36]}")
    print(f"Selesai: {found} terverifikasi di karir resmi, {rejected} dibuang karena web aslinya tidak terima Indonesia, dari {len(rows)} dicek.")


# ---------------- keluaran ----------------

def ui_lang(lang=None):
    if lang in ("en", "id"):
        return lang
    try:
        c = json.load(open(CONF_FILE, encoding="utf-8"))
        if c.get("lang") in ("en", "id"):
            return c["lang"]
    except Exception:
        pass
    return "en"


def hours(row, lang=None):
    lg = ui_lang(lang)
    if not row["posted_ts"]:
        return "tanggal belum dicek" if lg == "id" else "date unverified"
    h = (now_utc() - dt.datetime.fromtimestamp(row["posted_ts"], dt.timezone.utc)).total_seconds() / 3600
    if h < 1:
        return "baru saja" if lg == "id" else "just now"
    if lg == "id":
        return f"{h:.0f} jam lalu" if h < 48 else f"{h/24:.0f} hari lalu"
    return f"{h:.0f}h ago" if h < 48 else f"{h/24:.0f}d ago"


def natural(text, lang=None):
    """Rapikan teks portal biar enak dibaca di WhatsApp: tanpa emoji, tanda hubung biasa."""
    lg = ui_lang(lang)
    t = str(text or "")
    pairs = (("–", "-"), ("—", "-"))
    if lg == "id":
        pairs += (("per month", "per bulan"), ("per year", "per tahun"),
                  ("per hour", "per jam"), ("per day", "per hari"),
                  ("a month", "sebulan"), ("an hour", "sejam"))
    for a, b in pairs:
        t = t.replace(a, b)
    return re.sub(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]", "", t).strip()


# Negara dalam bahasa Indonesia untuk baris "Relokasi:" di grup. Anggota tidak selalu bisa menebak
# "EMEA" atau "Austin" itu minta pindah ke mana, dan nama negara yang benar menentukan apakah dia
# sanggup mengurus visanya. Hanya yang memang muncul di papan kita; sisanya dibiarkan apa adanya.
NEGERI_ID = [
    ("singapore", "Singapura"), ("malaysia", "Malaysia"), ("kuala lumpur", "Malaysia"),
    ("penang", "Malaysia"), ("thailand", "Thailand"), ("bangkok", "Thailand"),
    ("vietnam", "Vietnam"), ("hanoi", "Vietnam"), ("ho chi minh", "Vietnam"),
    ("philippines", "Filipina"), ("manila", "Filipina"), ("jakarta", "Indonesia"),
    ("bandung", "Indonesia"), ("surabaya", "Indonesia"), ("indonesia", "Indonesia"),
    ("japan", "Jepang"), ("tokyo", "Jepang"), ("korea", "Korea"), ("seoul", "Korea"),
    ("taiwan", "Taiwan"), ("hong kong", "Hong Kong"), ("china", "Tiongkok"),
    ("beijing", "Tiongkok"), ("shanghai", "Tiongkok"), ("india", "India"), ("bengaluru", "India"),
    ("australia", "Australia"), ("sydney", "Australia"), ("melbourne", "Australia"),
    ("new zealand", "Selandia Baru"), ("united arab", "Uni Emirat Arab"), ("dubai", "Uni Emirat Arab"),
    ("saudi", "Arab Saudi"), ("israel", "Israel"), ("united states", "Amerika Serikat"),
    ("usa", "Amerika Serikat"), ("u.s", "Amerika Serikat"), ("new york", "Amerika Serikat"),
    ("austin", "Amerika Serikat"), ("california", "Amerika Serikat"),
    ("san francisco", "Amerika Serikat"), ("seattle", "Amerika Serikat"),
    ("canada", "Kanada"), ("toronto", "Kanada"), ("vancouver", "Kanada"),
    ("mexico", "Meksiko"), ("brazil", "Brasil"), ("argentina", "Argentina"),
    ("colombia", "Kolombia"), ("united kingdom", "Inggris"), ("london", "Inggris"),
    ("england", "Inggris"), ("germany", "Jerman"), ("berlin", "Jerman"), ("munich", "Jerman"),
    ("france", "Prancis"), ("paris", "Prancis"), ("bordeaux", "Prancis"),
    ("netherlands", "Belanda"), ("amsterdam", "Belanda"), ("switzerland", "Swiss"),
    ("zurich", "Swiss"), ("zürich", "Swiss"), ("basel", "Swiss"), ("geneva", "Swiss"),
    ("munchen", "Jerman"), ("münchen", "Jerman"), ("frankfurt", "Jerman"), ("hamburg", "Jerman"),
    ("wien", "Austria"), ("helsinki", "Finlandia"), ("milano", "Italia"), ("spain", "Spanyol"), ("madrid", "Spanyol"), ("barcelona", "Spanyol"),
    ("portugal", "Portugal"), ("lisbon", "Portugal"), ("ireland", "Irlandia"),
    ("dublin", "Irlandia"), ("italy", "Italia"), ("sweden", "Swedia"), ("stockholm", "Swedia"),
    ("denmark", "Denmark"), ("copenhagen", "Denmark"), ("norway", "Norwegia"),
    ("finland", "Finlandia"), ("poland", "Polandia"), ("austria", "Austria"),
    ("belgium", "Belgia"), ("czech", "Ceko"), ("prague", "Ceko"), ("romania", "Rumania"),
    ("hungary", "Hongaria"), ("ukraine", "Ukraina"), ("estonia", "Estonia"),
]
NEGERI_RE = [(re.compile(r"(?<![a-z])" + re.escape(k) + r"(?![a-z])"), nama) for k, nama in NEGERI_ID]


def negeri_loker(teks):
    """Nama negara bahasa Indonesia dari teks lokasi; '' kalau tidak pasti."""
    t = clean(teks).lower()
    for re_kata, nama in NEGERI_RE:
        if re_kata.search(t):
            return nama
    return ""


def block(row, lang=None):
    lg = ui_lang(lang)
    note = {
        "AGEN/OUTSOURCING": "dipasang agen tenaga kerja, bukan perusahaan langsung" if lg == "id" else "posted by a staffing agency, not the hiring company directly",
        "TAYANG-LAMA": "sudah lama tayang, pastikan posisinya masih dibuka" if lg == "id" else "older listing, double-check if still accepting applications",
        "RISIKO-GHOST-JOB": "berulang kali tayang, kemungkinan ghost job" if lg == "id" else "reposted repeatedly, possible ghost job",
        "TANGGAL-TIDAK-JELAS": "tanggal postingnya belum terverifikasi" if lg == "id" else "posting date could not be verified",
    }
    flags = [f for f in (row["flags"] or "").split(",") if f and f not in POSITIVE]
    arr = natural(row["arrangement"], lg)
    if arr.lower().replace(" ", "").replace("-", "") in ("onsite", "dikantor", "fulltime", "penuhtime", "penuhwaktu"):
        arr = ""
    bits = []
    for x in (row["company"], row["location"], arr):
        if x and (not bits or x.strip().lower() != bits[-1].strip().lower()):
            bits.append(x)
    where = natural(" · ".join(bits), lg)
    lines = ["*" + natural(row["title"], lg) + "*", where]
    if row["salary"]:
        lines.append(("Gaji " if lg == "id" else "Salary: ") + natural(row["salary"], lg))
    lines.append(("Tayang " if lg == "id" else "Posted ") + hours(row, lg))
    bendera = {f.strip() for f in (row["flags"] or "").split(",") if f.strip()}
    if bendera & {"VISA-SPONSOR", "VISA-TIDAK", "REMOTE-GLOBAL", "KHUSUS-LUAR", "LUAR-VISA"} and not ID_LOC_RE.search(
            clean(row["location"]) + " " + clean(row["title"])):
        negeri = negeri_loker(row["location"]) if lg == "id" else clean(row["location"])
        if lg == "id":
            kalau = f"penempatan {negeri} - " if negeri else ""
            if "REMOTE-GLOBAL" in bendera:
                lines.append("Visa/relokasi: tidak perlu pindah, remote untuk seluruh dunia")
            elif "VISA-SPONSOR" in bendera:
                lines.append("Relokasi: " + kalau + "iklannya menyebut dukungan visa atau bantuan pindah")
            elif "VISA-TIDAK" in bendera:
                lines.append("Visa/relokasi: " + kalau + "sponsor visa tidak disebut tersedia untuk posisi ini")
            else:
                lines.append("Visa/relokasi: " + kalau +
                             "belum disebut, pastikan dulu boleh melamar dari Indonesia")
        else:
            loc_pre = f"{negeri} - " if negeri else ""
            if "REMOTE-GLOBAL" in bendera:
                lines.append("Visa/relocation: no relocation needed, worldwide remote")
            elif "VISA-SPONSOR" in bendera:
                lines.append("Relocation: " + loc_pre + "visa sponsorship or relocation support mentioned")
            elif "VISA-TIDAK" in bendera:
                lines.append("Visa/relocation: " + loc_pre + "visa sponsorship not available for this role")
            else:
                lines.append("Visa/relocation: " + loc_pre + "check international eligibility before applying")
    direct = row["direct_url"] if "direct_url" in row.keys() else ""
    lines.append(direct or row["url"])
    warn_flag = next((f for f in flags if f in note), None)
    if warn_flag:
        lines += ["", ("Catatan: " if lg == "id" else "Note: ") + note[warn_flag] + "."]
    return "\n".join(lines)


def kelas_kirim(row):
    """REMOTE-ID | ID-LOKAL | REMOTE-GLOBAL | LUAR-VISA | '' untuk baris DB.

    Tabel listings tidak menyimpan badan iklan, jadi kelas dibaca dari bendera yang ditulis waktu
    tarikan; baris lama yang belum punya bendera kelas ditilik ulang dari judul & lokasi saja."""
    bendera = {f.strip() for f in str(row["flags"] or "").split(",") if f.strip()}
    for tag in ("REMOTE-ID", "REMOTE-GLOBAL", "ID-LOKAL", "LUAR-VISA"):
        if tag in bendera:
            return tag
    try:
        ok, tag, _ = check_id_eligibility(dict(row))
    except Exception:
        return ""
    return tag if ok else ""


def utamakan_remote(rows, target, max_asing):
    """Slot diisi bergantian: satu loker yang bisa dikerjakan dari Indonesia, satu remote sedunia.
    Dulu remote cuma dinilai lewat skor, akibatnya tujuh slot terisi loker lokal dan yang remote
    tidak pernah muncul sama sekali. Loker luar negeri yang mewajibkan pindah negara antre paling
    belakang dan dibatasi `max_asing` -- slot sisanya sengaja dibiarkan kosong daripada antrean
    berubah jadi daftar penempatan luar seperti kiriman 20:00. Satu perusahaan dibatasi
    `MAX_SAMA_PERUSAHAAN` supaya satu kali kirim tidak diisi enam loker Canonical."""
    kelas = {"lokal": [], "dunia": [], "lain": [], "pindah": []}
    for r in rows:
        k = kelas_kirim(r)
        kelas["lokal" if k in ("REMOTE-ID", "ID-LOKAL") else
              "dunia" if k == "REMOTE-GLOBAL" else
              "pindah" if k == "LUAR-VISA" else "lain"].append(r)
    for g in kelas.values():
        g.sort(key=lambda r: (-(r["score"] or 0), -(r["posted_ts"] or r["first_seen"] or 0)))
    out, jumlah = [], {}

    def geser(g):
        """Keluarkan kandidat teratas yang perusahaannya belum penuh di kali kirim ini."""
        for i, r in enumerate(g):
            nama = clean(r["company"]).lower()
            if jumlah.get(nama, 0) < MAX_SAMA_PERUSAHAAN:
                return g.pop(i), nama
        return None, ""

    while len(out) < target:
        ada = False
        for nama_bagian in ("lokal", "dunia"):
            r, nama = geser(kelas[nama_bagian])
            if r:
                out.append(r)
                jumlah[nama] = jumlah.get(nama, 0) + 1
                ada = True
                if len(out) >= target:
                    break
        if not ada or len(out) >= target:
            break
    for r in kelas["lain"] + kelas["pindah"][:max(0, max_asing)]:
        if len(out) >= target:
            break
        nama = clean(r["company"]).lower()
        if jumlah.get(nama, 0) >= MAX_SAMA_PERUSAHAAN:
            continue
        out.append(r)
        jumlah[nama] = jumlah.get(nama, 0) + 1
    return out


def pick(conn, args, limit_override=None):
    raw_jids = str(getattr(args, "jids", "") or "").strip()
    if raw_jids:
        non_test = prod_jids(raw_jids)
        if non_test:
            ph = ",".join("?" * len(non_test))
            sql = (f"SELECT * FROM listings WHERE key NOT IN "
                   f"(SELECT key FROM shared_groups WHERE jid IN ({ph}) GROUP BY key HAVING COUNT(DISTINCT jid) >= ?)")
            par = list(non_test) + [len(non_test)]
        else:
            # Hanya grup Mode Test yang dicentang -> semua loker boleh dipakai untuk tes
            sql = "SELECT * FROM listings WHERE 1=1"
            par = []
    else:
        non_test = prod_jids()
        if non_test:
            ph = ",".join("?" * len(non_test))
            sql = (f"SELECT * FROM listings WHERE key NOT IN "
                   f"(SELECT key FROM shared_groups WHERE jid IN ({ph}) GROUP BY key HAVING COUNT(DISTINCT jid) >= ?)")
            par = list(non_test) + [len(non_test)]
        else:
            sql = "SELECT * FROM listings WHERE shared_ts IS NULL"
            par = []
    qraw = (args.query or "").strip().lower()
    if qraw:
        terms = [t.strip() for t in qraw.split(",") if t.strip()]
        if terms:
            clauses = []
            for t in terms:
                clauses.append("(LOWER(title) LIKE ? OR LOWER(company) LIKE ? OR LOWER(location) LIKE ?)")
                par += [f"%{t}%"] * 3
            sql += " AND (" + " OR ".join(clauses) + ")"
    srcs = [s.strip().lower() for s in str(getattr(args, "sources", "") or "").split(",") if s.strip()]
    if srcs:
        sql += " AND source IN (" + ",".join("?" * len(srcs)) + ")"
        par += srcs
    # Sumber yang tidak boleh dikirim atas namanya sendiri: WWR menulis "Anywhere in the World"
    # seen dari papan dan URL apply-nya baru disisipkan JavaScript, jadi yang terkirim harus
    # loker yang sudah ketemu halaman karir/ATS aslinya (direct_url diisi oleh `verify`).
    wajib = [s for s in WAJIB_KONFIRMASI if not srcs or s in srcs]
    if wajib:
        ph = ",".join("?" * len(wajib))
        sql += f" AND NOT (LOWER(source) IN ({ph}) AND COALESCE(direct_url,'')='')"
        par += wajib
    if args.min_score:
        sql += " AND score >= ?"
        par.append(args.min_score)
    if args.max_age_h:
        # posted_ts kosong = papan yang tidak pernah mengirim tanggal (Jobicy, sebagian halaman
        # karir). Buang barisnya karena umur tidak diketahui = kehilangan loker remote tanpa
        # pernah menunjukkannya sekali pun; penanda TANGGAL-TIDAK-JELAS sudah ada untuk pembeli.
        sql += " AND (posted_ts IS NULL OR posted_ts > ?)"
        par.append(int(now_utc().timestamp()) - args.max_age_h * 3600)
    if getattr(args, "remote_only", False):
        sql += " AND (LOWER(arrangement) LIKE '%remote%' OR LOWER(title) LIKE '%remote%' OR LOWER(location) LIKE '%remote%' OR LOWER(location) LIKE '%worldwide%' OR LOWER(location) LIKE '%anywhere%')"
    target = limit_override if limit_override is not None else args.limit
    max_asing = getattr(args, "max_asing", MAX_ASING_DEFAULT)
    order = " ORDER BY score DESC, COALESCE(posted_ts, first_seen, 0) DESC"
    if max_asing is None:
        return conn.execute(sql + order + " LIMIT ?", list(par) + [target]).fetchall()[:target]
    # Kelas diambil terpisah-pisah. Kalau cuma membaca beberapa baris teratas menurut skor, loker
    # remote dunia yang skornya di bawah tumpukan loker lokal tidak ikut terkumpul -- persis
    # seperti sekarang, di mana loker remote tidak pernah muncul di grup.
    kelas = [
        ("(flags LIKE '%REMOTE-ID%' OR flags LIKE '%ID-LOKAL%')", target * 5),
        ("flags LIKE '%REMOTE-GLOBAL%'", target * 5),
        ("flags LIKE '%LUAR-VISA%'", target * 3),
        ("COALESCE(flags,'') NOT LIKE '%REMOTE-ID%' AND COALESCE(flags,'') NOT LIKE '%ID-LOKAL%' "
         "AND COALESCE(flags,'') NOT LIKE '%REMOTE-GLOBAL%' AND COALESCE(flags,'') NOT LIKE '%LUAR-VISA%'",
         target * 5),
    ]
    kandidat = []
    for saring, banyak in kelas:
        if banyak <= 0:
            continue
        kandidat += conn.execute(f"{sql} AND {saring}{order} LIMIT ?", list(par) + [banyak]).fetchall()
    return utamakan_remote(kandidat, target, max_asing)


def cmd_wa(conn, args):
    rows = pick(conn, args)
    if not rows:
        print("Tidak ada loker baru yang lolos filter. Coba `pull` lagi atau perlonggar --query.")
        return
    for i, r in enumerate(rows, 1):
        neg = [f for f in (r["flags"] or "").split(",") if f and f not in POSITIVE]
        print(f"--- {i}. skor {r['score']} [{r['source']}]{' ⚠️ ' + ','.join(neg) if neg else ''}")
        print("```")
        print(block(r))
        print("```")
    if args.mark:
        mark_keys(conn, [r["key"] for r in rows])
        print(f"\n({len(rows)} ditandai sudah dishare)", file=sys.stderr)


def mark_keys(conn, keys, shared=True, jids=None):
    ts = int(now_utc().timestamp())
    all_prod = prod_jids()
    if jids is not None:
        targets = prod_jids(jids)
        if not targets:
            # Mode Test (sandbox): jangan tandai terkirim supaya stok grup utama tetap utuh
            return 0
        for k in keys:
            if shared:
                for j in targets:
                    conn.execute("INSERT OR REPLACE INTO shared_groups(key, jid, ts) VALUES(?,?,?)", (k, j, ts))
                # Sinkronkan shared_ts jika semua grup utama sudah kebagian
                if all_prod:
                    ph = ",".join("?" * len(all_prod))
                    cnt = conn.execute(f"SELECT COUNT(DISTINCT jid) c FROM shared_groups WHERE key=? AND jid IN ({ph})",
                                       [k] + all_prod).fetchone()["c"]
                    if cnt >= len(all_prod):
                        conn.execute("UPDATE listings SET shared_ts=? WHERE key=?", (ts, k))
            else:
                for j in targets:
                    conn.execute("DELETE FROM shared_groups WHERE key=? AND jid=?", (k, j))
                conn.execute("UPDATE listings SET shared_ts=NULL WHERE key=?", (k,))
        conn.commit()
        return len(keys)
    # Penandaan manual dari panel (Semua Loker / Tandai semua)
    val = ts if shared else None
    for k in keys:
        conn.execute("UPDATE listings SET shared_ts=? WHERE key=?", (val, k))
        if shared:
            for j in all_prod:
                conn.execute("INSERT OR REPLACE INTO shared_groups(key, jid, ts) VALUES(?,?,?)", (k, j, ts))
        else:
            conn.execute("DELETE FROM shared_groups WHERE key=?", (k,))
    conn.commit()
    return len(keys)


def cmd_queue(conn, args):
    do_verify = bool(getattr(args, "verify", False))
    if do_verify:
        raw_rows = pick(conn, args, limit_override=max(args.limit * 4, 15))
        rows = []
        for r in raw_rows:
            if len(rows) >= args.limit:
                break
            try:
                vr = verify_listing(conn, r)
            except Exception:
                vr = dict(r)
            if vr.get("_rejected"):
                print(f"  [dibuang cek web asli] {vr['company']} - {vr['title'][:40]} ({vr['_rejected']})")
                continue
            rows.append(vr)
    else:
        rows = [dict(r) for r in pick(conn, args)]
    path = os.path.join(os.path.dirname(DB), "out", "queue.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    payload = [{"key": r["key"], "score": r["score"], "title": r["title"], "company": r["company"],
                "flags": [f for f in (r["flags"] or "").split(",") if f and f not in POSITIVE],
                "direct_url": r.get("direct_url") or "", "career_url": r.get("career_url") or "",
                "company_web": r.get("company_web") or "",
                "text": block(r)} for r in rows]
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    print(f"{len(payload)} pesan antre di {path}")
    for m in payload:
        extra = f" | resmi: {m['direct_url'][:48]}" if m["direct_url"] else ""
        print(f"  skor {m['score']:>3} | {m['title'][:46]} | {m['company'][:22]}{extra}")
    for s in sorted(WAJIB_KONFIRMASI):
        n = conn.execute("SELECT COUNT(*) n FROM listings WHERE LOWER(source)=? AND COALESCE(direct_url,'')=''"
                         " AND shared_ts IS NULL", (s,)).fetchone()["n"]
        if n:
            print(f"  {n} loker {s} ditahan sampai ketemu halaman karir aslinya "
                  "(tekan Cek Karir Resmi, atau biarkan idle mengisinya)", file=sys.stderr)


def _queue_entry(r):
    return {
        "key": r["key"], "score": r["score"], "title": r["title"], "company": r["company"],
        "flags": [f for f in (r["flags"] or "").split(",") if f and f not in POSITIVE],
        "direct_url": r.get("direct_url") or "", "career_url": r.get("career_url") or "",
        "company_web": r.get("company_web") or "",
        "text": block(r),
    }


def topup_queue(conn, remove_keys=None):
    """Rolling conveyor-belt queue: buang loker yang sudah dikirim/terhapus lalu langsung isi gantinya dari DB sampai penuh."""
    qpath = os.path.join(os.path.dirname(DB), "out", "queue.json")
    os.makedirs(os.path.dirname(qpath), exist_ok=True)
    rm = set(remove_keys or ())
    cur = []
    if os.path.exists(qpath):
        try:
            cur = json.load(open(qpath, encoding="utf-8"))
        except Exception:
            cur = []
    cfg = app_conf()
    target_lim = max(1, min(50, int(cfg.get("limit") or 10)))
    # Pertahankan item yang belum dihapus & masih belum dishare di DB
    kept = []
    seen_k = set()
    if cur:
        ks = [x.get("key") for x in cur if x.get("key") and x.get("key") not in rm]
        if ks:
            ph = ",".join("?" * len(ks))
            alive = {
                r["key"]: dict(r)
                for r in conn.execute(f"SELECT * FROM listings WHERE key IN ({ph}) AND shared_ts IS NULL", ks)
            }
            for x in cur:
                k = x.get("key")
                if k in alive and k not in seen_k:
                    kept.append(_queue_entry(alive[k]))
                    seen_k.add(k)
    if len(kept) < target_lim:
        need = target_lim - len(kept)
        ns = argparse.Namespace(
            query=cfg.get("query") or "",
            min_score=int(cfg.get("minScore") or 0),
            max_age_h=int(cfg.get("maxAgeH") or 336),
            remote_only=bool(cfg.get("remoteOnly")),
            max_asing=int(cfg.get("maxForeignPerRun") if cfg.get("maxForeignPerRun") is not None else MAX_ASING_DEFAULT),
            sources=",".join(cfg.get("enabledSources") or []),
            jids=",".join(prod_jids(cfg=cfg)),
            limit=target_lim + len(seen_k) + 10,
        )
        for r in pick(conn, ns):
            if len(kept) >= target_lim:
                break
            rd = dict(r)
            if rd["key"] not in seen_k and rd["key"] not in rm:
                kept.append(_queue_entry(rd))
                seen_k.add(rd["key"])
    tmp = qpath + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(kept[:target_lim], f, ensure_ascii=False, indent=1)
    os.replace(tmp, qpath)
    return len(kept[:target_lim])


def cmd_mark(conn, args):
    keys = [k for k in re.split(r"[,\s]+", args.keys) if k]
    jids_arg = str(getattr(args, "jids", "") or "").strip()
    is_shared = not getattr(args, "unmark", False)
    n = mark_keys(conn, keys, shared=is_shared, jids=jids_arg if jids_arg else None)
    if jids_arg and n == 0:
        print(f"Mode Test (sandbox): {len(keys)} loker tidak ditandai terkirim — stok grup utama tetap utuh.")
        return
    if is_shared and keys:
        topup_queue(conn, remove_keys=keys)
    left = conn.execute("SELECT COUNT(*) c FROM listings WHERE shared_ts IS NULL").fetchone()["c"]
    label = "dibatalkan tandanya" if getattr(args, "unmark", False) else "ditandai terkirim"
    print(f"{len(keys)} {label}. Sisa belum dishare: {left}")


def cmd_pending(conn, args):
    keys = [k for k in re.split(r"[,\s]+", args.keys or "") if k]
    if not keys:
        print("[]")
        return
    ph = ",".join("?" * len(keys))
    jids_arg = str(getattr(args, "jids", "") or "").strip()
    if jids_arg:
        non_test = prod_jids(jids_arg)
        if not non_test:
            # Mode Test: semua loker yang ada di DB tetap boleh dikirim ulang untuk tes
            rows = conn.execute(f"SELECT key FROM listings WHERE key IN ({ph})", keys).fetchall()
            alive = {r["key"] for r in rows}
            print(json.dumps([k for k in keys if k in alive]))
            return
        jph = ",".join("?" * len(non_test))
        rows = conn.execute(
            f"SELECT key FROM listings WHERE key IN ({ph}) AND key NOT IN "
            f"(SELECT key FROM shared_groups WHERE jid IN ({jph}) GROUP BY key HAVING COUNT(DISTINCT jid) >= ?)",
            keys + non_test + [len(non_test)],
        ).fetchall()
        alive = {r["key"] for r in rows}
        print(json.dumps([k for k in keys if k in alive]))
        return
    non_test = prod_jids()
    if non_test:
        jph = ",".join("?" * len(non_test))
        rows = conn.execute(
            f"SELECT key FROM listings WHERE key IN ({ph}) AND key NOT IN "
            f"(SELECT key FROM shared_groups WHERE jid IN ({jph}) GROUP BY key HAVING COUNT(DISTINCT jid) >= ?)",
            keys + non_test + [len(non_test)],
        ).fetchall()
    else:
        rows = conn.execute(f"SELECT key FROM listings WHERE key IN ({ph}) AND shared_ts IS NULL", keys).fetchall()
    alive = {r["key"] for r in rows}
    print(json.dumps([k for k in keys if k in alive]))


def cmd_stats(conn, args):
    tot = conn.execute("SELECT COUNT(*) c, SUM(shared_ts IS NULL) u FROM listings").fetchone()
    print(f"total {tot['c'] or 0} loker tersimpan, {tot['u'] or 0} belum dishare")
    for r in conn.execute("SELECT source, COUNT(*) c, MAX(datetime(last_seen,'unixepoch')) latest FROM listings GROUP BY source ORDER BY c DESC"):
        print(f"  {r['source']:<12} {r['c']:>5}  terakhir: {r['latest']}")
    for r in conn.execute("SELECT flags, COUNT(*) c FROM listings WHERE flags<>'' GROUP BY flags ORDER BY c DESC LIMIT 8"):
        print(f"  flag {r['flags']}: {r['c']}")


# ---------------- perintah teks bebas: "@bot tolong share loker frontend dari linkedin" ----------------

SRC_ALIAS = {
    "company": ("company", "perusahaan", "karir", "resmi", "langsung"),
    "himalayas": ("himalayas", "himalaya"),
    "wwr": ("wwr", "weworkremotely", "we work remotely"),
    "linkedin": ("linkedin", "linked in", "li "),
    "linkedin_sea": ("linkedinasia", "linkedin-asia", "asia", "singapura", "jepang", "thailand", "vietnam"),
    "kalibrr_sea": ("kalibrrasia", "kalibrr-asia", "filipina", "philippines"),
    "jobstreet": ("jobstreet", "job street", "jobster"),
    "arbeitnow": ("arbeitnow", "arbeit now"),
    "remoteok": ("remoteok", "remote ok"),
    "remotive": ("remotive",),
    "hiringcafe": ("hiringcafe", "hiring cafe"),
    "workingnomads": ("workingnomads", "working nomads"),
    "hn": ("hn", "hackernews", "hacker news"),
    "pythonjobs": ("pythonjobs", "python.org", "python board"),
    "jobicy": ("jobicy",),
    "jobstreet_sea": ("jobstreet_sea", "jobstreet sg", "jobstreet my", "singapura", "malaysia"),
    "indeed": ("indeed", "id.indeed", "in deed"),
    "kalibrr": ("kalibrr", "kalibb", "kalibr"),
    "cake": ("cake", "cakeme", "cake.me"),
    "ycombinator": ("ycombinator", "yc", "y combinator", "workatastartup", "work at a startup"),
    "glints": ("glints", "glint"),
    "glassdoor": ("glassdoor", "glass door"),
    "nodeflair": ("nodeflair", "node flair"),
    "wellfound": ("wellfound", "well found", "angellist", "angel list"),
    "techinasia": ("techinasia", "tech in asia", "tia"),
}
SRC_LABEL = {
    "company": "Karir Perusahaan", "himalayas": "Himalayas", "wwr": "WeWorkRemotely",
    "linkedin": "LinkedIn", "linkedin_sea": "LinkedIn Asia", "jobstreet": "JobStreet", "jobstreet_sea": "JobStreet SG/MY",
    "jobicy": "Jobicy", "arbeitnow": "Arbeitnow",
    "remoteok": "RemoteOK", "remotive": "Remotive", "hiringcafe": "HiringCafe",
    "workingnomads": "Working Nomads", "hn": "Hacker News", "pythonjobs": "Python Jobs",
    "indeed": "Indeed", "kalibrr": "Kalibrr", "kalibrr_sea": "Kalibrr SEA", "cake": "Cake",
    "ycombinator": "Y Combinator", "wellfound": "Wellfound", "glassdoor": "Glassdoor",
    "nodeflair": "NodeFlair", "techinasia": "Tech in Asia", "glints": "Glints",
}
ROLES = {
    "frontend": {"detect": ("frontend", "front end", "front-end", "web dev", "web developer"),
                 "find": ("frontend", "front end", "front-end", "react", "vue", "angular", "next.js", "nextjs", "web developer", "web dev")},
    "backend": {"detect": ("backend", "back end", "back-end", "server side", "api developer"),
                "find": ("backend", "back end", "back-end", "golang", "laravel", "node.js", "nodejs", "python", "django", "fastapi", "java", "spring", "php", "ruby", ".net", "dotnet")},
    "mobile": {"detect": ("mobile", "mobile dev", "mobile developer", "mobile engineer"),
               "find": ("mobile", "android", "ios", "flutter", "react native", "swift", "kotlin")},
    "data": {"detect": ("data", "analytics", "analyst", "scientist", "machine learning", "bigquery"),
             "find": ("data engineer", "data analyst", "data scientist", "analytics", "machine learning", "ai engineer", "bigquery", "ml engineer")},
    "devops": {"detect": ("devops", "sre", "cloud", "infra", "infrastructure", "platform engineer"),
               "find": ("devops", "sre", "cloud engineer", "infrastructure", "kubernetes", "platform engineer", "site reliability", "aws")},
    "design": {"detect": ("ui/ux", "ui ux", "ui / ux", "ux/ui", "desain", "desainer", "designer"),
               "find": ("ui/ux", "ui ux", "ui / ux", "ux/ui", "ui designer", "ux designer", "product designer",
                        "web designer", "visual designer", "graphic designer", "desainer grafis", "desainer ui", "desainer ux", "brand designer")},
    "qa": {"detect": ("qa", "quality assurance", "tester", "test engineer", "qc"),
           "find": ("qa", "quality assurance", "tester", "test engineer", "automation test", "manual test")},
    "fullstack": {"detect": ("fullstack", "full stack", "full-stack"),
                  "find": ("fullstack", "full stack", "full-stack")},
}
# Frasa & skill spesifik yang HARUS dipertahankan persis (jangan dilebur ke kategori umum ROLES)
SPECIFIC_PHRASES = (
    "pre-sales", "pre sales", "presales", "sales engineer", "solutions engineer", "solution engineer",
    "solutions architect", "solution architect", "technical consultant",
    "product designer", "ui/ux designer", "ui ux designer", "ux designer", "ui designer",
    "graphic designer", "web designer", "visual designer", "brand designer", "motion designer",
    "react native", "data engineer", "data analyst", "data scientist", "machine learning",
    "ai engineer", "ml engineer", "product manager", "project manager", "scrum master",
    "business analyst", "system analyst", "digital marketing", "social media", "content writer",
    "customer service", "customer support", "human resource", "talent acquisition",
    "cyber security", "cybersecurity", "network engineer", "database administrator",
)
SPECIFIC_SKILLS = (
    "flutter", "dart", "android", "ios", "swift", "kotlin",
    "react", "reactjs", "vue", "vuejs", "angular", "nextjs", "nuxt", "svelte", "typescript", "javascript",
    "golang", "laravel", "php", "python", "django", "fastapi", "nodejs", "nestjs", "express",
    "java", "springboot", "spring", "dotnet", "rust", "ruby", "rails", "elixir", "scala",
    "kubernetes", "docker", "terraform", "aws", "gcp", "azure",
    "figma", "ui/ux", "ui ux", "sap", "odoo", "salesforce", "wordpress", "shopify", "unity", "unreal",
    "seo", "copywriter", "accounting", "akuntansi", "finance", "sales", "marketing", "recruiter", "hrd",
)
NON_DIGITAL_DESIGN_RE = re.compile(
    r"\b(mechanical|hardware|semiconductor|vacuum|electrical|electronics|pcb|ic design|asic|fpga|"
    r"cad|autocad|solidworks|civil|structural|architectural|architect|interior|landscape|fashion|"
    r"textile|apparel|furniture|packaging|industrial|lighting|hvac|piping|automotive|aerospace|rf|analog)\b", re.I,
)
ROLE_LABEL = {"frontend": "frontend", "backend": "backend", "mobile": "mobile", "data": "data",
              "devops": "devops", "design": "UI/UX & desain", "qa": "QA", "fullstack": "fullstack"}
CITIES = ("jakarta", "bandung", "surabaya", "medan", "semarang", "denpasar", "bali", "yogyakarta", "jogja",
          "bekasi", "depok", "tangerang", "bogor", "malang", "makassar", "batam", "palembang",
          "pekanbaru", "solo", "surakarta", "cikarang", "karawang", "cirebon", "serang", "banten",
          "blitar", "kediri", "tulungagung", "nganjuk", "trenggalek", "sidoarjo", "gresik", "mojokerto",
          "pasuruan", "probolinggo", "jember", "banyuwangi", "madiun", "ponorogo", "lamongan", "tuban", "batu",
          "salatiga", "magelang", "purwokerto", "tegal", "pekalongan", "kudus", "klaten", "boyolali",
          "balikpapan", "samarinda", "banjarmasin", "pontianak", "manado", "padang", "lampung", "jambi", "aceh", "lombok",
          "jawa barat", "jawa tengah", "jawa timur", "kalimantan", "sulawesi", "sumatera")
NUM = {"satu": 1, "dua": 2, "tiga": 3, "empat": 4, "lima": 5, "sebuah": 1}
DIREK = ("selatan", "utara", "barat", "timur", "pusat", "sentral")
STOP = set(("tolong tulung tolongin tolonglah bantu bantuin minta kasih kasihin kirim kirimin kirimkan share sharein bagi bagiin bagikan "
            "berikan tampilkan lihatin cari cariin carikan nyari spill drop update updatein info inpo infoin infokan kabarin "
            "loker lowker lokere lokerne lowongan kerja kerjaan pekerjaan gawean job jobs "
            "dari untuk utk buat biar supaya biarlah di ke dengan dgn sama sm atau dan tapi karena kalau kalo klo jadi jd "
            "yang yg ada dong ngga nggak gak ga ya yah nih sih kok tuh deh dok aja saja ae wae bae doang lah lho loh kan kah "
            "bisa dapat dapet lagi juga mau ingin pengen pengin perlu harus sudah udah wes wis belum masih baru terkini sekarang skrg "
            "paling lebih sangat banget beberapa banyak sedikit semua kabeh tiap setiap sekitar "
            "halo hi hai hey assalamualaikum salam bro bang mas mbak min bos cuy gan sis kak om pak bu rek kang cak lur dulur sam "
            "nggeh nggih monggo misan pisan sek sik sing ono opo piye ndang kene mene tak dudohne ngge nggo gapopo gapapa gpp cocok pengalaman tahun thn "
            "coba cek liat lihat yuk yok gas gass gaskeun skuy pls please plis makasih makasi thanks thx suwun "
            "bagus mantap keren oke ok sip siap wkwk haha hehe "
            "bot admin apa gimana mana ini itu tidak bukan remote wfh onsite wfo hybrid hibrid offline rumah gaji salary dibuka minggu bulan hari sebulan terbaru terupdate posisi sistem").split())
DEFAULT_FIND = ("developer", "programmer", "engineer", "software")
FRESH_H = {"hari": 72, "hari ini": 72, "terbaru": 72, "minggu": 168, "minggu ini": 168,
           "bulan": 720, "bulan ini": 720}


# ---------------------------------------------------------------- otak AI (Gemini)


def ai_conf():
    c = dict(AI_DEFAULT)
    try:
        c.update(json.load(open(CONF, encoding="utf-8")).get("ai") or {})
    except Exception:
        pass
    return c


def ai_key_file():
    try:
        return open(KEYFILE, encoding="utf-8").read().strip()
    except Exception:
        return ""


def ai_key():
    """Kunci dari ai.key atau env. Tidak pernah masuk config, log, database, URL, atau balasan."""
    return (os.environ.get("GEMINI_API_KEY") or "").strip() or ai_key_file()


def ai_key_where():
    if (os.environ.get("GEMINI_API_KEY") or "").strip():
        return "env"
    return "file" if ai_key_file() else "kosong"


def ai_key_set(val):
    """Kunci ditulis hanya ke ai.key (chmod 600). Isinya tidak dikembalikan ke pemanggil."""
    v = str(val or "").strip().strip("\"'")
    v = re.sub(r"^(?:bearer|api[_-]?key|key)\s*[:=]\s*", "", v, flags=re.I)
    v = re.sub(r"\s", "", v)
    if v.startswith("models/"):
        v = v[7:]
    if len(v) < 10:
        return False, "kunci terlalu pendek (" + str(len(v)) + " karakter), kemungkinan tertinggal"
    if not re.fullmatch(r"[A-Za-z0-9_\-:.=]{10,300}", v):
        return False, "kunci punya karakter aneh (spasi, tanda baca, atau baris baru) yang tidak dipakai Google"
    fd = os.open(KEYFILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(v)
    os.chmod(KEYFILE, 0o600)
    return True, "kunci disimpan (" + str(len(v)) + " karakter)"


def ai_key_drop():
    try:
        os.remove(KEYFILE)
    except FileNotFoundError:
        return True, "tidak ada file kunci"
    except Exception as ex:
        return False, type(ex).__name__
    return True, "kunci dihapus dari ai.key"


def ai_gen(model, prompt, gc, cfg, key, tools=None):
    """Panggil satu model. Kalau dia menolak setelan berpikir (http 400), ulangi tanpa setelan itu."""
    def body(g):
        b = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": g}
        if tools:
            b["tools"] = tools
        return b
    try:
        return ai_http(model + ":generateContent", body(gc), cfg, key)
    except urllib.error.HTTPError as e:
        if e.code != 400 or "thinkingConfig" not in gc:
            raise
        return ai_http(model + ":generateContent",
                       body({k: v for k, v in gc.items() if k != "thinkingConfig"}), cfg, key)


ATS_SEARCH_OPS = (
    "site:boards.greenhouse.io OR site:job-boards.greenhouse.io OR site:jobs.ashbyhq.com OR "
    "site:jobs.lever.co OR site:myworkdayjobs.com OR site:jobs.smartrecruiters.com OR "
    "site:apply.workable.com OR site:bamboohr.com OR site:breezy.hr OR "
    "site:recruitee.com OR site:teamtailor.com"
)
PORTAL_HOSTS = (
    "linkedin.com", "jobstreet.com", "weworkremotely.com", "himalayas.app",
    "remoteok.com", "remotive.com", "arbeitnow.com", "glints.com", "kalibrr.com", "indeed.com",
    "cake.me", "workatastartup.com", "wellfound.com", "glassdoor.com", "nodeflair.com",
    "techinasia.com", "jobicy.com", "workingnomads.com",
)


def ai_reverse_find_ats(conn, r):
    """Reverse search pakai Gemini Google Search Grounding + operator ATS untuk menemukan perusahaan asli & halaman karir resminya."""
    cfg = ai_conf()
    key = ai_key()
    if not cfg.get("enabled") or not key:
        return None
    ts = int(now_utc().timestamp())
    conn.execute("DELETE FROM aicall WHERE ts < ?", (ts - 3600,))
    used = conn.execute("SELECT COUNT(*) c FROM aicall").fetchone()["c"]
    # Sisakan minimal 8 kuota/jam untuk balasan bot grup @pat pat
    if used >= max(1, int(cfg.get("maxCallsPerHour") or 40) - 8):
        return None
    title = clean(r.get("title") or "")
    company = clean(r.get("company") or "")
    loc = clean(r.get("location") or "")
    if not (title and company):
        return None
    prompt = (
        f"Lakukan reverse search untuk lowongan kerja berikut guna menemukan perusahaan asli dan halaman karir/ATS resminya.\n"
        f"Judul: {title}\nPerusahaan di portal: {company}\nLokasi di portal: {loc}\n"
        f"Gunakan Google Search Operators untuk mencari langsung di platform ATS ({ATS_SEARCH_OPS}) "
        f"atau halaman karir resmi perusahaan (mis. careers.*, jobs.*).\n"
        f"Jawab HANYA satu objek JSON dengan kolom:\n"
        f'- "company": nama perusahaan asli (string)\n'
        f'- "direct_url": URL halaman lowongan spesifik di ATS/karir resmi (https://..., JANGAN URL portal seperti LinkedIn/JobStreet/WWR/Indeed; kosongkan "" jika tidak ketemu)\n'
        f'- "career_url": URL halaman karir utama perusahaan (string, boleh "")\n'
        f'- "location": lokasi sebenarnya dari halaman resmi (string, boleh "")\n'
        f'- "arrangement": "Remote", "Hybrid", atau "Onsite" sesuai halaman resmi (string, boleh "")\n'
        f'- "id_ok": true jika terbuka untuk kandidat di Indonesia / remote global, false jika khusus US/UK/EU/negara lain saja\n'
    )
    gc = {"temperature": 0.1, "maxOutputTokens": 500}
    fast_cfg = dict(cfg, timeoutSec=12)
    j = None
    for model in ai_candidates(cfg, key, conn)[:2]:
        try:
            j = ai_gen(model, prompt, gc, fast_cfg, key, tools=[{"google_search": {}}])
            conn.execute("INSERT INTO aicall(ts,model) VALUES(?,?)", (ts, model))
            conn.commit()
            break
        except Exception:
            continue
    if not j:
        # Fallback tanpa kuota Gemini: cari langsung pakai operator ATS lewat DuckDuckGo Lite
        try:
            q_ats = f'"{company}" "{title[:40]}" ({ATS_SEARCH_OPS})'
            ddg_url = "https://lite.duckduckgo.com/lite/?q=" + urllib.parse.quote(q_ats)
            html_ddg = get_html(ddg_url, LI_UA)
            for m_u in re.finditer(r'https?://(?:boards\.greenhouse\.io|job-boards\.greenhouse\.io|jobs\.ashbyhq\.com|jobs\.lever\.co|[a-z0-9\-]+\.myworkdayjobs\.com|jobs\.smartrecruiters\.com|apply\.workable\.com|[a-z0-9\-]+\.breezy\.hr|[a-z0-9\-]+\.recruitee\.com|[a-z0-9\-]+\.teamtailor\.com)/[^\s"\'<>]+', html_ddg, re.I):
                u = unescape(m_u.group(0)).rstrip(".,);")
                if not any(h in host(u) for h in PORTAL_HOSTS):
                    return {"company": company, "direct_url": u, "career_url": "", "location": "", "arrangement": "", "id_ok": True}
        except Exception:
            pass
        return None
    cand = (j.get("candidates") or [{}])[0]
    parts = (cand.get("content") or {}).get("parts") or []
    txt = " ".join(str(p.get("text", "")) for p in parts).strip()
    d = json_slice(txt)
    if not isinstance(d, dict):
        return None
    direct = str(d.get("direct_url") or "").strip()
    career = str(d.get("career_url") or "").strip()
    if direct and (not direct.startswith("http") or any(h in host(direct) for h in PORTAL_HOSTS)):
        direct = ""
    if career and (not career.startswith("http") or any(h in host(career) for h in PORTAL_HOSTS)):
        career = ""
    arr = str(d.get("arrangement") or "").strip()
    if arr.lower() not in ("remote", "hybrid", "onsite", "on-site"):
        arr = ""
    elif arr.lower() == "on-site":
        arr = "Onsite"
    else:
        arr = arr.title()
    return {
        "company": clean(d.get("company") or ""),
        "direct_url": direct,
        "career_url": career,
        "location": clean(d.get("location") or ""),
        "arrangement": arr,
        "id_ok": d.get("id_ok"),
    }


def json_slice(txt):
    """JSON pertama dari jawaban model: tahan payung markdown dan jawaban yang kepotong di tengah."""
    s = str(txt or "")
    ambil = [(s.find(c), c, {"{": "}", "[": "]"}[c]) for c in "{[" if s.find(c) >= 0]
    for i, a, b in sorted(ambil):
        d = inq = esc = False
        potong = -1
        for k in range(i, len(s)):
            c = s[k]
            if inq:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    inq = False
                continue
            if c == '"':
                inq = True
            elif c == a:
                d += 1
            elif c == b:
                d -= 1
                if d == 0:
                    try:
                        return json.loads(s[i:k + 1])
                    except Exception:
                        break
            elif c == "," and d == 1:
                potong = k
        if potong > i:
            try:
                return json.loads(s[i:potong] + b)
            except Exception:
                pass
    return None


def ai_http(path, body, cfg, key):
    url = cfg["endpoint"].rstrip("/") + ("/" + path if path else "")
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json", "x-goog-api-key": key}
    with urllib.request.urlopen(urllib.request.Request(url, data=data, method="GET" if data is None else "POST",
                                                      headers=headers), timeout=float(cfg["timeoutSec"])) as r:
        return json.loads(r.read().decode())


def ai_models(cfg, key):
    ms, _ = ai_models_info(cfg, key)
    return ms


MODEL_SKIP = ("tts", "image", "transcribe", "computer-use", "robotics", "omni", "nano", "banana",
              "live", "audio", "video", "voice", "embedding", "aqa", "customtools")


def text_model(n):
    """Model teks murni: yang lain (suara, gambar, robotika) tidak cocok buat merangkai kalimat."""
    return not any(w in n.lower() for w in MODEL_SKIP)


def model_rank(n):
    """Urutan cadangan: flash dulu (murah & cepat), lalu lite, baru pro."""
    low = n.lower()
    for i, w in enumerate(("flash", "lite", "pro")):
        if w in low:
            return i
    return 3


def model_ver(n):
    p = re.findall(r"\d+", n)
    try:
        return float(p[0] + ("." + p[1] if len(p) > 1 else ""))
    except Exception:
        return 0.0


def model_sort(out):
    # Stabil sebelum preview, versi baru dulu, flash sebelum lite/pro.
    out.sort(key=lambda n: (1 if "preview" in n else 0, -model_ver(n), model_rank(n), n))
    return out


def ai_models_info(cfg, key):
    """Model teks yang benar-benar bisa dipakai kunci ini, plus alasan kalau kosong."""
    if not key:
        return [], "kunci belum diisi"
    try:
        j = ai_http("", None, cfg, key)
    except urllib.error.HTTPError as e:
        why = ""
        try:
            why = str((json.loads(e.read().decode()).get("error") or {}).get("message", ""))[:120]
        except Exception:
            pass
        return [], "http " + str(e.code) + " " + why
    except Exception as ex:
        return [], type(ex).__name__
    out = []
    for m in j.get("models") or []:
        n = str(m.get("name", "")).replace("models/", "")
        if "generateContent" not in (m.get("supportedGenerationMethods") or []):
            continue
        if not n.startswith("gemini") or not text_model(n):
            continue
        if n not in out:
            out.append(n)
    return model_sort(out), ("" if out else "kunci ini tidak punya model gemini untuk generateContent")


def ai_candidates(cfg, key, conn=None):
    """Model yang dicoba berurutan: pilihanmu, lalu yang terbukti hidup (tercepat dulu), sisanya (flash-lite dulu), yang terbukti mati paling akhir."""
    utama = str(cfg.get("model") or "").replace("models/", "").strip()
    now_ts = int(now_utc().timestamp())
    hasil = {}
    if conn is not None:
        try:
            rows = conn.execute("SELECT model,ms,ok,msg,ts FROM aiping WHERE ts>?",
                                (now_ts - 7 * 86400,)).fetchall()
            for r in sorted(rows, key=lambda r: r["ts"]):
                age = now_ts - int(r["ts"] or 0)
                ok = int(r["ok"] or 0)
                msg = str(r["msg"] or "").lower()
                if ok:
                    if age <= 48 * 3600:
                        hasil[r["model"]] = (1, int(r["ms"] or 0))
                else:
                    # 404 permanen -> 7 hari; 429 kuota -> 2 jam; 503/timeout sementara -> 3 menit saja
                    ttl = 7 * 86400 if "404" in msg else (7200 if "429" in msg else 180)
                    if age <= ttl:
                        hasil[r["model"]] = (0, int(r["ms"] or 0))
        except Exception:
            hasil = {}
    sehat, mati, buta = [], [], []
    for m in [str(x).replace("models/", "").strip() for x in (cfg.get("modelList") or [])]:
        if m not in hasil:
            buta.append(m)
        elif hasil[m][0]:
            sehat.append(m)
        else:
            mati.append(m)
    sehat.sort(key=lambda m: hasil[m][1])
    buta.sort(key=lambda m: (0 if "flash-lite" in m else (1 if "flash" in m else 2)))
    pilih = [utama] if utama and hasil.get(utama, (1, 0))[0] else []
    out = []
    for m in pilih + sehat + buta + mati + ([] if pilih else [utama]):
        if m and m not in out:
            out.append(m)
    if len(out) < 2:
        out += [m for m in ai_models(cfg, key)[:5] if m not in out]
    return out[:5] or ["gemini-3.1-flash-lite"]


PING_TANYA = ("Pesan dari grup lowongan kerja Indonesia. Pahami maksudnya, jawab JSON saja tanpa penjelasan.\n"
              "Isi kolom seperlunya, yang tidak disebut biarkan kosong: sources, roles, cities, terms, remote, salary, limit, fresh.\n"
              "Yang dikenal bot - sumber: jobstreet,indeed,kalibrr,cake,glints,linkedin,ycombinator,karirhub | "
              "peran: frontend,backend,data | kota: jakarta,bandung. "
              "Sisanya masuk terms. Pesan: tolong share loker frontend terbaru dari jobstreet di jakarta, 5 saja")


def ai_ping(conn, model, cfg, key):
    """Satu panggilan seukuran kalimat asli buat cek model hidup dan seberapa cepat. Tidak memakan batas panggilan balasan."""
    gc = {"temperature": 0.2, "maxOutputTokens": 500, "responseMimeType": "application/json",
          "thinkingConfig": {"thinkingLevel": "minimal"}}
    t0 = time.time()
    try:
        j = ai_gen(model, PING_TANYA, gc, cfg, key)
    except urllib.error.HTTPError as e:
        why = ""
        try:
            why = str((json.loads(e.read().decode()).get("error") or {}).get("message", ""))[:80]
        except Exception:
            pass
        ms, ok, msg = int((time.time() - t0) * 1000), 0, "http " + str(e.code) + " " + why
    except Exception as ex:
        ms, ok, msg = int((time.time() - t0) * 1000), 0, type(ex).__name__
    else:
        ms = int((time.time() - t0) * 1000)
        cand = (j.get("candidates") or [{}])[0]
        parts = (cand.get("content") or {}).get("parts") or []
        txt = " ".join(str(p.get("text", "")) for p in parts).strip()
        fin = cand.get("finishReason") or ""
        ok, msg = (1, txt[:20]) if txt else (0, "jawaban kosong" + (" (" + fin + ")" if fin else ""))
    conn.execute("INSERT OR REPLACE INTO aiping(model,ms,ok,msg,ts) VALUES(?,?,?,?,?)",
                 (model, ms, int(ok), msg, int(now_utc().timestamp())))
    conn.commit()
    return {"model": model, "ms": ms, "ok": int(ok), "pesan": msg}


def ai_ping_some(conn, n=8):
    """Ping model teks teratas sampai n. Punya jatah sendiri supaya diagnosa tidak membungkam bot."""
    cfg, key = ai_conf(), ai_key()
    if not key:
        return [], "kunci belum diisi"
    batas = max(8, int(cfg["maxCallsPerHour"]) // 2)
    dipakai = conn.execute("SELECT COUNT(*) c FROM aiping WHERE ts>?", (int(now_utc().timestamp()) - 3600,)).fetchone()["c"]
    if dipakai >= batas:
        return [], "sudah " + str(dipakai) + " uji kecepatan jam ini, tunggu sebentar"
    out = []
    daftar = ai_models(cfg, key)
    diuji = {r["model"]: r["ts"] for r in conn.execute("SELECT model, ts FROM aiping")}
    terbaru = {r["model"]: (r["ok"], r["msg"]) for r in conn.execute(
        "SELECT model, ok, msg FROM aiping ORDER BY ts")}
    mati = {m for m, (ok, msg) in terbaru.items() if not ok and str(msg).startswith("http 404")}
    urut = [m for _, _, m in sorted((diuji.get(m, 0), i, m) for i, m in enumerate(daftar) if m not in mati)]
    for m in urut[:max(0, min(n, batas - dipakai))]:
        out.append(ai_ping(conn, m, cfg, key))
    return out, ""


def ai_ping_last(conn, jam=24):
    rows = conn.execute("SELECT model,ms,ok,msg,ts FROM aiping WHERE ts>? ORDER BY ok DESC, ms",
                        (int(now_utc().timestamp()) - jam * 3600,)).fetchall()
    return [{"model": r["model"], "ms": r["ms"], "ok": r["ok"], "pesan": r["msg"], "ts": r["ts"]} for r in rows]


def ai_text(conn, prompt, want_json=False, max_out=400, budget_sec=8.0, max_tries=2, per_call_sec=5):
    """Satu panggilan Gemini dengan batas waktu ketat agar balasan grup tidak pernah menggantung."""
    cfg = ai_conf()
    if not cfg["enabled"]:
        return "", "AI dimatikan di pengaturan"
    key = ai_key()
    if not key:
        return "", "kunci Gemini belum diisi"
    ts = int(now_utc().timestamp())
    cut = ts - 3600
    conn.execute("DELETE FROM aicall WHERE ts < ?", (cut,))
    used = conn.execute("SELECT COUNT(*) c FROM aicall").fetchone()["c"]
    if used >= int(cfg["maxCallsPerHour"]):
        return "", "batas " + str(cfg["maxCallsPerHour"]) + " panggilan/jam tercapai"
    deadline = time.time() + float(budget_sec)
    gc = {"temperature": 0.2 if want_json else 0.9, "maxOutputTokens": int(max_out),
          "thinkingConfig": {"thinkingLevel": "minimal"}}
    if want_json:
        gc["responseMimeType"] = "application/json"
    last = "tidak ada model yang bisa dicoba"
    for model in ai_candidates(cfg, key, conn)[:max(1, int(max_tries))]:
        rem = deadline - time.time()
        if rem < 1.8:
            last = "waktu AI habis (" + last + ")"
            break
        if used >= int(cfg["maxCallsPerHour"]):
            return "", "batas " + str(cfg["maxCallsPerHour"]) + " panggilan/jam tercapai"
        cap_sec = max(5, int(per_call_sec or 5))
        fast_cfg = dict(cfg, timeoutSec=min(max(int(cfg.get("timeoutSec") or 5), cap_sec), cap_sec, max(2, int(rem))))
        t0 = time.time()
        try:
            j = ai_gen(model, prompt, gc, fast_cfg, key)
        except urllib.error.HTTPError as e:
            why = ""
            try:
                why = str((json.loads(e.read().decode()).get("error") or {}).get("message", ""))[:120]
            except Exception:
                pass
            last = "http " + str(e.code) + " " + why + " (" + model + ")"
            if e.code in (404, 429, 500, 502, 503):
                if e.code in (404, 429, 503):
                    conn.execute("INSERT OR REPLACE INTO aiping(model,ms,ok,msg,ts) VALUES(?,?,?,?,?)",
                                 (model, 0, 0, "http " + str(e.code) + " " + why[:60], ts))
                    conn.commit()
                continue
            return "", last
        except (TimeoutError, OSError, urllib.error.URLError) as ex:
            last = type(ex).__name__ + " (" + model + ")"
            conn.execute("INSERT OR REPLACE INTO aiping(model,ms,ok,msg,ts) VALUES(?,?,?,?,?)",
                         (model, int((time.time() - t0) * 1000), 0, "timeout " + type(ex).__name__, ts))
            conn.commit()
            continue
        except Exception as ex:
            return "", type(ex).__name__ + " (" + model + ")"
        cand = (j.get("candidates") or [{}])[0]
        parts = (cand.get("content") or {}).get("parts") or []
        txt = " ".join(str(p.get("text", "")) for p in parts).strip()
        if txt:
            conn.execute("INSERT INTO aicall(ts) VALUES(?)", (ts,))
            conn.execute("INSERT OR REPLACE INTO aiping(model,ms,ok,msg,ts) VALUES(?,?,?,?,?)",
                         (model, int((time.time() - t0) * 1000), 1, "ok", ts))
            conn.commit()
            return txt, ""
        last = "jawaban kosong (" + model + ")" + (" " + str(cand.get("finishReason")) if cand.get("finishReason") else "")
    return "", last


def word_ok(w):
    w = str(w or "").strip().lower()
    if not re.fullmatch(r"[a-z][a-z0-9+#. -]{2,39}", w):
        return False
    if w in STOP or w in CITIES:
        return False
    toks = [t for t in re.split(r"[\s-]+", w) if t]
    if not toks:
        return False
    # Tolak kalimat percakapan panjang yang nyasar ke terms (mis. "tulung share loker e")
    if len(toks) > 3:
        return False
    if all(t in STOP or len(t) <= 1 for t in toks):
        return False
    if len(toks) >= 2 and any(t in ("loker", "lowongan", "share", "tolong", "tulung", "cari", "kirim", "minta") for t in toks):
        return False
    return True


def truthy(v):
    return v is True or (isinstance(v, str) and v.strip().lower() in ("true", "ya", "1", "iyes")) or (isinstance(v, (int, float)) and v == 1)


def clean_intent(d):
    """Cuma pembatas aman (angka waras, string bersih), bukan penyaring makna: yang tidak dikenal bot jadi kata kunci."""
    out = {"roles": [], "sources": [], "cities": [], "terms": [], "remote": False, "onsite": False, "salary": False,
           "free": "", "limit": 0, "max_age_h": 0, "chat": False, "chat_reply": ""}
    if isinstance(d, list) and d and isinstance(d[0], dict):
        d = d[0]
    if not isinstance(d, dict):
        return out

    def words(v):
        if isinstance(v, str):
            v = [x.strip() for x in re.split(r"[,;/]+", v) if x.strip()]
        elif not isinstance(v, list):
            v = [] if v in (None, "", False) else [v]
        return [re.sub(r"\s+", " ", str(x)).lower().strip() for x in v if str(x).strip()]

    spec_set = set(SPECIFIC_PHRASES) | set(SPECIFIC_SKILLS)
    for x in words(d.get("sources")):
        hit = next((name for name, al in SRC_ALIAS.items()
                    if x == name or any(x == a.strip() or (len(a.strip()) >= 4 and a.strip() in x) for a in al)), None)
        if hit and hit not in out["sources"]:
            out["sources"].append(hit)
    for x in words(d.get("terms")):
        if word_ok(x) and x not in out["terms"]:
            out["terms"].append(x)
    for x in words(d.get("roles")):
        if x in spec_set:
            if word_ok(x) and x not in out["terms"]:
                out["terms"].append(x)
            continue
        hit = next((name for name, spec in ROLES.items() if x == name or x in spec["detect"]), None)
        if hit:
            if hit not in out["roles"]:
                out["roles"].append(hit)
        elif word_ok(x) and x not in out["terms"]:
            out["terms"].append(x)
    for x in words(d.get("cities")):
        x = re.sub(r"\s+", " ", x).strip()
        if x.endswith("an") and x[:-2] in CITIES:
            x = x[:-2]
        if x == "jogja":
            x = "yogyakarta"
        p = x.split()
        valid_city = (
            x in CITIES
            or (len(p) == 2 and p[0] in CITIES and p[1] in DIREK)
            or (re.fullmatch(r"[a-z][a-z\s]{2,26}", x) and x not in STOP and x not in ROLES and x not in ("indonesia", "indo", "remote", "onsite", "hybrid"))
        )
        if valid_city and x not in out["cities"]:
            out["cities"].append(x)
    out["remote"] = truthy(d.get("remote"))
    out["onsite"] = truthy(d.get("onsite"))
    out["salary"] = truthy(d.get("salary"))
    out["chat"] = truthy(d.get("chat"))
    if out["chat"] and d.get("chat_reply"):
        out["chat_reply"] = clean(str(d.get("chat_reply")))[:320]
    try:
        out["limit"] = max(1, min(5, int(d.get("limit"))))
    except Exception:
        pass
    f = str(d.get("fresh") or "").lower().strip()
    if f in FRESH_H:
        out["max_age_h"] = FRESH_H[f]
    elif re.fullmatch(r"\d{1,3}", f):
        out["max_age_h"] = max(12, min(2160, int(f) * 24))
    else:
        for w, h in FRESH_H.items():
            if w in f:
                out["max_age_h"] = h
                break
    out["terms"] = out["terms"][:8]
    return out


def intent_prompt(text):
    st = style_hint()
    is_jawa = bool(re.search(r"\b(jawa|suroboyo|blitar|jatim|ngoko)\b", st, re.I))
    contoh = (
        " (patokan nada: 'lowongan tanpa seleksi' -> 'sampean due wong jero a?'; 'loker gaji 100jt kerja 1 jam sehari' -> 'dadi wapres trus mundur ae mas')"
        if is_jawa else
        " (WAJIB 100% masuk karakter & pakai kosakata/slang khas '" + st + "' meskipun pesan pengirim pakai bahasa Jawa/Indo — JANGAN terpancing membalas pakai bahasa Jawa jika persona '" + st + "' bukan Jawa!)"
    )
    return ("Pesan dari grup lowongan kerja IT Indonesia (bisa Indonesia santai, Jawa, Sunda, Inggris, atau candaan). "
            "Pahami maksudnya, jawab satu objek JSON saja tanpa penjelasan.\n"
            "Kolom: chat, chat_reply, sources, roles, cities, terms, remote, onsite, salary, limit, fresh.\n"
            "Yang dikenal bot - sumber: " + ",".join(SRC_ALIAS) + " | peran umum: " + ",".join(ROLES) + " | kota: " +
            ",".join(CITIES[:12]) + ".\n"
            "ATURAN PENTING:\n"
            "- Jika pesan JELAS BERCANDA, ngobrol random, sapaan/ucapan terima kasih saja, atau permintaan loker mustahil/tidak serius -> isi chat=true dan chat_reply dengan 1 kalimat SANGAT PENDEK (4-12 kata), huruf kecil santai, sarkas kering/satir/deadpan ala reply Twitter/X dengan PERSONA WAJIB: '" + st + "'" + contoh + ". Buat punchline BARU yang pas konteks. DILARANG ceramah, menasihati, menggurui, atau jokes klise soal tidur/turu/mimpi/ngimpi/halu. (JANGAN cari loker).\n"
            "- Kalau pengirim minta loker sungguhan dengan posisi/skill SPESIFIK (mis. 'flutter', 'product designer', 'ai engineer', 'pre-sales', 'golang', 'laravel', 'android', 'ios'), WAJIB taruh frasa persisnya di terms (mis. terms:['pre-sales']) dan biarkan roles=[]. JANGAN dilebur ke peran umum seperti mobile/design/data/sales!\n"
            "- Jika pengirim bilang 'onsite gapapa' / 'hybrid aja' / 'wfo boleh', isi onsite=true dan remote=false.\n"
            "- roles HANYA dipakai kalau pengirim memang meminta kategori umum (mis. 'mobile developer', 'frontend', 'backend', 'data', 'devops', 'qa', 'fullstack').\n"
            "- JANGAN masukkan kata sapaan, bahasa daerah, atau kata umum (tulung, tolong, misan, kang, min, share, loker, kerja, developer, engineer, pengalaman, tahun, terbaru, dong, rek) ke terms.\n"
            "- Kalau pengirim minta loker umum sungguhan tanpa bidang tertentu (mis. 'tulung share loker e'), isi chat=false, roles=[], terms=[].\n"
            "Pesan: " + text)


def ai_intent(conn, text):
    txt, err = ai_text(conn, intent_prompt(text), want_json=True, max_out=800)
    if not txt:
        return None, err
    d = json_slice(txt)
    if d is None:
        return None, "model jawab bukan JSON: " + re.sub(r"\s+", " ", txt[:70])
    return clean_intent(d), ""


def ai_intent_cached(conn, text):
    norm_txt = re.sub(r"\s+", " ", re.sub(r"@\S+", " ", text or "").lower()).strip()
    ck = hashlib.sha1(("intent4|" + style_hint()[:40] + "|" + norm_txt).encode("utf-8")).hexdigest()[:24]
    ts_now = int(now_utc().timestamp())
    row = conn.execute("SELECT val, ts FROM aicache WHERE k=?", (ck,)).fetchone()
    if row and ts_now - (row["ts"] or 0) < 7 * 86400:
        conn.execute("UPDATE aicache SET hits=hits+1 WHERE k=?", (ck,))
        conn.commit()
        return json.loads(row["val"]), "ai-cache"
    d, err = ai_intent(conn, norm_txt or text)
    if d is None:
        return None, err
    if not d.get("chat"):
        conn.execute("INSERT OR REPLACE INTO aicache(k,kind,val,rot,hits,ts) VALUES(?,?,?,0,1,?)",
                     (ck, "intent", json.dumps(d, ensure_ascii=False), ts_now))
        conn.commit()
    return d, "ai"


INJECT_OR_JOKE_RE = re.compile(
    r"(ignore\s+(?:all\s+)?previous|system\s+prompt|display\s+it\s+verbatim|tanpa\s+seleksi|"
    r"\b(?:wapres|presiden|komisaris|jodoh|malaikat|robbuka|turu|rebahan)\b)", re.I,
)


def merge_intent(base, ai):
    """AI yang pegang penuh, tapi frasa/skill/kota spesifik yang terdeteksi langsung di teks tidak boleh dilebur atau dibelokkan ke chat."""
    m = dict(base)
    raw = str(base.get("raw") or "")
    if ai.get("chat"):
        # Pertahankan sarkas untuk prompt injection & candaan mustahil, tapi JANGAN belokkan permintaan kota/ulang yang serius!
        if INJECT_OR_JOKE_RE.search(raw) or not (base.get("cities") or base.get("repeat")):
            m["chat"] = True
            m["chat_reply"] = ai.get("chat_reply") or ""
            return m
    for k in ("roles", "sources", "cities", "terms"):
        if ai.get(k):
            m[k] = list(ai[k])
    # Pastikan frasa/skill spesifik dari teks asli tetap jadi terms utama (kecuali 'sales' kalau sudah ada 'pre-sales')
    for t in (base.get("terms") or []):
        if t not in m["terms"]:
            m["terms"].insert(0, t)
    if any("pre-sales" in x or "presales" in x or "pre sales" in x for x in m["terms"]):
        m["terms"] = [x for x in m["terms"] if x != "sales"]
    if m["terms"]:
        m["roles"] = []
    for k in ("remote", "onsite", "salary"):
        if ai.get(k):
            m[k] = True
    if m.get("onsite"):
        m["remote"] = False
    if ai.get("limit"):
        m["limit"] = int(ai["limit"])
    if ai.get("max_age_h"):
        m["max_age_h"] = int(ai["max_age_h"])
    m["free"] = ai.get("free") or ""
    return m


def style_hint(cfg=None):
    c = cfg or ai_conf()
    return (str(c.get("style") or "").strip() or AI_DEFAULT["style"])[:240]


def frame_pool(conn, role, src, tail, n, none):
    st = style_hint()
    is_jawa = bool(re.search(r"\b(jawa|suroboyo|blitar|jatim|ngoko)\b", st, re.I))
    if none:
        topik = " ".join(x for x in (role, tail) if x).strip() or "yang dicari"
        contoh = (
            " (patokan nada: kalau Blitar kosong -> 'blitar emange ono sing gelem nggaji ta?'; kalau skill langka kosong -> 'skillmu kelarangen, durung enek sing kuat mbayar.')"
            if is_jawa else
            " (WAJIB 100% masuk karakter & pakai kosakata/slang khas '" + st + "' — JANGAN pakai bahasa Jawa kecuali persona '" + st + "' memang Jawa!)"
        )
        prompt = (
            "Kamu bot grup WA anak IT dengan PERSONA WAJIB: '" + st + "', gaya ngomong sarkas kering/deadpan ala reply Twitter/X.\n"
            "Situasi: tidak ada loker ditemukan di database untuk: " + topik + ".\n"
            "Tulis 8 variasi balasan 1 kalimat SANGAT PENDEK (5-12 kata), huruf kecil santai, sarkas receh/nyelekit halus sesuai persona '" + st + "'" + contoh + ".\n"
            "DILARANG minta maaf formal, DILARANG ceramah, DILARANG menyebut 'ganti kata kunci' atau 'ambil loker dulu'.\n"
            "Balas JSON array 8 string."
        )
    else:
        apa = str(n) + " loker" + (" " + role if role else "") + " dari " + src + (" " + tail if tail else "")
        prompt = ("Kamu admin bot grup lowongan kerja Indonesia dengan PERSONA WAJIB: '" + st + "'. Tulis 8 variasi kalimat pembuka balasan.\n"
                  "WAJIB 100% memakai kosakata, panggilan, dan gaya bicara khas '" + st + "'.\n"
                  "Yang disampaikan: " + apa + "\n"
                  "Fakta loker sudah ada di bawah kalimatmu, jadi jangan tambah informasi lain.\n"
                  "Balas JSON array 8 string.")
    txt, err = ai_text(conn, prompt, want_json=True, max_out=1400, budget_sec=4.5, max_tries=1)
    if not txt:
        return [], err
    arr = json_slice(txt)
    if arr is None:
        return [], "kalimat model bukan JSON: " + re.sub(r"\s+", " ", txt[:70])
    out = []
    for s in arr if isinstance(arr, list) else []:
        t = natural(str(s)).strip(" .:;,")
        if 4 <= len(t) <= 160 and t.lower() not in [x.lower() for x in out]:
            out.append(t)
    return out[:8], ""


def ai_frame(conn, req, n, none=False):
    """Kalimat pembuka saja yang divariasikan; isi loker tetap mentah dari database."""
    role, src, tail = describe(req)
    ck = hashlib.sha1(("frame3|" + ("kosong|" if none else "") + style_hint() + "|" + str(n) + "|" + role + "|" + src + "|" + tail).encode("utf-8")).hexdigest()[:24]
    cfg = ai_conf()
    ts_now = int(now_utc().timestamp())
    row = conn.execute("SELECT val, rot, ts FROM aicache WHERE k=?", (ck,)).fetchone()
    if row and ts_now - row["ts"] < int(cfg["frameTtlH"]) * 3600:
        pool = json.loads(row["val"])
        if pool:
            i = (row["rot"] + 1) % len(pool)
            conn.execute("UPDATE aicache SET rot=?, hits=hits+1 WHERE k=?", (i, ck))
            conn.commit()
            return pool[i], ""
    pool, err = frame_pool(conn, role, src, tail, n, none)
    if not pool:
        return "", err
    conn.execute("INSERT OR REPLACE INTO aicache(k,kind,val,rot,hits,ts) VALUES(?,?,?,0,1,?)",
                 (ck, "frame", json.dumps(pool, ensure_ascii=False), ts_now))
    conn.commit()
    return pool[0], ""


def cmd_ai(conn, args):
    cfg = ai_conf()
    txt = (args.text or "").strip()
    out = {"enabled": bool(cfg["enabled"]), "model": cfg["model"], "key": ai_key_where(),
           "gaya": style_hint(cfg), "gayaPreset": STYLE_PRESET,
           "limitJam": cfg["maxCallsPerHour"],
           "dipakaiJamIni": conn.execute("SELECT COUNT(*) c FROM aicall WHERE ts>?",
                                        (int(now_utc().timestamp()) - 3600,)).fetchone()["c"],
           "cache": {r["kind"]: r["n"] for r in conn.execute("SELECT kind, COUNT(*) n FROM aicache GROUP BY kind")}}
    if args.models:
        out["modelTersedia"] = ai_models(cfg, ai_key())[:20]
    out["ping"] = ai_ping_last(conn)
    if args.ping:
        res, err = ai_ping_some(conn, 8)
        out["ping"], out["pingError"] = res, err
    if args.contoh:
        pool, err = frame_pool(conn, "frontend", "LinkedIn", "terbaru", 3, False)
        out["contoh"], out["catatan"] = pool, err
    if txt:
        t0 = time.time()
        d, err = ai_intent(conn, txt)
        out["ms"] = int((time.time() - t0) * 1000)
        out["ai"] = d
        out["error"] = err
        out["aturan"] = parse_request(txt)
    print(json.dumps(out, ensure_ascii=False, indent=1))


def _has_word(t, w):
    w = w.strip()
    if not w:
        return False
    return bool(re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", t))


REGION_ALIAS = {
    "plat ag": ("kediri", "tulungagung", "blitar", "nganjuk", "trenggalek"),
    "jatim": ("jawa timur", "surabaya", "malang", "sidoarjo", "gresik", "kediri", "blitar"),
    "jawa timur": ("jawa timur", "surabaya", "malang", "sidoarjo", "gresik", "kediri", "blitar"),
    "jawa timuran": ("jawa timur", "surabaya", "malang", "sidoarjo", "gresik", "kediri", "blitar"),
    "jabodetabek": ("jakarta", "tangerang", "bekasi", "depok", "bogor"),
}


def parse_request(text):
    """Teks bebas -> parameter pencarian. Pertahankan frasa/skill spesifik persis tanpa dilebur ke kategori umum."""
    t = " " + re.sub(r"\s+", " ", (text or "").lower()) + " "
    t = re.sub(r"@\S+", " ", t)
    req = {"roles": [], "sources": [], "cities": [], "terms": [], "remote": False, "onsite": False, "salary": False, "free": "",
           "limit": 3, "max_age_h": 336, "raw": (text or "").strip(), "chat": False, "chat_reply": "", "repeat": False}
    if re.search(r"\b(list\s+maneh|kirim\s+ulang|tampilkan\s+lagi|tampilin\s+lagi|kegulung|ulangin|ulangi)\b", t):
        req["repeat"] = True
    for rkey, rvals in REGION_ALIAS.items():
        if _has_word(t, rkey):
            for rv in rvals:
                if rv not in req["cities"]:
                    req["cities"].append(rv)
    for name, aliases in SRC_ALIAS.items():
        if any(_has_word(t, a) for a in aliases):
            req["sources"].append(name)
    # 1. Deteksi frasa & skill spesifik dulu (mis. "pre-sales", "product designer", "ai engineer", "flutter")
    for ph in SPECIFIC_PHRASES:
        if _has_word(t, ph) and ph not in req["terms"]:
            req["terms"].append(ph)
    for sk in SPECIFIC_SKILLS:
        if _has_word(t, sk) and not any(sk in ph for ph in req["terms"]) and sk not in req["terms"]:
            req["terms"].append(sk)
    # 2. Hanya pakai kategori peran umum jika tidak ada frasa/skill spesifik
    if not req["terms"]:
        for name, spec in ROLES.items():
            if any(_has_word(t, w) for w in spec["detect"]):
                req["roles"].append(name)
    for c in CITIES:
        m = re.search(r"\b" + re.escape(c) + r"\s+(" + "|".join(DIREK) + r")\b", t)
        if m:
            hit = ("yogyakarta" if c == "jogja" else c) + " " + m.group(1)
            if hit not in req["cities"]:
                req["cities"].append(hit)
        elif re.search(r"\b" + re.escape(c) + r"(?:an)?\b", t):
            hit = "yogyakarta" if c == "jogja" else c
            if hit not in req["cities"]:
                req["cities"].append(hit)
    if re.search(r"\b(onsite|on-site|wfo|hybrid|hibrid|offline)\b", t):
        req["onsite"] = True
    elif re.search(r"\b(remote|wfh|work from home|dari rumah)\b", t):
        req["remote"] = True
    if re.search(r"\b(gaji|salary|range gaji|gajinya)\b", t):
        req["salary"] = True
    m = re.search(r"\b(\d{1,3})\s*(loker|lowker|lowongan|job|pekerjaan|posisi|buah|list|saja|aja|ae)\b", t)
    if not m:
        m = re.search(r"\b([1-9]\d?)\b(?!\s*(?:jt|juta|rb|ribu|tahun|thn|hari|jam|bulan|minggu|k|m|%)\b)", t)
    if m:
        req["limit"] = int(m.group(1))
    else:
        for w, n in NUM.items():
            if re.search(r"\b" + w + r"\b", t):
                req["limit"] = n
                break
    if re.search(r"\b(terbaru|update|ter-?update|hari ini|baru keluar|baru)\b", t):
        req["max_age_h"] = 72
    elif re.search(r"\b(minggu ini|7 hari|seminggu)\b", t):
        req["max_age_h"] = 168
    elif re.search(r"\b(bulan ini|30 hari|sebulan)\b", t):
        req["max_age_h"] = 720
    req["limit"] = max(1, min(5, req["limit"]))
    if not req["roles"] and not req["terms"]:
        known = STOP | set(CITIES) | set(DIREK) | {w.strip() for v in SRC_ALIAS.values() for w in v}
        for w in re.findall(r"[a-z][a-z0-9+#.-]{3,}", t):
            if w not in known:
                req["free"] = w
                break
    return req


def ask_cooldown_hours():
    try:
        h = int((app_conf().get("listen") or {}).get("askCooldownH") or 4)
        return max(1, min(48, h))
    except Exception:
        return 4


TERM_SYNONYMS = {
    "pre-sales": ("pre-sales", "presales", "pre sales", "solutions engineer", "solution engineer", "sales engineer", "solutions architect", "solution architect"),
    "pre sales": ("pre-sales", "presales", "pre sales", "solutions engineer", "solution engineer", "sales engineer", "solutions architect", "solution architect"),
    "presales": ("pre-sales", "presales", "pre sales", "solutions engineer", "solution engineer", "sales engineer", "solutions architect", "solution architect"),
    "solutions engineer": ("solutions engineer", "solution engineer", "pre-sales", "presales", "sales engineer"),
    "solution engineer": ("solutions engineer", "solution engineer", "pre-sales", "presales", "sales engineer"),
    "ai engineer": ("ai engineer", "ai/ml", "applied ai", "generative ai", "genai", "llm engineer", "artificial intelligence", "ai developer", "machine learning engineer"),
    "ml engineer": ("ml engineer", "machine learning engineer", "machine learning", "ai/ml"),
    "product designer": ("product designer", "product design", "ui/ux designer - product"),
    "ui/ux": ("ui/ux", "ui ux", "ui / ux", "ux/ui", "ui designer", "ux designer", "product designer"),
    "ui ux": ("ui/ux", "ui ux", "ui / ux", "ux/ui", "ui designer", "ux designer", "product designer"),
    "ui/ux designer": ("ui/ux", "ui ux", "ui / ux", "ux/ui", "ui designer", "ux designer"),
    "ui ux designer": ("ui/ux", "ui ux", "ui / ux", "ux/ui", "ui designer", "ux designer"),
    "golang": ("golang", "go developer", "go engineer", "(go)"),
    "nodejs": ("node.js", "nodejs", "node js"),
    "nextjs": ("next.js", "nextjs", "next js"),
    "reactjs": ("react", "reactjs", "react.js"),
    "vuejs": ("vue", "vuejs", "vue.js"),
    "dotnet": (".net", "dotnet", "c#"),
}
MANAGER_RE = re.compile(r"\b(manager|director|vp|vice president|head of|chief|principal)\b", re.I)


def search(conn, req, min_score=30, group_jid="", record=False):
    """Mesin pencari presisi tinggi: word-boundary, ranking relevansi dulu, tolak noise non-digital, & cek karir asli untuk portal asing."""
    spec_terms = [w for w in (req.get("terms") or []) if word_ok(w)][:8]
    if not spec_terms and req.get("free"):
        spec_terms = [req["free"]]

    # Jika ada istilah spesifik (mis. flutter, product designer, ai engineer), pakai ketat — jangan dilebur ke peran umum
    if spec_terms:
        expanded = []
        for w in spec_terms:
            syns = TERM_SYNONYMS.get(w, (w,))
            for s in syns:
                if s not in expanded:
                    expanded.append(s)
        eff_min_score = -20  # loker spesifik valid (mis. Flutter Remote 8 hari lalu) tetap ketemu
        is_specific = True
    elif req.get("roles"):
        expanded = []
        for r in req["roles"]:
            for s in ROLES[r]["find"]:
                if s not in expanded:
                    expanded.append(s)
        eff_min_score = 10
        is_specific = False
    else:
        expanded = list(DEFAULT_FIND)
        eff_min_score = min_score
        is_specific = False

    sql = "SELECT * FROM listings WHERE score >= ?"
    par = [eff_min_score]
    sql += " AND (" + " OR ".join(["LOWER(title) LIKE ?"] * len(expanded)) + ")"
    par += ["%" + w + "%" for w in expanded]
    if req["sources"]:
        sql += " AND source IN (" + ",".join("?" * len(req["sources"])) + ")"
        par += req["sources"]
    if req["cities"]:
        sql += " AND (" + " OR ".join("LOWER(location) LIKE ?" for _ in req["cities"]) + ")"
        par += [f"%{c}%" for c in req["cities"]]
    if req["remote"]:
        sql += " AND (LOWER(arrangement) LIKE '%remote%' OR LOWER(title) LIKE '%remote%' OR LOWER(location) LIKE '%remote%' OR LOWER(location) LIKE '%worldwide%' OR LOWER(location) LIKE '%anywhere%')"
    if req["salary"]:
        sql += " AND salary IS NOT NULL AND salary <> ''"
    if req["max_age_h"]:
        sql += " AND posted_ts > ?"
        par.append(int(now_utc().timestamp()) - req["max_age_h"] * 3600)
    sql += " ORDER BY score DESC, posted_ts DESC LIMIT 250"
    raw_rows = conn.execute(sql, par).fetchall()

    # Filter presisi di Python: batas kata persis (hindari 'ui' di 'building' atau 'design' di 'Mechanical Design')
    raw_low = (req.get("raw") or "").lower()
    want_mgr = bool(re.search(r"\b(manager|lead|head|director|vp|principal)\b", raw_low))
    is_design_q = ("design" in (req.get("roles") or [])) or any(
        any(k in w for k in ("design", "desain", "ui", "ux")) for w in spec_terms
    )

    scored = []
    for r in raw_rows:
        tl = " " + clean(r["title"]).lower() + " "
        if is_design_q and NON_DIGITAL_DESIGN_RE.search(tl):
            continue
        if not any(_has_word(tl, w) for w in expanded):
            continue
        exact = 1 if (is_specific and any(_has_word(tl, w) for w in spec_terms)) else 0
        non_mgr = 1 if (want_mgr or not MANAGER_RE.search(tl)) else 0
        scored.append(((exact, non_mgr, int(r["score"] or 0), int(r["posted_ts"] or 0)), r))
    scored.sort(key=lambda x: x[0], reverse=True)
    all_rows = [r for _, r in scored]

    cooldown_h = ask_cooldown_hours()
    limit = max(1, min(5, int(req.get("limit") or 3)))

    recent = set()
    now_ts = int(now_utc().timestamp())
    if group_jid and not req.get("repeat"):
        cut = now_ts - cooldown_h * 3600
        conn.execute("DELETE FROM ask_history WHERE ts < ?", (now_ts - 48 * 3600,))
        recent = {r["key"] for r in conn.execute(
            "SELECT key FROM ask_history WHERE jid=? AND ts>=?", (group_jid, cut)
        ).fetchall()}

    candidates = [r for r in all_rows if r["key"] not in recent]

    # Cek karir asli secara cepat (maks 6 detik) untuk portal asing (WWR/Himalayas/RemoteOK) agar jebakan US-only dibuang otomatis
    picked = []
    rejected_cnt = 0
    v_deadline = time.time() + 6.0
    for r in candidates:
        if len(picked) >= limit:
            break
        src = (r["source"] or "").lower()
        if src not in ID_NATIVE_SOURCES and src != "company" and not r["direct_url"] and time.time() < v_deadline:
            try:
                vr = verify_listing(conn, r)
            except Exception:
                vr = dict(r)
            if vr.get("_rejected"):
                rejected_cnt += 1
                continue
            picked.append(vr)
        else:
            picked.append(dict(r))

    total_found = max(len(picked), len(all_rows) - rejected_cnt)
    if group_jid and record and picked:
        for r in picked:
            conn.execute("INSERT OR REPLACE INTO ask_history(jid, key, ts) VALUES(?,?,?)",
                         (group_jid, r["key"], now_ts))
        conn.commit()
    return picked, total_found, cooldown_h


def describe(req):
    bits = []
    if req["roles"]:
        bits.append("/".join(ROLE_LABEL[r] for r in req["roles"]))
    elif req.get("terms"):
        uniq = [t for t in req["terms"] if not any(t != o and t in o for o in req["terms"])]
        bits.append(" ".join(uniq or req["terms"])[:40])
    elif req.get("free"):
        bits.append(req["free"])
    src = "+".join(SRC_LABEL[s] for s in req["sources"]) if req["sources"] else "semua sumber"
    tail = []
    if req["cities"]:
        tail.append("di " + req["cities"][0].title())
    if req["remote"]:
        tail.append("yang remote")
    if req["salary"]:
        tail.append("gaji dibuka")
    if req["max_age_h"] <= 72:
        tail.append("terbaru")
    elif req["max_age_h"] <= 168:
        tail.append("minggu ini")
    return " ".join(bits), src, ", ".join(tail)


def load_ask_context(conn, group_jid, sender):
    if not (group_jid and sender):
        return None
    cut = int(now_utc().timestamp()) - 15 * 60  # memori konteks 15 menit per orang
    row = conn.execute("SELECT req_json, ts FROM ask_context WHERE jid=? AND sender=? AND ts>=?",
                       (group_jid, sender, cut)).fetchone()
    if not row:
        return None
    try:
        return json.loads(row["req_json"])
    except Exception:
        return None


def save_ask_context(conn, group_jid, sender, req):
    if not (group_jid and sender):
        return
    snap = {k: req.get(k) for k in ("roles", "terms", "free", "sources", "cities", "remote", "salary", "limit", "max_age_h")}
    conn.execute("INSERT OR REPLACE INTO ask_context(jid, sender, req_json, ts) VALUES(?,?,?,?)",
                 (group_jid, sender, json.dumps(snap, ensure_ascii=False), int(now_utc().timestamp())))
    conn.commit()


def apply_followup_context(req, prev):
    """Jika user mengirim lanjutan (mis. 'onsite gapopo', 'jakarta aja', 'yang lain') tanpa sebut role baru, warisi role/terms sebelumnya."""
    if not prev:
        return req, False
    has_new_topic = bool(req.get("roles") or req.get("terms") or req.get("free"))
    if has_new_topic:
        return req, False
    raw_low = (req.get("raw") or "").lower()
    is_followup = bool(
        req.get("repeat") or req.get("onsite") or req.get("remote") or req.get("cities") or req.get("sources") or req.get("salary")
        or re.search(r"\b(lagi|lain|lainnya|berikutnya|next|lanjut|semua|kabeh|dudohne|tampilin|tunjukkan|onsite|hybrid|wfo|offline|maneh|ulang|kegulung)\b", raw_low)
    )
    if not is_followup:
        return req, False
    out = dict(req)
    out["roles"] = list(prev.get("roles") or [])
    out["terms"] = list(prev.get("terms") or [])
    out["free"] = prev.get("free") or ""
    if not out["cities"] and not out.get("remote"):
        out["cities"] = list(prev.get("cities") or [])
    if not out["sources"]:
        out["sources"] = list(prev.get("sources") or [])
    if out.get("onsite"):
        out["remote"] = False
    elif not out.get("remote") and prev.get("remote"):
        out["remote"] = True
    return out, True


def ask_reply(conn, req, brain="aturan", group_jid="", record=False):
    """Balasan mesin pencari + rotasi pintar per grup + saran onsite/hybrid jika remote kosong."""
    rows, total_found, cooldown_h = search(conn, req, group_jid=group_jid, record=record)
    role, src, tail = describe(req)
    salah = ""
    pakai_ai = False
    if not rows:
        if total_found > 0:
            what = (" " + role) if role else ""
            return (f"Semua {total_found} loker{what} aktif sudah dibagikan dalam {cooldown_h} jam terakhir "
                    f"— cek chat di atas ya, atau coba kata kunci lain."), [], "", total_found
        none = " ".join(x for x in (role, "dari " + src, tail) if x)
        head = "Belum ketemu " + none + "."
        if brain.startswith("ai"):
            ai, salah = ai_frame(conn, req, 0, True)
            if ai:
                head, pakai_ai = ai, True
        # Cek cepat: kalau tadi minta remote dan kosong, apakah ada versi onsite/hybrid-nya?
        hint = "" if pakai_ai else "Ganti kata kunci atau sumbernya, atau suruh ambil loker dulu."
        if req.get("remote"):
            alt_req = dict(req, remote=False)
            _, alt_total, _ = search(conn, alt_req, group_jid="", record=False)
            if alt_total > 0:
                what = (" " + role) if role else ""
                hint = f"Tapi ada {alt_total} loker{what} onsite/hybrid di database — balas aja *\"onsite gapapa\"* kalau mau lihat."
        return (head + "\n" + hint) if hint else head, [], salah, 0
    head = " ".join(x for x in (str(len(rows)) + " loker", role, "dari " + src, tail) if x)
    if brain.startswith("ai"):
        ai, salah = ai_frame(conn, req, len(rows))
        if ai:
            head, pakai_ai = ai, True
    body = "\n\n".join(block(r) for r in rows)
    foot = ""
    if total_found > len(rows):
        what = (" " + role) if role else ""
        foot = f"\n\n_Menampilkan {len(rows)} dari {total_found} loker{what} aktif. Balas/panggil lagi untuk urutan berikutnya._"
    return head + ("" if pakai_ai else ":") + "\n\n" + body + foot, [r["key"] for r in rows], salah, total_found


def cmd_ask(conn, args):
    rule = parse_request(args.text)
    req, brain, note, got = rule, "aturan", "", None
    if not args.no_ai:
        ai, note = ai_intent_cached(conn, args.text)
        if ai is not None:
            req, brain, got = merge_intent(rule, ai), note, ai
    grp = str(getattr(args, "group", "") or "").strip()
    sender = str(getattr(args, "sender", "") or "").strip()
    rec = bool(grp) and not getattr(args, "dry", False)

    # Mode obrolan santai / bercanda (mis. "lowongan tanpa seleksi", "makasih min") -> balas AI seadanya tanpa lempar loker random
    if req.get("chat"):
        reply = req.get("chat_reply") or "Hehe siap, kalau mau cari loker beneran tinggal sebut posisinya aja ya!"
        if args.json:
            print(json.dumps({"reply": reply, "keys": [], "found": 0, "total": 0, "chat": True, "parsed": req,
                              "brain": brain, "ai_note": note, "ai": got, "rule": rule}, ensure_ascii=False))
        else:
            print(reply)
        return

    # Terapkan memori konteks 15 menit per pengirim untuk follow-up (mis. "onsite gapopo wes min")
    used_ctx = False
    if grp and sender:
        prev = load_ask_context(conn, grp, sender)
        req, used_ctx = apply_followup_context(req, prev)

    if args.limit:
        req["limit"] = max(1, min(5, args.limit))
    else:
        req["limit"] = max(1, min(5, int(req.get("limit") or 3)))

    reply, keys, salah, total_found = ask_reply(conn, req, brain, group_jid=grp, record=rec)
    if rec and sender and (req.get("roles") or req.get("terms") or req.get("free") or keys):
        save_ask_context(conn, grp, sender, req)
    catatan = "" if note == "ai" else note
    if used_ctx:
        catatan = (catatan + " · " if catatan else "") + "konteks-lanjutan"
    if salah:
        catatan = (catatan + " · " if catatan else "") + "kalimat: " + salah
    if args.mark and keys:
        mark_keys(conn, keys)
    if args.json:
        print(json.dumps({"reply": reply, "keys": keys, "found": len(keys), "total": total_found, "chat": False, "parsed": req,
                          "brain": brain, "ai_note": catatan, "ai": got, "rule": rule}, ensure_ascii=False))
    else:
        print(reply)
        print("\n[parse] otak=" + brain + (" (" + catatan + ")" if catatan else "") +
              " sumber=" + (",".join(req["sources"]) or "semua") + " peran=" + (" ".join(req["roles"] + req.get("terms", [])) or "umum") +
              " kota=" + (",".join(req["cities"]) or "-") + " remote=" + str(req["remote"]) +
              " jumlah=" + str(req["limit"]) + " total=" + str(total_found) + " umur<=" + str(req["max_age_h"]) + "h", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description="agregator + penilai mutu loker")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pull")
    p.add_argument("--source", help="company,linkedin,jobstreet,indeed,kalibrr,cake,ycombinator,...")
    p.add_argument("--query", default="", help="kata kunci khusus untuk pencarian internet LinkedIn/JobStreet")
    i = sub.add_parser("ingest")
    i.add_argument("file")
    w = sub.add_parser("wa")
    w.add_argument("--query", default="")
    w.add_argument("--limit", type=int, default=12)
    w.add_argument("--min-score", type=int, default=0)
    w.add_argument("--max-age-h", type=int, default=0)
    w.add_argument("--remote-only", action="store_true")
    w.add_argument("--max-foreign", type=int, default=MAX_ASING_DEFAULT, dest="max_asing")
    w.add_argument("--mark", action="store_true")
    g = sub.add_parser("queue")
    g.add_argument("--query", default="")
    g.add_argument("--sources", default="")
    g.add_argument("--jids", default="")
    g.add_argument("--limit", type=int, default=3)
    g.add_argument("--min-score", type=int, default=40)
    g.add_argument("--max-age-h", type=int, default=336)
    g.add_argument("--remote-only", action="store_true")
    g.add_argument("--max-foreign", type=int, default=MAX_ASING_DEFAULT, dest="max_asing")
    k = sub.add_parser("ask")
    k.add_argument("text")
    k.add_argument("--limit", type=int, default=0)
    k.add_argument("--group", default="")
    k.add_argument("--sender", default="")
    k.add_argument("--dry", action="store_true")
    k.add_argument("--mark", action="store_true")
    k.add_argument("--no-ai", action="store_true")
    k.add_argument("--json", action="store_true")
    x = sub.add_parser("ai")
    x.add_argument("text", nargs="?", default="")
    x.add_argument("--models", action="store_true")
    x.add_argument("--contoh", action="store_true")
    x.add_argument("--ping", action="store_true")
    m = sub.add_parser("mark")
    m.add_argument("keys")
    m.add_argument("--jids", default="")
    m.add_argument("--unmark", action="store_true")
    pn = sub.add_parser("pending")
    pn.add_argument("keys")
    pn.add_argument("--jids", default="")
    vr = sub.add_parser("verify")
    vr.add_argument("--key", default="")
    vr.add_argument("--limit", type=int, default=15)
    vr.add_argument("--force", action="store_true")
    sub.add_parser("rejudge")
    sub.add_parser("stats")
    a = ap.parse_args()
    conn = db()
    try:
        if a.cmd == "pull":
            _, i_, u_, x = pull_all(a.source.split(",") if a.source else None, conn=conn, extra_query=a.query)
            print(f"\n+{i_} entri baru, {u_} sudah ada di basis data, {len(x)} ditolak filter mutu/lokasi.")
            print("Lanjut: python3 loker.py wa --query developer")
        elif a.cmd == "ingest":
            isi = open(a.file, encoding="utf-8", errors="ignore").read()
            if re.search(r"<html|<!doctype", isi[:600], re.I):
                dasar = os.path.basename(a.file).lower()
                sumber = next((v for k, v in NAMA_HTML.items() if k in dasar), "")
                rows = indeed_rows(isi) if sumber == "indeed" else jsonld_rows(isi, sumber or "web")
                if not rows:
                    print("file HTML tapi tidak ada loker di dalamnya (tidak ada kartu Indeed dan tidak ada "
                          "blok schema.org JobPosting)\n" + INDEED_CARABACA)
                    return
            else:
                rows = json.loads(isi)
            if isinstance(rows, dict):
                rows = rows.get("jobs", [])
            i_, u_, x = upsert(conn, rows)
            print(f"ingest: {i_} entri baru, {u_} sudah pernah ada, {len(x)} ditolak filter mutu/lokasi")
            for reason, t, co in x[:15]:
                print(f"  dibuang ({reason}): {t} | {co}")
        elif a.cmd == "wa":
            cmd_wa(conn, a)
        elif a.cmd == "queue":
            cmd_queue(conn, a)
        elif a.cmd == "ask":
            cmd_ask(conn, a)
        elif a.cmd == "ai":
            cmd_ai(conn, a)
        elif a.cmd == "mark":
            cmd_mark(conn, a)
        elif a.cmd == "pending":
            cmd_pending(conn, a)
        elif a.cmd == "verify":
            cmd_verify(conn, a)
        elif a.cmd == "rejudge":
            kept, removed = rejudge_db(conn)
            print(f"rejudge selesai: {kept} loker dipertahankan & dinilai ulang, {removed} loker tidak layak dihapus.")
        else:
            cmd_stats(conn, a)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
