#!/usr/bin/env python3
"""
Mission Lab: simulasi login + auto-misi yang AMAN dan LOKAL.

Tujuan belajar:
- form login, session cookie, dan CSRF token
- HTTP client dengan cookie jar
- mengambil antrean misi dari API lokal
- mengurutkan misi berdasarkan reward per menit
- menyelesaikan misi dummy secara otomatis
- rate limit sederhana di server

Batasan keamanan yang disengaja:
- server hanya bind ke 127.0.0.1
- client menolak host selain localhost/127.0.0.1/::1
- akun dan misi semuanya dummy
- script ini bukan bot untuk pr.social atau media sosial asli

Jalankan demo satu perintah:
    python lab/mission_lab.py demo

Atau jalankan server dan client terpisah di dua sesi Termux:
    python lab/mission_lab.py server
    python lab/mission_lab.py client

Akun dummy default:
    username: student
    password: lab-only

Ubah akun dummy lewat environment variable LAB_USER dan LAB_PASSWORD.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import hmac
import html
import http.cookiejar
import json
import os
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict, deque
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

VERSION = "1.2.0"
HOST = "127.0.0.1"
DEFAULT_PORT = 8765
ALLOWED_HOSTS = {"localhost", "127.0.0.1", "::1"}
PRIORITY_PLATFORMS = ["Instagram", "MAX", "TikTok", "YouTube"]
PRIORITY_TYPES = {"like", "follow", "subscribe"}


def lab_username() -> str:
    return os.environ.get("LAB_USER", "student")


def lab_password() -> str:
    return os.environ.get("LAB_PASSWORD", "lab-only")


def password_digest(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def fresh_missions() -> list[dict[str, Any]]:
    return [
        {
            "id": 1,
            "platform": "Instagram",
            "type": "like",
            "reward_usd": 0.004,
            "estimated_minutes": 1.0,
            "title": "Dummy Instagram like mission",
            "status": "pending",
        },
        {
            "id": 2,
            "platform": "TikTok",
            "type": "follow",
            "reward_usd": 0.009,
            "estimated_minutes": 2.0,
            "title": "Dummy TikTok follow mission",
            "status": "pending",
        },
        {
            "id": 3,
            "platform": "YouTube",
            "type": "subscribe",
            "reward_usd": 0.012,
            "estimated_minutes": 2.0,
            "title": "Dummy YouTube subscribe mission",
            "status": "pending",
        },
        {
            "id": 4,
            "platform": "MAX",
            "type": "like",
            "reward_usd": 0.003,
            "estimated_minutes": 0.5,
            "title": "Dummy MAX like mission",
            "status": "pending",
        },
        {
            "id": 5,
            "platform": "Instagram",
            "type": "comment",
            "reward_usd": 0.020,
            "estimated_minutes": 1.0,
            "title": "Dummy non-priority comment mission",
            "status": "pending",
        },
    ]


def mission_sort_key(mission: dict[str, Any]) -> tuple[Any, ...]:
    platform = str(mission.get("platform", ""))
    mission_type = str(mission.get("type", "")).lower()
    reward = float(mission.get("reward_usd", 0))
    minutes = max(float(mission.get("estimated_minutes", 1)), 0.01)
    is_priority = platform in PRIORITY_PLATFORMS and mission_type in PRIORITY_TYPES
    platform_order = (
        PRIORITY_PLATFORMS.index(platform) if platform in PRIORITY_PLATFORMS else 99
    )
    return (
        0 if is_priority else 1,
        -(reward / minutes),
        -reward,
        platform_order,
        int(mission.get("id", 0)),
    )


class LabState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.missions = fresh_missions()
        self.sessions: dict[str, dict[str, str]] = {}
        self.csrf_tokens: set[str] = set()
        self.request_times: dict[str, deque[float]] = defaultdict(deque)
        self.rate_limit = 60
        self.rate_window_seconds = 60

    def rate_limited(self, client_ip: str) -> bool:
        now = time.monotonic()
        with self.lock:
            times = self.request_times[client_ip]
            while times and now - times[0] > self.rate_window_seconds:
                times.popleft()
            if len(times) >= self.rate_limit:
                return True
            times.append(now)
            return False


STATE = LabState()


class LabHandler(BaseHTTPRequestHandler):
    server_version = "MissionLab/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        sys.stderr.write("[server] %s - %s\n" % (self.address_string(), format % args))

    def send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def send_html(self, status: int, body_text: str) -> None:
        body = body_text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length", "0") or "0")
        return self.rfile.read(length) if length > 0 else b""

    def session(self) -> dict[str, str] | None:
        cookie_header = self.headers.get("Cookie", "")
        cookies: dict[str, str] = {}
        for part in cookie_header.split(";"):
            if "=" in part:
                name, value = part.strip().split("=", 1)
                cookies[name] = value
        session_id = cookies.get("lab_session", "")
        with STATE.lock:
            return STATE.sessions.get(session_id)

    def require_session(self) -> dict[str, str] | None:
        session = self.session()
        if session is None:
            self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "login required"})
        return session

    def do_GET(self) -> None:
        if STATE.rate_limited(self.client_address[0]):
            self.send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "rate limit exceeded"})
            return

        path = urllib.parse.urlparse(self.path).path
        if path == "/":
            csrf = secrets.token_urlsafe(24)
            with STATE.lock:
                STATE.csrf_tokens.add(csrf)
            self.send_html(
                HTTPStatus.OK,
                f"""<!doctype html>
