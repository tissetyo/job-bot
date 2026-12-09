# Loker — panel lokal bot berbagi loker di WhatsApp

Alat kecil di Mac ini untuk: ambil loker dari banyak sumber → cek halaman karir asli perusahaan →
nilai mutunya → susun antrean → kirim ke grup WhatsApp → dan menjawab `@loker` di grup pakai "otak" Gemini.

Tanpa dependensi tambahan: Python stdlib + SQLite + Node/Baileys. Panel cuma listen di
`127.0.0.1:8765`, tidak terbuka ke jaringan.

---

## 1. Nyalakan dan matikan

### Jalan di Mac (bawaan)

| Kebutuhan | Perintah |
|---|---|
| Buka panel (paling gampang) | klik dua kali `buka-panel.command` |
| Lewat terminal | `sh panel.sh start` lalu `open http://127.0.0.1:8765` |
| Status | `sh panel.sh status` (panel hidup/mati + penyimak grup hidup/mati) |
| Matikan | `sh panel.sh stop` (sekaligus mematikan penyimak) |
| Muat ulang kode | `sh panel.sh restart` |
| Buka browser saja | `sh panel.sh open` |

Nyalakan sendiri saat Mac nyala (opsional):

```sh
cp wabot/com.qoder.lokerpanel.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.qoder.lokerpanel.plist
```

Hapus dengan `launchctl unload` lalu buang file plist-nya. Yang ikut hidup saat panel start:
**penyimak grup** kalau sakelar *nyala sendiri* aktif di kartu "Dengar grup".

### Jalan 24/7 di GCP (Always Free, e2-micro)

```sh
sh deploy-gcp.sh                # buat VM + setup + upload + service systemd
sh deploy-gcp.sh --update-only  # kode baru: upload ulang + restart, tanpa bikin VM
```

Lalu klik dua kali `buka-panel-gcp.command` di Mac: ia membuat terowongan SSH
(`-L 8765:127.0.0.1:8765`) dan membuka panel dari VM. Jendela itu harus tetap terbuka selama
dipakai; ditutup hanya memutus tampilan, bot di VM tetap jalan.

> ⚠️ `deploy-gcp.sh` meng-upload **seluruh folder `loker/`** kecuali `node_modules`, `panel.pid`,
> `listen.pid`, `__pycache__`, `.git`. Artinya `wabot/auth/` (sesi WhatsApp = setara kredensial),
> `ai.key`, dan `config.json` ikut pindah ke disk VM. Jaga project GCP-nya privat, dan kalau VM
> pernah dipakai orang lain atau dibuang: putuskan perangkat di WhatsApp, lalu hapus VM.

---

## 2. Operasi harian (lewat panel)

Urutan yang aman:

1. **Update DB** / **Tarik Loker Baru** — tarik kerjaan terbaru dari sumber aktif ke `loker.db`.
   Kolom kata kunci di sebelahnya mempersempit pencarian sumber yang mendukungnya.
2. **Cek Karir Resmi** — buka loker di situs aslinya, timpa lokasi/sistem kerja dengan fakta
   perusahaan, buang yang 404 / tidak terima Indonesia. Jalan otomatis juga di latar belakang.
3. **Susun Antrean** — saring (kata kunci, skor minimal, umur maksimal, remote saja) →
   ditulis ke `out/queue.json`. Ini yang akan dikirim.
4. **Pratinjau** — menjalankan seluruh alur kirim TAPI tidak ada yang keluar ke WhatsApp.
   Baca dulu kalimat pembukanya.
5. **Kirim Semua** — baru ini benar-benar mengirim ke grup terpilih. Butuh dua kali tekan.
   Atau kirim sepotong: tombol **Kirim** di satu baris antrean.

Kartu penting:

- **Sumber** — centang sumber mana yang ikut saat Update DB. Ada pintasan *Semua* dan *Utama*.
- **Jadwal Update DB** (`pullSchedule`) + **Jadwal Kirim Antrean** (`schedule`) — masing-masing
  punya sakelar sendiri dan daftar jam. "Kirim sungguhan saat jadwal" MATI = jadwal cuma pratinjau.
- **Karir Resmi PT (ATS)** — daftar papan ATS yang dipakai, mis. `greenhouse:xendit`, `ashby:supabase`.
- **Blokir Perusahaan** — nama di daftar ini tidak pernah masuk antrean.
- **Deteksi grup** — grup yang diikuti nomor bot + jumlah anggota; *Pilih* untuk menentukan tujuan.
  Ada **grup uji** (`testJids`) terpisah dari grup asli (`allowedJids`) — aman untuk eksperimen.
- **Log Kirim** — riwayat pesan yang benar-benar keluar.

Kirim tidak lagi memutus sambungan: panel menaruh pekerjaan ke `wabot/outbox/` dan penyimak yang
sudah online yang mengirim, jadi bot tetap tersambung (fallback ke `send.mjs` kalau penyimak mati).

