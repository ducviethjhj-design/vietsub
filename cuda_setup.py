# -*- coding: utf-8 -*-
"""
Nạp DLL CUDA cho faster-whisper / ctranslate2 trên Windows + dò GPU.

ctranslate2 (bản PyPI cho Windows) CÓ sẵn CUDA, nhưng lúc chạy nó cần:
  - cublas64_12.dll, cublasLt64_12.dll          (từ gói nvidia-cublas-cu12)
  - cudnn64_9.dll + các cudnn_*64_9.dll         (từ gói nvidia-cudnn-cu12)
  - cudart64_12.dll                             (từ gói nvidia-cuda-runtime-cu12)
Nếu máy đã cài CUDA/cuDNN toàn hệ thống thì Windows tự thấy.
Nếu không, chạy: python tools/tai_cuda.py  -> tải DLL vào thư mục cuda_libs/ cạnh app.
Module này tự thêm cuda_libs/ (và nvidia/*/bin) vào đường tìm DLL của Windows.
"""
import glob
import os
import subprocess

_da_them = []
_handles = []


def _thu_muc_ung_vien():
    import app_paths
    ds = [os.path.join(app_paths.goc(), "cuda_libs")]
    for base in (app_paths.noi_bo(), app_paths.goc()):
        ds.extend(glob.glob(os.path.join(base, "nvidia", "*", "bin")))
        ds.extend(glob.glob(os.path.join(base, "cuda_libs", "*")))
    try:
        import site
        for sp in set(list(site.getsitepackages()) + [site.getusersitepackages()]):
            ds.extend(glob.glob(os.path.join(sp, "nvidia", "*", "bin")))
    except Exception:
        pass
    ra, da_co = [], set()
    for d in ds:
        if os.path.isdir(d) and d not in da_co:
            da_co.add(d)
            ra.append(d)
    return ra


def nap_dll():
    """Thêm mọi thư mục chứa DLL CUDA vào đường tìm DLL. Gọi trước khi tạo WhisperModel."""
    if os.name != "nt":
        return _thu_muc_ung_vien()
    for d in _thu_muc_ung_vien():
        if d in _da_them:
            continue
        try:
            _handles.append(os.add_dll_directory(d))  # phải giữ handle, không thì Windows gỡ ra
        except Exception:
            pass
        os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
        _da_them.append(d)
    return _thu_muc_ung_vien()


def so_gpu():
    """Số GPU CUDA mà ctranslate2 nhìn thấy (0 = chỉ chạy được CPU)."""
    nap_dll()
    try:
        import ctranslate2
        return int(ctranslate2.get_cuda_device_count())
    except Exception:
        return 0


def ten_gpu():
    """Tên GPU lấy từ driver (nvidia-smi), rỗng nếu máy không có NVIDIA."""
    try:
        flags = 0x08000000 if os.name == "nt" else 0
        r = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version",
                            "--format=csv,noheader"],
                           capture_output=True, text=True, timeout=8, creationflags=flags)
        dong = [x.strip() for x in (r.stdout or "").strip().splitlines() if x.strip()]
        return dong[0] if dong else ""
    except Exception:
        return ""


def thong_tin():
    """Dict tóm tắt tình trạng GPU để hiện lên giao diện."""
    ds = nap_dll()
    n = so_gpu()
    return {
        "co_cuda": n > 0,
        "so_gpu": n,
        "ten_gpu": ten_gpu(),
        "thu_muc_dll": ds,
    }


def mo_ta_ngan():
    t = thong_tin()
    if t["co_cuda"]:
        return "GPU: " + (t["ten_gpu"] or f"{t['so_gpu']} thiết bị CUDA")
    if t["thu_muc_dll"]:
        return "Không thấy GPU (đã nạp DLL CUDA nhưng driver/GPU không dùng được) — sẽ chạy CPU"
    return ("Không thấy GPU. Máy có card NVIDIA thì chạy: python tools/tai_cuda.py "
            "để tải thư viện CUDA, hoặc cài CUDA 12 + cuDNN 9.")
