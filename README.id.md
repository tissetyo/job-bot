# qo-job

[English](README.md) | **Bahasa Indonesia**

Agregator lowongan kerja IT otomatis, dashboard web lokal, dan bot grup WhatsApp berbasis AI yang dibangun dengan **Python stdlib**, **SQLite**, dan **Node.js (Baileys)** — tanpa dependensi Python tambahan, panel lokal aman (`127.0.0.1:8765`), serta dukungan UI multi-bahasa (**English** bawaan + tombol **Bahasa Indonesia**).

---

## Arsitektur

```mermaid
flowchart LR
    S["17+ Sumber Loker & API ATS Resmi"] --> P["loker.py (Tarik, Verifikasi, Skor)"]
    P --> DB[("loker.db (SQLite WAL)")]
    DB --> W["panel.py + web/index.html (Panel Web Lokal)"]
    W --> Q["out/queue.json (Rolling Queue)"]
    W --> OB["wabot/outbox/ (Antrean Kirim Tanpa Jeda)"]
    OB --> L["wabot/listen.mjs (1 Sesi WA Aktif)"]
    L <--> WA["Grup WhatsApp"]
    L <--> AI["Gemini AI (Niat & Gaya Bahasa)"]
    L <--> DB
```

---

## Fitur Utama

- **Dashboard Terpadu Resume AI + ATS:** Upload CV (`.pdf`, `.docx`, `.txt`) atau tempel teks untuk langsung mendapatkan cek ATS instan lalu otomatis diperkaya **analisa CV terstruktur dari Gemini AI** (skor 0–100 di 4 pilar, level senioritas, kelebihan, perbaikan prioritas, dan ringkasan ATS siap pakai). Mesin pencocok database kemudian **menyesuaikan peringkat loker di `loker.db` berdasarkan skill, target posisi, senioritas, dan filter eksklusi hasil AI**, lengkap dengan **Analisis Celah Skill**, **Pratinjau Teks ATS**, dan tren pasar 7 hari.
- **Agregator 17+ Sumber Loker:** Menarik lowongan IT dari papan ATS resmi perusahaan (`Greenhouse`, `Ashby`, `Lever`), portal Indonesia & Asia (`JobStreet`, `LinkedIn`, `Indeed`, `Kalibrr`, `Cake`, `JobStreet SG/MY`, `LinkedIn Asia`, `Kalibrr SEA`), serta portal remote global (`Himalayas`, `WeWorkRemotely`, `Jobicy`, `RemoteOK`, `Remotive`, `Working Nomads`, `Hacker News`, `Python Jobs`, `Y Combinator`, `Arbeitnow`), ditambah impor HTML simpanan browser lewat folder `incoming/`.
- **Halaman Karir Resmi sebagai Sumber Kebenaran:** Otomatis memverifikasi loker ke API JSON publik ATS (`boards-api.greenhouse.io`, `api.lever.co`, `api.ashbyhq.com`) dan halaman detail LinkedIn — menimpa klaim lokasi/remote portal yang meleset, membuang loker yang sudah tutup (`404`), dan berjalan otomatis di background saat sistem idle.
- **Penilaian Mutu & Kelayakan Ketat:** Menyaring penipuan/scam, penalti agen/outsourcing, posisi non-IT, judul bahasa asing non-Inggris/ID, serta loker remote terkunci wilayah luar negeri kecuali eksplisit menerima Indonesia/APAC/Worldwide atau menyediakan Visa Sponsorship/Relokasi.
- **Rolling Queue & Jadwal Terpisah:**
  - **Jadwal Update DB** (`pullSchedule`): menarik loker baru ke SQLite secara otomatis tanpa mengganggu antrean kirim atau menjeda bot grup.
  - **Jadwal Kirim Antrean** (`schedule`): mengirim dari `out/queue.json` dengan interval fleksibel presisi menit (mis. tiap 30m, 45m, 1j, 3j). Setiap 1 loker terkirim langsung hilang dari antrean dan diisi pengganti baru dari DB.
- **Bot Grup WhatsApp Tanpa Jeda (`@loker` / Reply Pesan Bot):**
  - Menggunakan 1 sesi Baileys (`wabot/listen.mjs`) untuk membalas chat grup sekaligus mengirim jadwal lewat `wabot/outbox/` tanpa pernah memutus koneksi bot.
  - Gemini AI memahami permintaan loker berbahasa natural (dengan memori konteks lanjutan 15 menit per pengirim, antrean balasan FIFO per grup, dan gaya balasan yang bisa dikustomisasi).
  - Mendukung **Grup Uji / Mode Test** (`testJids`) terpisah dari grup utama (`allowedJids`) agar aman untuk tes tanpa mengurangi stok loker.
- **UI Multi-Bahasa (`EN` | `ID`):** Default **English**, dapat diganti instan ke **Bahasa Indonesia** lewat tombol di pojok kanan atas panel.

---

## Mulai Cepat

