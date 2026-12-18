# -*- coding: utf-8 -*-
"""Đường dẫn của app — chạy từ source hay từ bản đóng gói .exe đều đúng."""
import os
import sys


def dong_goi():
    """True nếu đang chạy bản đóng gói .exe (PyInstaller)."""
    return bool(getattr(sys, "frozen", False))


def goc():
    """Thư mục chứa app: nơi để settings.json, ten_rieng.txt, cuda_libs/, log..."""
    if dong_goi():
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def noi_bo():
    """Thư mục tài nguyên đi kèm (bản đóng gói: _internal / _MEIPASS)."""
    if dong_goi():
        return getattr(sys, "_MEIPASS", goc())
    return os.path.dirname(os.path.abspath(__file__))


def tim_tep(ten):
    """Tìm file/thư mục 'ten': ưu tiên cạnh app, rồi tới thư mục tài nguyên đi kèm."""
    for d in (goc(), noi_bo()):
        p = os.path.join(d, ten)
        if os.path.exists(p):
            return p
    return os.path.join(goc(), ten)
