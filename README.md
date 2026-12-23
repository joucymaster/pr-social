# pr-social

Pr Social script termux

## PR Social Tracker untuk Termux

Script Python untuk mencatat tugas manual pr.social, mengatur antrean berdasarkan prioritas, dan mengorganisasi screenshot bukti di Termux Android.

## Fitur

- Tracker tugas: tambah, daftar, buka link, tandai selesai, dan statistik reward lokal.
- Antrean prioritas untuk misi **like/follow** di **Instagram, MAX, TikTok, dan YouTube**.
- Urutan default: **reward per menit tertinggi**.
- Mode urutan alternatif: reward nominal tertinggi atau urutan platform.
- Mode kerja berurutan `prs work`: script membuka tugas prioritas satu per satu, menunggu pengguna mengerjakan like/follow manual dan mengambil screenshot, lalu memasang screenshot, menandai selesai, dan lanjut ke tugas berikutnya.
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

### Menu interaktif (paling mudah)

Setelah instalasi, jalankan `prs` tanpa argumen atau `prs menu`:

```bash
prs
```

Tampilan menu berbasis pilihan nomor:

```text
============================================
  PR SOCIAL TRACKER
  Pending prioritas: 0 | Pending total: 0 | Selesai: 0
============================================
  1. Login pr.social di browser
  2. Tambah tugas
  3. Lihat antrean prioritas
  4. Mode kerja berurutan
  5. Statistik
  6. Cek screenshot
  0. Keluar
```

Pada menu **Tambah tugas**, platform dan jenis misi dipilih dengan nomor. Reward dapat ditulis dengan koma desimal, misalnya `0,004`. Script menampilkan ringkasan data sebelum menyimpannya.

Buka halaman login pr.social di browser Android:

```bash
prs login
```

Login dilakukan manual di browser. Script tidak meminta atau menyimpan email, password, cookie, token, maupun OTP. Jangan masukkan kredensial ke Termux atau script.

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

Mode kerja berurutan yang paling praktis:

```bash
prs work
```

Script akan membuka tugas prioritas berikutnya. Kerjakan like/follow sendiri, ambil screenshot, kembali ke Termux, tekan Enter, lalu konfirmasi screenshot terbaru. Setelah itu script menandai tugas selesai dan membuka tugas berikutnya. Ketik `s` untuk melewati tugas atau `q` untuk berhenti. Batasi jumlah tugas dalam satu sesi dengan misalnya `prs work --limit 10`.

Setelah tugas dikerjakan manual dan screenshot diambil, kamu juga bisa menandai selesai sekaligus memasang screenshot terbaru secara manual:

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


## Mission Lab lokal: login + auto-misi dummy

`lab/mission_lab.py` adalah laboratorium cybersecurity lokal untuk mempelajari form login, session cookie, CSRF token, cookie jar, antrean misi, reward per menit, dan rate limit.

Script ini **bukan bot pr.social**. Server hanya berjalan di `127.0.0.1`, akun dan misinya dummy, dan client menolak host selain `localhost`, `127.0.0.1`, atau `::1` sebelum meminta password.

Menu pilihan lab:

```bash
python lab/mission_lab.py
```

atau:

```bash
python lab/mission_lab.py menu
```

Menu menyediakan auto-misi semua, auto-misi terbatas, laporan terakhir, server lokal, client lokal, dan info keamanan lab.

Auto-misi dan laporan langsung di Termux:

```bash
python lab/mission_lab.py auto
```

Laporan menampilkan total misi, berhasil, gagal, misi prioritas selesai, reward dummy, estimasi waktu manual, durasi eksekusi, dan rincian setiap misi. Laporan JSON dan teks juga disimpan ke `~/cyber-lab/pr-social/lab-reports/`. Gunakan `--no-report` bila hanya ingin laporan tampil di Termux, atau `--limit 3` untuk membatasi jumlah misi.

Perintah `demo` tetap tersedia sebagai alias alur yang sama:

```bash
python lab/mission_lab.py demo
```

Server dan client terpisah di dua sesi Termux:

```bash
python lab/mission_lab.py server
python lab/mission_lab.py client
```

Akun dummy default adalah `student` / `lab-only`. Ganti lewat environment variable `LAB_USER` dan `LAB_PASSWORD` bila ingin latihan konfigurasi.
