#!/usr/bin/env python3
"""Hybrid AI + Deterministic ATS Resume Analyzer, Parser (.docx/.txt), Market Analytics & DB Job Matcher.

Zero external dependencies (Python stdlib only). Inspired by Resume-Matcher & OpenResume:
- Deterministic 100-point ATS baseline across 4 pillars (Format, Sections, Impact, Skills)
- AI-Powered CV Analysis via Gemini (loker.ai_text) returning structured score, pillars, level,
  skills, target/exclude job titles, strengths, fixes, and professional summary
- AI-Driven DB Matcher that adapts loker.db job recommendations to the AI-extracted profile
"""
import base64, datetime as dt, io, json, re, time, xml.etree.ElementTree as ET, zipfile
from collections import Counter

# Canonical skill taxonomy: (Display Name, regex pattern, category)
SKILLS = [
    # Frontend
    ("JavaScript", r"\b(javascript|js)\b", "frontend"),
    ("TypeScript", r"\b(typescript|ts)\b", "frontend"),
    ("React", r"\b(react|reactjs|react\.js)\b", "frontend"),
    ("Next.js", r"\b(next\.?js|nextjs)\b", "frontend"),
    ("Vue", r"\b(vue|vuejs|vue\.js|nuxt)\b", "frontend"),
    ("Angular", r"\bangular\b", "frontend"),
    ("Svelte", r"\bsvelte\b", "frontend"),
    ("HTML/CSS", r"\b(html5?|css3?|sass|scss)\b", "frontend"),
    ("Tailwind CSS", r"\btailwind\b", "frontend"),
    # Backend
    ("Node.js", r"\b(node\.?js|nodejs|express|nestjs|fastify)\b", "backend"),
    ("Python", r"\bpython\b", "backend"),
    ("Golang", r"\b(golang|go\s+developer|go\s+engineer|\bgo\b(?=\s*[,/|)&]|\s+lang))\b", "backend"),
    ("Java", r"\bjava\b(?!\s*script)", "backend"),
    ("Spring Boot", r"\bspring\s*boot\b", "backend"),
    ("PHP", r"\bphp\b", "backend"),
    ("Laravel", r"\blaravel\b", "backend"),
    ("C# / .NET", r"(?:(?<!\w)c#|(?<![a-z0-9\-])\.net\b|\bdotnet\b|\basp\.net\b)", "backend"),
    ("Ruby / Rails", r"\b(ruby|rails)\b", "backend"),
    ("Rust", r"\brust\b", "backend"),
    ("GraphQL", r"\bgraphql\b", "backend"),
    ("REST API", r"\b(rest\s*api|restful|microservices?)\b", "backend"),
    # Mobile
    ("Flutter", r"\b(flutter|dart)\b", "mobile"),
    ("React Native", r"\breact\s+native\b", "mobile"),
    ("Android / Kotlin", r"\b(android|kotlin)\b", "mobile"),
    ("iOS / Swift", r"\b(ios|swift|swiftui)\b", "mobile"),
    # Databases
    ("PostgreSQL", r"\b(postgres|postgresql)\b", "data"),
    ("MySQL", r"\b(mysql|mariadb)\b", "data"),
    ("MongoDB", r"\bmongodb\b", "data"),
    ("Redis", r"\bredis\b", "data"),
    ("SQL", r"\bsql\b", "data"),
    ("Elasticsearch", r"\belasticsearch\b", "data"),
    ("Kafka", r"\bkafka\b", "data"),
    # Cloud & DevOps
    ("AWS", r"\b(aws|amazon web services)\b", "devops"),
    ("GCP", r"\b(gcp|google cloud)\b", "devops"),
    ("Azure", r"\bazure\b", "devops"),
    ("Docker", r"\bdocker\b", "devops"),
    ("Kubernetes", r"\b(kubernetes|k8s)\b", "devops"),
    ("Terraform", r"\bterraform\b", "devops"),
    ("CI/CD", r"\b(ci/cd|github actions|gitlab ci|jenkins)\b", "devops"),
    ("Linux", r"\blinux\b", "devops"),
    ("Git", r"\b(git|github|gitlab)\b", "devops"),
    # Data & AI
    ("Machine Learning", r"\b(machine learning|\bml\b|scikit|xgboost)\b", "ai"),
    ("PyTorch / TensorFlow", r"\b(pytorch|tensorflow|keras)\b", "ai"),
    ("LLM / GenAI", r"\b(llm|genai|generative ai|langchain|rag|openai|gemini|prompt engineering)\b", "ai"),
    ("Data Engineering", r"\b(spark|airflow|dbt|snowflake|bigquery|etl)\b", "ai"),
    ("Data Analytics / BI", r"\b(tableau|power\s*bi|looker|metabase|pandas)\b", "ai"),
    # QA & Testing
    ("QA / Automation", r"\b(selenium|playwright|cypress|appium|jest|pytest|junit|automation testing|qa engineer)\b", "qa"),
    # Design & Product
    ("Figma", r"\bfigma\b", "design"),
    ("UI/UX Design", r"\b(ui/ux|ui ux|ux design|product design|wirefram|prototyp)\b", "design"),
    ("Product Management", r"\b(product manager|product management|agile|scrum|jira|roadmap)\b", "product"),
    # Security
    ("Cybersecurity", r"\b(cybersecurity|infosec|pentest|soc|siem|devsecops|owasp)\b", "devops"),
]
COMPILED_SKILLS = [(name, re.compile(pat, re.I), cat) for name, pat, cat in SKILLS]
CANONICAL_LOWER = {name.lower(): name for name, _, _ in SKILLS}

