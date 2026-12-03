"""First-launch download dialog for the LingYan Windows installer."""
import ctypes as ct
from ctypes import wintypes as wt
import os
from pathlib import Path
from queue import Empty, SimpleQueue
import sys
from threading import Event, Thread
import tkinter as tk
from tkinter import messagebox, ttk
import traceback

from setup_lingyan import Cancelled, package_path, provision, ready


ROOT = Path(__file__).resolve().parent


def prepare(data):
    root = tk.Tk()
    root.title("灵言 · 首次启动")
    root.iconbitmap(default=str(ROOT / "assets" / "lingyan.ico"))
    root.resizable(False, False)
    panel = ttk.Frame(root, padding=24)
    panel.grid(sticky="nsew")
    panel.columnconfigure((0, 1), weight=1)
    ttk.Label(panel, text="准备本地听写", font=("Microsoft YaHei UI", 14, "bold")).grid(
        row=0, columnspan=2, sticky="w")
    ttk.Label(panel, text="首次需要联网下载约 7.5 GB。完成后可离线听写。",
              wraplength=410).grid(row=1, columnspan=2, sticky="w", pady=(6, 14))
    label = tk.StringVar()
    ttk.Label(panel, textvariable=label, width=56, wraplength=410).grid(row=2, columnspan=2, sticky="ew")
    bar = ttk.Progressbar(panel, maximum=100)
    bar.grid(row=3, columnspan=2, sticky="ew", pady=(7, 13))

    cancel = Event()
    results = SimpleQueue()
    latest = ("正在准备…", 0, 0)
    active = False
    success = False

    def report(text, current, total):
        nonlocal latest
        latest = text, current, total

    def worker():
        try:
            provision(data, report, cancel)
        except Cancelled:
            results.put(("cancel", ""))
        except Exception as error:
            try:
                with (data / "logs" / "setup.log").open("a", encoding="utf-8") as log:
                    traceback.print_exc(file=log)
            except OSError:
                pass
            results.put(("error", str(error)))
        else:
            results.put(("success", ""))

    def poll():
        nonlocal active, success
        try:
            result, detail = results.get_nowait()
        except Empty:
            text, current, total = latest
            if cancel.is_set():
                label.set("正在停止…")
            elif total:
                label.set(f"{text}  {current / 1048576:,.0f} / {total / 1048576:,.0f} MB")
                bar["value"] = 100 * current / total
            else:
                label.set(text)
                bar["value"] = 0
            root.after(120, poll)
            return
        active = False
        if result == "success" and not cancel.is_set():
            success = True
            root.destroy()
        elif result == "cancel" or cancel.is_set():
            root.destroy()
        else:
            label.set("准备失败。可以重试，已完成的文件会保留。")
            retry.state(["!disabled"])
            close.state(["!disabled"])
            messagebox.showerror("灵言", f"{detail}\n\n日志：{data / 'logs' / 'setup.log'}", parent=root)

    def start():
        nonlocal active
        active = True
        cancel.clear()
        report("正在准备…", 0, 0)
        retry.state(["disabled"])
        Thread(target=worker, name="灵言准备").start()
        poll()

    def stop():
        if active:
            close.state(["disabled"])
            cancel.set()
        else:
            root.destroy()

    retry = ttk.Button(panel, text="重试", command=start)
    retry.grid(row=4, column=0, sticky="w")
    close = ttk.Button(panel, text="退出", command=stop)
    close.grid(row=4, column=1, sticky="e")
    root.protocol("WM_DELETE_WINDOW", stop)
    root.after_idle(start)
    root.mainloop()
    return success


def main():
    data = Path(os.environ["LOCALAPPDATA"]) / "LingYan"
    os.environ["LINGYAN_DATA"] = str(data)
    user = ct.WinDLL("user32")
    user.SetProcessDpiAwarenessContext.argtypes = (wt.HANDLE,)
    user.SetProcessDpiAwarenessContext(ct.c_void_p(-4))
    if "--stop" in sys.argv:
        sys.path.insert(0, str(ROOT / "app"))
        from resident import instance_name, signal
        signal(instance_name(data), "-Stop", wait=True)
        return
    if not ready(data):
        if "--background" in sys.argv:
            return
        kernel = ct.WinDLL("kernel32", use_last_error=True)
        kernel.CreateEventW.argtypes = (wt.LPVOID, wt.BOOL, wt.BOOL, wt.LPCWSTR)
        kernel.CreateEventW.restype = wt.HANDLE
        kernel.CloseHandle.argtypes = (wt.HANDLE,)
        handle = kernel.CreateEventW(None, True, False, "Local\\LingYanFirstLaunch")
        if not handle:
            raise ct.WinError(ct.get_last_error())
        try:
            if ct.get_last_error() == 183:
                return
            if not prepare(data):
                return
        finally:
            kernel.CloseHandle(handle)
    sys.path[:0] = [str(ROOT / "app"), str(package_path(data))]
    from app import main as launch
    launch()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # pythonw has no terminal. Show a startup error even before the main window exists.
        ct.windll.user32.MessageBoxW(None, traceback.format_exc(), "灵言启动失败", 0x10)
        sys.exit(1)