### Prasyarat
- **Python 3.9+** (cukup stdlib bawaan — tidak perlu `pip install`)
- **Node.js 18+** (untuk klien WhatsApp Baileys di folder `wabot/`)
- Opsional: **API Key Google Gemini** untuk fitur bot obrolan AI

### 1. Clone & Konfigurasi

```bash
git clone https://github.com/tissetyo/qo-job.git
cd qo-job
cp config.example.json config.json
```

Pasang dependensi bot WhatsApp:

```bash
cd wabot && npm install && cd ..
```

### 2. Jalankan Panel Lokal

```bash
sh panel.sh start
```

Buka **http://127.0.0.1:8765** di browser (atau klik dua kali `buka-panel.command` di macOS).

Perintah operasional utama:

| Kebutuhan | Perintah |
|---|---|
| Jalankan panel | `sh panel.sh start` |
| Matikan panel + bot | `sh panel.sh stop` |
| Muat ulang setelah ubah kode | `sh panel.sh restart` |
| Cek status | `sh panel.sh status` |
| Buka di browser | `sh panel.sh open` |

### 3. Tautkan WhatsApp & Pilih Grup

1. Buka panel (`http://127.0.0.1:8765`) lalu klik **Tautkan QR** dan pindai lewat **WhatsApp → Perangkat Tertaut**.
2. Masuk ke tab **Jadwal & Grup → Deteksi** untuk memuat daftar grup WA.
3. Tandai grup tujuan utama sebagai **Utama** (`allowedJids`) dan grup eksperimen sebagai **Test** (`testJids`).
4. *(Opsional)* Masuk ke tab **Bot Grup → Gemini AI**, masukkan API Key Gemini, pilih gaya bahasa, lalu aktifkan **Bot @loker**.

---

## Daftar Sumber Loker

| Kategori | Sumber | Catatan |
|---|---|---|
| **ATS Resmi** | `company` (Greenhouse, Ashby, Lever) | Paling akurat; tambah slug di **Pengaturan → Karir Resmi PT** (`ashby:supabase`, `greenhouse:xendit`, dll.) |
| **Indonesia & Asia** | `jobstreet`, `linkedin`, `indeed`, `kalibrr`, `cake`, `jobstreet_sea`, `linkedin_sea`, `kalibrr_sea` | LinkedIn membaca halaman detail asli untuk memastikan `Remote`/`Hibrid`/`Onsite` & deteksi loker tutup |
| **Startup & Tech** | `hn` (Hacker News *Who is Hiring*), `ycombinator`, `pythonjobs` | API publik / RSS |
| **Remote Global** | `himalayas`, `wwr`, `jobicy`, `remoteok`, `remotive`, `workingnomads`, `arbeitnow` | Diverifikasi ke API ATS asli untuk menyaring klaim "Worldwide" palsu |
| **Impor HTML Browser** | `glints`, `glassdoor`, `wellfound`, `nodeflair`, `techinasia` | Simpan halaman hasil pencarian (`Cmd+S → Hanya HTML`) ke `incoming/<platform>.html` lalu klik **Tarik Loker Baru** |

---

## Referensi CLI (`loker.py`)

```bash
# Tarik loker terbaru dari semua sumber aktif
python3 loker.py pull

# Nilai ulang dan bersihkan DB sesuai aturan mutu terbaru
python3 loker.py rejudge

# Verifikasi loker ke API ATS resmi / halaman detail LinkedIn
python3 loker.py verify --limit 15

# Susun antrean kirim dari SQLite (instan, tanpa akses internet)
python3 loker.py queue --limit 10

# Tes mesin pencari bot grup tanpa mengirim ke WhatsApp
python3 loker.py ask --json --dry -- "@loker backend golang remote"

# Lihat statistik database
python3 loker.py stats
```

---

## Deploy 24/7 (GCP Always Free)

Untuk menjalankan `qo-job` 24/7 di VM `e2-micro` Google Cloud:

```bash
export LOKER_GCP_PROJECT="id-project-gcp-kamu"
sh deploy-gcp.sh                # buat VM, pasang dependensi, jalankan service systemd
sh deploy-gcp.sh --update-only  # upload pembaruan kode & restart service
```

Buka panel VM dengan aman lewat terowongan SSH:

```bash
export LOKER_GCP_PROJECT="id-project-gcp-kamu"
sh buka-panel-gcp.command
```

---

## Keamanan & Privasi

- Dashboard hanya listen di **`127.0.0.1`** dan memvalidasi header `Host` untuk mencegah *DNS rebinding*.
- File sensitif lokal diabaikan lewat `.gitignore` dan **tidak boleh di-commit**:
  - `ai.key` (API key Gemini)
  - `wabot/auth/` (kredensial sesi WhatsApp)
  - `config.json` (JID grup & daftar pengirim pribadi)
  - `loker.db*`, `panel.state.json`, `wabot/log/`, `wabot/outbox/`
- Prompt bot grup mengunci output AI ke JSON terstruktur dengan batas panjang balasan sehingga aman dari *prompt injection*.

---

## Lisensi

MIT