---

## 3. Sumber loker

| Sumber | Cara ambil | Catatan |
|---|---|---|
| `company` | papan ATS perusahaan (Greenhouse / Ashby / Lever) + halaman karir | paling akurat, butuh `companyBoards` |
| `himalayas`, `wwr`, `jobicy`, `workingnomads`, `remoteok`, `remotive` | API/RSS publik | lokasi sering meleset → wajib **Cek Karir Resmi** |
| `jobstreet` | halaman pencari (menyamar sebagai browser) | paling banyak loker Indonesia, tapi sering diblok |
| `linkedin` | pencariaan "guest" tanpa login | sering kosong karena tembok login |
| `hn` | API Algolia: thread "Who is hiring?" | sedikit tapi bersih |
| `pythonjobs` | RSS papan kerja python.org | |
| `jobstreet_sea` | SEEK GraphQL (SG & MY) | ketat: hanya yang menawarkan visa/relokasi atau remote yang terbuka ASEAN/APAC |
| `linkedin_sea` | LinkedIn guest, remote saja, SG/MY/TH/VN/JP/PH + 2 badan iklan dibaca per negara | hampir semuanya tertahan aturan visa — lihat bagian 4 |
| `kalibrr_sea` | API Kalibrr `country=Philippines/Malaysia/Singapore` | PH ~100 kartu/tarikan, mayoritas on-site sehingga tertahan |
| `arbeitnow` | API publik | Eropa-heavy |
| **`indeed`** | **API pencarian aplikasi HP Indeed** (otomatis) | simpanan HTML tetap diterima sebagai cadangan |
| **`kalibrr`** | **API pencarian publik `kalibrr.com/api/job_board/search`** (otomatis) | hanya kartu bernegara Indonesia; tanggal tayang + gaji angka |
| **`cake`** | **halaman SSR `cake.me`** (otomatis) | satu halaman terbaru saja; sering menolak → cadangan HTML |
| **`ycombinator`** | **halaman `workatastartup.com/jobs`** (otomatis) | 29 loker terbaru; filter halaman tidak berfungsi |
| `glints`, `glassdoor`, `nodeflair`, `wellfound`, `techinasia` | **simpanan HTML dari browser** | tembok anti-bot — lihat "Lima yang dikunci" |

### Indeed

