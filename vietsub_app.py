# -*- coding: utf-8 -*-
"""
VIETSUB TOOL — giao diện cửa sổ (thay menu console).
Kéo thả file -> chọn vài thứ trên 1 màn hình -> Bắt đầu.
g4f được tự bật ngay trong tool, không cần Docker.
"""
import os
import sys
import json
import queue
import threading
import contextlib
import traceback
import subprocess
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app_paths  # noqa: E402

APP_DIR = app_paths.goc()

# chạy bằng pythonw.exe thì không có stdout/stderr -> tạo cái giả cho thư viện khỏi lỗi
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

import vietsub_core as core      # noqa: E402
import g4f_server                # noqa: E402
import cuda_setup                # noqa: E402

try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
    HAS_DND = True
except Exception:
    HAS_DND = False

SETTINGS_PATH = os.path.join(APP_DIR, "settings.json")
NAMES_PATH = os.path.join(APP_DIR, "ten_rieng.txt")

MODES = {"Video": "1", "Audio": "2", "Truyện chữ": "3"}
MODE_BY_KEY = {v: k for k, v in MODES.items()}
FILETYPES = {
    "1": [("Video", "*.mp4 *.mkv *.avi *.mov *.m4v *.webm *.flv *.ts"), ("Tất cả", "*.*")],
    "2": [("Audio", "*.mp3 *.m4a *.wav *.aac *.flac *.ogg"), ("Tất cả", "*.*")],
    "3": [("Truyện chữ", "*.txt"), ("Tất cả", "*.*")],
}
DEFAULT_DIRS = {"1": r"C:\Vietsub\Video", "2": r"C:\Vietsub\Audio", "3": r"C:\Vietsub\Truyện"}

LANG_ORDER = ["1", "2", "3", "4", "0"]
LANG_NAMES = [core.LANGUAGES[k]["name"] for k in LANG_ORDER]
LANG_KEY_BY_NAME = {core.LANGUAGES[k]["name"]: k for k in LANG_ORDER}

GENRE_KEYS = list(core.PROMPTS.keys())
GENRE_NAMES = [core.PROMPTS[k]["name"] for k in GENRE_KEYS]
GENRE_KEY_BY_NAME = {core.PROMPTS[k]["name"]: k for k in GENRE_KEYS}

WHISPER_SIZES = ["tiny", "base", "small", "medium", "large-v3"]

# Thiết bị chạy Whisper: auto = dùng GPU nếu máy có, không thì CPU
DEVICE_LABELS = {"auto": "Tự động (GPU nếu có)", "cuda": "GPU (CUDA)", "cpu": "CPU"}
LABEL_DEVICE = {v: k for k, v in DEVICE_LABELS.items()}

AI_FREE = "API miễn phí (g4f)"
AI_PERSONAL = "API cá nhân"
PRESETS = {
    "OpenAI": ("https://api.openai.com/v1/chat/completions", "gpt-4o-mini"),
    "Gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "gemini-2.5-flash"),
    "Tự nhập endpoint": ("", ""),
}

DEFAULT_SETTINGS = {
    "mode": "1", "lang": "Tiếng Trung", "genre": GENRE_NAMES[0],
    "ai": AI_FREE, "model_free": "auto", "model_personal": "",
    "provider": "OpenAI", "url": PRESETS["OpenAI"][0], "key": "",
    "whisper": "small", "device": "auto", "gpu": True, "last_dir": "",
}


def mo_bang_he_thong(path):
    try:
        if os.name == "nt":
            os.startfile(path)  # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception as e:
        messagebox.showerror("Lỗi", f"Không mở được:\n{path}\n\n{e}")


def sach_chuoi_log(s):
    """Tk cũ không hiển thị được ký tự ngoài BMP (emoji) -> đổi/ bỏ."""
    s = s.replace("🇻🇳", "Dịch:").replace("🌐", "Gốc:")
    return "".join(ch for ch in s if ord(ch) <= 0xFFFF)


class QueueWriter:
    def __init__(self, q):
        self.q = q

    def write(self, s):
        if s:
            self.q.put(("log", s))
        return len(s) if s else 0

    def flush(self):
        pass

    def isatty(self):
        return False


class _Base(ctk.CTk):
    pass


if HAS_DND:
    class _Base(ctk.CTk, TkinterDnD.DnDWrapper):   # type: ignore
        pass