ROLE_SIGNALS = [
    ("Frontend", r"\b(front[- ]?end|react|vue|angular|next\.?js|tailwind|ui developer)\b", {"frontend"}),
    ("Backend", r"\b(back[- ]?end|golang|laravel|spring boot|node\.?js|django|fastapi|microservices|api)\b", {"backend"}),
    ("Fullstack", r"\b(full[- ]?stack|mern|mean)\b", {"frontend", "backend"}),
    ("Mobile", r"\b(mobile|flutter|android|ios|swift|kotlin|react native)\b", {"mobile"}),
    ("Data & AI", r"\b(data engineer|data scien|machine learning|ai engineer|llm|genai|analytics|etl|bi\b)\b", {"ai", "data"}),
    ("DevOps / Cloud", r"\b(devops|sre\b|cloud engineer|kubernetes|terraform|infrastructure|platform engineer|security)\b", {"devops"}),
    ("QA / Testing", r"\b(qa\b|quality assurance|test engineer|tester|sdet|automation test)\b", {"qa"}),
    ("UI/UX & Product", r"\b(ui[- /]?ux|product design|product manager|figma|scrum master)\b", {"design", "product"}),
]
COMPILED_ROLES = [(name, re.compile(pat, re.I), cats) for name, pat, cats in ROLE_SIGNALS]

LEVEL_ORDER = {
    "intern": 0, "internship": 0, "trainee": 0, "fresh graduate": 0,
    "junior": 1, "entry": 1, "entry-level": 1, "associate": 1,
    "mid": 2, "mid-level": 2, "middle": 2, "intermediate": 2,
    "senior": 3, "sr": 3,
    "lead": 4, "tech lead": 4, "staff": 4, "principal": 4, "manager": 4, "architect": 4, "head": 4,
}
JOB_LEVEL_PATS = [
    (0, re.compile(r"\b(intern|internship|magang|trainee|fresh\s*grad)\b", re.I)),
    (1, re.compile(r"\b(junior|jr\.?|entry[- ]?level|associate)\b", re.I)),
    (2, re.compile(r"\b(mid[- ]?level|middle|intermediate)\b", re.I)),
    (3, re.compile(r"\b(senior|sr\.?)\b", re.I)),
    (4, re.compile(r"\b(staff|principal|lead|manager|head of|director|vp|chief|architect)\b", re.I)),
]

ACTION_VERBS_RE = re.compile(
    r"\b(built|engineered|architected|developed|designed|implemented|led|managed|optimized|improved|"
    r"reduced|increased|launched|shipped|deployed|migrated|automated|scaled|mentored|created|"
    r"delivered|streamlined|integrated|refactored|spearheaded|membangun|mengembangkan|merancang|"
    r"memimpin|mengoptimalkan|meningkatkan|mengurangi|meluncurkan|mengelola|mengotomasi)\b", re.I
)
METRIC_RE = re.compile(
    r"(?:\b\d+(?:[.,]\d+)?\s*(?:%|percent|persen|x\b|ms\b|s\b|k\+?|m\+?|rb|jt|juta|users?|pengguna|clients?|requests?|req/s|rps|hours?|jam|days?|hari|months?|bulan)\b|"
    r"(?:\$|usd|rp\.?|idr)\s*\d+)", re.I
)
SECTION_PATS = {
    "experience": re.compile(r"\b(experience|work history|employment|pengalaman|riwayat kerja|career)\b", re.I),
    "education": re.compile(r"\b(education|academic|university|universitas|pendidikan|bachelor|sarjana|degree)\b", re.I),
    "skills": re.compile(r"\b(skills|technologies|tech stack|keahlian|kemampuan|kompetensi|tools)\b", re.I),
    "projects": re.compile(r"\b(projects?|portfolio|proyek|karya|summary|profile|about me|ringkasan|tentang)\b", re.I),
}
EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
PHONE_RE = re.compile(r"(?:\+?\d[\d\s\-()]{8,18}\d)")
LINK_RE = re.compile(r"(?:linkedin\.com/in/|github\.com/|gitlab\.com/|behance\.net/|dribbble\.com/|https?://[a-z0-9.\-]+\.[a-z]{2,})", re.I)
DATE_RE = re.compile(r"\b(?:19|20)\d{2}\b")