Situs `id.indeed.com` dikunci Cloudflare: membuka halamannya dari skrip dibalas **403** dan RSS-nya
sudah **404**. Yang tidak dikunci adalah pintu pencarian aplikasi HP-nya,
`apis.indeed.com/graphql` — cara yang dipakai juga oleh [JobSpy](https://github.com/speedyapply/JobSpy).
Jadi Indeed ikut **Update DB** tanpa kamu sentuh apa pun:

```sh
python3 loker.py pull --source indeed
```

Kueri bawaan ada di `INDEED_TANYA` (loker.py) dan jendela umurnya `INDEED_USIA_JAM` (72 jam).
Kolom kata kunci di kartu Update DB menggantikannya sementara (maksimal 6). Jeda antar permintaan
`INDEED_GAP` = 5 detik, satu kali pull = 6 permintaan.

Yang kamu dapat dari API ini lebih lengkap daripada dari halaman web: tanggal tayang pasti (bukan
tebak-tebak), gaji angka dari perusahaan, kota, label seperti "Fresh graduate"/"Full-time", dan kalau
perusahaan membuka loker di situs sendiri, **tautan aslinya yang dikirim ke grup**, bukan tautan Indeed.
Gaji taksiran Indeed sengaja tidak dipakai — itu angka Google, bukan angka perusahaan. Kalau gaji
rupiah di bawah sejuta per bulan (hampir pasti tersimpan dalam satuan ribu), angkanya tidak ditulis.

Indeed tercatat sebagai **sumber ID-natif** (`ID_NATIVE_SOURCES`), jadi loker-nya tidak dibuang hanya
karena kotanya "Jakarta" atau "Tangerang"; yang lokasinya eksplisit negara lain tetap ditolak.

**Cadangan kalau API-nya mati** (Indeed bisa saja mengganti kunci atau versinya): simpan halaman dari
browser, `incoming/indeed.html` tetap dibaca.

1. Buka pencarian dengan **filter Tanggal** — contoh:
   `https://id.indeed.com/jobs?q=backend%20developer&l=Jakarta&fromage=3`
   (kartu HTML tidak menempel tanggal; tanpa `fromage=N` umur loker tidak terbaca dan skornya turun
   + dapat flag `TANGGAL-TIDAK-JELAS`)
2. **Cmd+S → "Hanya HTML"** → simpan sebagai `loker/incoming/indeed.html`
3. Tekan **Update DB** — file terpakai dipindah ke `incoming/paket/` dengan cap waktu, jadi tidak
   dihitung dua kali

### Kalibrr, Cake, Y Combinator

Ketiganya ikut **Update DB** tanpa langkah tambahan:

```sh
python3 loker.py pull --source kalibrr,cake,ycombinator
```

- **`kalibrr`** — halamannya butuh JavaScript, tapi API pencariannya membalas JSON polos dan tidak
  dikunci. Satu function = maksimal `KALIBRR_HAL` × `KALIBRR_BATAS` kartu (300), jeda `KALIBRR_GAP`
  = 4 detik, dan kuerinya selalu menempel `country=Indonesia` karena feed aslinya mencampur
  Indonesia dengan Filipina. Yang diambil: dua function di `KALIBRR_FUNGSI` (`IT and Software`,
  `Media and Creatives`).
- **`cake`** — datanya menempel di `__NEXT_DATA__` halaman `cake.me/jobs?locations=Indonesia`.
  `?page=2` dibalas halaman anti-pagination ("請從第 1 頁開始瀏覽"), jadi hanya halaman pertama
  (± 600 kartu) yang dibaca. Situs ini kadang membalas **403** setelah beberapa permintaan —
  itu pendinginan reputasi IP, biasanya pulih sendiri; kalau butuh sekarang, pakai cadangan HTML.
- **`ycombinator`** — kartu loker ada di atribut `data-page=` (Inertia) pada
  `workatastartup.com/jobs`, 29 loker terbaru. Parameter `page`, `remote=true`, `q=` terbukti
  diabaikan saat render, dan URL detail loker mengembalikan 404 — jadi tautannya ke halaman
  perusahaan. Isinya mayoritas loker AS, jadi hampir semuanya berhenti di filter lokasi; yang
  lolos hanya yang benar-benar Indonesia/remote.

### Lima yang dikunci (Glints, Glassdoor, NodeFlair, Wellfound, Tech in Asia)

Sudah dicoba satu-satu dan memang tidak bisa dibuka dari skrip tanpa memasang apa pun:

| Platform | Yang terjadi |
|---|---|
| `glints` | firewall sendiri: halaman "Glints - Firewall" + `meta refresh 360`, bukan Cloudflare |
| `glassdoor` | Cloudflare "Just a moment" di semua jalur, termasuk `/api/v1/jobSearch` |
| `nodeflair` | Cloudflare; datanya baru muncul setelah JavaScript jalan |
| `wellfound` | halaman kosong (React ambil data sendiri) **dan** `robots.txt` melarang `/search`, `?role=*`, `/_jobs/`; API Partner butuh kunci |
| `techinasia` | cangkang JavaScript; RSS-nya hanya berisi berita |

Kelima nama itu punya label dan alias di mesin (jadi `loker backend glassdoor` dan sejenisnya
dipahami), tapi **tidak muncul sebagai centang di kartu Sumber** — memang tidak ada penarik yang bisa
dipanggil. Jalannya lewat file. Kalau kamu **Simpan Halaman → Hanya HTML** ke `loker/incoming/`
dengan salah satu nama ini,

```
incoming/glints.html   incoming/glassdoor.html   incoming/nodeflair.html
incoming/wellfound.html   incoming/techinasia.html   incoming/cake.html
incoming/ycombinator.html   incoming/indeed.html   incoming/kalibrr.html
```

**Update DB** akan membacanya lebih dulu, sebelum sumber mana pun menyentuh internet. Namanya yang
menentukan platformnya, bukan isinya. Yang dibaca adalah blok `application/ld+json` bertipe
`JobPosting` — format yang dipakai hampir semua papan loker untuk Google for Jobs, jadi selama
halamannya tampil di browser, datanya bisa diambil: judul, perusahaan, lokasi, gaji, tanggal,
susunan kerja, dan deskripsi. File yang sudah dipakai dipindah ke `incoming/paket/`.

Cara tercepat: buka halaman pencariannya, Cmd+S "Hanya HTML", tekan Update DB. Butuh 30 detik,
dan hasilnya masuk ke skor, filter kelayakan, dan antrean yang sama dengan sumber otomatis.

---

## 4. Cek karir resmi (anti lokasi palsu & ghost job)

`loker.py verify` menelusuri dari cepat ke mahal:

1. URL loker dicek langsung ke API Greenhouse/Lever/Ashby (aman, tanpa browser). 404 → lowongan
   ditutup → baris dibuang sebelum pernah dikirim.
2. Kalau bukan ATS, cari domain perusahaan → tautan "Careers" → papan ATS perusahaan.
3. Kalau masih buntu, AI dipakai sebagai pencarian terbalik (`ai_reverse_find_ats`) untuk menebak
   pintu karir yang benar, lalu diverifikasi lagi ke web.
4. Fakta dari halaman asli (lokasi, remote/WFO/Hybrid, gaji, tanggal) **menimpa** klaim portal,
   lalu loker dinilai ulang. Lulus → flag `TERVERIFIKASI-KARIR`; sudah dicek → `AI-CEK` supaya
   tidak dimahalkan dua kali.

Jalan otomatis: thread *idle_verifier* memanggil `verify --limit 3` tiap 5 menit saat tidak ada
pekerjaan lain — tidak menahan run-lock, jadi tombol manualmu tidak pernah antre di belakangnya.

### WWR wajib konfirmasi dulu (tidak pernah dikirim atas namanya sendiri)

WeWorkRemotely adalah papan iklan: isi field `region` adalah **harapan pengiklan**, bukan fakta —
"Anywhere in the World" dipakai untuk loker yang di ATS-nya tertulis
"San Francisco, CA, US; Remote, US". Tautan tombol Apply-nya juga tidak bisa diambil: seluruh
situs membalas **403** ke skrip (hanya `/remote-jobs.rss` yang terbuka) dan URL apply baru
disisipkan JavaScript, jadi tidak ada di RSS maupun di HTML halaman.

Makanya ada `WAJIB_KONFIRMASI` (loker.py, di samping `ID_NATIVE_SOURCES`): **satu loker WWR hanya
boleh masuk antrean kalau `verify` sudah menemukan loker yang sama di karir/ATS perusahaan**,
yaitu saat `direct_url` terisi. Yang belum ketemu ditahan, dan setiap kali antrean disusun kamu
diberi tahu jumlahnya:

```
10 loker wwr ditahan sampai ketemu halaman karir aslinya (tekan Cek Karir Resmi, atau biarkan idle mengisinya)
```

Kalau loker itu memang hanya untuk AS/Jepang/Jerman, ATS menolaknya dan barisnya dibuang — yang
terjadi pada tiga kandidat "Worldwide" saat diuji: Pinterest → *San Francisco, CA, US; Remote, US*,
Databricks → *Tokyo, Japan*, Databricks → *Munich, Germany*. Tautan yang akhirnya dikirim ke grup
pun tautan ATS perusahaan, bukan tautan WWR.

Sumber lain yang kamu tidak percaya bisa ikut aturan yang sama: tambahkan namanya ke
`WAJIB_KONFIRMASI`. `pull_wwr` sendiri sekarang menulis `Worldwide` (bukan kalimat papan),
membuang `utm_*` dari URL, dan menyimpan deklarasi papan + pintu karir tebakan ke deskripsi
supaya langkah verifikasi punya bahan.

### Loker luar negeri: hanya dikirim kalau visa/relokasi jelas

Pekerjaan luar negeri boleh ikut — dengan syarat ada konfirmasi soal pindah atau izin kerja.
**Aturannya: kirim kalau remote seluruh dunia ATAU teks iklan menyebut dukungan visa/relokasi;
yang luar negeri tanpa keterangan ditahan.** Yang tertahan tidak masuk DB (alasan pembuangan
dicetak saat `pull`: `luar Indonesia tanpa bukti visa/relokasi: ...`).

Tiga regex di bagian atas `loker.py` yang menentukannya:

| Bendera | Pencocok | Artinya |
|---|---|---|
| `VISA-SPONSOR` | `VISA_OK_RE` | ada penawaran: "visa sponsorship is available", "we will sponsor/relocate", "relocation assistance", "applicants from anywhere" |
| `VISA-TIDAK` | `VISA_NO_RE` | ada penolakan: "no visa sponsorship", "Visa sponsorship: Not available", "unable to provide ... sponsorship", "must already be authorized to work", "only local candidates" |
| (penahan) | `LOCK_KAKU_RE` | "USA Only", "Europe only", "EMEA", "LATAM" — kalimat relokasi **tidak** membatalkan klaim ini, lokernya tetap ditahan |

Yang dicari adalah kata yang **menawarkan**, bukan yang menyebut visa: "provide your valid visa"
dan "Virtualisation technologies (KVM, VMware)" harus tetap kosong. Urutan penilaian juga
sengaja kaku — satu kalimat penolakan membatalkan semua kalimat penawaran di iklan yang sama,
karena "tidak jelas" harus berujung tahan, bukan kirim.

Kenapa wujudnya bendera, bukan kolom? Tabel `listings` tidak menyimpan `description`, jadi
hasil pembacaan teks harus ikut tersimpan sebagai flag; `judge()` menulis `VISA-SPONSOR` /
`VISA-TIDAK`, dan saat baris dinilai ulang tanpa teks (`rejudge_db`, `pending`) jawaban lama
dipakai ulang — kalau tidak, setiap penilaian ulang menghapus bukti dan antrean luar negeri
tiba-tiba menjadi "tanpa keterangan".

Buktinya sering ada di bagian bawah iklan, jadi `pangkas_bukti()` menyelamatkan kalimat
visa/relokasi ke ekor deskripsi sebelum teks dipotong. Contoh nyata dari papan WWR: tubuh iklan
Anthropic rata-rata 9.000 karakter dan "Visa sponsorship: We do sponsor visas!" baru muncul di
karakter ke-5.006 — dipotong buta di 2.600 membuat lokernya terlihat tanpa keterangan.

Fakta dari halaman ATS menang: `verify` menimpa `description` dengan teks resmi perusahaan lalu
menilai ulang, jadi klaim papan ("Anywhere in the World") yang ternyata "Remote, AMER" tanpa
bukti visa akan ditahan dengan alasan visa:

```
[DITOLAK-ASLI] Supabase - Partner Solutions Architect -> luar Indonesia tanpa bukti visa/relokasi: Remote, AMER
```

Setiap loker luar yang jadi dikirim membawa satu baris keterangan (lihat bagian 9). Loker dalam
negeri tidak pernah menampilkannya.

Diukur pada tarikan langsung 674 kartu dari tujuh papan (wwr, himalayas, remoteok, remotive,
workingnomads, jobicy, arbeitnow): 9 loker luar negeri lolos **berkat** aturan ini (semuanya
karena kalimat relokasi/visa yang benar-benar ditulis pengiklan, mis. "Relocation assistance is
provided for those willing to relocate including visa sponsorship where applicable"), dan **0**
loker yang dulu lolos menjadi tertahan. 36 kalimat jebakan (penawaran, penolakan, dan berita
distraksi seperti "we will cover up to £150 in expenses") semuanya dinilai benar.

### Loker Asia: relokasi ke SG/MY/TH/VN/JP/PH diperlakukan sama

Pindah ke Singapura atau Tokyo tetap pindah — aturannya sama dengan loker Eropa, tidak ada keringanan
karena "masih Asia". Yang ditambah hanya jalur suplainya:

| Sumber | Isi | Catatan |
|---|---|---|
| `jobstreet_sea` | JobStreet Singapura & Malaysia (SEEK GraphQL), 6 kata kunci termasuk "visa sponsorship" dan "relocation assistance" | kartu dibuang saat penarikan kalau tidak menawarkan visa/relokasi **dan** tidak remote-yang-terbuka-ASEAN |
| `linkedin_sea` | LinkedIn guest, remote saja (`f_WT=2`), 6 negara: SG, MY, TH, VN, JP, PH | papan khas Asia (JobsDB TH, NodeFlair, GaijinPot) semuanya diblokir Cloudflare atau cuma mengirim cangkang JavaScript; `location` pencarian guest menerima negara apa pun |
| `kalibrr_sea` | Kalibrr Philippines + Malaysia + Singapore | parameter `country` API-nya berfungsi; MY/SG biasanya kosong, PH ~100 kartu |

`pull_linkedin_sea` membaca **badan iklan** untuk `LI_SEA_BACA` (2) kartu teratas tiap negara lewat
`li_deskripsi()` — kartu LinkedIn hanya berisi judul, perusahaan, dan kota, dan tiga hal itu tidak
cukup untuk memutuskan visa. Dibatasi 2 kartu karena host yang sama membalas 429 kalau dipacu, dan
tarikan berjalan tiap jam.

Keterbukaan wilayah dikenali `SEA_TERBUKA_RE` ("open to candidates from ASEAN", "remote from anywhere",
"covering APAC"). Kata "indonesia" atau "worldwide" yang muncul begitu saja **tidak** cukup: pola
lamanya membuat iklan Apple "build for customers worldwide" ikut terkirim seolah-olah menerima WNI.

Konsekuensinya harus disebut jujur: kartu Asia hampir tidak pernah menulis dukungan visa, jadi
tarikan 60 kartu LinkedIn Asia + 100 kartu Kalibrr Filipina menghasilkan **0** loker baru — ditahan
dengan alasan `luar Indonesia tanpa bukti visa/relokasi` dan `on-site/hibrid di luar Indonesia`.
Aturannya memang begitu; menambah sumber tidak menambah kiriman selama iklannya diam soal pindah.

### Susunan satu kali kirim (`pick` + `utamakan_remote`)

Antrean tidak lagi murni urutan skor:

- Kandidat diambil **per kelas** (`REMOTE-ID`/`ID-LOKAL`, `REMOTE-GLOBAL`, `LUAR-VISA`, sisanya).
  Kalau cuma membaca beberapa baris teratas menurut skor, loker remote dunia yang skornya di bawah
  tumpukan loker lokal tidak pernah ikut terkumpul — persis alasan loker remote tidak muncul-muncul.
- Slot diisi bergantian: satu loker yang bisa dikerjakan dari Indonesia, satu remote sedunia.
- `maxForeignPerRun` (bawaan 2; tuas **Batas loker luar** di Pengaturan, CLI `--max-foreign`)
  membatasi loker yang mewajibkan pindah negara. Slot sisanya sengaja kosong, tidak diisi loker asing.
- `MAX_SAMA_PERUSAHAAN = 2`: satu kali kirim pernah terisi enam loker Canonical berturut-turut.
- Baris tanpa tanggal (`posted_ts IS NULL` — Jobicy dan sebagian halaman karir) tetap lolos filter
  umur dan dinilai +12 (bukan +30, bukan 0): umur yang tidak diketahui bukan berarti lokernya layak.
- Kelas dibaca dari bendera yang ditulis saat tarikan (`REMOTE-ID`, `ID-LOKAL`, `REMOTE-GLOBAL`,
  `LUAR-VISA`), karena tabel `listings` tidak menyimpan badan iklan. Ganti aturan kelas → jalankan
  `python3 loker.py rejudge` supaya benderanya ikut diperbarui.

Hasil penilaian ulang 5 Des (692 baris): 618 dipertahankan, 74 ditahan. Komposisi kelas:
`ID-LOKAL` 396, `REMOTE-GLOBAL` 99, `LUAR-VISA` 21, `REMOTE-ID` 12, tanpa kelas 90 (semuanya sudah
pernah dikirim). Tujuh slot berikutnya: 4 loker Indonesia + 3 remote sedunia, 0 penempatan luar.

---

## 5. Dengar `@loker` di grup (penyimak)

Penyimak = `wabot/listen.mjs`, satu proses Node yang sambung terus ke WhatsApp.

Alur satu pesan:

1. Pesan harus dari grup yang dipilih, dan bukan dari kita sendiri.
2. Harus ada pemicu: mention asli, `@<angka LID>`, atau `@loker` / `@bot` / nama bot.
3. Pengirim harus lolos **daftar Izinkan** — kecuali **`allowAll`** aktif (semua orang boleh nyapa).
4. Kuota: batas total sejam (`maxPerHour`), batas satu orang sejam (`perSenderPerHour`),
   jeda antar jawaban satu grup (`groupCooldownSec`), dan jeda per orang untuk pertanyaan
   yang sama (`askCooldownH`).
5. Kalau lolos, jeda beberapa detik, lalu jawab sebagai balasan pesan tadi.

Yang perlu kamu tahu:

- `config.json` dibaca ulang saat berubah — mengganti izin/keluaran tidak perlu restart sambungan
  (ada baris `IZIN 1 -> 2 orang` di log).
- **Izinkan** di samping nama yang pernah nyapa; kalau format alamatnya tidak dikenali, ia hilang
  sendiri saat simpan (pesan `buang`).
- Pesan ber-`@` yang tidak kena pemicu dicatat `LEWAT` supaya ketahuan kenapa diam.
- `wabot/log/listen.ready` = tanda sesi sudah siap; panel memakainya sebelum kirim.

```sh
tail -f wabot/log/listen.log                 # apa yang terjadi
python3 loker.py ask -- "loker backend remote"   # lihat jawaban TANPA WhatsApp
node wabot/listen.mjs --sim "loker jakarta"      # alur lengkap, jangan kirim
```

---

## 6. Otak AI (Gemini)

Dua tahap, supaya fakta loker tidak pernah diubah model:

1. **Intent** — kalimat bebas kamu → filter terstruktur (sumber, peran, kota, remote, gaji, umur).
   Jawaban model harus JSON; kalau kepotong, masih ditambal lalu dipakai.
2. **Framing** — model cuma menulis kalimat pembuka; daftar loker tetap teks asli dari basis data.
   Kalimat pembuka di-cache per kombinasi, jadi pertanyaan serupa tidak bayar dua kali.

**Gaya bahasa** adalah kolom teks bebas (bukan dropdown). Ketik apa saja, mis. `budak korporat`.
Gaya ikut jadi bagian kunci cache, jadi menggantinya benar-benar mengubah kalimat.

Kartu "Otak AI":

- **Simpan kunci** — ditulis ke `ai.key` (hak akses 600). Tidak pernah masuk config, database, log,
  atau URL. **Hapus** membuang file itu.
- **Sinkronkan model** — ambil daftar model yang bisa dipakai kunci ini.
- **Cek koneksi** — pastikan model terpilih benar-benar tersedia.
- **Uji kecepatan** — timbang tiap model dengan soal mirip soal asli; hasilnya memilih urutan
  cadangan (sehat → belum tahu → mati).
- **sisa panggilan N/batas** + **isi ulang** — batas per jam di panel ini saja; kuota asli Google
  tidak ikut terisi. Hitungan bertambah hanya untuk jawaban yang berhasil.

```sh
python3 loker.py ai --models        # daftar model
python3 loker.py ai --ping          # uji kecepatan
python3 loker.py ai "loker remote gaji 10jt" --contoh
```

---

## 7. Tuas pengaman

Semuanya di `config.json` dan ada tombolnya di panel. Nilai bawaan sengaja pelan.

| Kunci | Arti | Aman |
|---|---|---|
| `allowedJids` | grup asli yang boleh dikirimi | kosong = kirim ke grup asli diblokir |
| `testJids` | grup uji | pakai ini waktu mencoba alur kirim |
| `enabledSources` | sumber yang ikut Update DB | matikan yang sering kena bot |
| `blockedCompanies` | daftar hitam nama perusahaan | saring rekruter bermasalah |
| `maxPerRun` | maksimal pesan per sekali kirim | kecil (≤ 7) |
| `delayMinSec` / `delayMaxSec` | jeda acak antar pesan | 45 / 90 |
| `minScore` / `maxAgeH` / `remoteOnly` | ambang mutu, umur, remote saja | 40 / 72 |
| `listen.allowSenders` | siapa yang boleh nyuruh bot jawab | daftar pendek |
| `listen.allowAll` | semua orang boleh nyapa | MATI-kan kalau grup ramai |
| `listen.maxPerHour` / `perSenderPerHour` | kuota jawaban | 30 / 10 |
| `listen.groupCooldownSec` / `askCooldownH` | jeda grup / jeda pertanyaan sama | 8 / 4 |
| `ai.maxCallsPerHour` | batas panggilan model sejam | 40 |
| `schedule.live` | jadwal boleh kirim sungguhan | false = pratinjau |
| `pullSchedule.enabled` / `schedule.enabled` | pekerjaan otomatis | nyalakan setelah yakin |

Aturan pakai yang dijaga: nomor bot = nomor cadangan, volume kecil, jeda panjang, selalu pratinjau
dulu, dan tidak ada yang masuk grup tanpa kamu tekan tombol.

---

## 8. Terminal (kalau tidak mau buka browser)

```sh
python3 loker.py pull                              # semua sumber aktif (+ incoming/*.html lebih dulu)
python3 loker.py pull --source indeed              # hanya Indeed; file simpanan tetap ikut dibaca
python3 loker.py pull --source kalibrr,cake,ycombinator   # tiga sumber baru yang otomatis
python3 loker.py ingest incoming/glints.html       # impor file HTML — nama file = platformnya
python3 loker.py ingest incoming/indeed.html       # (Indeed pakai parser kartunya sendiri)
python3 loker.py ingest incoming/jobstreet.json    # impor JSON
python3 loker.py verify --limit 5                  # cek karir resmi 5 loker teratas
python3 loker.py verify --key <key> --force        # paksa satu loker
python3 loker.py queue --query developer --limit 3 --min-score 40 --max-age-h 336
python3 loker.py wa --query developer              # cetak blok pesan, tidak mengirim
python3 loker.py ask -- "loker indeed backend"     # jawab pertanyaan tanpa WhatsApp
python3 loker.py mark <key>                        # tandai sudah dishare
python3 loker.py stats                             # isi basis data + flag
cd wabot && node send.mjs --dry                    # pratinjau
cd wabot && node send.mjs --live                   # kirim sungguhan
cd wabot && node send.mjs --live <key>             # kirim satu loker
sh wabot/run.sh                                    # pull + queue + pratinjau (untuk cron)
```

---

## 9. Bentuk pesan yang dikirim

Teks polos, tanpa emoji per baris:

```
*JUDUL PEKERJAAN*
PT Perusahaan · Jakarta, DKI Jakarta · WFO
Gaji Rp 8.000.000 - Rp 12.000.000 per bulan
Tayang 20 jam lalu
https://id.jobstreet.com/id/job/12345678
```

Baris `Catatan:` hanya muncul untuk peringatan yang benar-benar berisiko (agensi, sudah lama,
ghost job, tanggal tidak jelas) — bukan untuk gaji yang tidak ditulis.

Loker luar negeri selalu membawa satu baris `Visa/relokasi:` (yang dalam negeri tidak), karena
itu satu-satunya dasar dia boleh dikirim:

```
*Manufacturing Engineer*
The Exploration Company · Bordeaux, France
Tayang 12 jam lalu
Relokasi: penempatan Prancis - iklannya menyebut dukungan visa atau bantuan pindah
https://www.arbeitnow.fr/jobs/companies/the-exploration-company/manufacturing-engineer-bordeaux-73299
```

Negaranya ditulis dalam bahasa Indonesia lewat `negeri_loker()` (Singapura, Malaysia, Jepang,
Prancis, Swiss, ...) supaya anggota tahu ke mana loker itu mengajak pindah tanpa harus membuka
tautan dulu. Lokasi yang tidak dikenali ("Remote - EMEA") dibiarkan tanpa nama negara.

Tiga varian lain: `Visa/relokasi: tidak perlu pindah, remote untuk seluruh dunia` (remote global,
diprioritaskan di atas kalimat visa karena itu jawaban yang lebih berguna), `sponsor visa tidak
disebut tersedia untuk posisi ini` (`VISA-TIDAK`), dan `belum disebut, pastikan dulu boleh melamar
dari Indonesia` (baris lama yang dibuat sebelum aturan ini ada).

---

## 10. Kalau bermasalah

| Gejala | Penyebab paling mungkin | Cek |
|---|---|---|
| Indeed 0 loker | API-nya berganti (kunci/versi aplikasi Indeed) | pakai cadangan: simpan halaman ber-`fromage` ke `incoming/indeed.html` |
| Skor Indeed rendah + `TANGGAL-TIDAK-JELAS` | datang dari file HTML tanpa filter Tanggal | buka ulang dengan `&fromage=3` lalu simpan lagi |
| `cake` 0 diambil (403) | Cake mendinginkan IP setelah beberapa permintaan | tunggu beberapa jam, atau simpan halamannya ke `incoming/cake.html` |
| `ycombinator` 29 diambil → 0 entri baru | wajar: isinya loker AS, filter lokasi membuangnya | cek `python3 loker.py stats` setelah simpanan manual |
| Antrean sepi padahal WWR ramai | loker WWR ditahan sampai ketemu halaman karir aslinya (`WAJIB_KONFIRMASI`) | tekan **Cek Karir Resmi**, atau biarkan idle bekerja; pesan `N loker wwr ditahan...` menyebut jumlahnya |
| `[glints] / [glassdoor] / [nodeflair] ... diblok` | Cloudflare / firewall mereka, bukan bug panel | simpan halaman dari browser ke `incoming/<nama>.html` |
| `nama file tidak menyebut platform` saat Update DB | file di `incoming/` tidak mirip nama platform mana pun | ganti nama: `incoming/glassdoor.html`, `incoming/wellfound.html`, dst. |
| `403` / halaman kosong saat pull | situs menolak bot (Indeed, JobStreet, LinkedIn) | ambil lewat browser → `ingest`, matikan sumbernya sementara |
| `otak: aturan (...)` | jawaban model bukan JSON / model mati | `ai --ping`, ganti model, lihat `catatan` |
| Diam saat di-mention | belum diizinkan, kuota habis, pemicu tidak kena, `askCooldownH` | `tail wabot/log/listen.log` (`SKIP` / `LEWAT`) |
| Tombol **Izinkan** tidak hilang | format alamat tidak dikenali (`@s.whatsapp.net` / `@lid` / `@g.us`) | lihat pesan `buang` saat menyimpan |
| AI berhenti di tengah jam | kuota per jam habis | tekan **isi ulang** |
| Grup tidak muncul | bot belum diundang / sesi mati | **Deteksi grup**, lalu **Tautkan nomor** |
| Kirim diblokir | `allowedJids` kosong | pilih grup di kartu Grup |
| Loker hilang sendiri sebelum kirim | 404 / non-ID saat **Cek Karir Resmi** | lihat baris `[DITOLAK-ASLI]` di log |
| Loker luar ditahan padahal ada kata "visa" | yang ditulis adalah syarat pelamar ("provide your valid visa") atau penolakan sponsor | cari `tanpa bukti visa/relokasi` pada log `pull`; `VISA-TIDAK` terlihat sebagai badge di kartu Database |
| Antrean didominasi loker luar negeri | `VISA-SPONSOR` meloloskan loker yang dulu ditahan, dan hari itu loker Indonesia yang segar sedikit | `python3 loker.py wa --limit 7` (tanpa `--mark`, hanya cetak) sebelum menekan susun antrean |
| Panel error aneh | kode terbaru belum kebaca | `sh panel.sh restart` |

Log: `log/panel.out`, `wabot/log/listen.log`, `wabot/log/bot.log`, `wabot/log/listen.state.json`,
`wabot/outbox/*.log`, `log/launchd.out` (kalau pakai launchd).

---

## 11. File dan privasi

```
loker/
  panel.py            server + API lokal + penjadwal + idle_verifier
  loker.py            mesin: pull, verify, nilai, antrean, jawab, AI
  config.json         semua pengaturan (alamat grup/pengirim — jangan di-upload)
  ai.key              kunci Gemini, hak akses 600, jangan pernah dibagikan
  loker.db            basis data loker
  out/queue.json      antrean yang akan dikirim
  incoming/           file impor manual (indeed.html, glints.html, glassdoor.html, cake.html, ...)
  incoming/paket/     file terpakai, arsip dengan cap waktu
  panel.state.json    cap jadwal + grup hasil deteksi
  web/index.html      layar panel
  deploy-gcp.sh       pasang/perbarui panel di GCP
  buka-panel-gcp.command  terowongan SSH ke panel di GCP
  wabot/
    listen.mjs        penyimak grup + pengirim via outbox
    send.mjs          pengirim mandiri
    wa.mjs            koneksi + QR
    outbox/           titipan kirim untuk sesi yang sedang online
    auth/             SESI WHATSAPP = setara kredensial. Jangan pernah masuk git,
                      folder bersama, atau cloud drive.
```

Isi `.gitignore`: `ai.key`, `loker.db`, `out/`, `log/`, `__pycache__/`, `wabot/auth/`, `config.json`.
Sudah kucoret sekalian — jangan dihapus dari sana hanya supaya "ikut ke repo".