class App(_Base):
    def __init__(self):
        super().__init__()
        self.title("Vietsub Tool")
        self.geometry("860x800")
        self.minsize(760, 700)
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.dnd_ok = False
        if HAS_DND:
            try:
                self.TkdndVersion = TkinterDnD._require(self)
                self.dnd_ok = True
            except Exception:
                self.dnd_ok = False

        self.S = dict(DEFAULT_SETTINGS)
        self._load_settings()

        self.q = queue.Queue()
        self.ds_model = list(core.AVAILABLE_MODELS)   # danh sách model lấy từ server
        self.running = False
        self.last_srt = ""

        self._build()
        self._apply_mode()
        self._apply_ai()
        self._check_transcript()

        if self.dnd_ok:
            try:
                self.drop_target_register(DND_FILES)
                self.dnd_bind("<<Drop>>", self._on_drop)
            except Exception:
                self.dnd_ok = False

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._poll)

    # ---------------- cài đặt ----------------
    def _load_settings(self):
        try:
            with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                self.S.update(json.load(f))
        except Exception:
            pass
        if self.S["lang"] not in LANG_NAMES:
            self.S["lang"] = DEFAULT_SETTINGS["lang"]
        if self.S["genre"] not in GENRE_NAMES:
            self.S["genre"] = GENRE_NAMES[0]
        if self.S["mode"] not in MODE_BY_KEY:
            self.S["mode"] = "1"
        if self.S["provider"] not in PRESETS:
            self.S["provider"] = "OpenAI"
        if self.S.get("device") not in DEVICE_LABELS:
            # bản cũ chỉ có "gpu": true/false
            self.S["device"] = "auto" if self.S.get("gpu") else "cpu"

    def _save_settings(self):
        try:
            self.S.update({
                "mode": MODES[self.seg_mode.get()],
                "lang": self.var_lang.get(), "genre": self.var_genre.get(),
                "ai": self.seg_ai.get(), "provider": self.var_provider.get(),
                "url": self.var_url.get().strip(), "key": self.var_key.get().strip(),
                "whisper": self.var_whisper.get(),
                "device": LABEL_DEVICE.get(self.var_device.get(), "auto"),
                "gpu": LABEL_DEVICE.get(self.var_device.get(), "auto") != "cpu",
            })
            if self.seg_ai.get() == AI_FREE:
                self.S["model_free"] = self.var_model.get().strip()
            else:
                self.S["model_personal"] = self.var_model.get().strip()
            with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
                json.dump(self.S, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    # ---------------- giao diện ----------------
    def _build(self):
        P = dict(padx=14, pady=(8, 0))
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(5, weight=1)

        # 1) Chế độ + file
        f1 = ctk.CTkFrame(self)
        f1.grid(row=0, column=0, sticky="ew", **P)
        f1.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(f1, text="Loại file").grid(row=0, column=0, padx=10, pady=(10, 4), sticky="w")
        self.seg_mode = ctk.CTkSegmentedButton(f1, values=list(MODES.keys()), command=lambda _v: self._on_mode_change())
        self.seg_mode.set(MODE_BY_KEY[self.S["mode"]])
        self.seg_mode.grid(row=0, column=1, columnspan=2, padx=10, pady=(10, 4), sticky="w")

        ctk.CTkLabel(f1, text="File").grid(row=1, column=0, padx=10, pady=(4, 4), sticky="w")
        self.var_file = tk.StringVar()
        self.var_file.trace_add("write", lambda *_: self._check_transcript())
        self.ent_file = ctk.CTkEntry(f1, textvariable=self.var_file,
                                     placeholder_text="Kéo thả file vào cửa sổ này hoặc bấm Chọn file..." if HAS_DND
                                     else "Bấm Chọn file...")
        self.ent_file.grid(row=1, column=1, padx=(10, 6), pady=(4, 4), sticky="ew")
        ctk.CTkButton(f1, text="Chọn file...", width=110, command=self._choose_file).grid(row=1, column=2, padx=(0, 10), pady=(4, 4))

        self.var_reuse = tk.BooleanVar(value=True)
        self.cb_reuse = ctk.CTkCheckBox(f1, text="Đã có transcript lưu từ lần trước — dùng lại (bỏ qua Whisper, tiết kiệm hàng giờ)",
                                        variable=self.var_reuse)
        self.cb_reuse.grid(row=2, column=1, columnspan=2, padx=10, pady=(0, 10), sticky="w")
        self.cb_reuse.grid_remove()

        # 2) Ngôn ngữ + thể loại
        f2 = ctk.CTkFrame(self)
        f2.grid(row=1, column=0, sticky="ew", **P)
        f2.grid_columnconfigure((1, 3), weight=1)
        ctk.CTkLabel(f2, text="Ngôn ngữ gốc").grid(row=0, column=0, padx=10, pady=10, sticky="w")
        self.var_lang = tk.StringVar(value=self.S["lang"])
        ctk.CTkOptionMenu(f2, values=LANG_NAMES, variable=self.var_lang).grid(row=0, column=1, padx=(0, 14), pady=10, sticky="ew")
        ctk.CTkLabel(f2, text="Thể loại").grid(row=0, column=2, padx=10, pady=10, sticky="w")
        self.var_genre = tk.StringVar(value=self.S["genre"])
        ctk.CTkOptionMenu(f2, values=GENRE_NAMES, variable=self.var_genre).grid(row=0, column=3, padx=(0, 10), pady=10, sticky="ew")

        # 3) AI dịch
        f3 = ctk.CTkFrame(self)
        f3.grid(row=2, column=0, sticky="ew", **P)
        f3.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(f3, text="AI dịch").grid(row=0, column=0, padx=10, pady=(10, 4), sticky="w")
        self.seg_ai = ctk.CTkSegmentedButton(f3, values=[AI_FREE, AI_PERSONAL], command=lambda _v: self._on_ai_change())
        self.seg_ai.set(self.S["ai"] if self.S["ai"] in (AI_FREE, AI_PERSONAL) else AI_FREE)
        self.seg_ai.grid(row=0, column=1, padx=10, pady=(10, 4), sticky="w")

        ctk.CTkLabel(f3, text="Model").grid(row=1, column=0, padx=10, pady=4, sticky="w")
        self.var_model = tk.StringVar()
        self.cmb_model = ctk.CTkComboBox(f3, values=core.AVAILABLE_MODELS, variable=self.var_model)
        self.cmb_model.grid(row=1, column=1, padx=10, pady=4, sticky="ew")

        self.fr_personal = ctk.CTkFrame(f3, fg_color="transparent")
        self.fr_personal.grid(row=2, column=0, columnspan=2, sticky="ew")
        self.fr_personal.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(self.fr_personal, text="Nhà cung cấp").grid(row=0, column=0, padx=10, pady=4, sticky="w")
        self.var_provider = tk.StringVar(value=self.S["provider"])
        ctk.CTkOptionMenu(self.fr_personal, values=list(PRESETS.keys()), variable=self.var_provider,
                          command=self._on_provider_change).grid(row=0, column=1, padx=10, pady=4, sticky="w")
        ctk.CTkLabel(self.fr_personal, text="Endpoint").grid(row=1, column=0, padx=10, pady=4, sticky="w")
        self.var_url = tk.StringVar(value=self.S["url"])
        ctk.CTkEntry(self.fr_personal, textvariable=self.var_url).grid(row=1, column=1, padx=10, pady=4, sticky="ew")
        ctk.CTkLabel(self.fr_personal, text="API Key").grid(row=2, column=0, padx=10, pady=(4, 10), sticky="w")
        self.var_key = tk.StringVar(value=self.S["key"])
        ctk.CTkEntry(self.fr_personal, textvariable=self.var_key, show="•").grid(row=2, column=1, padx=10, pady=(4, 10), sticky="ew")

        # 4) Whisper
        f4 = ctk.CTkFrame(self)
        f4.grid(row=3, column=0, sticky="ew", **P)
        ctk.CTkLabel(f4, text="Whisper").grid(row=0, column=0, padx=10, pady=10, sticky="w")
        self.var_whisper = tk.StringVar(value=self.S["whisper"] if self.S["whisper"] in WHISPER_SIZES else "small")
        self.opt_whisper = ctk.CTkOptionMenu(f4, values=WHISPER_SIZES, variable=self.var_whisper, width=120)
        self.opt_whisper.grid(row=0, column=1, padx=(0, 14), pady=10)
        self.var_device = tk.StringVar(value=DEVICE_LABELS.get(self.S.get("device", "auto"),
                                                              DEVICE_LABELS["auto"]))
        self.opt_device = ctk.CTkOptionMenu(f4, values=list(DEVICE_LABELS.values()),
                                            variable=self.var_device, width=190)
        self.opt_device.grid(row=0, column=2, padx=(0, 10), pady=10)
        ctk.CTkButton(f4, text="Kiểm tra GPU", width=110, fg_color="gray30", hover_color="gray40",
                      command=self._check_gpu).grid(row=0, column=3, padx=(0, 10), pady=10)

        # 5) Nút
        f5 = ctk.CTkFrame(self, fg_color="transparent")
        f5.grid(row=4, column=0, sticky="ew", padx=14, pady=(10, 0))
        self.btn_start = ctk.CTkButton(f5, text="▶  Bắt đầu", height=38, width=150, command=self._start)
        self.btn_start.grid(row=0, column=0, padx=(0, 8))
        self.btn_cancel = ctk.CTkButton(f5, text="■  Hủy", height=38, width=90, fg_color="#a33", hover_color="#c44",
                                        state="disabled", command=self._cancel)
        self.btn_cancel.grid(row=0, column=1, padx=(0, 8))
        ctk.CTkButton(f5, text="Sửa bảng tên riêng", height=38, fg_color="gray30", hover_color="gray40",
                      command=self._edit_names).grid(row=0, column=2, padx=(0, 8))
        self.btn_open = ctk.CTkButton(f5, text="Mở thư mục SRT", height=38, fg_color="gray30", hover_color="gray40",
                                      state="disabled", command=self._open_folder)
        self.btn_open.grid(row=0, column=3)

        # 6) Tiến độ + log
        f6 = ctk.CTkFrame(self)
        f6.grid(row=5, column=0, sticky="nsew", padx=14, pady=(10, 14))
        f6.grid_columnconfigure(0, weight=1)
        f6.grid_rowconfigure(2, weight=1)
        self.lbl_status = ctk.CTkLabel(f6, text="Sẵn sàng.", anchor="w")
        self.lbl_status.grid(row=0, column=0, padx=10, pady=(10, 2), sticky="ew")
        self.progress = ctk.CTkProgressBar(f6)
        self.progress.set(0)
        self.progress.grid(row=1, column=0, padx=10, pady=(0, 8), sticky="ew")
        self.log = ctk.CTkTextbox(f6, state="disabled", wrap="word")
        self.log.grid(row=2, column=0, padx=10, pady=(0, 10), sticky="nsew")

    # ---------------- sự kiện giao diện ----------------
    def _mode_key(self):
        return MODES[self.seg_mode.get()]

    def _on_mode_change(self):
        self._apply_mode()
        self._check_transcript()

    def _apply_mode(self):
        story = self._mode_key() == "3"
        st = "disabled" if story else "normal"
        self.opt_whisper.configure(state=st)
        self.opt_device.configure(state=st)

    def _on_ai_change(self):
        # lưu model của chế độ cũ rồi nạp model của chế độ mới
        if self.seg_ai.get() == AI_FREE:
            self.S["model_personal"] = self.var_model.get().strip()
        else:
            self.S["model_free"] = self.var_model.get().strip()
        self._apply_ai()

    def _apply_ai(self):
        if self.seg_ai.get() == AI_FREE:
            self.cmb_model.configure(values=self.ds_model)
            self.var_model.set(self.S.get("model_free") or "auto")
            self.fr_personal.grid_remove()
        else:
            self.cmb_model.configure(values=[])
            m = self.S.get("model_personal") or PRESETS.get(self.var_provider.get(), ("", ""))[1]
            self.var_model.set(m)
            self.fr_personal.grid()

    def _on_provider_change(self, name):
        url, model = PRESETS.get(name, ("", ""))
        self.var_url.set(url)
        self.var_model.set(model)

    def _transcript_path(self):
        p = self.var_file.get().strip().strip('"')
        if not p:
            return ""
        folder, base = os.path.dirname(p), os.path.splitext(os.path.basename(p))[0]
        return os.path.join(folder, f"{base}_transcript.json")

    def _check_transcript(self):
        if not hasattr(self, "cb_reuse"):
            return
        tp = self._transcript_path()
        if self._mode_key() in ("1", "2") and tp and os.path.exists(tp):
            self.cb_reuse.grid()
        else:
            self.cb_reuse.grid_remove()

    def _choose_file(self):
        k = self._mode_key()
        init = self.S.get("last_dir") or DEFAULT_DIRS[k]
        if not os.path.isdir(init):
            init = os.path.expanduser("~")
        p = filedialog.askopenfilename(title="Chọn file", initialdir=init, filetypes=FILETYPES[k])
        if p:
            self._set_file(p)

    def _set_file(self, p):
        self.var_file.set(os.path.normpath(p))
        self.S["last_dir"] = os.path.dirname(p)
        ext = os.path.splitext(p)[1].lower()
        if ext == ".txt":
            self.seg_mode.set("Truyện chữ")
        elif ext in (".mp3", ".m4a", ".wav", ".aac", ".flac", ".ogg") and self._mode_key() == "3":
            self.seg_mode.set("Audio")
        elif ext in (".mp4", ".mkv", ".avi", ".mov", ".m4v", ".webm", ".flv", ".ts") and self._mode_key() == "3":
            self.seg_mode.set("Video")
        self._apply_mode()
        self._check_transcript()

    def _on_drop(self, event):
        try:
            files = self.tk.splitlist(event.data)
        except Exception:
            files = [event.data]
        if files:
            self._set_file(files[0].strip("{}"))

    def _edit_names(self):
        core.doc_bang_ten(NAMES_PATH)   # tạo file mẫu nếu chưa có
        mo_bang_he_thong(NAMES_PATH)

    def _check_gpu(self):
        t = cuda_setup.thong_tin()
        dong = [cuda_setup.mo_ta_ngan()]
        if t["thu_muc_dll"]:
            dong.append("\nĐã nạp DLL từ:\n" + "\n".join(t["thu_muc_dll"][:5]))
        else:
            dong.append("\nChưa thấy thư mục DLL CUDA nào (cuda_libs / nvidia).")
        dong.append("\nMuốn tải thư viện CUDA (~1.1 GB): chạy tools\\tai_cuda.py")
        messagebox.showinfo("Kiểm tra GPU", "\n".join(dong))

    def _open_folder(self):
        if not self.last_srt:
            return
        if os.name == "nt":
            subprocess.Popen(["explorer", "/select,", os.path.normpath(self.last_srt)])
        else:
            mo_bang_he_thong(os.path.dirname(self.last_srt))

    # ---------------- chạy ----------------
    def _set_running(self, on):
        self.running = on
        self.btn_start.configure(state="disabled" if on else "normal")
        self.btn_cancel.configure(state="normal" if on else "disabled")

    def _append_log(self, text):
        text = sach_chuoi_log(text)
        self.log.configure(state="normal")
        self.log.insert("end", text)
        try:
            n = int(self.log.index("end-1c").split(".")[0])
            if n > 4000:
                self.log.delete("1.0", f"{n - 3000}.0")
        except Exception:
            pass
        try:
            self.log.see("end")
        except Exception:
            self.log._textbox.see("end")
        self.log.configure(state="disabled")

    def _start(self):
        if self.running:
            return
        path = self.var_file.get().strip().strip('"')
        if not path or not os.path.exists(path):
            messagebox.showwarning("Chưa có file", "Hãy chọn (hoặc kéo thả) 1 file hợp lệ.")
            return
        model = self.var_model.get().strip()
        if not model:
            messagebox.showwarning("Thiếu model", "Hãy nhập tên model.")
            return
        free = self.seg_ai.get() == AI_FREE
        if not free:
            if not self.var_url.get().strip():
                messagebox.showwarning("Thiếu endpoint", "API cá nhân cần endpoint /v1/chat/completions.")
                return
            if self.var_provider.get() in ("OpenAI", "Gemini") and not self.var_key.get().strip():
                messagebox.showwarning("Thiếu API key", f"{self.var_provider.get()} cần API Key.")
                return

        self._save_settings()
        k = self._mode_key()
        cfg = {
            "che_do": k, "file_path": path,
            "lang_key": LANG_KEY_BY_NAME[self.var_lang.get()],
            "genre_key": GENRE_KEY_BY_NAME[self.var_genre.get()],
            "model": model,
            "whisper_size": self.var_whisper.get(),
            "device": LABEL_DEVICE.get(self.var_device.get(), "auto"),
            "use_gpu": LABEL_DEVICE.get(self.var_device.get(), "auto") != "cpu",
            "model_khac": self.ds_model,
            "reuse_transcript": bool(self.var_reuse.get()) and self.cb_reuse.winfo_ismapped(),
            "name_map": core.doc_bang_ten(NAMES_PATH),
        }
        ai = {"free": free, "provider": self.var_provider.get(),
              "url": self.var_url.get().strip(), "key": self.var_key.get().strip(), "model": model}

        self.last_srt = ""
        self.btn_open.configure(state="disabled")
        self.progress.set(0)
        self.lbl_status.configure(text="Đang bắt đầu...")
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self._set_running(True)
        threading.Thread(target=self._worker, args=(cfg, ai), daemon=True).start()

    def _cancel(self):
        if self.running:
            core.CANCEL_EVENT.set()
            self.lbl_status.configure(text="Đang hủy... (chờ lượt xử lý hiện tại xong rồi sẽ lưu phần đã dịch)")
            self.btn_cancel.configure(state="disabled")

    def _ask_from_worker(self, batch, got, total):
        reply = queue.Queue()
        self.q.put(("ask", batch, got, total, reply))
        return reply.get()

    def _worker(self, cfg, ai):
        q = self.q
        writer = QueueWriter(q)
        result = {"status": "error", "message": "Lỗi không xác định."}
        try:
            with contextlib.redirect_stdout(writer), contextlib.redirect_stderr(writer):
                ok = True
                if ai["free"]:
                    q.put(("status", "Đang bật g4f..."))
                    port, err = g4f_server.bat(print)
                    if port:
                        core.AI_CONFIG.update(mode="free", provider="API miễn phí",
                                              url=f"http://localhost:{port}/v1/chat/completions",
                                              api_key="", model=ai["model"])
                        ds = core.lay_danh_sach_model(f"http://localhost:{port}/v1/chat/completions")
                        if ds:
                            q.put(("models", ds))
                            cfg["model_khac"] = ds
                            if ai["model"] not in ds:
                                chon = "auto" if "auto" in ds else ds[0]
                                q.put(("log", f"\n⚠️ Model '{ai['model']}' không còn trên server, "
                                              f"tự chuyển sang '{chon}'.\n"))
                                core.AI_CONFIG["model"] = chon
                                cfg["model"] = chon
                    else:
                        ok = False
                        result = {"status": "error", "message": "Không bật được g4f.\n" + err}
                else:
                    core.AI_CONFIG.update(mode="personal", provider=ai["provider"], url=ai["url"],
                                          api_key=ai["key"], model=ai["model"])
                if ok:
                    core.ASK_HOOK = self._ask_from_worker
                    result = core.run_job(cfg, lambda f, m: q.put(("progress", f, m)))
        except Exception:
            result = {"status": "error", "message": traceback.format_exc()}
        finally:
            core.ASK_HOOK = None
            q.put(("done", result))

    # ---------------- nhận tin từ luồng chạy ----------------
    def _poll(self):
        try:
            while True:
                item = self.q.get_nowait()
                kind = item[0]
                if kind == "log":
                    self._append_log(item[1])
                elif kind == "progress":
                    self.progress.set(max(0.0, min(1.0, item[1])))
                    self.lbl_status.configure(text=item[2])
                elif kind == "status":
                    self.lbl_status.configure(text=item[1])
                elif kind == "models":
                    self.ds_model = item[1]
                    if self.seg_ai.get() == AI_FREE:
                        self.cmb_model.configure(values=self.ds_model)
                        if self.var_model.get().strip() not in self.ds_model:
                            self.var_model.set("auto" if "auto" in self.ds_model
                                               else self.ds_model[0])
                elif kind == "ask":
                    self._show_ask(*item[1:])
                elif kind == "done":
                    self._on_done(item[1])
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _show_ask(self, batch, got, total, reply):
        top = ctk.CTkToplevel(self)
        top.title("Dịch chưa đủ")
        self.update_idletasks()
        x = self.winfo_x() + max(0, (self.winfo_width() - 460) // 2)
        y = self.winfo_y() + max(0, (self.winfo_height() - 230) // 3)
        top.geometry(f"460x230+{x}+{y}")
        top.transient(self)
        done = {"v": False}

        def pick(v):
            if not done["v"]:
                done["v"] = True
                reply.put(v)
            top.destroy()

        top.protocol("WM_DELETE_WINDOW", lambda: pick("cancel"))
        ctk.CTkLabel(top, text=f"Batch {batch}: dịch chưa đủ sau {core.AUTO_ATTEMPTS} lần thử tự động\n"
                               f"(đã nhận {got}/{total} câu)", justify="left").pack(padx=18, pady=(18, 10), anchor="w")
        ctk.CTkButton(top, text=f"Thử lại thêm {core.EXTRA_ATTEMPTS} lần", command=lambda: pick("retry")).pack(padx=18, pady=4, fill="x")
        ctk.CTkButton(top, text="Bỏ qua batch này (giữ câu gốc, đánh dấu CHƯA DỊCH)",
                      fg_color="gray30", hover_color="gray40", command=lambda: pick("skip")).pack(padx=18, pady=4, fill="x")
        ctk.CTkButton(top, text="Hủy và LƯU SRT phần đã dịch", fg_color="#a33", hover_color="#c44",
                      command=lambda: pick("cancel")).pack(padx=18, pady=4, fill="x")
        top.after(150, lambda: (top.lift(), top.focus_force(), top.grab_set()))

    def _on_done(self, r):
        self._set_running(False)
        tb = (core.THIET_BI or {}).get("device")
        if tb:
            ten_tb = "GPU " + (core.THIET_BI.get("gpu") or "") if tb == "cuda" else "CPU"
            self._append_log(f"\nThiết bị bóc thoại: {ten_tb}\n")
        st = r.get("status")
        srt = r.get("srt") or ""
        if srt and os.path.exists(srt):
            self.last_srt = srt
            self.btn_open.configure(state="normal")
        if st == "done":
            self.progress.set(1.0)
            self.lbl_status.configure(text=f"Xong! Đã lưu: {srt}")
            messagebox.showinfo("Hoàn thành", f"Đã tạo xong phụ đề:\n{srt}")
        elif st == "cancelled":
            self.lbl_status.configure(text=f"Đã hủy. Đã dịch {r.get('translated', 0)}/{r.get('total', 0)} câu."
                                           + (f" Đã lưu: {srt}" if srt else ""))
        else:
            msg = r.get("message", "Lỗi không xác định.")
            self.lbl_status.configure(text="Lỗi — xem khung log bên dưới.")
            self._append_log("\n❌ " + msg + "\n")
            messagebox.showerror("Lỗi", msg[:1200])

    def _on_close(self):
        if self.running:
            if not messagebox.askyesno("Đang chạy", "Tool đang chạy. Thoát và hủy?"):
                return
            core.CANCEL_EVENT.set()
        self._save_settings()
        g4f_server.tat()
        self.destroy()


def selftest():
    """python vietsub_app.py --selftest  (hoặc VietsubTool.exe --selftest): kiểm tra gói đủ chưa."""
    out = []
    ok = True
    for mod in ["customtkinter", "tkinterdnd2", "faster_whisper", "ctranslate2", "onnxruntime",
                "av", "tokenizers", "huggingface_hub", "requests"]:
        try:
            __import__(mod)
            out.append(f"OK   import {mod}")
        except Exception as e:
            ok = False
            out.append(f"LOI  import {mod}: {e}")
    if app_paths.dong_goi():
        exe = os.path.join(APP_DIR, "g4f_server.exe" if os.name == "nt" else "g4f_server")
        out.append(("OK   " if os.path.exists(exe) else "LOI  ") + "có " + os.path.basename(exe))
        ok = ok and os.path.exists(exe)
    try:
        out.append("GPU: " + cuda_setup.mo_ta_ngan())
    except Exception as e:
        out.append("GPU: không kiểm tra được (" + str(e) + ")")
    m = os.path.join(app_paths.tim_tep("models"), "small", "model.bin")
    out.append(("OK   " if os.path.exists(m) else "CHUA ") + "model Whisper small có sẵn: " + m)
    out.append("KET QUA: " + ("PASS" if ok else "FAIL"))
    text = "\n".join(out)
    try:
        with open(os.path.join(APP_DIR, "selftest.log"), "w", encoding="utf-8") as f:
            f.write(text)
    except Exception:
        pass
    print(text)
    return 0 if ok else 1


def main():
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    try:
        app = App()
        app.mainloop()
    except Exception:
        err = traceback.format_exc()
        try:
            with open(os.path.join(APP_DIR, "loi.log"), "w", encoding="utf-8") as f:
                f.write(err)
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror("Tool bị lỗi khi mở", err[-1500:] + "\n\n(Đã ghi vào loi.log)")
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()
