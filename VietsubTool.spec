# -*- mode: python ; coding: utf-8 -*-
# Đóng gói: VietsubTool.exe (giao diện + Whisper) + g4f_server.exe (g4f chạy ngầm)
#
# LƯU Ý những chỗ từng làm hỏng bản build cũ:
#  1. MERGE(...) gọi rời bên ngoài là vô nghĩa -> đã bỏ (gây phình gói, dễ vượt giới hạn tải).
#  2. Thiếu hiddenimport của uvicorn/anyio -> g4f_server.exe chết ngay khi mở.
#  3. Model Whisper và thư mục models/ không được đóng vào gói -> app phải tải lúc chạy.
#  4. DLL CUDA không được đóng vào -> tick GPU cũng chỉ chạy CPU.
#     (Mặc định KHÔNG nhúng CUDA vì nặng ~1.1GB; app tự dùng thư mục cuda_libs/ cạnh file exe.
#      Muốn nhúng: đặt biến môi trường BUNDLE_CUDA=1 trước khi build.)
import glob
import os
import sys

from PyInstaller.utils.hooks import collect_all

BUNDLE_CUDA = os.environ.get("BUNDLE_CUDA", "0") == "1"


def gom(pkgs):
    datas, bins, hid = [], [], []
    for p in pkgs:
        try:
            d, b, h = collect_all(p)
            datas += d
            bins += b
            hid += h
        except Exception as e:
            print("BO QUA", p, e)
    return datas, bins, hid


app_d, app_b, app_h = gom(["customtkinter", "tkinterdnd2", "faster_whisper", "ctranslate2",
                           "onnxruntime", "av", "tokenizers", "huggingface_hub"])
g_d, g_b, g_h = gom(["g4f", "uvicorn", "fastapi", "starlette", "pydantic", "pydantic_core"])

# --- model Whisper có sẵn trong thư mục models/ thì đóng luôn vào gói ---
if os.path.isdir("models"):
    app_d.append(("models", "models"))
# --- file cấu hình mẫu (nếu có) ---
for ten in ("ten_rieng.txt",):
    if os.path.isfile(ten):
        app_d.append((ten, "."))

# uvicorn/anyio nạp module động -> phải khai báo tay, không là g4f_server chết khi mở
app_h += []
g_h += [
    "uvicorn.logging", "uvicorn.loops", "uvicorn.loops.auto", "uvicorn.loops.asyncio",
    "uvicorn.protocols", "uvicorn.protocols.http", "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl", "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto", "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.lifespan", "uvicorn.lifespan.on", "uvicorn.lifespan.off",
    "anyio._backends._asyncio", "anyio._backends._trio",
    "g4f.cli", "g4f.api", "g4f.client", "g4f.gui", "g4f.providers",
    "python_multipart", "multipart", "websockets", "a2wsgi", "loguru",
]
app_h += [
    "ctranslate2", "faster_whisper", "av", "onnxruntime.capi._pybind_state",
    "huggingface_hub", "tkinterdnd2", "PIL", "PIL.Image", "cuda_setup",
]

# --- DLL CUDA (chỉ khi BUNDLE_CUDA=1) ---
cuda_b = []
if BUNDLE_CUDA:
    try:
        import site
        for sp in site.getsitepackages():
            for dll in glob.glob(os.path.join(sp, "nvidia", "*", "bin", "*.dll")):
                cuda_b.append((dll, "cuda_libs"))
    except Exception as e:
        print("Khong gom duoc CUDA:", e)

app_b += cuda_b

a_app = Analysis(["vietsub_app.py"], pathex=["."], binaries=app_b, datas=app_d,
                 hiddenimports=app_h, excludes=["g4f"], noarchive=False)
a_g4f = Analysis(["g4f_launcher.py"], pathex=["."], binaries=g_b, datas=g_d,
                 hiddenimports=g_h,
                 excludes=["tkinter", "customtkinter", "tkinterdnd2", "faster_whisper",
                           "ctranslate2", "onnxruntime", "av", "torch", "matplotlib",
                           "pandas", "scipy", "PyQt5", "PySide6", "IPython", "pytest"],
                 noarchive=False)

pyz_app = PYZ(a_app.pure)
pyz_g4f = PYZ(a_g4f.pure)

exe_app = EXE(pyz_app, a_app.scripts, [], exclude_binaries=True, name="VietsubTool",
              console=False, upx=False)
exe_g4f = EXE(pyz_g4f, a_g4f.scripts, [], exclude_binaries=True, name="g4f_server",
              console=True, upx=False)

coll = COLLECT(exe_app, a_app.binaries, a_app.datas,
               exe_g4f, a_g4f.binaries, a_g4f.datas,
               name="VietsubTool", upx=False)
