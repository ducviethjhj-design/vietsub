# -*- coding: utf-8 -*-
"""
Tải thư viện CUDA (cuBLAS 12 + cuDNN 9 + cudart) để Whisper chạy bằng GPU.

Vì sao cần: ctranslate2 bản Windows ĐÃ có sẵn CUDA, nhưng lúc chạy nó cần
cublas64_12.dll / cudnn64_9.dll ... Nếu máy chưa cài CUDA toolkit thì GPU
không chạy được và app tự lùi về CPU.

Cách dùng (máy có card NVIDIA + driver mới):
    python tools\\tai_cuda.py                       -> tải vào .\\cuda_libs
    python tools\\tai_cuda.py "D:\\VietsubTool\\cuda_libs"   -> tải thẳng cạnh app

Tải khoảng 1.1 GB (bộ cuDNN 9 khá nặng), sau đó app tự thấy GPU.
"""
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

GOI = ["nvidia-cublas-cu12", "nvidia-cudnn-cu12", "nvidia-cuda-runtime-cu12"]


def tai(dich):
    os.makedirs(dich, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="cuda_")
    try:
        print("⏳ Đang tải " + ", ".join(GOI) + " ... (khoảng 1.1 GB)")
        r = subprocess.run([sys.executable, "-m", "pip", "download", "--no-deps",
                            "--only-binary=:all:", "-d", tmp] + GOI,
                           capture_output=True, text=True)
        if r.returncode != 0:
            print("❌ pip download lỗi:\n" + (r.stderr or r.stdout)[-2000:])
            return 1

        so_dll = 0
        tong = 0
        for whl in glob.glob(os.path.join(tmp, "*.whl")):
            print("  • " + os.path.basename(whl))
            with zipfile.ZipFile(whl) as z:
                for ten in z.namelist():
                    if "/bin/" not in ten or not ten.lower().endswith(".dll"):
                        continue
                    ra = os.path.join(dich, os.path.basename(ten))
                    with z.open(ten) as src, open(ra, "wb") as out:
                        shutil.copyfileobj(src, out)
                    so_dll += 1
                    tong += os.path.getsize(ra)

        if not so_dll:
            print("❌ Không tìm thấy DLL nào trong gói tải về.")
            return 1
        print(f"✅ Đã copy {so_dll} DLL ({tong / 1e6:.0f} MB) vào: {dich}")
        print("   Mở lại VietsubTool, chọn 'Tự động (GPU nếu có)' hoặc 'GPU (CUDA)'.")
        print("   Nếu vẫn báo CPU: driver NVIDIA cần bản mới (CUDA 12.2+ / driver 535+).")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    dich = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cuda_libs")
    sys.exit(tai(dich))
