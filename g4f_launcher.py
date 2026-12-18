# -*- coding: utf-8 -*-
"""Điểm vào của g4f_server.exe (bản đóng gói). Nhận: --bind 127.0.0.1:8080 --no-gui"""
import sys
import multiprocessing

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from g4f.cli import main
    sys.argv = ["g4f", "api"] + sys.argv[1:]
    main()