def extract_docx_text(b64_data):
    """Extract clean plain text from a base64-encoded .docx file using Python stdlib only."""
    raw = base64.b64decode(b64_data)
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    lines = []
    for p in root.iter():
        if p.tag.endswith("}p"):
            txt = "".join(t.text or "" for t in p.iter() if t.tag.endswith("}t")).strip()
            if txt:
                lines.append(txt)
    return "\n".join(lines)


def extract_skills(text):
    t = str(text or "")
    found = []
    for name, pat, cat in COMPILED_SKILLS:
        if pat.search(t):
            found.append((name, cat))
    return found


def canonicalize_skill(raw_skill):
    s = re.sub(r"\s+", " ", str(raw_skill or "")).strip()
    if not s or len(s) > 40:
        return ""
    low = s.lower()
    if low in CANONICAL_LOWER:
        return CANONICAL_LOWER[low]
    for name, pat, _ in COMPILED_SKILLS:
        if pat.fullmatch(s) or pat.search(s):
            return name
    return s


def detect_roles(text, skills):
    t = str(text or "")
    cat_counts = Counter(cat for _, cat in skills)
    scores = []
    for rname, pat, cats in COMPILED_ROLES:
        sc = len(pat.findall(t)) * 2 + sum(cat_counts[c] for c in cats) * 3
        if sc > 0:
            scores.append((sc, rname))
    scores.sort(reverse=True)
    return [r for _, r in scores[:3]]


def _clamp_int(v, lo, hi, default=0):
    try:
        return max(lo, min(hi, int(round(float(v)))))
    except Exception:
        return default


def _clean_str_list(v, limit=12, max_len=60):
    if not isinstance(v, list):
        return []
    out, seen = [], set()
    for x in v:
        s = re.sub(r"\s+", " ", str(x or "")).strip()[:max_len]
        if not s:
            continue
        k = s.lower()
        if k not in seen:
            seen.add(k)
            out.append(s)
        if len(out) >= limit:
            break
    return out


