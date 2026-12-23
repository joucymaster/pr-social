# pr-social

Pr Social script termux

## PR Social Tracker untuk Termux

Script Python untuk mencatat tugas manual pr.social, mengatur antrean berdasarkan prioritas, dan mengorganisasi screenshot bukti di Termux Android.

## Fitur

- Tracker tugas: tambah, daftar, buka link, tandai selesai, dan statistik reward lokal.
- Antrean prioritas untuk misi **like/follow** di **Instagram, MAX, TikTok, dan YouTube**.
- Urutan default: **reward per menit tertinggi**.
- Mode urutan alternatif: reward nominal tertinggi atau urutan platform.
- Pengatur screenshot: pasang screenshot terbaru, beri nama rapi, catat SHA-256, deteksi duplikat, verifikasi file, dan cari tugas selesai yang belum punya screenshot.
- Data tersimpan lokal di `~/.pr_social_tracker.json`.
- Screenshot tersimpan di `~/cyber-lab/pr-social/screenshots/`.

## Batasan keamanan

Script ini adalah tracker manual. Script ini **tidak**:

- login ke pr.social atau media sosial;
- menyimpan password, cookie, token, atau OTP;
- melakukan like, follow, comment, subscribe, atau view otomatis;
- mengedit, crop, atau mengompresi screenshot;
- mengunggah screenshot otomatis.

Kerjakan tugas sendiri di aplikasi/browser dan gunakan screenshot asli yang utuh sesuai aturan platform.

## Instalasi di Termux

Install paket dasar:

```bash
pkg update
pkg install -y git python
termux-setup-storage
```

Clone repository dan jalankan installer:

```bash
git clone https://github.com/joucymaster/pr-social.git
cd pr-social
bash install.sh
```

Setelah instalasi, perintah `prs` tersedia:

```bash
prs --version
prs doctor
prs queue
prs next --open
```

Jika perintah `prs` belum ditemukan, buka sesi Termux baru atau jalankan langsung:

```bash
python ~/cyber-lab/pr-social/pr_social.py --version
```

## Update

```bash
cd ~/pr-social
git pull
bash install.sh
```

Sesuaikan path clone jika kamu menyimpannya di folder lain.

## Cara pakai

Tambah tugas:

```bash
prs add \
  --platform Instagram \
  --task like \
  --reward 0.004 \
  --minutes 1 \
  --url "https://contoh.invalid/tugas/1"
```

Lihat antrean prioritas. Default-nya reward per menit tertinggi:

```bash
prs queue
prs next --open
prs list --priority
```

Mode urutan lain:

```bash
prs queue --sort reward
prs queue --sort platform
```

Setelah tugas dikerjakan manual dan screenshot diambil, tandai selesai sekaligus pasang screenshot terbaru:

```bash
prs done 1 --latest
```

Perintah screenshot dan statistik:

```bash
prs screenshots
prs verify-screenshots
prs missing-screenshots
prs stats
prs doctor
prs --help
```

## Catatan estimasi waktu

Isi `--minutes` dengan estimasi waktu pengerjaan yang realistis. Jika tidak diisi, script menganggap tugas berdurasi 1 menit, sehingga reward per menit sama dengan reward nominal.

## Struktur data

- Tracker: `~/.pr_social_tracker.json`
- Script terpasang: `~/cyber-lab/pr-social/pr_social.py`
- Screenshot: `~/cyber-lab/pr-social/screenshots/Tahun/Bulan/Tanggal/`

Jangan commit file data tracker atau screenshot pribadi ke GitHub.
