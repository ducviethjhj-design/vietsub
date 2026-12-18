# -*- coding: utf-8 -*-
"""
Tải model Whisper (dạng CTranslate2 để faster-whisper đọc trực tiếp) vào models/<cỡ>.

Dùng:
    python tools/tai_model.py                -> models/small
    python tools/tai_model.py models medium  -> models/medium

build_exe.bat gọi: tools\\tai_model.py dist\\VietsubTool\\models small
GitHub Actions gọi: tools/tai_model.py models small
"""
import os
import sys


def tai(thu_muc_dich, co="small"):
    try:
        from huggingface_hub import snapshot_download
    except Exception:
        print("Chưa có huggingface_hub. Chạy: pip install -r requirements.txt")
        return 1

    repo = f"Systran/faster-whisper-{co}"
    dich = os.path.join(thu_muc_dich, co)
    os.makedirs(dich, exist_ok=True)
    print(f"⏳ Tải {repo} -> {dich} (vài trăm MB, tùy mạng)...")
    try:
        snapshot_download(
            repo_id=repo,
            local_dir=dich,
            allow_patterns=["*.bin", "*.json", "*.txt", "*.md"],
        )
    except Exception as e:
        print(f"❌ Tải model lỗi: {e}")
        return 1

    if not os.path.isfile(os.path.join(dich, "model.bin")):
        print("❌ Tải xong nhưng thiếu model.bin — kiểm tra mạng rồi chạy lại.")
        return 1

    tong = sum(os.path.getsize(os.path.join(dich, f)) for f in os.listdir(dich)
               if os.path.isfile(os.path.join(dich, f)))
    print(f"✅ Xong: {dich} ({tong / 1e6:.0f} MB)")
    return 0


if __name__ == "__main__":
    args = [a for a in sys.argv[1:]]
    thu_muc = args[0] if args else "models"
    co = args[1] if len(args) > 1 else "small"
    sys.exit(tai(thu_muc, co))
