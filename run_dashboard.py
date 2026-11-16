"""Khoi chay nhanh TraceLeaf dashboard — tu mo `opencode serve` va doc password.

Mot lenh, khong can copy/pass:
    .venv\\Scripts\\python run_dashboard.py

Luong:
1. Neu da co `opencode serve` chay va phan hroi duoc (khong auth) → dung luon.
2. Neu OPENCODE_SERVER_PASSWORD trong env va dung → dung luon.
3. Neu port da bi chiem → bao rõ, khong tranh.
4. Con lai: tu mo `opencode serve` (an), doc `server password ...` tu stdout
   cua chinh no, xac nhan server phan hroi, roi mo Flask dashboard.
   Ctrl+C → tu tat serve.

Tuy chon:
    --port 5000          cong dashboard
    --watch-interval 10  chu ky quet session dang theo doi (giay)
    --external-serve     chi doc password, KHONG tu mo serve
"""

from __future__ import annotations

import argparse
import atexit
import base64
import os
import queue
import re
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

PW_RE = re.compile(r"server password ([A-Za-z0-9_\-]{20,})")
USERNAME = os.getenv("OPENCODE_SERVER_USERNAME", "opencode")


def _auth_header(pw: str | None) -> dict[str, str]:
    if not pw:
        return {}
    token = base64.b64encode(f"{USERNAME}:{pw}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def probe(base_url: str, pw: str | None, timeout: float = 4.0) -> bool:
    """GET /api/session thanh cong (200) → server dung + password dung/khong can."""
    try:
        req = urllib.request.Request(f"{base_url}/api/session", headers=_auth_header(pw))
        urllib.request.urlopen(req, timeout=timeout).read()
        return True
    except Exception:
        return False


def _port_free(port: int) -> bool:
    import socket
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _serve_cmd(port: int) -> list[str]:
    # Windows: opencode là shim npm (.cmd/.ps1) — gọi qua cmd /c cho chắc chắn
    if os.name == "nt":
        return ["cmd", "/c", "opencode", "serve", "--hostname", "127.0.0.1", "--port", str(port)]
    exe = shutil.which("opencode")
    return [exe or "opencode", "serve", "--hostname", "127.0.0.1", "--port", str(port)]


def start_own_serve(base_url: str, port: int, timeout_s: float = 30.0) -> tuple[subprocess.Popen, str | None]:
    """Mo opencode serve an, doc password tu stdout, xac nhan API phan hhoi.

    Log serve ghi vao results/serve.log de debug khi server bien mat.
    """
    log_path = Path(__file__).resolve().parent / "results" / "serve.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    passwords: queue.Queue[str] = queue.Queue()
    child_env = {k: v for k, v in os.environ.items() if k != "OPENCODE_SERVER_PASSWORD"}
    proc = subprocess.Popen(
        _serve_cmd(port),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
        env=child_env,
    )
    def read_output() -> None:
        with open(log_path, "w", encoding="utf-8", errors="replace") as log:
            if proc.stdout is None:
                return
            for line in proc.stdout:
                log.write(line)
                log.flush()
                match = PW_RE.search(line)
                if match:
                    passwords.put(match.group(1))

    threading.Thread(target=read_output, daemon=True).start()
    deadline = time.monotonic() + timeout_s
    password = None
    while (remaining := deadline - time.monotonic()) > 0:
        if proc.poll() is not None:
            print(f"[launch] serve ket ngay (code={proc.returncode}) — xem {log_path}")
            return proc, None
        if password is None:
            try:
                password = passwords.get(timeout=min(0.2, remaining))
            except queue.Empty:
                continue
        else:
            if probe(base_url, password, timeout=min(2.0, remaining)):
                return proc, password
            time.sleep(min(0.4, max(0, deadline - time.monotonic())))
    _stop(proc)
    return proc, None


def _stop(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            result = subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=5, check=False,
            )
            if result.returncode == 0:
                proc.wait(timeout=5)
                return
        proc.terminate()
        proc.wait(timeout=5)
    except (OSError, subprocess.SubprocessError):
        try:
            proc.kill()
            proc.wait(timeout=5)
        except (OSError, subprocess.SubprocessError):
            pass


def main() -> None:
    ap = argparse.ArgumentParser(description="Mo TraceLeaf dashboard nhanh (tu mo serve)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5000)
    ap.add_argument("--watch-interval", type=int, default=10)
    ap.add_argument("--external-serve", action="store_true",
                    help="Khong tu mo serve; chi dung password env da co")
    args = ap.parse_args()
    if args.host.lower() not in {"localhost", "127.0.0.1", "::1"}:
        ap.error("dashboard chi ho tro host loopback: localhost, 127.0.0.1, ::1")

    base_url = os.getenv("OPENCODE_BASE_URL", "http://127.0.0.1:4096")
    serve_port = int(base_url.rsplit(":", 1)[-1]) if ":" in base_url else 4096

    password = os.getenv("OPENCODE_SERVER_PASSWORD") or None
    proc: subprocess.Popen | None = None

    def _why(base: str, pw: str | None) -> str:
        try:
            req = urllib.request.Request(f"{base}/api/session", headers=_auth_header(pw))
            urllib.request.urlopen(req, timeout=6).read()
            return "ok"
        except urllib.error.HTTPError as e:
            return f"HTTP {e.code}"
        except Exception as e:
            return f"{type(e).__name__}: {e}"

    if probe(base_url, password):
        print(f"[1/3] dung server OpenCode tai {base_url}"
              f"{' (env password)' if password else ' (khong can auth)'}")
    elif password:
        print(f"[1/3] server {base_url} tra loi auth — thu tu khoi dong serve moi")
        proc, password = (None, None) if args.external_serve else start_own_serve(base_url, serve_port)
    elif args.external_serve:
        print("[1/3] --external-serve: thieu OPENCODE_SERVER_PASSWORD va server chua chay")
    elif not _port_free(serve_port):
        # Serve của bạn/TUI đang chiếm port mặc định → tự tìm port trống để không tranh
        for cand in range(serve_port + 1, serve_port + 20):
            if _port_free(cand):
                base_url = f"http://127.0.0.1:{cand}"
                serve_port = cand
                os.environ["OPENCODE_BASE_URL"] = base_url
                print(f"[1/3] port {serve_port - 1} dang ban; chuyen sang port trong {base_url}")
                break
        else:
            print("[1/3] khong tim duoc port trong de mo serve")
            return
        print(f"[1/3] khoi dong 'opencode serve' tai {base_url}...")
        proc, password = start_own_serve(base_url, serve_port)
    else:
        print(f"[1/3] khoi dong 'opencode serve' tai {base_url}...")
        proc, password = start_own_serve(base_url, serve_port)

    if password:
        os.environ["OPENCODE_SERVER_PASSWORD"] = password
    if base_url:
        os.environ["OPENCODE_BASE_URL"] = base_url

    if proc is not None:
        atexit.register(_stop, proc)
        print(f"[2/3] serve da mo va giu process, password doc tu stdout - len={len(password or '')}"
              f" | kiem tra API: {_why(base_url, password)}")
    elif password:
        print("[2/3] password san sang tu moi truong")
    else:
        print("[2/3] KHONG co password - trang 'Truc tiep' se bao khong noi duoc server")

    from src import dashboard as dash
    import threading
    threading.Thread(target=dash.oc_watch_loop,
                     kwargs={"interval_s": args.watch_interval}, daemon=True).start()
    print(f"[3/3] dashboard: http://{args.host}:{args.port}  (Ctrl+C de dung, serve tu tat theo)")
    dash.app.run(host=args.host, port=args.port, threaded=True)


if __name__ == "__main__":
    main()