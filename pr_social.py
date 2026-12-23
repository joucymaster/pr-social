#!/usr/bin/env python3
"""PR Social manual tracker + screenshot organizer untuk Termux.

Script ini membantu mencatat tugas yang dikerjakan manual, membuka link
tugas, mengorganisasi screenshot asli, dan menghitung estimasi reward lokal.

Script ini TIDAK:
- login ke pr.social atau media sosial;
- menyimpan password, cookie, token, atau OTP;
- melakukan like/follow/comment/view otomatis;
- mengedit, crop, atau mengompresi screenshot;
- mengunggah screenshot otomatis.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

VERSION = "1.5.0"
DATA_FILE = Path.home() / ".pr_social_tracker.json"
BASE_DIR = Path.home() / "cyber-lab" / "pr-social"
SCREENSHOT_DIR = BASE_DIR / "screenshots"
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
DEFAULT_SCREENSHOT_DIRS = [
    Path.home() / "storage" / "shared" / "Pictures" / "Screenshots",
    Path.home() / "storage" / "shared" / "DCIM" / "Screenshots",
    Path.home() / "storage" / "pictures" / "Screenshots",
]

# Prioritas antrean manual: like/follow Instagram/MAX/TikTok/YouTube,
# dengan reward per menit tertinggi sebagai urutan default.
PLATFORM_PRIORITY = {
    "instagram": 0,
    "ig": 0,
    "max": 1,
    "tiktok": 2,
    "tt": 2,
    "youtube": 3,
    "yt": 3,
}
TASK_PRIORITY = {
    "like": 0,
    "follow": 1,
    "subscribe": 1,  # Di YouTube, subscribe diperlakukan setara follow.
}


# ---------------------------------------------------------------------------
# Data tracker
# ---------------------------------------------------------------------------

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_tasks(*, create_if_missing: bool = False) -> list[dict]:
    if not DATA_FILE.exists():
        if create_if_missing:
            return []
        raise SystemExit(
            f"Data tracker belum ada: {DATA_FILE}\n"
            "Buat tugas pertama dengan perintah add."
        )

    try:
        data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Data tracker rusak/tidak terbaca: {exc}") from exc

    if not isinstance(data, list):
        raise SystemExit("Format data tracker tidak valid: harus berupa list.")
    return data


def save_tasks(tasks: list[dict]) -> None:
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = DATA_FILE.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(tasks, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    os.replace(tmp, DATA_FILE)


def find_task(tasks: list[dict], task_id: int) -> dict:
    for task in tasks:
        if task.get("id") == task_id:
            return task
    raise SystemExit(f"Tugas ID {task_id} tidak ditemukan.")


def normalized_key(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value).lower())


def platform_rank(task: dict) -> int:
    return PLATFORM_PRIORITY.get(normalized_key(task.get("platform")), 99)


def task_rank(task: dict) -> int:
    key = normalized_key(task.get("type"))
    for name, rank in TASK_PRIORITY.items():
        if name in key:
            return rank
    return 99


def is_priority_task(task: dict) -> bool:
    return platform_rank(task) < 99 and task_rank(task) < 99


def reward_per_minute(task: dict) -> float:
    try:
        minutes = float(task.get("estimated_minutes", 1) or 1)
    except (TypeError, ValueError):
        minutes = 1.0
    if minutes <= 0:
        minutes = 1.0
    return float(task.get("reward_usd", 0) or 0) / minutes


def priority_sort_key(task: dict, sort_mode: str = "rate") -> tuple:
    """Urutkan tugas prioritas lebih dulu.

    Mode sort:
    - rate: reward per menit tertinggi lebih dulu (default).
    - reward: reward nominal tertinggi lebih dulu.
    - platform: Instagram -> MAX -> TikTok -> YouTube, lalu like -> follow.

    Tugas like/follow pada platform prioritas selalu berada sebelum tugas
    lain. Urutan platform dan jenis tugas menjadi penentu seri.
    """
    priority_group = 0 if is_priority_task(task) else 1
    reward = float(task.get("reward_usd", 0) or 0)
    rate = reward_per_minute(task)
    task_id = int(task.get("id", 0))

    if sort_mode == "rate":
        return (
            priority_group,
            -rate,
            -reward,
            platform_rank(task),
            task_rank(task),
            task_id,
        )
    if sort_mode == "platform":
        return (
            priority_group,
            platform_rank(task),
            task_rank(task),
            -reward,
            -rate,
            task_id,
        )
    # Mode reward: nominal tertinggi.
    return (
        priority_group,
        -reward,
        -rate,
        platform_rank(task),
        task_rank(task),
        task_id,
    )


def sorted_by_priority(
    tasks: list[dict], sort_mode: str = "rate"
) -> list[dict]:
    return sorted(tasks, key=lambda task: priority_sort_key(task, sort_mode))


def format_task(task: dict, *, position: int | None = None) -> str:
    screenshot_state = (
        "screenshot:ada"
        if isinstance(task.get("screenshot"), dict)
        else "screenshot:belum"
    )
    prefix = f"{position}. " if position is not None else ""
    priority_label = "PRIORITAS" if is_priority_task(task) else "biasa"
    return (
        f"{prefix}#{task['id']} [{task['status']}] [{priority_label}] "
        f"{task['platform']} - {task['type']} "
        f"| ${float(task['reward_usd']):.4f} "
        f"| ${reward_per_minute(task):.4f}/menit "
        f"| {screenshot_state} | {task['url']}"
    )


# ---------------------------------------------------------------------------
# Screenshot: validasi, hash, penyalinan, dan pencatatan
# ---------------------------------------------------------------------------

def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def detect_image_type(path: Path) -> str | None:
    """Kenali gambar dari magic bytes, bukan hanya ekstensi file."""
    with path.open("rb") as file:
        header = file.read(16)

    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if header.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "webp"
    if header.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    return None


def slugify(value: object) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(value).lower()).strip("-")
    return slug or "task"


def validate_source(path: Path) -> str:
    path = path.expanduser()
    if not path.exists():
        raise SystemExit(f"File tidak ditemukan: {path}")
    if not path.is_file():
        raise SystemExit(f"Path bukan file: {path}")
    if path.suffix.lower() not in IMAGE_EXTENSIONS:
        allowed = ", ".join(sorted(IMAGE_EXTENSIONS))
        raise SystemExit(f"Ekstensi tidak didukung. Gunakan: {allowed}")

    image_type = detect_image_type(path)
    if image_type is None:
        raise SystemExit("Isi file tidak dikenali sebagai gambar PNG/JPEG/WebP/GIF.")
    return image_type


def attach_screenshot_to_task(
    tasks: list[dict],
    task: dict,
    source: Path,
    *,
    replace: bool = False,
    allow_duplicate: bool = False,
) -> Path:
    """Salin screenshot apa adanya dan catat metadata/hash-nya pada tugas."""
    source = source.expanduser().resolve()
    image_type = validate_source(source)
    digest = sha256_file(source)
    task_id = int(task["id"])

    if task.get("screenshot") and not replace:
        raise SystemExit(
            f"Tugas #{task_id} sudah punya screenshot. "
            "Gunakan --replace jika memang ingin mengganti catatannya."
        )

    duplicates = [
        other
        for other in tasks
        if other.get("id") != task_id
        and isinstance(other.get("screenshot"), dict)
        and other["screenshot"].get("sha256") == digest
    ]
    if duplicates and not allow_duplicate:
        ids = ", ".join(f"#{item['id']}" for item in duplicates)
        raise SystemExit(
            f"Screenshot yang sama sudah dipakai untuk tugas {ids}. "
            "Ditolak untuk mencegah bukti duplikat."
        )

    extension = ".jpg" if image_type == "jpeg" else f".{image_type}"
    now = datetime.now()
    destination_dir = (
        SCREENSHOT_DIR / now.strftime("%Y") / now.strftime("%m") / now.strftime("%d")
    )
    destination_dir.mkdir(parents=True, exist_ok=True)

    filename = (
        f"task-{task_id:04d}_{slugify(task.get('platform'))}_"
        f"{slugify(task.get('type'))}_{now.strftime('%Y%m%d-%H%M%S')}_"
        f"{digest[:8]}{extension}"
    )
    destination = destination_dir / filename

    if source != destination.resolve():
        # copy2 menyalin isi file apa adanya; tidak ada edit/crop/kompresi.
        shutil.copy2(source, destination)

    task["screenshot"] = {
        "path": str(destination),
        "original_name": source.name,
        "sha256": digest,
        "size_bytes": destination.stat().st_size,
        "image_type": image_type,
        "attached_at": now_iso(),
    }
    return destination


def newest_screenshot(extra_dir: str | None = None) -> Path:
    directories = (
        [Path(extra_dir).expanduser()] if extra_dir else DEFAULT_SCREENSHOT_DIRS
    )
    candidates: list[Path] = []

    for directory in directories:
        if directory.is_dir():
            candidates.extend(
                path
                for path in directory.iterdir()
                if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
            )

    if not candidates:
        searched = "\n".join(f"- {directory}" for directory in directories)
        raise SystemExit(
            "Tidak ada screenshot ditemukan di folder berikut:\n"
            f"{searched}\n"
            "Pastikan sudah menjalankan termux-setup-storage dan memberi izin file, "
            "atau gunakan attach dengan path manual."
        )

    return max(candidates, key=lambda path: path.stat().st_mtime)


def confirm_latest(candidate: Path, task_id: int, *, yes: bool) -> bool:
    modified = datetime.fromtimestamp(candidate.stat().st_mtime)
    age_minutes = (datetime.now() - modified).total_seconds() / 60

    print("Screenshot terbaru yang ditemukan:")
    print(candidate)
    print(f"Dimodifikasi: {modified:%Y-%m-%d %H:%M:%S} ({age_minutes:.1f} menit lalu)")

    if yes:
        return True

    answer = input(f"Pasang file ini ke tugas #{task_id}? [y/N] ").strip().lower()
    return answer in {"y", "yes", "ya"}


# ---------------------------------------------------------------------------
# Perintah tracker
# ---------------------------------------------------------------------------

def cmd_add(args: argparse.Namespace) -> None:
    if args.reward < 0:
        raise SystemExit("Reward tidak boleh negatif.")
    if args.minutes <= 0:
        raise SystemExit("Estimasi menit harus lebih besar dari 0.")

    parsed = urlparse(args.url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise SystemExit("URL harus berupa alamat HTTPS yang valid.")

    tasks = load_tasks(create_if_missing=True)
    task = {
        "id": max((item.get("id", 0) for item in tasks), default=0) + 1,
        "platform": args.platform,
        "type": args.task,
        "reward_usd": args.reward,
        "estimated_minutes": args.minutes,
        "url": args.url,
        "status": "pending",
        "created_at": now_iso(),
        "completed_at": None,
        "note": "",
        "screenshot": None,
    }
    tasks.append(task)
    save_tasks(tasks)
    print(f"[OK] Tugas #{task['id']} ditambahkan: {args.platform} / {args.task}")


def cmd_list(args: argparse.Namespace) -> None:
    tasks = load_tasks()
    shown = [
        task
        for task in tasks
        if args.status == "all" or task.get("status") == args.status
    ]
    if not shown:
        print("Tidak ada tugas pada status tersebut.")
        return

    should_sort = args.priority or args.sort is not None
    if should_sort:
        shown = sorted_by_priority(shown, args.sort or "rate")

    for position, task in enumerate(shown, start=1):
        print(format_task(task, position=position if should_sort else None))


def cmd_queue(args: argparse.Namespace) -> None:
    """Tampilkan antrean pending: like/follow IG, MAX, TikTok, YouTube dulu."""
    tasks = [task for task in load_tasks() if task.get("status") == "pending"]
    if not args.all:
        tasks = [task for task in tasks if is_priority_task(task)]

    tasks = sorted_by_priority(tasks, args.sort)
    if args.limit > 0:
        tasks = tasks[: args.limit]

    if not tasks:
        if args.all:
            print("Tidak ada tugas pending.")
        else:
            print(
                "Tidak ada tugas pending prioritas "
                "(like/follow Instagram, MAX, TikTok, YouTube)."
            )
            print("Gunakan queue --all untuk melihat semua tugas pending.")
        return

    sort_labels = {
        "reward": "reward tertinggi",
        "rate": "reward per menit tertinggi",
        "platform": "urutan platform Instagram, MAX, TikTok, YouTube",
    }
    print(
        "Antrean prioritas: like/follow Instagram/MAX/TikTok/YouTube, "
        f"diurutkan berdasarkan {sort_labels[args.sort]}"
    )
    for position, task in enumerate(tasks, start=1):
        print(format_task(task, position=position))


def cmd_next(args: argparse.Namespace) -> None:
    """Tampilkan satu tugas prioritas berikutnya untuk dikerjakan manual."""
    tasks = [
        task
        for task in load_tasks()
        if task.get("status") == "pending" and is_priority_task(task)
    ]
    if not tasks:
        print(
            "Tidak ada tugas pending prioritas "
            "(like/follow Instagram, MAX, TikTok, YouTube)."
        )
        return

    task = sorted_by_priority(tasks, args.sort)[0]
    print("Tugas berikutnya:")
    print(format_task(task, position=1))

    if args.open:
        opener = shutil.which("termux-open-url")
        if opener:
            subprocess.run([opener, task["url"]], check=False)
            print("Link dibuka. Kerjakan sendiri, ambil screenshot, lalu:")
        else:
            print("termux-open-url tidak ditemukan. Buka link di atas manual, lalu:")
        print(f"prs done {task['id']} --latest")


def cmd_login(args: argparse.Namespace) -> None:
    """Buka halaman login pr.social di browser Android.

    Login tetap dilakukan manual di browser. Script tidak meminta,
    menerima, atau menyimpan email, password, cookie, token, maupun OTP.
    """
    url = "https://pr.social/login"
    if args.no_open:
        print(url)
        return

    opener = shutil.which("termux-open-url")
    if opener:
        subprocess.run([opener, url], check=False)
        print("Halaman login pr.social dibuka di browser.")
        print("Login manual di browser; jangan masukkan password ke Termux/script.")
    else:
        print("termux-open-url tidak ditemukan. Buka alamat ini di browser:")
        print(url)
        print("Di Termux, termux-open-url biasanya tersedia dari paket termux-tools.")


def cmd_work(args: argparse.Namespace) -> None:
    """Mode kerja semi-otomatis yang tetap manual pada engagement-nya.

    Script memilih tugas prioritas berikutnya, membuka link, menunggu
    pengguna mengerjakan like/follow sendiri dan mengambil screenshot,
    lalu memasang screenshot terbaru, menandai selesai, dan lanjut ke
    tugas berikutnya. Script tidak melakukan engagement otomatis.
    """
    if args.limit < 0:
        raise SystemExit("--limit tidak boleh negatif.")

    skipped_ids: set[int] = set()
    completed = 0

    print("Mode kerja manual terbantu aktif.")
    print("Script membuka tugas satu per satu; like/follow tetap kamu lakukan sendiri.")
    print("Ketik q untuk berhenti, s untuk melewati tugas saat ini.\n")

    while args.limit == 0 or completed < args.limit:
        tasks = load_tasks()
        pending = [
            task
            for task in tasks
            if task.get("status") == "pending"
            and is_priority_task(task)
            and int(task.get("id", 0)) not in skipped_ids
        ]
        if not pending:
            print("Antrean prioritas selesai atau semua tugas dilewati.")
            break

        task = sorted_by_priority(pending, args.sort)[0]
        print(format_task(task, position=completed + 1))

        if args.no_open:
            print(f"Link: {task['url']}")
        else:
            opener = shutil.which("termux-open-url")
            if opener:
                subprocess.run([opener, task["url"]], check=False)
                print("Link dibuka di aplikasi/browser.")
            else:
                print("termux-open-url tidak ditemukan. Buka link ini manual:")
                print(task["url"])

        try:
            answer = input(
                "Setelah like/follow manual dan screenshot, tekan Enter "
                "[Enter=selesai, s=skip, q=berhenti]: "
            ).strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\nMode kerja dihentikan. Tugas belum ditandai selesai.")
            break

        if answer == "q":
            print("Mode kerja dihentikan.")
            break
        if answer == "s":
            skipped_ids.add(int(task["id"]))
            print(f"Tugas #{task['id']} dilewati untuk sesi ini.\n")
            continue
        if answer:
            print("Input tidak dikenali. Mode kerja dihentikan agar tidak salah tandai.")
            break

        # Muat ulang data sebelum menulis, untuk mengurangi risiko menimpa
        # perubahan yang mungkin terjadi selama pengguna mengerjakan tugas.
        tasks = load_tasks()
        task = find_task(tasks, int(task["id"]))
        candidate = newest_screenshot(args.dir).resolve()
        if not confirm_latest(candidate, int(task["id"]), yes=False):
            print(
                "Screenshot tidak dikonfirmasi. Tugas tetap pending dan "
                "mode kerja dihentikan."
            )
            break

        destination = attach_screenshot_to_task(tasks, task, candidate)
        task["status"] = "done"
        task["completed_at"] = now_iso()
        save_tasks(tasks)
        completed += 1
        print(f"[OK] Tugas #{task['id']} selesai. Screenshot: {destination}\n")

    print(f"Sesi selesai: {completed} tugas ditandai selesai.")


def cmd_open(args: argparse.Namespace) -> None:
    task = find_task(load_tasks(), args.id)
    opener = shutil.which("termux-open-url")
    if opener:
        subprocess.run([opener, task["url"]], check=False)
        print("Link dibuka. Kerjakan sendiri di aplikasi/browser, lalu tandai selesai.")
    else:
        print("termux-open-url tidak ditemukan. Buka manual:")
        print(task["url"])


def cmd_done(args: argparse.Namespace) -> None:
    if args.screenshot and args.latest:
        raise SystemExit("Pilih salah satu: --screenshot PATH atau --latest.")

    tasks = load_tasks()
    task = find_task(tasks, args.id)

    destination: Path | None = None
    if args.latest:
        candidate = newest_screenshot(args.dir).resolve()
        if not confirm_latest(candidate, args.id, yes=args.yes):
            print("Dibatalkan. Tugas tidak ditandai selesai.")
            return
        destination = attach_screenshot_to_task(
            tasks,
            task,
            candidate,
            replace=args.replace,
            allow_duplicate=args.allow_duplicate,
        )
    elif args.screenshot:
        destination = attach_screenshot_to_task(
            tasks,
            task,
            Path(args.screenshot),
            replace=args.replace,
            allow_duplicate=args.allow_duplicate,
        )

    task["status"] = "done"
    task["completed_at"] = now_iso()
    if args.note:
        task["note"] = args.note
    save_tasks(tasks)

    print(f"[OK] Tugas #{args.id} ditandai selesai.")
    if destination is not None:
        print(f"Screenshot: {destination}")


def cmd_stats(_args: argparse.Namespace) -> None:
    tasks = load_tasks()
    pending = [task for task in tasks if task.get("status") == "pending"]
    done = [task for task in tasks if task.get("status") == "done"]
    with_screenshot = [
        task for task in tasks if isinstance(task.get("screenshot"), dict)
    ]
    missing = [
        task
        for task in done
        if not isinstance(task.get("screenshot"), dict)
    ]

    pending_total = sum(float(task.get("reward_usd", 0)) for task in pending)
    done_total = sum(float(task.get("reward_usd", 0)) for task in done)

    print(f"Pending    : {len(pending)} tugas | estimasi ${pending_total:.4f}")
    print(f"Selesai    : {len(done)} tugas | estimasi ${done_total:.4f}")
    print(f"Screenshot : {len(with_screenshot)} tercatat | {len(missing)} tugas selesai belum punya")
    print("Catatan: estimasi lokal, bukan saldo resmi pr.social.")


# ---------------------------------------------------------------------------
# Perintah screenshot
# ---------------------------------------------------------------------------

def cmd_attach(args: argparse.Namespace) -> None:
    tasks = load_tasks()
    task = find_task(tasks, args.id)
    destination = attach_screenshot_to_task(
        tasks,
        task,
        Path(args.path),
        replace=args.replace,
        allow_duplicate=args.allow_duplicate,
    )
    save_tasks(tasks)
    print(f"[OK] Screenshot tugas #{args.id} tersimpan:")
    print(destination)
    print(f"SHA-256: {task['screenshot']['sha256']}")


def cmd_attach_latest(args: argparse.Namespace) -> None:
    tasks = load_tasks()
    task = find_task(tasks, args.id)
    candidate = newest_screenshot(args.dir).resolve()

    if not confirm_latest(candidate, args.id, yes=args.yes):
        print("Dibatalkan. Tidak ada file yang disalin.")
        return

    destination = attach_screenshot_to_task(
        tasks,
        task,
        candidate,
        replace=args.replace,
        allow_duplicate=args.allow_duplicate,
    )
    save_tasks(tasks)
    print(f"[OK] Screenshot tugas #{args.id} tersimpan:")
    print(destination)
    print(f"SHA-256: {task['screenshot']['sha256']}")


def cmd_screenshots(_args: argparse.Namespace) -> None:
    tasks = load_tasks()
    found = False
    for task in tasks:
        screenshot = task.get("screenshot")
        if isinstance(screenshot, dict):
            found = True
            print(
                f"#{task['id']} [{task.get('status')}] "
                f"{task.get('platform')} - {task.get('type')}\n"
                f"    {screenshot.get('path')}"
            )
    if not found:
        print("Belum ada screenshot yang tercatat.")


def cmd_verify_screenshots(_args: argparse.Namespace) -> None:
    tasks = load_tasks()
    checked = 0
    problems = 0

    for task in tasks:
        screenshot = task.get("screenshot")
        if not isinstance(screenshot, dict):
            continue

        checked += 1
        path = Path(str(screenshot.get("path", ""))).expanduser()
        if not path.is_file():
            problems += 1
            print(f"[HILANG] Tugas #{task['id']}: {path}")
            continue

        if sha256_file(path) != screenshot.get("sha256"):
            problems += 1
            print(f"[BERUBAH] Tugas #{task['id']}: hash tidak sama dengan catatan.")
        else:
            print(f"[OK] Tugas #{task['id']}: {path.name}")

    if checked == 0:
        print("Belum ada screenshot untuk diverifikasi.")
    else:
        print(f"Selesai: {checked} diperiksa, {problems} bermasalah.")


def cmd_missing_screenshots(_args: argparse.Namespace) -> None:
    tasks = load_tasks()
    missing = [
        task
        for task in tasks
        if task.get("status") == "done"
        and not isinstance(task.get("screenshot"), dict)
    ]
    if not missing:
        print("Semua tugas selesai sudah punya screenshot tercatat.")
        return

    print("Tugas selesai yang belum punya screenshot:")
    for task in missing:
        print(f"#{task['id']} {task.get('platform')} - {task.get('type')}")


def cmd_doctor(_args: argparse.Namespace) -> None:
    print(f"PR Social Tracker v{VERSION}")
    print(f"Python          : {sys.version.split()[0]}")
    print(f"Data tracker    : {DATA_FILE} ({'ada' if DATA_FILE.exists() else 'belum ada'})")
    print(f"Folder screenshot: {SCREENSHOT_DIR}")
    print(
        "termux-open-url : "
        f"{shutil.which('termux-open-url') or 'tidak ditemukan (normal di luar Termux)'}"
    )
    print("Folder screenshot Android yang diperiksa:")
    for directory in DEFAULT_SCREENSHOT_DIRS:
        state = "ada" if directory.is_dir() else "tidak ditemukan"
        print(f"- {directory} [{state}]")


# ---------------------------------------------------------------------------
# Menu interaktif: input data cukup memilih angka
# ---------------------------------------------------------------------------

def prompt_choice(title: str, options: list[str]) -> int | None:
    """Tampilkan pilihan bernomor. Return indeks 0-based atau None jika batal."""
    while True:
        print(f"\n{title}")
        for index, option in enumerate(options, start=1):
            print(f"  {index}. {option}")
        print("  0. Batal / kembali")
        answer = input("Pilih nomor: ").strip().lower()
        if answer in {"0", "q", "batal"}:
            return None
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return int(answer) - 1
        print("Pilihan tidak valid. Masukkan nomor yang tersedia.")


def prompt_text(label: str, *, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    value = input(f"{label}{suffix}: ").strip()
    return value or default


def parse_decimal(value: str) -> float:
    """Terima desimal titik maupun koma, misalnya 0.004 atau 0,004."""
    normalized = value.strip().replace("$", "").replace(" ", "")
    if "," in normalized and "." not in normalized:
        normalized = normalized.replace(",", ".")
    return float(normalized)


def prompt_decimal(
    label: str, *, default: float | None = None, minimum: float = 0
) -> float | None:
    while True:
        default_text = "" if default is None else str(default)
        value = prompt_text(label, default=default_text)
        if value.lower() in {"q", "batal"}:
            return None
        try:
            number = parse_decimal(value)
        except ValueError:
            print("Angka tidak valid. Contoh: 0.004 atau 0,004")
            continue
        if number < minimum or (minimum == 0 and number <= 0 and "menit" in label.lower()):
            print("Angka harus lebih besar dari 0.")
            continue
        return number


def add_task_wizard() -> None:
    """Form tambah tugas berbasis pilihan agar input di Termux lebih mudah."""
    print("\n=== TAMBAH TUGAS ===")

    platforms = ["Instagram", "MAX", "TikTok", "YouTube", "Lainnya (ketik sendiri)"]
    platform_index = prompt_choice("Platform:", platforms)
    if platform_index is None:
        print("Penambahan tugas dibatalkan.")
        return
    platform = platforms[platform_index]
    if platform.startswith("Lainnya"):
        platform = prompt_text("Nama platform")
        if not platform:
            print("Nama platform kosong. Penambahan tugas dibatalkan.")
            return

    task_types = ["like", "follow", "subscribe", "comment", "view", "Lainnya (ketik sendiri)"]
    type_index = prompt_choice("Jenis misi:", task_types)
    if type_index is None:
        print("Penambahan tugas dibatalkan.")
        return
    task_type = task_types[type_index]
    if task_type.startswith("Lainnya"):
        task_type = prompt_text("Jenis misi")
        if not task_type:
            print("Jenis misi kosong. Penambahan tugas dibatalkan.")
            return

    reward = prompt_decimal("Reward USD (contoh 0,004)")
    if reward is None:
        print("Penambahan tugas dibatalkan.")
        return

    minutes = prompt_decimal("Estimasi waktu menit", default=1.0)
    if minutes is None:
        print("Penambahan tugas dibatalkan.")
        return

    while True:
        url = prompt_text("Link tugas (https://...)")
        if url.lower() in {"q", "batal"}:
            print("Penambahan tugas dibatalkan.")
            return
        parsed = urlparse(url)
        if parsed.scheme == "https" and parsed.netloc:
            break
        print("Link harus diawali https:// dan valid.")

    rate = reward / minutes if minutes else 0
    print("\nPeriksa data:")
    print(f"  Platform : {platform}")
    print(f"  Misi     : {task_type}")
    print(f"  Reward   : ${reward:.4f}")
    print(f"  Estimasi : {minutes:g} menit (${rate:.4f}/menit)")
    print(f"  Link     : {url}")
    confirm = input("Simpan tugas ini? [Y/n] ").strip().lower()
    if confirm in {"n", "no", "tidak", "q"}:
        print("Penambahan tugas dibatalkan.")
        return

    cmd_add(
        argparse.Namespace(
            platform=platform,
            task=task_type,
            reward=reward,
            minutes=minutes,
            url=url,
        )
    )


def menu_summary() -> str:
    try:
        tasks = load_tasks(create_if_missing=True)
    except SystemExit:
        return "Data tracker belum bisa dibaca."
    pending = [task for task in tasks if task.get("status") == "pending"]
    priority = [task for task in pending if is_priority_task(task)]
    done = [task for task in tasks if task.get("status") == "done"]
    return (
        f"Pending prioritas: {len(priority)} | "
        f"Pending total: {len(pending)} | Selesai: {len(done)}"
    )


def cmd_menu(_args: argparse.Namespace) -> None:
    """Menu utama interaktif untuk penggunaan sehari-hari di Termux."""
    while True:
        print("\n" + "=" * 44)
        print(f"  PR SOCIAL TRACKER v{VERSION}")
        print(f"  {menu_summary()}")
        print("=" * 44)
        print("  1. Login pr.social di browser")
        print("  2. Tambah tugas")
        print("  3. Lihat antrean prioritas")
        print("  4. Mode kerja berurutan")
        print("  5. Statistik")
        print("  6. Cek screenshot")
        print("  0. Keluar")

        try:
            choice = input("Pilih nomor: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\nSampai jumpa.")
            return

        try:
            if choice in {"0", "q", "keluar"}:
                print("Sampai jumpa.")
                return
            if choice == "1":
                cmd_login(argparse.Namespace(no_open=False))
            elif choice == "2":
                add_task_wizard()
            elif choice == "3":
                cmd_queue(argparse.Namespace(limit=10, all=False, sort="rate"))
            elif choice == "4":
                cmd_work(
                    argparse.Namespace(limit=0, no_open=False, dir=None, sort="rate")
                )
            elif choice == "5":
                cmd_stats(argparse.Namespace())
            elif choice == "6":
                cmd_verify_screenshots(argparse.Namespace())
                cmd_missing_screenshots(argparse.Namespace())
            else:
                print("Pilihan tidak valid. Masukkan nomor 0-6.")
        except (EOFError, KeyboardInterrupt):
            print("\nDibatalkan. Kembali ke menu.")
        except SystemExit as exc:
            # Error validasi dari sub-perintah ditampilkan tanpa keluar menu.
            if exc.code not in (None, 0):
                print(exc.code)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def add_sort_option(
    parser: argparse.ArgumentParser, *, default: str | None = "rate"
) -> None:
    parser.add_argument(
        "--sort",
        choices=["reward", "rate", "platform"],
        default=default,
        help=(
            "Urutan antrean: rate=reward per menit tertinggi (default), "
            "reward=reward nominal tertinggi, "
            "platform=Instagram, MAX, TikTok, YouTube"
        ),
    )


def add_screenshot_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--replace", action="store_true", help="Ganti catatan screenshot lama")
    parser.add_argument(
        "--allow-duplicate",
        action="store_true",
        help="Izinkan hash screenshot yang sama (tidak disarankan)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Tracker manual pr.social + pengatur screenshot untuk Termux"
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_add = sub.add_parser("add", help="Tambah tugas")
    p_add.add_argument("--platform", required=True, help="Contoh: Instagram")
    p_add.add_argument("--task", required=True, help="Contoh: follow, like, comment")
    p_add.add_argument("--reward", required=True, type=float, help="Reward USD, contoh 0.004")
    p_add.add_argument(
        "--minutes",
        type=float,
        default=1.0,
        help="Estimasi menit pengerjaan untuk hitung reward/menit (default 1)",
    )
    p_add.add_argument("--url", required=True, help="URL HTTPS tugas")
    p_add.set_defaults(func=cmd_add)

    p_list = sub.add_parser("list", help="Lihat tugas")
    p_list.add_argument(
        "--status",
        choices=["pending", "done", "all"],
        default="pending",
    )
    p_list.add_argument(
        "--priority",
        action="store_true",
        help="Urutkan tugas prioritas lebih dulu, default reward per menit tertinggi",
    )
    add_sort_option(p_list, default=None)
    p_list.set_defaults(func=cmd_list)

    p_queue = sub.add_parser(
        "queue",
        help="Antrean pending prioritas like/follow IG, MAX, TikTok, YouTube",
    )
    p_queue.add_argument("--limit", type=int, default=10, help="Jumlah tugas (0 = semua)")
    p_queue.add_argument(
        "--all",
        action="store_true",
        help="Sertakan tugas non-prioritas setelah tugas prioritas",
    )
    add_sort_option(p_queue)
    p_queue.set_defaults(func=cmd_queue)

    p_next = sub.add_parser(
        "next",
        help="Tampilkan satu tugas prioritas berikutnya",
    )
    p_next.add_argument(
        "--open",
        action="store_true",
        help="Buka link tugas berikutnya untuk dikerjakan manual",
    )
    add_sort_option(p_next)
    p_next.set_defaults(func=cmd_next)

    p_login = sub.add_parser(
        "login",
        help="Buka halaman login pr.social di browser (login tetap manual)",
    )
    p_login.add_argument(
        "--no-open",
        action="store_true",
        help="Hanya tampilkan URL login, jangan buka browser",
    )
    p_login.set_defaults(func=cmd_login)

    p_work = sub.add_parser(
        "work",
        help="Mode kerja berurutan: buka tugas, tunggu manual, pasang screenshot",
    )
    p_work.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Maksimal tugas selesai dalam sesi ini (0 = sampai antrean habis)",
    )
    p_work.add_argument(
        "--no-open",
        action="store_true",
        help="Jangan buka link otomatis, hanya tampilkan URL",
    )
    p_work.add_argument("--dir", help="Folder screenshot khusus")
    add_sort_option(p_work)
    p_work.set_defaults(func=cmd_work)

    p_open = sub.add_parser("open", help="Buka link tugas untuk dikerjakan manual")
    p_open.add_argument("id", type=int)
    p_open.set_defaults(func=cmd_open)

    p_done = sub.add_parser("done", help="Tandai selesai, opsional pasang screenshot")
    p_done.add_argument("id", type=int)
    p_done.add_argument("--note", default="", help="Catatan opsional")
    p_done.add_argument("--screenshot", help="Path screenshot yang akan dipasang")
    p_done.add_argument(
        "--latest",
        action="store_true",
        help="Pasang screenshot terbaru setelah konfirmasi",
    )
    p_done.add_argument("--dir", help="Folder screenshot khusus untuk --latest")
    p_done.add_argument("--yes", action="store_true", help="Lewati konfirmasi --latest")
    add_screenshot_options(p_done)
    p_done.set_defaults(func=cmd_done)

    p_stats = sub.add_parser("stats", help="Lihat statistik lokal")
    p_stats.set_defaults(func=cmd_stats)

    p_attach = sub.add_parser("attach", help="Pasang screenshot dari path tertentu")
    p_attach.add_argument("id", type=int)
    p_attach.add_argument("path", help="Path file screenshot")
    add_screenshot_options(p_attach)
    p_attach.set_defaults(func=cmd_attach)

    p_latest = sub.add_parser(
        "attach-latest",
        help="Pasang screenshot terbaru setelah konfirmasi",
    )
    p_latest.add_argument("id", type=int)
    p_latest.add_argument("--dir", help="Folder screenshot khusus")
    p_latest.add_argument("--yes", action="store_true", help="Lewati konfirmasi")
    add_screenshot_options(p_latest)
    p_latest.set_defaults(func=cmd_attach_latest)

    p_screenshots = sub.add_parser("screenshots", help="Lihat screenshot tercatat")
    p_screenshots.set_defaults(func=cmd_screenshots)

    p_verify = sub.add_parser(
        "verify-screenshots",
        help="Periksa keberadaan dan hash screenshot",
    )
    p_verify.set_defaults(func=cmd_verify_screenshots)

    p_missing = sub.add_parser(
        "missing-screenshots",
        help="Lihat tugas selesai yang belum punya screenshot",
    )
    p_missing.set_defaults(func=cmd_missing_screenshots)

    p_doctor = sub.add_parser("doctor", help="Periksa konfigurasi dan folder")
    p_doctor.set_defaults(func=cmd_doctor)

    p_menu = sub.add_parser(
        "menu",
        help="Buka menu interaktif berbasis pilihan nomor",
    )
    p_menu.set_defaults(func=cmd_menu)

    return parser


def main() -> int:
    # Jalankan `prs` tanpa argumen di terminal interaktif untuk membuka menu.
    # Di pipe/script non-interaktif, tampilkan bantuan seperti CLI biasa.
    if len(sys.argv) == 1 and sys.stdin.isatty():
        cmd_menu(argparse.Namespace())
        return 0

    args = build_parser().parse_args()
    args.func(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
