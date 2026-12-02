"""Controls for recording and managing local voiceprints."""
import ctypes as ct
from ctypes import wintypes as wt
import sqlite3
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from caption import target_layout
from recognition import ENROLL_SECONDS
from windows_hotkeys import user
from ui_theme import ACCENT, ACCENT_PRESSED, BORDER, FONT, INK, PAGE, SUBTLE, SURFACE


DATA_ERRORS = (OSError, ValueError, sqlite3.Error)


def center_dialog(window, owner):
    window.update_idletasks()
    width, height = window.winfo_reqwidth(), window.winfo_reqheight()
    window.minsize(width, height)
    parent = user.GetAncestor(owner.winfo_id(), 2)
    left, top, right, bottom, dpi = target_layout(parent)
    rect = wt.RECT()
    if not user.GetWindowRect(parent, ct.byref(rect)):
        raise ct.WinError(ct.get_last_error())
    # Include title bar and resize borders when centering and clamping the window.
    hwnd = user.GetAncestor(window.winfo_id(), 2)
    frame = wt.RECT(0, 0, width, height)
    style = user.GetWindowLongW(wt.HWND(hwnd), -16)
    ex_style = user.GetWindowLongW(wt.HWND(hwnd), -20)
    user.AdjustWindowRectExForDpi(ct.byref(frame), style, False, ex_style, dpi)
    outer_w, outer_h = frame.right-frame.left, frame.bottom-frame.top
    x = max(left, min((rect.left+rect.right-outer_w)//2, right-outer_w))
    y = max(top, min((rect.top+rect.bottom-outer_h)//2, bottom-outer_h))
    window.geometry(f"{width}x{height}+{x}+{y}")
    window.deiconify()


class VoiceprintDialog:
    def __init__(self, app):
        self.app = app
        self.window = tk.Toplevel(app.root)
        self.window.withdraw()
        self.window.title("管理声纹")
        self.window.transient(app.root)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.pending_name = None

        px = app.px
        self.window.configure(bg=PAGE)
        shell = ttk.Frame(self.window, style="Page.TFrame", padding=px(16))
        shell.pack(fill="both", expand=True)
        body = ttk.Frame(shell, style="Card.TFrame", padding=px(20))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="已录入的声纹", style="DialogTitle.TLabel").pack(anchor="w")
        list_frame = ttk.Frame(body)
        list_frame.pack(fill="both", expand=True, pady=(px(9), px(10)))
        list_scroll = ttk.Scrollbar(list_frame, orient="vertical")
        list_scroll.pack(side="right", fill="y")
        self.items = tk.Listbox(
            list_frame, height=6, width=43, exportselection=False, yscrollcommand=list_scroll.set,
            font=(FONT, 11), background=SUBTLE, foreground=INK,
            selectbackground="#E8DFEB", selectforeground=ACCENT_PRESSED,
            highlightthickness=px(1), highlightbackground=BORDER, highlightcolor=ACCENT, relief="flat",
            activestyle="dotbox")
        self.items.pack(side="left", fill="both", expand=True)
        list_scroll.configure(command=self.items.yview)
        self.items.bind("<<ListboxSelect>>", self.update_actions)
        self.items.bind("<Double-1>", lambda _evt: self.use())
        self.items.bind("<Return>", lambda _evt: self.use())

        actions = ttk.Frame(body)
        actions.pack(fill="x", pady=(0, px(13)))
        self.use_button = ttk.Button(actions, text="设为当前", command=self.use)
        self.rename_button = ttk.Button(actions, text="重命名", command=self.rename)
        self.delete_button = ttk.Button(actions, text="删除", style="Danger.TButton", command=self.delete)
        for button in (self.use_button, self.rename_button, self.delete_button):
            button.pack(side="left", padx=(0, px(6)))

        ttk.Separator(body).pack(fill="x", pady=(0, px(12)))
        ttk.Label(body, text="录入设备", style="Field.TLabel").pack(anchor="w", pady=(0, px(4)))
        capture = ttk.Frame(body)
        capture.pack(fill="x")
        self.device = tk.StringVar(value=app.input_device.get())
        self.device_menu = ttk.Combobox(capture, state="readonly", width=12, textvariable=self.device,
                                       values=("G10S", "电脑麦克风"))
        self.device_menu.pack(side="left", padx=(0, px(8)))
        self.add_button = ttk.Button(capture, text="录入新声纹…", style="Primary.TButton", command=self.add)
        self.add_button.pack(side="left")
        self.close_button = ttk.Button(capture, text="关闭", command=self.close)
        self.close_button.pack(side="right")

        self.status = tk.StringVar(value=f"录入约 {ENROLL_SECONDS} 秒，请只让要录入的人说话。")
        ttk.Label(body, textvariable=self.status, style="CardHint.TLabel",
                  wraplength=px(385)).pack(fill="x", pady=(px(8), 0))
        progress_area = ttk.Frame(body, height=px(14))
        progress_area.pack(fill="x")
        progress_area.pack_propagate(False)
        self.enroll_progress = ttk.Progressbar(progress_area, mode="determinate", maximum=ENROLL_SECONDS)
        self.refresh(app.active_id)
        self.window.bind("<Escape>", self.escape)
        center_dialog(self.window, app.root)
        self.window.grab_set()
        self.items.focus_set()

    def selected(self):
        selection = self.items.curselection()
        return self.app.profiles[selection[0]] if selection else None

    def refresh(self, highlight=None):
        self.items.delete(0, "end")
        for index, profile in enumerate(self.app.profiles):
            label = profile.name
            if self.app.active_id == profile.id:
                label += "  ·  当前使用"
            self.items.insert("end", label)
            if profile.id == highlight:
                self.items.selection_set(index)
                self.items.see(index)
        self.update_actions()

    def update_actions(self, *_):
        selected = self.pending_name is None and self.selected() is not None
        for button in (self.use_button, self.rename_button, self.delete_button):
            button.state(["!disabled" if selected else "disabled"])

    def use(self):
        profile = self.selected()
        if profile is not None and self.pending_name is None:
            try:
                self.app.select_voiceprint(profile.id)
            except DATA_ERRORS as error:
                self.status.set(str(error))
                return
            self.status.set(f"当前声纹为「{profile.name}」。")

    def rename(self):
        profile = self.selected()
        if profile is None:
            return
        name = simpledialog.askstring("重命名声纹", "输入新的声纹名称。", initialvalue=profile.name,
                                      parent=self.window)
        self.window.grab_set()
        if name is None:
            return
        try:
            self.app.voiceprints.rename(profile.id, name)
            self.app.refresh_voiceprints(profile.id)
            self.status.set("声纹已重命名。")
        except DATA_ERRORS as error:
            self.status.set(str(error))

    def delete(self):
        profile = self.selected()
        if profile is None:
            return
        confirmed = messagebox.askyesno("删除声纹", f"删除「{profile.name}」的声纹和参考音频？",
                                        parent=self.window, icon="warning", default="no")
        if confirmed:
            try:
                self.app.voiceprints.delete(profile.id)
                self.app.refresh_voiceprints()
                self.status.set(f"已删除「{profile.name}」。")
            except DATA_ERRORS as error:
                self.status.set(str(error))

    def add(self):
        if self.app.future is not None:
            self.status.set("灵言正在准备，请稍后录入。")
            return
        name = simpledialog.askstring("录入新声纹", f"输入姓名后开始录音。请让此人连续说约 {ENROLL_SECONDS} 秒。",
                                      parent=self.window)
        self.window.grab_set()
        if name is None:
            return
        try:
            name = self.app.voiceprints.validate_new_name(name)
            self.app.start_enrollment(self.device.get())
        except DATA_ERRORS as error:
            self.status.set(str(error))
            return
        self.pending_name = name
        self.enroll_progress.configure(value=0)
        self.enroll_progress.pack(fill="x", pady=(self.app.px(5), 0))
        self.add_button.state(["disabled"])
        self.device_menu.state(["disabled"])
        self.update_actions()
        self.close_button.configure(text="取消录入")
        self.status.set("正在开启麦克风…")

    def progress(self, seconds):
        if self.app.cancel.is_set():
            return
        self.enroll_progress.configure(value=seconds)
        message = (f"请说话 · 已录 {seconds}/{ENROLL_SECONDS} 秒" if seconds < ENROLL_SECONDS
                   else "正在提取声纹…")
        self.status.set(message)

    def finish(self, sample=None, error=None):
        name, self.pending_name = self.pending_name, None
        self.enroll_progress.pack_forget()
        self.add_button.state(["!disabled"])
        self.device_menu.state(["!disabled"])
        self.close_button.state(["!disabled"])
        self.close_button.configure(text="关闭")
        self.update_actions()
        if self.app.cancel.is_set():
            self.status.set("已取消录入。")
        elif error is not None:
            self.status.set(str(error))
        elif sample is not None:
            try:
                profile = self.app.voiceprints.add(name, sample)
                self.app.refresh_voiceprints(profile.id)
                self.status.set(f"「{profile.name}」已录入并设为当前声纹。")
            except DATA_ERRORS as error:
                self.status.set(str(error))

    def escape(self, _event):
        self.close()
        return "break"

    def close(self):
        if self.pending_name is not None:
            self.app.cancel.set()
            self.close_button.state(["disabled"])
            self.status.set("正在取消录入…")
            return
        self.window.destroy()
        self.app.voiceprint_dialog = None
        self.app.manage_button.focus_set()