<html lang="id"><head><meta charset="utf-8"><title>Mission Lab</title></head>
<body>
<h1>Mission Lab Lokal</h1>
<p>Server dummy untuk belajar session, CSRF, dan antrean misi.</p>
<form method="post" action="/login">
  <input type="hidden" name="csrf_token" value="{html.escape(csrf)}">
  <label>Username <input name="username" autocomplete="username"></label><br>
  <label>Password <input name="password" type="password" autocomplete="current-password"></label><br>
  <button type="submit">Login dummy</button>
</form>
</body></html>""",
            )
            return

        if path == "/api/me":
            session = self.require_session()
            if session:
                self.send_json(HTTPStatus.OK, {"username": session["username"]})
            return

        if path == "/api/missions":
            session = self.require_session()
            if not session:
                return
            with STATE.lock:
                missions = [dict(mission) for mission in STATE.missions]
            missions.sort(key=mission_sort_key)
            self.send_json(
                HTTPStatus.OK,
                {"missions": missions, "csrf_token": session["csrf_token"]},
            )
            return

        self.send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def do_POST(self) -> None:
        if STATE.rate_limited(self.client_address[0]):
            self.send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "rate limit exceeded"})
            return

        path = urllib.parse.urlparse(self.path).path
        if path == "/login":
            form = urllib.parse.parse_qs(self.read_body().decode("utf-8"))
            csrf = form.get("csrf_token", [""])[0]
            username = form.get("username", [""])[0]
            password = form.get("password", [""])[0]

            with STATE.lock:
                csrf_valid = csrf in STATE.csrf_tokens
                STATE.csrf_tokens.discard(csrf)

            username_valid = hmac.compare_digest(username, lab_username())
            password_valid = hmac.compare_digest(
                password_digest(password), password_digest(lab_password())
            )
            if not csrf_valid:
                self.send_json(HTTPStatus.FORBIDDEN, {"error": "invalid CSRF token"})
                return
            if not (username_valid and password_valid):
                self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "invalid dummy credentials"})
                return

            session_id = secrets.token_urlsafe(32)
            session_csrf = secrets.token_urlsafe(24)
            with STATE.lock:
                STATE.sessions[session_id] = {
                    "username": username,
                    "csrf_token": session_csrf,
                }

            body = json.dumps({"ok": True, "username": username}).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header(
                "Set-Cookie",
                f"lab_session={session_id}; Path=/; HttpOnly; SameSite=Strict",
            )
            self.end_headers()
            self.wfile.write(body)
            return

        match = re.fullmatch(r"/api/missions/(\d+)/complete", path)
        if match:
            session = self.require_session()
            if not session:
                return
            csrf = self.headers.get("X-CSRF-Token", "")
            if not hmac.compare_digest(csrf, session["csrf_token"]):
                self.send_json(HTTPStatus.FORBIDDEN, {"error": "invalid CSRF token"})
                return

            mission_id = int(match.group(1))
            with STATE.lock:
                mission = next(
                    (item for item in STATE.missions if item["id"] == mission_id),
                    None,
                )
                if mission is None:
                    self.send_json(HTTPStatus.NOT_FOUND, {"error": "mission not found"})
                    return
                already_done = mission["status"] == "done"
                mission["status"] = "done"
                result = dict(mission)

            self.send_json(
                HTTPStatus.OK,
                {"ok": True, "already_done": already_done, "mission": result},
            )
            return

        self.send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})


def make_server(port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((HOST, port), LabHandler)


def cmd_server(args: argparse.Namespace) -> None:
    server = make_server(args.port)
    print(f"Mission Lab server berjalan di http://{HOST}:{args.port}")
    print(f"Akun dummy: {lab_username()} / {lab_password()}")
    print("Tekan Ctrl+C untuk berhenti.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer berhenti.")
    finally:
        server.server_close()


def validate_local_base_url(base_url: str) -> str:
    parsed = urllib.parse.urlparse(base_url)
    if parsed.scheme != "http" or parsed.hostname not in ALLOWED_HOSTS:
        raise SystemExit(
            "Ditolak: client lab hanya boleh terhubung ke http://localhost, "
            "http://127.0.0.1, atau http://[::1]."
        )
    return base_url.rstrip("/")


class LabClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = validate_local_base_url(base_url)
        self.cookie_jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cookie_jar)
        )
        self.csrf_token = ""

    def request(
        self,
        path: str,
        *,
        data: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, str]:
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            headers=headers or {},
            method="POST" if data is not None else "GET",
        )
        try:
            with self.opener.open(request, timeout=10) as response:
                return response.status, response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def login(self, username: str, password: str) -> None:
        status, body = self.request("/")
        if status != 200:
            raise SystemExit(f"Gagal membuka halaman login lab: HTTP {status}")

        match = re.search(r'name="csrf_token" value="([^"]+)"', body)
        if not match:
            raise SystemExit("CSRF token tidak ditemukan di halaman login lab.")

        form = urllib.parse.urlencode(
            {
                "csrf_token": match.group(1),
                "username": username,
                "password": password,
            }
        ).encode("utf-8")
        status, body = self.request(
            "/login",
            data=form,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        if status != 200:
            raise SystemExit(f"Login dummy gagal: HTTP {status} {body}")
        print(f"[OK] Login dummy berhasil sebagai {username}")

    def missions(self) -> list[dict[str, Any]]:
        status, body = self.request("/api/missions")
        if status != 200:
            raise SystemExit(f"Gagal mengambil misi dummy: HTTP {status} {body}")
        payload = json.loads(body)
        self.csrf_token = str(payload["csrf_token"])
        missions = list(payload["missions"])
        missions.sort(key=mission_sort_key)
        return missions

    def complete(self, mission: dict[str, Any]) -> None:
        status, body = self.request(
            f"/api/missions/{mission['id']}/complete",
            data=b"{}",
            headers={
                "Content-Type": "application/json",
                "X-CSRF-Token": self.csrf_token,
            },
        )
        if status != 200:
            raise RuntimeError(
                f"HTTP {status} saat menyelesaikan misi dummy "
                f"#{mission['id']}: {body}"
            )
        reward = float(mission["reward_usd"])
        minutes = float(mission["estimated_minutes"])
        print(
            f"[DONE] #{mission['id']} {mission['platform']} / {mission['type']} "
            f"| ${reward:.4f} | ${reward / minutes:.4f}/menit"
        )

    def run_auto_missions(
        self, *, delay: float, limit: int
    ) -> dict[str, Any]:
        started_at = datetime.now(timezone.utc)
        started = time.monotonic()
        missions = [m for m in self.missions() if m.get("status") == "pending"]
        if limit > 0:
            missions = missions[:limit]

        print(f"Antrean misi dummy: {len(missions)} misi")
        results: list[dict[str, Any]] = []
        for mission in missions:
            if delay > 0:
                time.sleep(delay)
            reward = float(mission["reward_usd"])
            minutes = float(mission["estimated_minutes"])
            result: dict[str, Any] = {
                "id": int(mission["id"]),
                "platform": str(mission["platform"]),
                "type": str(mission["type"]),
                "priority": (
                    str(mission["platform"]) in PRIORITY_PLATFORMS
                    and str(mission["type"]).lower() in PRIORITY_TYPES
                ),
                "reward_usd": reward,
                "estimated_minutes": minutes,
                "reward_per_minute": reward / minutes if minutes else 0,
                "status": "failed",
                "error": None,
            }
            try:
                self.complete(mission)
                result["status"] = "done"
            except RuntimeError as exc:
                result["error"] = str(exc)
                print(f"[FAIL] #{mission['id']} {exc}")
            results.append(result)

        finished_at = datetime.now(timezone.utc)
        done = [item for item in results if item["status"] == "done"]
        failed = [item for item in results if item["status"] != "done"]
        return {
            "lab": "mission_lab",
            "version": VERSION,
            "started_at": started_at.isoformat(),
            "finished_at": finished_at.isoformat(),
            "duration_seconds": round(time.monotonic() - started, 3),
            "total_missions": len(results),
            "done": len(done),
            "failed": len(failed),
            "priority_done": sum(1 for item in done if item["priority"]),
            "total_reward_usd": round(
                sum(float(item["reward_usd"]) for item in done), 6
            ),
            "estimated_minutes": round(
                sum(float(item["estimated_minutes"]) for item in done), 3
            ),
            "results": results,
        }


def format_report(report: dict[str, Any]) -> str:
    lines = [
        "",
        "=" * 52,
        "LAPORAN AUTO MISI LAB LOKAL",
        "=" * 52,
        f"Waktu mulai     : {report['started_at']}",
        f"Waktu selesai   : {report['finished_at']}",
        f"Durasi eksekusi : {report['duration_seconds']:.3f} detik",
        f"Total misi      : {report['total_missions']}",
        f"Berhasil        : {report['done']}",
        f"Gagal           : {report['failed']}",
        f"Prioritas selesai: {report['priority_done']}",
        f"Reward dummy    : ${report['total_reward_usd']:.4f}",
        f"Estimasi manual : {report['estimated_minutes']:g} menit",
        "",
        "Rincian misi:",
    ]
    if not report["results"]:
        lines.append("  Tidak ada misi pending.")
    for index, item in enumerate(report["results"], start=1):
        status = "DONE" if item["status"] == "done" else "FAIL"
        priority = " [PRIORITAS]" if item["priority"] else ""
        lines.append(
            f"  {index}. [{status}] #{item['id']} "
            f"{item['platform']} / {item['type']}{priority} | "
            f"${item['reward_usd']:.4f} | "
            f"${item['reward_per_minute']:.4f}/menit"
        )
        if item.get("error"):
            lines.append(f"     Error: {item['error']}")
    lines.append("=" * 52)
    return "\n".join(lines)


def save_report(
    report: dict[str, Any], report_path: str | None, *, no_report: bool
) -> Path | None:
    if no_report:
        return None
    if report_path:
        path = Path(report_path).expanduser()
    else:
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = (
            Path.home()
            / "cyber-lab"
            / "pr-social"
            / "lab-reports"
            / f"mission-lab-{timestamp}.json"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    text_path = path.with_suffix(".txt")
    text_path.write_text(format_report(report) + "\n", encoding="utf-8")
    return path


def finish_with_report(
    report: dict[str, Any], args: argparse.Namespace
) -> None:
    print(format_report(report))
    saved = save_report(report, args.report, no_report=args.no_report)
    if saved:
        print(f"Laporan JSON tersimpan: {saved}")
        print(f"Laporan teks tersimpan: {saved.with_suffix('.txt')}")


def add_report_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--report",
        help="Path file laporan JSON khusus",
    )
    parser.add_argument(
        "--no-report",
        action="store_true",
        help="Tampilkan laporan di Termux tanpa menyimpan file",
    )


def cmd_client(args: argparse.Namespace) -> None:
    # Validasi host sebelum meminta password apa pun.
    client = LabClient(args.base_url)
    username = args.username or input("Username dummy: ").strip()
    password = os.environ.get("LAB_CLIENT_PASSWORD") or getpass.getpass(
        "Password dummy: "
    )
    client.login(username, password)
    report = client.run_auto_missions(delay=args.delay, limit=args.limit)
    finish_with_report(report, args)


def cmd_demo(args: argparse.Namespace) -> None:
    server = make_server(0)
    port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        print(f"Mission Lab demo lokal di http://{HOST}:{port}")
        client = LabClient(f"http://{HOST}:{port}")
        client.login(lab_username(), lab_password())
        report = client.run_auto_missions(delay=args.delay, limit=args.limit)
        finish_with_report(report, args)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def report_dir() -> Path:
    return Path.home() / "cyber-lab" / "pr-social" / "lab-reports"


def show_latest_report() -> None:
    directory = report_dir()
    reports = (
        sorted(directory.glob("*.txt"), key=lambda path: path.stat().st_mtime)
        if directory.is_dir()
        else []
    )
    if not reports:
        print("Belum ada laporan. Jalankan menu 1 untuk auto-misi lab.")
        return
    latest = reports[-1]
    print(f"\nLaporan terakhir: {latest}")
    print(latest.read_text(encoding="utf-8"))


def prompt_positive_int(label: str, default: int) -> int:
    while True:
        value = input(f"{label} [{default}]: ").strip()
        if not value:
            return default
        if value.isdigit() and int(value) > 0:
            return int(value)
        print("Masukkan angka bulat lebih besar dari 0.")


def menu_auto_args(limit: int = 0) -> argparse.Namespace:
    return argparse.Namespace(
        delay=0.2,
        limit=limit,
        report=None,
        no_report=False,
    )


def cmd_menu(_args: argparse.Namespace) -> None:
    while True:
        print("\n" + "=" * 52)
        print(f"  MISSION LAB LOKAL v{VERSION}")
        print("  Login dummy + auto-misi + laporan Termux")
        print("=" * 52)
        print("  1. Auto misi semua + laporan")
        print("  2. Auto misi terbatas + laporan")
        print("  3. Lihat laporan terakhir")
        print("  4. Jalankan server lokal saja")
        print("  5. Client ke server lokal")
        print("  6. Info akun dummy dan keamanan")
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
                cmd_demo(menu_auto_args())
            elif choice == "2":
                limit = prompt_positive_int("Jumlah misi yang dikerjakan", 3)
                cmd_demo(menu_auto_args(limit=limit))
            elif choice == "3":
                show_latest_report()
            elif choice == "4":
                print("Server lokal berjalan. Tekan Ctrl+C untuk kembali ke menu.")
                cmd_server(argparse.Namespace(port=DEFAULT_PORT))
            elif choice == "5":
                cmd_client(
                    argparse.Namespace(
                        base_url=f"http://{HOST}:{DEFAULT_PORT}",
                        username=None,
                        delay=0.5,
                        limit=0,
                        report=None,
                        no_report=False,
                    )
                )
            elif choice == "6":
                print("\nAkun dummy default:")
                print(f"  username: {lab_username()}")
                print(f"  password: {lab_password()}")
                print("\nKeamanan lab:")
                print("  - Server hanya berjalan di 127.0.0.1")
                print("  - Client menolak host eksternal")
                print("  - Session cookie memakai HttpOnly dan SameSite=Strict")
                print("  - Login dan penyelesaian misi memakai CSRF token")
                print("  - Laporan disimpan di ~/cyber-lab/pr-social/lab-reports/")
            else:
                print("Pilihan tidak valid. Masukkan nomor 0-6.")
        except (EOFError, KeyboardInterrupt):
            print("\nDibatalkan. Kembali ke menu.")
        except SystemExit as exc:
            if exc.code not in (None, 0):
                print(exc.code)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Lab lokal login + auto-misi dummy untuk belajar cybersecurity"
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_demo = sub.add_parser(
        "demo", help="Jalankan server dan client dummy sekaligus"
    )
    p_demo.add_argument("--delay", type=float, default=0.2)
    p_demo.add_argument("--limit", type=int, default=0)
    add_report_options(p_demo)
    p_demo.set_defaults(func=cmd_demo)

    p_auto = sub.add_parser(
        "auto",
        help="Auto-misi lab lokal lalu tampilkan laporan langsung di Termux",
    )
    p_auto.add_argument("--delay", type=float, default=0.2)
    p_auto.add_argument("--limit", type=int, default=0)
    add_report_options(p_auto)
    p_auto.set_defaults(func=cmd_demo)

    p_server = sub.add_parser("server", help="Jalankan server misi dummy lokal")
    p_server.add_argument("--port", type=int, default=DEFAULT_PORT)
    p_server.set_defaults(func=cmd_server)

    p_client = sub.add_parser("client", help="Login dummy lalu selesaikan misi lokal")
    p_client.add_argument("--base-url", default=f"http://{HOST}:{DEFAULT_PORT}")
    p_client.add_argument("--username", help="Username dummy lab")
    p_client.add_argument("--delay", type=float, default=0.5)
    p_client.add_argument("--limit", type=int, default=0)
    add_report_options(p_client)
    p_client.set_defaults(func=cmd_client)

    p_menu = sub.add_parser(
        "menu", help="Buka menu pilihan interaktif untuk lab lokal"
    )
    p_menu.set_defaults(func=cmd_menu)

    return parser


def main() -> int:
    if len(sys.argv) == 1 and sys.stdin.isatty():
        cmd_menu(argparse.Namespace())
        return 0

    args = build_parser().parse_args()
    args.func(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