def market_analytics(conn, loker_mod):
    """Aggregate global job market analytics from loker.db."""
    now_ts = int(time.time())
    rows = conn.execute("SELECT * FROM listings").fetchall()
    total = len(rows)
    unshared = 0
    new24 = 0
    new72 = 0
    verified = 0
    salary_n = 0
    arr_counts = Counter()
    src_counts = Counter()
    skill_counts = Counter()
    role_counts = Counter()
    day_counts = Counter()

    today = dt.datetime.now().date()
    last7_days = [(today - dt.timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
    last7_set = set(last7_days)

    for r in rows:
        rd = dict(r)
        if not rd.get("shared_ts"):
            unshared += 1
        pts = rd.get("posted_ts") or rd.get("first_seen") or 0
        if pts > now_ts - 86400:
            new24 += 1
        if pts > now_ts - 72 * 3600:
            new72 += 1
        if rd.get("direct_url") or (rd.get("source") == "company"):
            verified += 1
        if rd.get("salary"):
            salary_n += 1
        arr = (rd.get("arrangement") or "").lower()
        if "remote" in arr:
            arr_counts["remote"] += 1
        elif "hibrid" in arr or "hybrid" in arr:
            arr_counts["hybrid"] += 1
        else:
            arr_counts["onsite"] += 1
        src_counts[rd.get("source") or "other"] += 1
        if pts:
            dstr = dt.datetime.fromtimestamp(pts).date().isoformat()
            if dstr in last7_set:
                day_counts[dstr] += 1
        blob = f"{rd.get('title') or ''} {rd.get('location') or ''}"
        for sname, pat, _ in COMPILED_SKILLS:
            if pat.search(blob):
                skill_counts[sname] += 1
        for rname, pat, _ in COMPILED_ROLES:
            if pat.search(rd.get("title") or ""):
                role_counts[rname] += 1

    by_source = [
        {"id": k, "label": loker_mod.SRC_LABEL.get(k, k), "count": v}
        for k, v in src_counts.most_common(12)
    ]
    by_day = [{"day": d, "label": d[5:], "count": day_counts[d]} for d in last7_days]
    top_skills = [{"skill": k, "count": v} for k, v in skill_counts.most_common(14)]
    by_role = [{"role": k, "count": v} for k, v in role_counts.most_common(8)]

    return {
        "total": total,
        "unshared": unshared,
        "new24h": new24,
        "new72h": new72,
        "verified": verified,
        "verifiedPct": round(verified * 100 / total) if total else 0,
        "salaryCount": salary_n,
        "arrangements": {
            "remote": arr_counts["remote"],
            "hybrid": arr_counts["hybrid"],
            "onsite": arr_counts["onsite"],
        },
        "bySource": by_source,
        "byDay": by_day,
        "topSkills": top_skills,
        "byRole": by_role,
    }


def ai_extract_profile(conn, loker_mod, text, rule_score=0, lang="en"):
    """Use Gemini AI to deeply evaluate the CV and produce structured scoring & DB-matching signals."""
    lang_inst = (
        "Write verdict, strengths, fixes, and summary in clear, natural Bahasa Indonesia."
        if lang == "id"
        else "Write verdict, strengths, fixes, and summary in clear, concise English."
    )
    prompt = (
        f"You are a senior tech recruiter, ATS specialist, and job-matching engine. {lang_inst}\n"
        f"Deterministic baseline parse score: {rule_score}/100.\n"
        f"Analyze the candidate resume below and return ONLY ONE valid JSON object with these exact keys:\n"
        f'- "atsScore": integer 0-100 evaluating real ATS readiness & recruiter appeal\n'
        f'- "pillars": object with integers 0-25 for each key: "format", "sections", "impact", "skills" (sum should roughly match atsScore)\n'
        f'- "candidateLevel": one of "Intern", "Junior", "Mid", "Senior", "Lead", "Staff"\n'
        f'- "yearsExp": number (estimated years of professional experience, 0 if student/fresh grad)\n'
        f'- "primaryRoles": array of 1-3 clear tech role titles in English (e.g. ["Fullstack Engineer", "Backend Engineer"])\n'
        f'- "skills": array of 5-18 concrete technical skills/frameworks/tools actually evidenced in the resume\n'
        f'- "targetTitles": array of 5-10 lowercase search keywords/phrases that match ideal job titles in a job database (e.g. ["fullstack", "frontend", "react", "node", "software engineer", "web developer"])\n'
        f'- "excludeTitles": array of 3-8 lowercase job-title keywords that clearly do NOT fit this candidate (e.g. ["ios", "swift", "sap", "embedded", "data scientist"])\n'
        f'- "workPreference": one of "remote", "hybrid", "onsite", "any"\n'
        f'- "locations": array of 1-4 relevant locations/countries inferred from the resume (e.g. ["Indonesia", "Jakarta", "Remote"])\n'
        f'- "verdict": 1 concise sentence summarizing the candidate profile & market readiness\n'
        f'- "strengths": array of 2-3 short concrete strengths\n'
        f'- "fixes": array of 3-4 concrete, high-impact ATS & recruiter improvements\n'
        f'- "summary": 1 rewritten 2-sentence ATS-friendly professional summary tailored to this candidate\n\n'
        f"Resume:\n{str(text or '')[:4200]}"
    )
    txt, err = loker_mod.ai_text(
        conn, prompt, want_json=True, max_out=1500, budget_sec=24.0, max_tries=2, per_call_sec=14
    )
    if not txt:
        return None, err or "AI unavailable"
    d = loker_mod.json_slice(txt)
    if not isinstance(d, dict):
        return None, "Invalid AI JSON response"

    p_raw = d.get("pillars") if isinstance(d.get("pillars"), dict) else {}
    p_fmt = _clamp_int(p_raw.get("format"), 0, 25, 15)
    p_sec = _clamp_int(p_raw.get("sections"), 0, 25, 15)
    p_imp = _clamp_int(p_raw.get("impact"), 0, 25, 15)
    p_skl = _clamp_int(p_raw.get("skills"), 0, 25, 15)
    pillar_sum = p_fmt + p_sec + p_imp + p_skl
    ai_score = _clamp_int(d.get("atsScore"), 0, 100, pillar_sum)
    # Keep pillars consistent if model returned zeroed pillars with a real atsScore
    if pillar_sum == 0 and ai_score > 0:
        q = ai_score // 4
        p_fmt, p_sec, p_imp, p_skl = q, q, q, min(25, ai_score - 3 * q)

    lvl_raw = str(d.get("candidateLevel") or "Mid").strip()
    valid_lvls = ["Intern", "Junior", "Mid", "Senior", "Lead", "Staff"]
    lvl = next((x for x in valid_lvls if x.lower() == lvl_raw.lower()), "Mid")

    wp = str(d.get("workPreference") or "any").strip().lower()
    if wp not in ("remote", "hybrid", "onsite", "any"):
        wp = "any"

    try:
        years = max(0, min(40, round(float(d.get("yearsExp") or 0), 1)))
    except Exception:
        years = 0

    ai_skills_raw = _clean_str_list(d.get("skills"), limit=20, max_len=40)
    ai_skills, seen_sk = [], set()
    for sk in ai_skills_raw:
        c = canonicalize_skill(sk)
        if c and c.lower() not in seen_sk:
            seen_sk.add(c.lower())
            ai_skills.append(c)

    profile = {
        "atsScore": ai_score,
        "pillars": {"format": p_fmt, "sections": p_sec, "impact": p_imp, "skills": p_skl},
        "candidateLevel": lvl,
        "yearsExp": years,
        "primaryRoles": _clean_str_list(d.get("primaryRoles"), limit=3, max_len=45),
        "skills": ai_skills,
        "targetTitles": [x.lower() for x in _clean_str_list(d.get("targetTitles"), limit=12, max_len=40)],
        "excludeTitles": [x.lower() for x in _clean_str_list(d.get("excludeTitles"), limit=10, max_len=35)],
        "workPreference": wp,
        "locations": _clean_str_list(d.get("locations"), limit=5, max_len=35),
        "verdict": str(d.get("verdict") or "").strip()[:240],
        "strengths": _clean_str_list(d.get("strengths"), limit=4, max_len=180),
        "fixes": _clean_str_list(d.get("fixes"), limit=5, max_len=200),
        "summary": str(d.get("summary") or "").strip()[:500],
    }
    return profile, ""


def _job_level(title):
    for lvl, pat in JOB_LEVEL_PATS:
        if pat.search(title or ""):
            return lvl
    return None


def _compile_kw_pats(keywords):
    pats = []
    for kw in keywords or []:
        k = str(kw or "").strip()
        if len(k) < 2:
            continue
        esc = re.escape(k)
        # Allow "fullstack" <-> "full-stack", "front end" <-> "front-end"
        esc = re.sub(r"\\ |\\-", r"[\\s-]+", esc)
        esc = re.sub(r"(?i)(full|front|back)(stack|end)", r"\1[\\s-]?\2", esc)
        pats.append((k, re.compile(r"(?<!\w)" + esc + r"(?!\w)", re.I)))
    return pats


def analyze_resume(conn, loker_mod, text, filename="", pages=1, jd_text="", use_ai=False, lang="en", ai_profile=None):
    """Hybrid AI + deterministic ATS evaluation and personalized matching against all active jobs in loker.db."""
    raw = str(text or "").strip()
    clean_t = re.sub(r"\s+", " ", raw).strip()
    words = re.findall(r"[A-Za-z0-9+#./-]+", clean_t)
    w_count = len(words)
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    pages = max(1, int(pages or 1))

    checks = []

    def add_chk(cid, ok, sev, en, id_, tip_en="", tip_id=""):
        checks.append({
            "id": cid, "ok": bool(ok), "severity": "ok" if ok else sev,
            "en": en, "id_txt": id_, "tip_en": tip_en, "tip_id": tip_id,
        })

    # --- Pillar 1: ATS Parseability & Format (25 pts) ---
    p_format = 0
    if w_count >= 120:
        p_format += 10
        add_chk("parseable", True, "ok", f"ATS text readable ({w_count} words)", f"Teks terbaca mesin ATS ({w_count} kata)")
    else:
        add_chk("parseable", False, "bad",
                f"Very little readable text ({w_count} words) — possible image/scanned PDF",
                f"Teks terbaca sangat sedikit ({w_count} kata) — kemungkinan PDF hasil scan/gambar",
                "Export your resume as text-based PDF or DOCX (single column, no text inside images).",
                "Ekspor CV sebagai PDF berbasis teks atau DOCX (1 kolom, jangan teks di dalam gambar).")

    ideal_len = 250 <= w_count <= 1100
    if ideal_len:
        p_format += 6
        add_chk("length", True, "ok", f"Ideal resume length ({w_count} words, {pages}p)", f"Panjang CV ideal ({w_count} kata, {pages} hal)")
    elif w_count > 1100:
        p_format += 3
        add_chk("length", False, "warn", f"Resume is quite long ({w_count} words, {pages}p)", f"CV cukup panjang ({w_count} kata, {pages} hal)",
                "Aim for 1–2 pages (~400–850 words) focused on recent relevant impact.",
                "Usahakan 1–2 halaman (~400–850 kata) fokus ke pengalaman paling relevan.")
    else:
        add_chk("length", False, "warn", f"Resume looks brief ({w_count} words)", f"CV terlalu singkat ({w_count} kata)",
                "Add concrete project details, tech stack, and measurable outcomes.",
                "Tambahkan detail proyek, tech stack, dan hasil terukur.")

    dates = DATE_RE.findall(raw)
    if len(dates) >= 2:
        p_format += 5
        add_chk("dates", True, "ok", "Clear employment/education timeline dates", "Tahun/rentang tanggal pengalaman terbaca jelas")
    else:
        add_chk("dates", False, "warn", "Few or no timeline years detected", "Rentang tahun pengalaman/pendidikan belum terdeteksi",
                "Use standard Month YYYY – Month YYYY dates so ATS calculates years of experience.",
                "Gunakan format tanggal standar (mis. Jan 2022 – Sekarang) agar ATS bisa hitung lama pengalaman.")

    bullets = sum(1 for ln in lines if re.match(r"^(?:[-•*▪‣]|\d+\.)", ln))
    if bullets >= 4 or len(lines) >= 12:
        p_format += 4
        add_chk("structure", True, "ok", "Structured lines & bullet formatting", "Struktur baris & poin rapi untuk parsing ATS")
    else:
        add_chk("structure", False, "warn", "Few bullet points detected", "Poin bullet terlalu sedikit",
                "Break paragraphs into concise bullet points starting with action verbs.",
                "Pecah paragraf panjang menjadi poin bullet singkat diawali kata kerja aksi.")

    # --- Pillar 2: Contact & Standard Sections (25 pts) ---
    p_sections = 0
    has_email = bool(EMAIL_RE.search(raw))
    has_phone = bool(PHONE_RE.search(raw))
    has_link = bool(LINK_RE.search(raw))
    if has_email:
        p_sections += 5
    if has_phone:
        p_sections += 3
    if has_link:
        p_sections += 4
    add_chk("contact", has_email and (has_phone or has_link), "bad" if not has_email else "warn",
            "Contact info & profile links detected" if (has_email and (has_phone or has_link)) else "Incomplete contact info",
            "Kontak & tautan profil lengkap" if (has_email and (has_phone or has_link)) else "Informasi kontak belum lengkap",
            "Include email, phone, and LinkedIn/GitHub/portfolio URL in plain text.",
            "Cantumkan email, nomor HP, dan link LinkedIn/GitHub/portofolio dalam teks biasa.")

    sec_found = {k: bool(pat.search(raw)) for k, pat in SECTION_PATS.items()}
    p_sections += (5 if sec_found["experience"] else 0) + (3 if sec_found["education"] else 0) + (3 if sec_found["skills"] else 0) + (2 if sec_found["projects"] else 0)
    missing_sec = [k.title() for k, ok in sec_found.items() if not ok]
    add_chk("sections", not missing_sec, "warn",
            "All standard ATS sections present" if not missing_sec else f"Missing standard section(s): {', '.join(missing_sec)}",
            "Semua bagian standar ATS lengkap" if not missing_sec else f"Bagian standar belum ditemukan: {', '.join(missing_sec)}",
            "Use standard headings: Experience, Education, Skills, Projects/Summary.",
            "Gunakan judul bagian standar: Experience, Education, Skills, Projects/Summary.")

    # --- Pillar 3: Impact & Quantification (25 pts) ---
    verbs = set(v.lower() for v in ACTION_VERBS_RE.findall(raw))
    metrics = METRIC_RE.findall(raw)
    p_impact = min(12, len(verbs) * 2) + min(13, len(metrics) * 3)
    add_chk("verbs", len(verbs) >= 5, "warn",
            f"Strong action verbs used ({len(verbs)} unique)", f"Kata kerja aksi kuat ({len(verbs)} variasi)",
            "Start bullets with strong verbs: Built, Architected, Optimized, Reduced, Shipped.",
            "Awali poin pengalaman dengan kata kerja aktif: Built, Architected, Optimized, Reduced.")
    add_chk("metrics", len(metrics) >= 3, "warn",
            f"Quantified achievements found ({len(metrics)} metrics)", f"Pencapaian terukur ditemukan ({len(metrics)} metrik)",
            "Add measurable numbers (e.g. 'reduced latency by 40%', 'served 50k users', 'cut deploy time 3x').",
            "Tambahkan angka nyata (mis. 'pangkas latency 40%', '50rb pengguna aktif', 'percepat deploy 3x').")

    # --- Pillar 4: Tech Skill & Market Fit (25 pts) ---
    res_skills_pairs = extract_skills(raw)
    res_skill_names = [s for s, _ in res_skills_pairs]
    detected_roles = detect_roles(raw, res_skills_pairs)
    p_skills = min(25, len(res_skill_names) * 3) if res_skill_names else 0
    add_chk("skills", len(res_skill_names) >= 5, "warn",
            f"{len(res_skill_names)} technical skills extracted", f"{len(res_skill_names)} skill teknis terdeteksi",
            "Explicitly list your core languages, frameworks, databases, and cloud tools in a Skills section.",
            "Tulis eksplisit bahasa pemrograman, framework, database, dan cloud tools di bagian Skills.")

    rule_pillars = {"format": p_format, "sections": p_sections, "impact": p_impact, "skills": p_skills}
    rule_score = max(0, min(100, p_format + p_sections + p_impact + p_skills))

    # --- Optional / Primary AI Structured Evaluation ---
    ai_err = ""
    ai_data = ai_profile if isinstance(ai_profile, dict) and ai_profile.get("atsScore") is not None else None
    if use_ai and ai_data is None:
        ai_data, ai_err = ai_extract_profile(conn, loker_mod, raw, rule_score=rule_score, lang=lang)

    ai_used = bool(ai_data)
    if ai_used:
        ats_score = _clamp_int(ai_data.get("atsScore"), 0, 100, rule_score)
        pillars = ai_data.get("pillars") or rule_pillars
        # Merge AI-extracted skills + deterministic skills (AI first so priority skills lead)
        merged_skills, seen_sk = [], set()
        for sk in (ai_data.get("skills") or []) + res_skill_names:
            c = canonicalize_skill(sk)
            if c and c.lower() not in seen_sk:
                seen_sk.add(c.lower())
                merged_skills.append(c)
        res_skill_names = merged_skills
        if ai_data.get("primaryRoles"):
            detected_roles = ai_data["primaryRoles"][:3]
    else:
        ats_score = rule_score
        pillars = rule_pillars

    res_skill_set = set(res_skill_names)
    res_skill_low = {s.lower() for s in res_skill_names}
    # Compile extra AI skills that are not in canonical COMPILED_SKILLS
    extra_ai_skill_pats = _compile_kw_pats([s for s in res_skill_names if s.lower() not in CANONICAL_LOWER])
    target_title_pats = _compile_kw_pats(
        (ai_data.get("targetTitles") if ai_used else []) + (ai_data.get("primaryRoles") if ai_used else [])
    )
    exclude_title_pats = _compile_kw_pats(ai_data.get("excludeTitles") if ai_used else [])
    cand_lvl_num = LEVEL_ORDER.get(str((ai_data or {}).get("candidateLevel") or "").lower(), None) if ai_used else None
    work_pref = str((ai_data or {}).get("workPreference") or "any").lower() if ai_used else "any"
    loc_pats = _compile_kw_pats((ai_data or {}).get("locations") if ai_used else [])

    # --- Live Personalization: Match Resume (AI profile + skills) against ALL active jobs in loker.db ---
    rows = conn.execute("SELECT * FROM listings ORDER BY score DESC, posted_ts DESC").fetchall()
    matched_jobs = []
    missing_counter = Counter()
    your_skill_demand = Counter()
    remote_matches = 0
    # Canonical role bucket set from both AI primaryRoles and rule detected_roles
    role_blob = " ".join(detected_roles)
    res_role_set = {rn for rn, pat, _ in COMPILED_ROLES if pat.search(role_blob)} or set(detected_roles)

    for r in rows:
        rd = dict(r)
        title = rd.get("title") or ""
        loc = rd.get("location") or ""
        arr = rd.get("arrangement") or ""
        job_blob = f"{title} {loc} {arr}"

        # Canonical skills in job + any extra AI skills appearing in job title
        job_skills = [s for s, _ in extract_skills(job_blob)]
        for sk_name, sk_pat in extra_ai_skill_pats:
            if sk_name not in job_skills and sk_pat.search(job_blob):
                job_skills.append(sk_name)

        for js in job_skills:
            if js in res_skill_set or js.lower() in res_skill_low:
                your_skill_demand[js] += 1

        job_roles = [rn for rn, pat, _ in COMPILED_ROLES if pat.search(title)]
        matched_sk = [s for s in job_skills if s in res_skill_set or s.lower() in res_skill_low]
        missing_sk = [s for s in job_skills if s not in res_skill_set and s.lower() not in res_skill_low]
        role_hit = bool(res_role_set and set(job_roles) & res_role_set)

        # AI target title hits & exclude title hits
        title_hits = [kw for kw, pat in target_title_pats if pat.search(title)] if ai_used else []
        excl_hits = [kw for kw, pat in exclude_title_pats if pat.search(title)] if ai_used else []

        # Base match percentage
        reasons = []
        pct = 0
        if job_skills:
            sk_ratio = len(matched_sk) / len(job_skills)
            pct = int(round(sk_ratio * 58 + (24 if role_hit else 0) + (6 if len(matched_sk) >= 2 else 0)))
        elif title_hits:
            pct = 60 + min(22, len(title_hits) * 9)
        elif role_hit:
            pct = 58 + min(18, len(res_skill_names) * 2)
        else:
            t_words = {w.lower() for w in re.findall(r"[a-zA-Z]{3,}", title)} - {
                "senior", "junior", "lead", "staff", "manager", "engineer", "developer", "indonesia"
            }
            r_words = {w.lower() for w in words if len(w) >= 3}
            ov = len(t_words & r_words)
            if ov >= 1:
                pct = min(52, 24 + ov * 14)

        # AI-guided adjustments
        if ai_used:
            if title_hits:
                if job_skills:
                    pct += min(16, 8 + len(title_hits) * 4)
                reasons.append("AI Role Fit")
            if excl_hits and not matched_sk:
                pct -= 35
            elif excl_hits:
                pct -= 20
            # Seniority alignment
            jlvl = _job_level(title)
            if cand_lvl_num is not None and jlvl is not None:
                diff = abs(cand_lvl_num - jlvl)
                if diff == 0:
                    pct += 10
                    reasons.append(f"{ai_data['candidateLevel']} Fit")
                elif diff == 1:
                    pct += 4
                elif diff >= 2:
                    pct -= 20
            # Work preference & location alignment
            if work_pref != "any" and work_pref in arr.lower():
                pct += 6
                if work_pref == "remote":
                    reasons.append("Remote Pref")
            if loc_pats and any(pat.search(loc) for _, pat in loc_pats):
                pct += 4

        pct = max(0, min(98, pct))
        if pct >= 38:
            if "remote" in arr.lower():
                remote_matches += 1
            for ms in missing_sk:
                missing_counter[ms] += 1
            matched_jobs.append({
                "key": rd["key"],
                "title": title,
                "company": rd["company"],
                "location": loc,
                "arrangement": arr,
                "salary": rd.get("salary") or "",
                "source": rd.get("source") or "",
                "sourceLabel": loker_mod.SRC_LABEL.get(rd.get("source") or "", rd.get("source") or ""),
                "url": rd.get("direct_url") or rd.get("url") or "",
                "verified": bool(rd.get("direct_url") or rd.get("source") == "company"),
                "age": loker_mod.hours(rd),
                "score": rd.get("score") or 0,
                "matchPct": pct,
                "matchedSkills": matched_sk[:6],
                "missingSkills": missing_sk[:5],
                "reasons": reasons[:3],
                "shared": bool(rd.get("shared_ts")),
            })

    matched_jobs.sort(key=lambda x: (x["matchPct"], x["score"]), reverse=True)
    high_matches = sum(1 for x in matched_jobs if x["matchPct"] >= 60)
    avg_match = round(sum(x["matchPct"] for x in matched_jobs[:20]) / min(20, len(matched_jobs))) if matched_jobs else 0
    skill_gaps = [{"skill": k, "jobs": v} for k, v in missing_counter.most_common(10)]
    your_skills_ranked = [{"skill": s, "jobs": your_skill_demand[s]} for s in res_skill_names]
    your_skills_ranked.sort(key=lambda x: x["jobs"], reverse=True)

    # Optional direct JD comparison
    jd_match = None
    if str(jd_text or "").strip():
        jd_skills = [s for s, _ in extract_skills(jd_text)]
        jd_matched = [s for s in jd_skills if s in res_skill_set or s.lower() in res_skill_low]
        jd_missing = [s for s in jd_skills if s not in res_skill_set and s.lower() not in res_skill_low]
        jd_pct = round(len(jd_matched) * 100 / len(jd_skills)) if jd_skills else 0
        jd_match = {"matchPct": jd_pct, "matched": jd_matched, "missing": jd_missing}

    return {
        "ok": True,
        "filename": filename or "Pasted Resume",
        "pages": pages,
        "wordCount": w_count,
        "atsScore": ats_score,
        "ruleScore": rule_score,
        "aiUsed": ai_used,
        "aiError": ai_err,
        "pillars": pillars,
        "rulePillars": rule_pillars,
        "aiProfile": ai_data if ai_used else None,
        "checks": checks,
        "detectedRoles": detected_roles,
        "yourSkills": your_skills_ranked,
        "skillGaps": skill_gaps,
        "rawPreview": raw[:1800],
        "personalStats": {
            "matchedCount": len(matched_jobs),
            "highMatchCount": high_matches,
            "avgMatch": avg_match,
            "remoteMatches": remote_matches,
            "topMissingSkill": skill_gaps[0]["skill"] if skill_gaps else "",
        },
        "matchedJobs": matched_jobs[:24],
        "jdMatch": jd_match,
    }


def ai_resume_review(conn, loker_mod, text, ats_score, missing_skills, lang="en"):
    """Legacy wrapper: runs full AI profile extraction & returns strengths/fixes/summary."""
    prof, err = ai_extract_profile(conn, loker_mod, text, rule_score=ats_score, lang=lang)
    if not prof:
        return {"error": err or "AI unavailable"}
    return {
        "ok": True,
        "strengths": prof["strengths"],
        "fixes": prof["fixes"],
        "summary": prof["summary"],
        "profile": prof,
    }
