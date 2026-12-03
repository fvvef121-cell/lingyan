"""Windows settings and capture window for the independent assistant."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ctypes as ct
from dataclasses import asdict
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event
import time
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk
import winsound

from PIL import Image, ImageTk

from recognition import DATA, HERE, LOGS, SPEAKER_MODELS, Recognizer, device_spec
from caption import DictationPreview, target_layout
from command_runtime import CommandRuntime
from resident import RemoteControl, event, instance_name, signal
from settings import Settings
from ui_theme import ACCENT, ACCENT_PRESSED, BORDER, BRAND, FONT, INK, MUTED, PAGE, SURFACE, configure_theme
from voice_ribbon import VoiceRibbon
from voiceprint_dialog import DATA_ERRORS, VoiceprintDialog
from voiceprints import SELF_ID, VoiceprintStore
from windows_actions import execute_prepared_commands
from windows_hotkeys import stop_requested, user
from windows_typing import current_typing_target, type_text


logger = logging.getLogger(__name__)
SETTINGS_FILE = DATA / "settings.json"
VOICEPRINTS_FILE = DATA / "voiceprints.db"
TITLE = "灵言"
ICON = HERE / "assets" / ("灵言-新版.ico" if (HERE / "assets" / "灵言-新版.ico").is_file() else "lingyan.ico")
POSITIONS = {"bottom": "屏幕底部", "top": "屏幕顶部"}
REASONS = {
    "limit": "达到录音上限", "owner_silence": "所选人无声", "no_owner": "等待所选人开口超时",
    "silence": "连续静音", "no_speech": "等待语音超时",
    "manual": "手动结束", "input_end": "WAV 回放结束", "cancelled": "已取消",
}
SAMPLE = "我把今天的实验数据核对了一遍，最后确认蓝色文件夹在书架右上角。"
IDLE_RELEASE_SECONDS = 30
user.GetAncestor.argtypes = (ct.c_void_p, ct.c_uint)
user.GetAncestor.restype = ct.c_void_p


class AssistantWindow:
    def __init__(self, root, settings_file=SETTINGS_FILE, voiceprints=None, *, integration=None, events=None):
        self.root = root
        self.events = events
        self.remote = None
        self.commands = None
        self.remote_window = None
        self.finishing = False
        if events is not None:
            local = integration or {}
            legacy = Path(local["legacy_root"]) if local else None
            self.commands = CommandRuntime(
                Path(local["ollama"]) if local else DATA / "runtime" / "ollama" / "ollama.exe",
                legacy / "models" / "ollama" if legacy else DATA / "models" / "ollama", LOGS,
                legacy / "软件黑名单.json" if legacy else None,
            )
            self.remote = RemoteControl(self, legacy)
        self.settings_file = settings_file
        self.voiceprints = voiceprints if voiceprints is not None else VoiceprintStore(VOICEPRINTS_FILE, SPEAKER_MODELS)
        self.profiles, self.active_id = self.voiceprints.snapshot()
        self.voiceprint_dialog = None
        self.settings_error = ""
        try:
            self.config = Settings.load(settings_file)
        except (OSError, ValueError) as error:
            logger.warning("读取独立设置失败。", exc_info=True)
            self.config = Settings()
            self.settings_error = f"读取设置失败，已使用默认值。{error}"
        self.queue = SimpleQueue()
        self.recognizer = Recognizer()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="独立听写")
        self.future = None
        self.job = None
        self.release_at = None
        self.stop = Event()
        self.cancel = Event()
        self.closing = False
        self.arming = None
        self.overlay = None
        self.overlay_key = None
        self.overlay_error = False
        self.caption_target = None
        self.caption_config = self.config
        self.caption_text = ""
        self.caption_until = None
        self.caption_next_layout = 0
        self.capture_window = None
        self.typing_target = None
        self.last_result = None
        self.build()
        self.set_busy(True)
        self.root.protocol("WM_DELETE_WINDOW", self.root.withdraw if self.remote else self.close)
        if self.remote:
            self.remote.start()
            self.commands.catalog.start()
            self.background_status.set(self.remote.note)
        self.root.report_callback_exception = self.callback_error
        use_voiceprint = self.config.voiceprint and self.active_id is not None
        self.future = self.executor.submit(self.prepare, use_voiceprint)
        self.job = "prepare"
        self.root.after(30, self.poll)

    def px(self, size):
        return round(self.scale * size)

    def build(self):
        root = self.root
        root.title(TITLE)
        root.iconbitmap(default=str(ICON))
        self.scale = (user.GetDpiForSystem() or 96) / 96
        configure_theme(root, self.px)
        px = self.px
        root.minsize(px(644), px(472))
        root.geometry(f"{px(828)}x{px(536)}")
        self.active_page = tk.StringVar(value="设置")
        self.build_header()
        self.build_footer()
        workspace = ttk.Frame(root, padding=(px(24), 0, px(24), 0), style="Page.TFrame")
        workspace.pack(fill="both", expand=True)
        workspace.columnconfigure(0, weight=1)
        workspace.rowconfigure(0, weight=1)
        self.dictation_page = ttk.Frame(workspace, style="Page.TFrame")
        self.settings_page = ttk.Frame(workspace, style="Page.TFrame")
        for page in (self.dictation_page, self.settings_page):
            page.grid(row=0, column=0, sticky="nsew")
        self.active_page.trace_add("write", self.switch_page)
        self.switch_page()
        for key in ("<Control-Tab>", "<Control-Shift-Tab>"):
            root.bind(key, self.cycle_page)

        self.limit = tk.StringVar()
        self.silence = tk.StringVar()
        self.size = tk.StringVar()
        self.position = tk.StringVar()
        self.color = tk.StringVar()
        self.voiceprint = tk.BooleanVar(value=self.config.voiceprint)
        self.profile_status = tk.StringVar()
        self.build_dictation(self.dictation_page)
        self.build_settings(self.settings_page)
        self.refresh_voiceprints()
        self.set_fields(self.config)
        for field in (self.limit, self.silence, self.size, self.position, self.color, self.voiceprint):
            field.trace_add("write", self.edited)

    def switch_page(self, *_):
        active, hidden = ((self.dictation_page, self.settings_page) if self.active_page.get() == "录音测试"
                          else (self.settings_page, self.dictation_page))
        hidden.grid_remove()
        active.grid()

    def cycle_page(self, _event):
        name = "设置" if self.active_page.get() == "录音测试" else "录音测试"
        self.active_page.set(name)
        self.nav_buttons[name].focus_set()
        return "break"

    def build_header(self):
        px = self.px
        header = ttk.Frame(self.root, style="Page.TFrame", padding=(px(24), px(12)))
        header.pack(fill="x")
        with Image.open(ICON) as art:
            avatar = art.convert("RGBA").resize((px(44), px(44)), Image.Resampling.LANCZOS)
        self.header_icon = ImageTk.PhotoImage(avatar, master=self.root)
        ttk.Label(header, image=self.header_icon, background=PAGE).pack(side="left")
        ttk.Label(header, text=TITLE, style="TopTitle.TLabel").pack(side="left", padx=(px(8), px(12)))
        ttk.Label(header, text="语音助手设置", style="Small.TLabel").pack(side="left")
        nav = ttk.Frame(header, style="Page.TFrame")
        nav.pack(side="right")
        self.nav_buttons = {}
        for name in ("设置", "录音测试"):
            button = ttk.Radiobutton(nav, text=name, value=name, variable=self.active_page,
                                     style="Nav.TRadiobutton")
            button.pack(side="left", padx=px(2))
            self.nav_buttons[name] = button

    def build_footer(self):
        px = self.px
        health = ttk.Frame(self.root, style="Page.TFrame", padding=(px(26), px(8)))
        health.pack(side="bottom", fill="x")
        self.model = tk.StringVar(value="语音模型加载中…")
        self.device_status = tk.StringVar(value="G10S 检测中…")
        for side, value in (("left", self.model), ("right", self.device_status)):
            ttk.Label(health, textvariable=value, style="Small.TLabel",
                      wraplength=px(285)).pack(side=side)

    def build_dictation(self, page):
        px = self.px
        page.columnconfigure(1, weight=1)
        page.rowconfigure(0, weight=1)
        studio = ttk.Frame(page, style="Studio.TFrame", padding=px(16))
        studio.grid(row=0, column=0, sticky="nsew", padx=(0, px(12)))
        studio.columnconfigure(0, weight=1)
        studio.rowconfigure(1, weight=1)
        ttk.Label(studio, text="语音听写", style="PanelTitle.TLabel").grid(row=0, column=0, sticky="w")
        self.ribbon = VoiceRibbon(studio, px)
        self.ribbon.grid(row=1, column=0, sticky="nsew")
        self.status = tk.StringVar(value="语音模型准备中。")
        self.session_status = ttk.Label(studio, textvariable=self.status, style="Session.TLabel",
                                        wraplength=px(204), justify="left")
        self.session_status.grid(row=2, column=0, sticky="w", pady=(0, px(8)))
        actions = ttk.Frame(studio, style="Header.TFrame")
        actions.grid(row=3, column=0, sticky="ew")
        actions.columnconfigure(0, weight=1)
        self.record_button = ttk.Button(actions, text="开始录音", style="Record.TButton", command=self.request_record)
        self.record_button.grid(row=0, column=0, sticky="ew")
        self.stop_button = ttk.Button(actions, text="停止并定稿", style="Stop.TButton", command=self.finish_now)
        self.stop_button.grid(row=0, column=0, sticky="ew")
        self.stop_button.grid_remove()
        self.replay_button = ttk.Button(actions, text="回放 WAV", style="Replay.TButton", command=self.request_replay)
        self.replay_button.grid(row=1, column=0, sticky="ew", pady=(px(6),0))

        capture = ttk.Frame(page, padding=(px(16),px(12)), style="Card.TFrame")
        capture.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(px(12),0))
        title = ttk.Frame(capture)
        title.pack(fill="x")
        ttk.Label(title, text="输入与声纹", style="Heading.TLabel").pack(side="left")
        ttk.Label(title, textvariable=self.profile_status, style="CardHint.TLabel").pack(side="right")

        fields = ttk.Frame(capture)
        fields.pack(fill="x", pady=(px(8), 0))
        fields.columnconfigure((0, 1), weight=3, uniform="controls")
        fields.columnconfigure(2, weight=4, uniform="controls")
        self.input_device = tk.StringVar(value="G10S")
        self.output_target = tk.StringVar(value="本窗口")
        self.microphone_menu = self.session_choice(fields, 0, "输入设备", self.input_device, ("G10S", "电脑麦克风"))
        self.output_menu = self.session_choice(fields, 1, "听写写入", self.output_target, ("本窗口", "其他窗口"))

        speaker = ttk.Frame(fields)
        speaker.grid(row=0, column=2, sticky="new", padx=(px(10), 0))
        ttk.Label(speaker, text="使用声纹", style="Field.TLabel").pack(anchor="w", pady=(0, px(4)))
        speaker_controls = ttk.Frame(speaker)
        speaker_controls.pack(fill="x")
        self.profile_menu = ttk.Combobox(speaker_controls, state="readonly", width=7)
        self.profile_menu.pack(side="left", fill="x", expand=True)
        self.profile_menu.bind("<<ComboboxSelected>>", self.choose_voiceprint)
        self.manage_button = ttk.Button(speaker_controls, text="管理声纹", style="Quiet.TButton",
                                        command=self.manage_voiceprints)
        self.manage_button.pack(side="left", padx=(px(6), 0))

        output = ttk.Frame(page, padding=px(20), style="Card.TFrame")
        output.grid(row=0, column=1, sticky="nsew")
        output_header = ttk.Frame(output)
        output_header.pack(fill="x", pady=(0, px(8)))
        self.result_title = tk.StringVar(value="转写稿")
        ttk.Label(output_header, textvariable=self.result_title, style="Heading.TLabel").pack(side="left")
        self.copy_button = ttk.Button(output_header, text="复制定稿", style="Quiet.TButton", command=self.copy_result)
        self.copy_button.pack(side="right")
        self.copy_button.state(["disabled"])
        ttk.Separator(output).pack(fill="x", pady=(0, px(12)))
        result_box = tk.Frame(output, bg=SURFACE)
        result_box.pack(fill="both", expand=True)
        scrollbar = ttk.Scrollbar(result_box, orient="vertical")
        def scroll_range(first, last):
            scrollbar.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                scrollbar.pack_forget()
            elif not scrollbar.winfo_manager():
                scrollbar.pack(side="right", fill="y", before=self.result)

        self.result = tk.Text(
            result_box, height=3, width=20, wrap="word", font=(FONT, 13), relief="flat",
            padx=px(4), pady=px(4), spacing3=px(8), fg=INK, bg=SURFACE, state="disabled",
            highlightthickness=1, highlightbackground=SURFACE, highlightcolor=ACCENT,
            selectbackground=ACCENT_PRESSED, selectforeground=SURFACE, yscrollcommand=scroll_range)
        self.result.pack(side="left", fill="both", expand=True)
        scrollbar.configure(command=self.result.yview)
        self.result_placeholder = ttk.Frame(result_box)
        paper = tk.Canvas(self.result_placeholder, width=px(60), height=px(56), bg=SURFACE, highlightthickness=0)
        paper.pack()
        paper.create_oval(px(2), px(1), px(56), px(55), fill="#F3EDF4", outline="")
        paper.create_line(*(px(v) for v in (19,18,40,18,40,34,27,34,21,40,21,34,18,34,18,18)),
                          fill=ACCENT, width=px(1.5), joinstyle="round")
        for end, y in ((35,23),(31,28)):
            paper.create_line(px(23),px(y),px(end),px(y),fill=ACCENT,width=px(1.5),capstyle="round")
        self.empty_hint = tk.StringVar(value="录音或回放时，这里会显示文字")
        ttk.Label(self.result_placeholder, textvariable=self.empty_hint, style="CardHint.TLabel",
                  wraplength=px(210), justify="center").pack(pady=(px(8),0))
        self.result_placeholder.place(relx=.5, rely=.5, anchor="center")

    def session_choice(self, fields, column, label, variable, values):
        container = ttk.Frame(fields)
        container.grid(row=0, column=column, sticky="new", padx=(0, self.px(10)))
        ttk.Label(container, text=label, style="Field.TLabel").pack(anchor="w", pady=(0, self.px(4)))
        control = ttk.Combobox(container, state="readonly", textvariable=variable, values=values, width=8)
        control.pack(fill="x")
        return control

    def build_settings(self, page):
        px = self.px
        self.background_status = tk.StringVar(value="使用此处的设置调整语音助手。")
        ttk.Label(page, textvariable=self.background_status, style="PageHint.TLabel").pack(
            anchor="w", pady=(0, px(12)))
        options = ttk.Frame(page, style="Page.TFrame")
        ttk.Label(page, text="偏好设置", style="TopTitle.TLabel").pack(anchor="w", pady=(0, px(12)))
        options.pack(fill="x", pady=(0, px(16)))
        options.columnconfigure((0, 1), weight=1, uniform="settings_cards")
        recording = self.card(options, "录音设置", 0)
        subtitles = self.card(options, "字幕设置", 1)
        self.number_field(recording, "录音上限（秒）", self.limit, 1, 1, 600, 1)
        self.silence_label = self.number_field(recording, self.silence_label_text(), self.silence, 2, .4, 5, .1)
        self.voiceprint_check = ttk.Checkbutton(recording, text="声纹分析", variable=self.voiceprint)
        self.voiceprint_check.grid(row=3, column=0, columnspan=2, sticky="w", pady=(px(10), px(4)))
        ttk.Label(recording, text="开启后只转写所选声纹的语音。", style="CardHint.TLabel",
                  wraplength=px(235), justify="left").grid(row=4, column=0, columnspan=2, sticky="w")

        self.number_field(subtitles, "字号（px）", self.size, 1, 12, 60, 1)
        ttk.Label(subtitles, text="字幕位置", style="Field.TLabel").grid(row=2, column=0, sticky="w", pady=px(5))
        ttk.Combobox(subtitles, textvariable=self.position, values=list(POSITIONS.values()), state="readonly",
                     width=8).grid(row=2, column=1, sticky="ew", padx=(px(8), 0), pady=px(5))
        ttk.Label(subtitles, text="文字颜色", style="Field.TLabel").grid(row=3, column=0, sticky="w", pady=px(5))
        colors = ttk.Frame(subtitles)
        colors.grid(row=3, column=1, sticky="ew", padx=(px(8), 0), pady=px(5))
        self.swatch = tk.Label(colors, width=2, highlightbackground=BORDER, highlightthickness=1)
        self.swatch.pack(side="left", fill="y", padx=(0, px(6)))
        ttk.Entry(colors, textvariable=self.color, width=7).pack(side="left", fill="x", expand=True)
        ttk.Button(colors, text="选色", style="Quiet.TButton", command=self.pick_color).pack(side="left", padx=(px(5), 0))
        self.preview_button = ttk.Button(subtitles, text="预览字幕", command=self.demo_caption)
        self.preview_button.grid(row=4, column=0, columnspan=2, sticky="w", pady=(px(10), 0))

        actions = ttk.Frame(page, style="Page.TFrame")
        actions.pack(fill="x")
        self.save_button = ttk.Button(actions, text="保存设置", style="Save.TButton", command=self.save)
        self.save_button.pack(side="left")
        ttk.Button(actions, text="恢复默认值", style="Reset.TButton", command=self.reset).pack(side="left", padx=(px(8), 0))
        if self.remote:
            self.exit_button = ttk.Button(actions, text="退出后台助手", command=self.close)
            self.exit_button.pack(side="right")
        self.settings_status = tk.StringVar(value=self.settings_error)
        self.settings_feedback = ttk.Label(page, textvariable=self.settings_status, style="PageHint.TLabel",
                                           wraplength=px(520), justify="left")
        self.settings_feedback.pack(fill="x", pady=(px(8), 0))

    def card(self, parent, title, column):
        px = self.px
        panel = ttk.Frame(parent, style="Card.TFrame", padding=px(15))
        panel.grid(row=0, column=column, padx=(0, px(5)) if column == 0 else (px(5), 0), sticky="nsew")
        panel.columnconfigure(1, weight=1)
        ttk.Label(panel, text=title, style="Heading.TLabel").grid(row=0, column=0, columnspan=2,
                                                                 sticky="w", pady=(0, px(9)))
        return panel

    def number_field(self, parent, label, value, row, low, high, increment):
        px = self.px
        field_label = ttk.Label(parent, text=label, style="Field.TLabel")
        field_label.grid(row=row, column=0, sticky="w", pady=px(5))
        ttk.Spinbox(parent, textvariable=value, from_=low, to=high, increment=increment, width=6).grid(
            row=row, column=1, sticky="ew", padx=(px(8), 0), pady=px(5))
        return field_label

    def set_fields(self, config):
        self.limit.set(f"{config.limit:g}")
        self.silence.set(f"{config.silence:g}")
        self.size.set(str(config.size))
        self.position.set(POSITIONS[config.position])
        self.color.set(config.color)
        self.voiceprint.set(config.voiceprint)
        self.swatch.configure(bg=config.color)

    def read_fields(self):
        position = next((key for key, label in POSITIONS.items() if self.position.get() == label), None)
        return Settings.parse(self.limit.get(), self.silence.get(), self.size.get(), position,
                              self.color.get(), self.voiceprint.get())

    def silence_label_text(self):
        if not self.voiceprint.get():
            return "连续静音（秒）"
        return "本人无声（秒）" if self.active_id == SELF_ID else "所选人无声（秒）"

    def settings_notice(self, message, error=False):
        self.settings_feedback.configure(style="PageError.TLabel" if error else "PageHint.TLabel")
        self.settings_status.set(message)

    def edited(self, *_args):
        self.silence_label.configure(text=self.silence_label_text())
        try:
            draft = self.read_fields()
            self.swatch.configure(bg=draft.color)
        except ValueError as error:
            self.settings_notice(str(error), error=True)
            return
        self.settings_notice("设置已修改，保存后供下一次听写或语音指令使用。" if draft != self.config else "")

    def pick_color(self):
        try:
            initial = self.read_fields().color
        except ValueError:
            initial = self.config.color
        _, value = colorchooser.askcolor(initialcolor=initial, parent=self.root, title="字幕文字颜色")
        if value:
            self.color.set(value.upper())

    def save(self):
        try:
            config = self.read_fields()
            config.save(self.settings_file)
        except (ValueError, OSError) as error:
            self.settings_notice(f"保存失败。{error}", error=True)
            return
        self.config = config
        self.update_profile_status()
        self.settings_notice("已保存。下次听写或语音指令生效。")

    def reset(self):
        self.set_fields(Settings())
        self.settings_notice("已填入默认值。点击「保存设置」应用。")

    def own_window(self):
        return user.GetAncestor(self.root.winfo_id(), 2) or self.root.winfo_id()

    def demo_caption(self):
        try:
            draft = self.read_fields()
        except ValueError as error:
            self.settings_notice(str(error), error=True)
            return
        self.show_caption(self.own_window(), draft, SAMPLE, 5)

    def show_caption(self, target, config, text, duration=None):
        self.caption_target = target
        self.caption_config = config
        self.caption_text = text
        self.caption_until = None if duration is None else time.monotonic() + duration
        self.caption_next_layout = 0
        self.overlay_error = False
        self.update_caption()

    def update_caption(self):
        if self.caption_target is None or self.overlay_error:
            return
        now = time.monotonic()
        if self.caption_until is not None and now >= self.caption_until:
            self.clear_caption()
            return
        if (self.typing_target is not None or self.remote_window) and user.GetForegroundWindow() != self.caption_target:
            if self.overlay is not None:
                self.overlay.hide()
            return
        try:
            if now >= self.caption_next_layout:
                self.caption_next_layout = now + .2
                key = (target_layout(self.caption_target), self.caption_config)
                if key != self.overlay_key:
                    if self.overlay is not None:
                        self.overlay.close()
                    self.overlay = DictationPreview(*key)
                    self.overlay_key = key
            if self.overlay is not None:
                self.overlay.show(self.caption_text)
        except OSError:
            logger.exception("独立字幕显示失败。")
            self.overlay_error = True
            if self.overlay is not None:
                self.overlay.close()
                self.overlay = None
                self.overlay_key = None

    def clear_caption(self):
        self.caption_target = None
        self.caption_until = None
        if self.overlay is not None:
            self.overlay.close()
            self.overlay = None
        self.overlay_key = None

    def refresh_voiceprints(self, highlight=None):
        self.profiles, self.active_id = self.voiceprints.snapshot()
        self.profile_menu.configure(values=[profile.name for profile in self.profiles])
        name = next((profile.name for profile in self.profiles if profile.id == self.active_id), None)
        self.profile_menu.set(name or "")
        self.silence_label.configure(text=self.silence_label_text())
        self.update_profile_status()
        if self.voiceprint_dialog is not None:
            self.voiceprint_dialog.refresh(highlight or self.active_id)

    def update_profile_status(self):
        if not self.config.voiceprint:
            self.profile_status.set("声纹分析已关闭")
        else:
            self.profile_status.set("声纹分析已开启" if self.active_id else "请先选择声纹")

    def select_voiceprint(self, profile_id):
        self.voiceprints.select(profile_id)
        self.refresh_voiceprints(profile_id)

    def choose_voiceprint(self, _event):
        index = self.profile_menu.current()
        if index >= 0:
            profile = self.profiles[index]
            try:
                self.select_voiceprint(profile.id)
                self.status.set(f"当前声纹为「{profile.name}」。")
            except DATA_ERRORS as error:
                self.refresh_voiceprints()
                self.status.set(str(error))

    def manage_voiceprints(self):
        if self.voiceprint_dialog is None:
            self.clear_caption()
            self.voiceprint_dialog = VoiceprintDialog(self)

    def start_enrollment(self, device):
        if self.future is not None:
            raise ValueError("灵言正在准备，请稍后录入。")
        self.release_at = None
        self.cancel.clear()
        self.set_busy(True)
        self.job = "enroll"
        self.future = self.executor.submit(self.recognizer.enroll, device, self.cancel, self.publish)

    def publish(self, key, value):
        self.queue.put((key, value))

    def prepare(self, voiceprint):
        self.refresh_g10s()
        return self.recognizer.warmup(voiceprint)

    def refresh_g10s(self):
        try:
            device_spec("G10S")
            self.queue.put(("device", "G10S 已就绪"))
        except (ValueError, RuntimeError, OSError) as error:
            logger.info("G10S 检测：%s", error)
            self.queue.put(("device", "G10S 未就绪"))

    def set_busy(self, busy, can_stop=False):
        for control in (self.record_button, self.replay_button, self.preview_button,
                        self.profile_menu, self.manage_button, self.microphone_menu, self.output_menu):
            control.state(["disabled" if busy else "!disabled"])
        focused = str(self.root.tk.call("focus"))
        if can_stop:
            self.record_button.grid_remove()
            self.stop_button.grid()
        else:
            self.stop_button.grid_remove()
            self.record_button.grid()
        self.stop_button.state(["!disabled" if can_stop else "disabled"])
        if can_stop and focused in (str(self.record_button), str(self.replay_button)):
            self.stop_button.focus_set()
        elif not busy and focused == str(self.stop_button):
            self.record_button.focus_set()

    def request_record(self):
        if self.output_target.get() == "本窗口":
            self.begin()
            return
        self.clear_caption()
        self.set_busy(True, can_stop=True)
        self.countdown(3)

    def countdown(self, seconds):
        self.arming = None
        if seconds:
            self.stop_button.configure(text="取消倒计时")
            self.status.set(f"请切到目标文本框，{seconds} 秒后开始录音。")
            self.arming = self.root.after(1000, self.countdown, seconds - 1)
            return
        try:
            target = current_typing_target()
            if target.window == self.own_window():
                raise RuntimeError("焦点仍在语音助手窗口，请重试并切到目标文本框。")
            self.begin(target=target)
        except RuntimeError as error:
            self.status.set(str(error))
            self.set_busy(False)

    def request_replay(self):
        path = filedialog.askopenfilename(parent=self.root, title="选择 WAV 录音",
                                          filetypes=[("WAV 音频", "*.wav")])
        if path:
            self.begin(path=path)

    def available_for_remote(self):
        return (not self.closing and not self.finishing and self.future is None
                and self.arming is None and self.voiceprint_dialog is None)

    def remote_notice(self, window, message):
        self.status.set(message)
        if window:
            self.show_caption(window, self.config, message, 3)

    def remote_capture(self, foreground, *, dictation, path=None):
        if not self.available_for_remote():
            return
        target = None
        if dictation:
            try:
                target = current_typing_target()
                if target.window != foreground:
                    raise RuntimeError("目标窗口已切换。")
            except RuntimeError as error:
                self.remote_notice(foreground, str(error))
                return
        self.begin(path=path, target=target, remote_window=foreground)

    def capture_command(self, config, sample, path):
        result = self.recognizer.run(config, sample=sample, path=path, device_choice="G10S",
                                     stop=self.stop, cancel=self.cancel, publish=self.publish)
        if result["final"] and not self.cancel.is_set():
            self.publish("command", "正在用 Qwen3 解析指令…")
            # Speech recognition and command parsing can share a small GPU sequentially.
            self.recognizer.engine.close()
            try:
                result["actions"] = self.commands.plan(result["final"], self.cancel)
            finally:
                self.commands.close()
        return result

    def begin(self, path=None, target=None, remote_window=None):
        self.remote_window = remote_window
        command = remote_window is not None and target is None
        sample = None
        if self.config.voiceprint:
            if self.active_id is None:
                self.set_busy(False)
                self.remote_notice(remote_window, "请在灵言设置中录入并选择声纹，或关闭声纹分析。")
                return
            try:
                sample = self.voiceprints.load(self.active_id)
            except DATA_ERRORS as error:
                self.set_busy(False)
                self.remote_notice(remote_window, str(error))
                return
        self.release_at = None
        self.clear_caption()
        self.stop.clear()
        self.cancel.clear()
        self.last_result = None
        self.typing_target = target
        self.capture_window = remote_window or (target.window if target else self.own_window())
        self.set_result("", final=False)
        self.result_title.set("实时转写")
        self.stop_button.configure(text="停止并定稿")
        self.set_busy(True, can_stop=True)
        self.status.set("正在准备 WAV 回放…" if path else "正在开启麦克风…")
        self.show_caption(self.capture_window, self.config, self.status.get())
        self.job = "capture"
        choice = "G10S" if remote_window else self.input_device.get()
        mode = "语音指令" if command else "G10S 听写" if remote_window else "录音测试"
        logger.info("开始%s，设置 %s", mode, asdict(self.config))
        if remote_window and self.remote:
            self.remote.set_busy(True)
        if command:
            self.future = self.executor.submit(self.capture_command, self.config, sample, path)
            return
        self.future = self.executor.submit(
            self.recognizer.run, self.config, sample=sample, path=path, device_choice=choice,
            stop=self.stop, cancel=self.cancel, publish=self.publish,
        )

    def finish_now(self):
        if self.arming is not None:
            self.root.after_cancel(self.arming)
            self.arming = None
            self.status.set("已取消倒计时。")
            self.set_busy(False)
            return
        self.stop.set()
        self.ribbon.rest()
        self.stop_button.state(["disabled"])

    def set_result(self, text, *, final=True):
        self.result.configure(state="normal")
        self.result.delete("1.0", "end")
        self.result.insert("1.0", text)
        self.result.configure(state="disabled")
        if text:
            self.result_placeholder.place_forget()
        else:
            self.empty_hint.set("本次没有转写文字" if final else "等待语音转写…")
            self.result_placeholder.place(relx=.5, rely=.5, anchor="center")
        if not final:
            self.result.see("end")
        self.copy_button.state(["!disabled" if text and final else "disabled"])

    def copy_result(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.result.get("1.0", "end-1c"))
        self.status.set("定稿已复制。")

    def message(self, kind, value):
        if kind == "model":
            backend = "CUDA" if value == "cuda" else f"{value.upper()}，字幕可能延迟"
            self.model.set(f"R2T2 Q8 已就绪（{backend}）")
        elif kind == "device":
            self.device_status.set(value)
        elif kind == "enroll_progress" and self.voiceprint_dialog is not None:
            self.voiceprint_dialog.progress(value)
        elif kind == "input_rms":
            if not self.stop.is_set():
                self.ribbon.measure(value)
        elif kind == "command":
            self.status.set(value)
            self.caption_text = value
        elif kind == "started":
            if self.remote_window and self.remote:
                self.remote.set_listening(True)
                try:
                    winsound.PlaySound("SystemAsterisk", winsound.SND_ALIAS | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
                except RuntimeError:
                    pass
            if not self.stop.is_set():
                self.ribbon.listening = True
            if value == "正在按原速回放":
                self.status.set(value)
                self.caption_text = value + "…"
            else:
                self.status.set(f"录音中 · {value} · 请说话")
                self.caption_text = "请说话…"
                if self.input_device.get() == "G10S":
                    self.device_status.set("G10S 已就绪")
        elif kind == "stopped":
            if self.remote_window and self.remote:
                self.remote.set_listening(False)
            self.ribbon.rest()
            self.status.set(REASONS[value] + "，正在定稿…")
            if self.caption_text in ("请说话…", "正在按原速回放…"):
                self.caption_text = "正在定稿…"
            self.stop_button.state(["disabled"])
        elif kind == "preview":
            if value:
                self.caption_text = value
                self.set_result(value, final=False)

    def complete(self, result):
        self.last_result = result
        text = result["final"]
        self.result_title.set("转写定稿")
        self.set_result(text)
        reason = result["reason"]
        if reason == "cancelled":
            self.status.set("已取消。")
            self.clear_caption()
            return
        logger.info("结束条件=%s，音频=%.3fs，最后活动=%s，声纹分析=%s，字幕更新=%s，定稿=%d字",
                    reason, result["input_s"], result["activity_at_stop_s"], result["voiceprint"],
                    result["preview_updates_before_stop"], len(text))
        if "actions" in result:
            feedback = list(execute_prepared_commands(result["actions"], self.commands.catalog,
                                                      confirm_close=self.confirm_close))
            note = " ".join(feedback)
            logger.info("语音指令结果：%s", note)
            self.status.set(note)
            self.caption_text = note
            self.caption_until = time.monotonic() + 3
            return
        note = "未识别到所选声纹的语音" if result["voiceprint"] else "未识别到语音"
        if text:
            note = "定稿已保存在本窗口"
        if text and self.typing_target is not None:
            try:
                type_text(text, self.typing_target)
                note = "已写入目标窗口"
            except (ValueError, RuntimeError, OSError) as error:
                logger.info("外部写入未完成：%s", error)
                note = f"{error}定稿已保存在本窗口"
        self.status.set(f"{REASONS[reason]} · {result['input_s']:.2f} 秒 · {note}")
        self.caption_text = text or note
        self.caption_until = time.monotonic() + 2.5

    def confirm_close(self, candidates):
        options = "\n".join(
            f"{index}. {window.title or '记事本'}" for index, window in enumerate(candidates, 1)
        )
        # A foreground confirmation is intentional even if the settings panel is hidden.
        top = tk.Toplevel(self.root)
        top.withdraw()
        try:
            top.attributes("-topmost", True)
            selected = simpledialog.askinteger("关闭记事本前确认", "输入要关闭的窗口序号：\n" + options,
                                               parent=top, minvalue=1, maxvalue=len(candidates))
        finally:
            top.destroy()
        return candidates[selected - 1] if selected is not None and not self.closing else None

    def poll(self):
        if self.events is not None:
            show, stop = self.events
            if stop_requested(stop):
                self.close()
            if stop_requested(show) and not self.closing:
                self.root.deiconify()
                self.root.lift()
                self.root.focus_force()
            if self.remote and not self.closing:
                self.remote.poll()
        # Drain all final producer events before handing the controls back to the user.
        finished = self.future is not None and self.future.done()
        while True:
            try:
                kind, value = self.queue.get_nowait()
            except Empty:
                break
            if not self.closing:
                self.message(kind, value)
        if finished:
            future, self.future = self.future, None
            self.finishing = True
            try:
                result = future.result()
                if not self.closing:
                    if self.job == "prepare":
                        self.message("model", result)
                        self.status.set("等待录音")
                    elif self.job == "enroll":
                        self.voiceprint_dialog.finish(sample=result)
                    elif self.job == "idle_release":
                        self.model.set("本地模型待命 · 下次录音或回放时加载 R2T2")
                        logger.info("独立 R2T2 已释放。")
                    else:
                        self.complete(result)
            except Exception as error:
                logger.exception("独立助手任务失败。")
                if not self.closing:
                    if self.job == "enroll":
                        self.voiceprint_dialog.finish(error=error)
                    else:
                        if self.job == "prepare":
                            self.model.set("模型加载失败 · 可通过录音或回放重试")
                        if self.job == "capture" and self.remote_window:
                            self.remote_notice(self.remote_window, str(error))
                        else:
                            self.status.set(str(error))
                            self.clear_caption()
                        if self.job == "capture":
                            self.result_title.set("转写定稿")
                            self.set_result("")
            finally:
                self.finishing = False
                if self.job == "capture":
                    self.ribbon.rest()
                    if self.remote_window and self.remote:
                        self.remote.set_listening(False)
                        self.remote.set_busy(False)
                if not self.closing and self.job != "idle_release" and self.recognizer.engine.process is not None:
                    self.release_at = time.monotonic() + IDLE_RELEASE_SECONDS
                self.set_busy(self.closing)
        if self.closing and self.future is None:
            self.executor.shutdown(wait=True)
            try:
                self.recognizer.close()
                if self.commands:
                    self.commands.close()
            finally:
                if self.remote:
                    self.remote.close()
                self.root.destroy()
            return
        if (self.future is None and self.arming is None and (not self.remote or self.remote.pending is None)
                and self.release_at is not None
                and time.monotonic() >= self.release_at):
            self.release_at = None
            self.job = "idle_release"
            self.set_busy(True)
            self.future = self.executor.submit(self.recognizer.engine.close)
        self.update_caption()
        self.root.after(30, self.poll)

    def close(self):
        self.closing = True
        self.ribbon.rest()
        if self.arming is not None:
            self.root.after_cancel(self.arming)
            self.arming = None
        self.cancel.set()
        self.clear_caption()
        self.root.withdraw()

    @staticmethod
    def callback_error(kind, error, trace):
        logger.error("界面回调失败。", exc_info=(kind, error, trace))


def main(argv=None):
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--background", action="store_true")
    mode.add_argument("--stop", action="store_true")
    args = parser.parse_args(argv)
    name = instance_name(DATA)
    if args.stop:
        signal(name, "-Stop", wait=True)
        return
    handler = RotatingFileHandler(LOGS / "assistant.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler],
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    user.SetProcessDpiAwarenessContext(ct.c_void_p(-4))
    with event(name+"-Show", manual=False) as (show, _), event(name+"-Stop") as (stop, _), event(name) as (_, used):
        if used:
            if not args.background:
                signal(name, "-Show")
            return
        root = tk.Tk()
        root.withdraw()
        try:
            integration = DATA / "local-integration.json"
            local = json.loads(integration.read_text(encoding="utf-8-sig")) if integration.is_file() else None
            AssistantWindow(root, integration=local, events=(show, stop))
        except DATA_ERRORS as error:
            logger.exception("无法启动灵言。")
            if not args.background:
                messagebox.showerror(TITLE, str(error), parent=root)
            root.destroy()
            return
        if not args.background:
            root.deiconify()
        root.mainloop()


if __name__ == "__main__":
    main()
