# -*- coding: utf-8 -*-
"""
Tự bật / tắt g4f ngay trong tool — KHÔNG cần Docker.
g4f được cài cùng tool (pip, xem requirements.txt) và chạy ở nền bằng:
    python -m g4f.cli api --bind 127.0.0.1:<cổng> --no-gui   (chỉ nghe trong máy)
"""
import atexit
import os
import socket
import subprocess
import sys
import time

import requests

import app_paths

APP_DIR = app_paths.goc()
LOG_PATH = os.path.join(APP_DIR, "g4f_server.log")
PORTS = [8080, 1337, 8081, 8082, 8090]

_proc = None
_logf = None


def cong_trong(bat_dau=8080, so_lan=40):
    """Tìm cổng local còn trống (tránh lỗi 'port đã bị chiếm')."""
    for p in range(bat_dau, bat_dau + so_lan):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    return 0


def _ok(port, timeout=3):
    """Cổng có phải g4f thật không (phải trả JSON kiểu OpenAI)."""
    try:
        r = requests.get(f"http://127.0.0.1:{port}/v1/models", timeout=timeout)
        if r.status_code >= 500:
            return False
        data = r.json()
        return isinstance(data, dict) and ("data" in data or "object" in data)
    except Exception:
        return False


def dang_chay():
    """Cổng g4f đang phản hồi (vd. bản Docker cũ vẫn bật) hoặc None."""
    for p in PORTS:
        if _ok(p):
            return p
    return None


def _doc_log_cuoi(n=20):
    try:
        with open(LOG_PATH, "r", encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-n:]).strip()
    except Exception:
        return ""


def _lenh_khoi_dong(port):
    if app_paths.dong_goi():
        ten = "g4f_server.exe" if os.name == "nt" else "g4f_server"
        exe = os.path.join(APP_DIR, ten)
        if not os.path.exists(exe):
            return None, f"Thiếu file {ten} cạnh app. Hãy giải nén ĐỦ thư mục (đừng chỉ copy mỗi VietsubTool.exe)."
        return [exe, "--bind", f"127.0.0.1:{port}", "--no-gui"], ""
    try:
        import g4f  # noqa: F401
    except Exception:
        return None, "Chưa cài g4f. Chạy lại chay.bat (hoặc: pip install -r requirements.txt)."
    return [sys.executable, "-m", "g4f.cli", "api", "--bind", f"127.0.0.1:{port}", "--no-gui"], ""


def bat(log=print, port=8080, cho_giay=150):
    """Trả về (cổng, "") nếu OK, hoặc (None, lý do lỗi)."""
    global _proc, _logf

    p = dang_chay()
    if p:
        log(f"✅ g4f đã chạy sẵn ở cổng {p}.")
        return p, ""

    port = cong_trong(port) or port
    cmd, loi = _lenh_khoi_dong(port)
    if not cmd:
        return None, loi

    log("⏳ Đang bật g4f (lần đầu có thể mất ~30-60 giây)...")
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    try:
        _logf = open(LOG_PATH, "w", encoding="utf-8")
        _proc = subprocess.Popen(cmd, stdout=_logf, stderr=subprocess.STDOUT,
                                 cwd=APP_DIR, creationflags=flags)
    except Exception as e:
        return None, f"Không khởi động được g4f: {e}"

    t0 = time.time()
    while time.time() - t0 < cho_giay:
        if _proc.poll() is not None:
            return None, "g4f tự tắt ngay khi mở:\n" + _doc_log_cuoi()
        if _ok(port):
            log(f"✅ g4f sẵn sàng ở cổng {port} (sau {int(time.time() - t0)} giây).")
            return port, ""
        time.sleep(1.5)

    tat()
    return None, "g4f không phản hồi sau " + str(cho_giay) + " giây.\n" + _doc_log_cuoi()


def tat():
    global _proc, _logf
    if _proc and _proc.poll() is None:
        try:
            _proc.terminate()
            try:
                _proc.wait(timeout=5)
            except Exception:
                _proc.kill()
        except Exception:
            pass
    _proc = None
    if _logf:
        try:
            _logf.close()
        except Exception:
            pass
        _logf = None


atexit.register(tat)
