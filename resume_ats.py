#!/usr/bin/env python3
"""Deterministic ATS Resume Checker, Parser (.docx/.txt), Market Analytics & Live Job Matcher.

Zero external dependencies (Python stdlib only). Inspired by Resume-Matcher & OpenResume:
- Transparent 100-point ATS rubric across 4 pillars (Format/Parseability, Contact/Sections, Impact/Metrics, Skill Signal)
- Live personalization against loker.db (Top Matched Jobs, Skill Demand Gaps, Market Analytics)
- Optional Gemini AI deep review using loker.ai_text()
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
    ("C# / .NET", r"\b(c#|\.net|dotnet|asp\.net)\b", "backend"),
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


def analyze_resume(conn, loker_mod, text, filename="", pages=1, jd_text=""):
    """Deterministic ATS score (0-100) + personalized matching against all active jobs in loker.db."""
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
    res_skill_set = set(res_skill_names)
    detected_roles = detect_roles(raw, res_skills_pairs)
    p_skills = min(25, len(res_skill_names) * 3) if res_skill_names else 0
    add_chk("skills", len(res_skill_names) >= 5, "warn",
            f"{len(res_skill_names)} technical skills extracted", f"{len(res_skill_names)} skill teknis terdeteksi",
            "Explicitly list your core languages, frameworks, databases, and cloud tools in a Skills section.",
            "Tulis eksplisit bahasa pemrograman, framework, database, dan cloud tools di bagian Skills.")

    ats_score = max(0, min(100, p_format + p_sections + p_impact + p_skills))

    # --- Live Personalization: Match Resume against ALL active jobs in loker.db ---
    rows = conn.execute("SELECT * FROM listings ORDER BY score DESC, posted_ts DESC").fetchall()
    matched_jobs = []
    missing_counter = Counter()
    your_skill_demand = Counter()
    remote_matches = 0
    res_role_set = set(detected_roles)

    for r in rows:
        rd = dict(r)
        job_blob = f"{rd.get('title') or ''} {rd.get('location') or ''} {rd.get('arrangement') or ''}"
        job_skills = [s for s, _ in extract_skills(job_blob)]
        for js in job_skills:
            if js in res_skill_set:
                your_skill_demand[js] += 1
        job_roles = [rn for rn, pat, _ in COMPILED_ROLES if pat.search(rd.get("title") or "")]

        matched_sk = [s for s in job_skills if s in res_skill_set]
        missing_sk = [s for s in job_skills if s not in res_skill_set]
        role_hit = bool(res_role_set and set(job_roles) & res_role_set)

        # Compute realistic match percentage (0-98%)
        pct = 0
        if job_skills:
            sk_ratio = len(matched_sk) / len(job_skills)
            pct = int(round(sk_ratio * 65 + (28 if role_hit else 0) + (5 if len(matched_sk) >= 2 else 0)))
        elif role_hit:
            # Job title didn't list specific tech stack (e.g. "Senior Backend Engineer") -> use role + resume breadth
            pct = 62 + min(20, len(res_skill_names) * 2)
        else:
            # Fallback title token overlap
            t_words = {w.lower() for w in re.findall(r"[a-zA-Z]{3,}", rd.get("title") or "")} - {"senior", "junior", "lead", "staff", "manager", "engineer", "developer", "indonesia"}
            r_words = {w.lower() for w in words if len(w) >= 3}
            ov = len(t_words & r_words)
            if ov >= 1:
                pct = min(55, 25 + ov * 15)

        if pct >= 35:
            if "remote" in (rd.get("arrangement") or "").lower():
                remote_matches += 1
            for ms in missing_sk:
                missing_counter[ms] += 1
            matched_jobs.append({
                "key": rd["key"],
                "title": rd["title"],
                "company": rd["company"],
                "location": rd.get("location") or "",
                "arrangement": rd.get("arrangement") or "",
                "salary": rd.get("salary") or "",
                "source": rd.get("source") or "",
                "sourceLabel": loker_mod.SRC_LABEL.get(rd.get("source") or "", rd.get("source") or ""),
                "url": rd.get("direct_url") or rd.get("url") or "",
                "verified": bool(rd.get("direct_url") or rd.get("source") == "company"),
                "age": loker_mod.hours(rd),
                "score": rd.get("score") or 0,
                "matchPct": min(98, pct),
                "matchedSkills": matched_sk[:6],
                "missingSkills": missing_sk[:5],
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
        jd_matched = [s for s in jd_skills if s in res_skill_set]
        jd_missing = [s for s in jd_skills if s not in res_skill_set]
        jd_pct = round(len(jd_matched) * 100 / len(jd_skills)) if jd_skills else 0
        jd_match = {"matchPct": jd_pct, "matched": jd_matched, "missing": jd_missing}

    return {
        "ok": True,
        "filename": filename or "Pasted Resume",
        "pages": pages,
        "wordCount": w_count,
        "atsScore": ats_score,
        "pillars": {
            "format": p_format,
            "sections": p_sections,
            "impact": p_impact,
            "skills": p_skills,
        },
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
        "matchedJobs": matched_jobs[:20],
        "jdMatch": jd_match,
    }


def ai_resume_review(conn, loker_mod, text, ats_score, missing_skills, lang="en"):
    """Optional Gemini AI deep review of the uploaded resume."""
    lang_inst = "Answer in clear, concise Bahasa Indonesia." if lang == "id" else "Answer in clear, concise English."
    miss = ", ".join(missing_skills[:8]) or "none"
    prompt = (
        f"You are a senior tech recruiter & ATS specialist. {lang_inst}\n"
        f"Current ATS score: {ats_score}/100. Most demanded missing skills in target job market: {miss}.\n"
        f"Review this resume text and return ONLY 1 JSON object with:\n"
        f'- "strengths": array of 2-3 short strengths\n'
        f'- "fixes": array of 3-4 concrete, high-impact ATS & recruiter improvements\n'
        f'- "summary": 1 rewritten 2-sentence ATS-friendly professional summary tailored to this candidate\n\n'
        f"Resume:\n{str(text or '')[:3500]}"
    )
    txt, err = loker_mod.ai_text(conn, prompt, want_json=True, max_out=900, budget_sec=12.0, max_tries=2)
    if not txt:
        return {"error": err or "AI unavailable"}
    d = loker_mod.json_slice(txt)
    if not isinstance(d, dict):
        return {"error": "Invalid AI JSON response"}
    return {
        "ok": True,
        "strengths": [str(x).strip() for x in (d.get("strengths") or []) if str(x).strip()][:4],
        "fixes": [str(x).strip() for x in (d.get("fixes") or []) if str(x).strip()][:5],
        "summary": str(d.get("summary") or "").strip(),
    }
