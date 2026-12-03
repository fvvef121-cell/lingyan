"""Coordinate one background assistant and reopen its settings window."""
from contextlib import ExitStack, contextmanager
import ctypes as ct
from hashlib import sha256
import logging
from queue import Empty, SimpleQueue
import time

from windows_hotkeys import (
    ERROR_ALREADY_EXISTS, EVENT_MODIFY_STATE, G10SListener, kernel, stop_requested, user,
)


logger = logging.getLogger(__name__)
DOUBLE_PRESS_NS = 480_000_000
MAX_PRESS_AGE_NS = 2_000_000_000
OWNER = "Local\\LingYan-G10S"


@contextmanager
def event(name, manual=True):
    ct.set_last_error(0)
    handle = kernel.CreateEventW(None, manual, False, name)
    if not handle:
        raise ct.WinError(ct.get_last_error())
    existing = ct.get_last_error() == ERROR_ALREADY_EXISTS
    try:
        yield handle, existing
    finally:
        kernel.CloseHandle(handle)


def integration_name(path):
    return sha256(str(path.resolve()).casefold().encode("utf-8")).hexdigest()[:16]


def instance_name(path):
    return "Local\\LingYan-" + integration_name(path)


def signal(name, suffix, *, wait=False):
    owner = kernel.OpenEventW(0x100000, False, name)
    if not owner:
        return False
    try:
        handle = kernel.OpenEventW(EVENT_MODIFY_STATE, False, name + suffix)
        if not handle:
            raise ct.WinError(ct.get_last_error())
        try:
            if not kernel.SetEvent(handle):
                raise ct.WinError(ct.get_last_error())
        finally:
            kernel.CloseHandle(handle)
        # Keeping the old instance handle open would prevent an immediate relaunch.
    finally:
        kernel.CloseHandle(owner)
    if wait:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            owner = kernel.OpenEventW(0x100000, False, name)
            if not owner:
                return True
            kernel.CloseHandle(owner)
            time.sleep(.15)
        raise TimeoutError("灵言后台尚未退出。")
    return True


class RemoteControl:
    def __init__(self, app, legacy_root=None):
        self.app = app
        self.presses = SimpleQueue()
        self.pending = None
        self.listener = None
        self.activity = None
        self.legacy = None
        self.handles = ExitStack()
        self.legacy_name = ("Local\\ProjectVoiceAssistant-" + integration_name(legacy_root)
                            if legacy_root else None)
        self.note = "后台待命 · G10S 单按指令，双按听写"

    def start(self):
        try:
            _, used = self.handles.enter_context(event(OWNER))
            if used:
                raise RuntimeError("另一套灵言后台已在使用遥控器。")
            if self.legacy_name:
                from voice_activity import VoiceActivity

                self.legacy, used = self.handles.enter_context(event(self.legacy_name))
                if used:
                    self.legacy = None
                    raise RuntimeError("原语音助手仍在使用遥控器。")
                self.activity = VoiceActivity(self.legacy_name)
                self.activity.open()
            self.listener = G10SListener(self.presses.put)
            self.listener.start()
        except (OSError, RuntimeError) as error:
            self.close()
            self.note = str(error)
            logger.warning("G10S 后台未启动：%s", error)

    def set_busy(self, value):
        if self.activity is not None:
            self.activity.set_busy(value)

    def set_listening(self, value):
        if self.activity is not None:
            self.activity.set_listening(value)

    def poll(self):
        if self.legacy is not None and stop_requested(self.legacy):
            self.app.close()
            return
        while True:
            try:
                foreground, stamped = self.presses.get_nowait()
            except Empty:
                break
            if time.monotonic_ns() - stamped <= MAX_PRESS_AGE_NS:
                self.press(foreground, stamped)
        if self.pending is not None and time.monotonic_ns() - self.pending[1] >= DOUBLE_PRESS_NS:
            foreground, _ = self.pending
            self.pending = None
            if self.app.available_for_remote():
                self.app.remote_capture(foreground, dictation=False)

    def press(self, foreground, stamped):
        if not self.app.available_for_remote():
            self.pending = None
            return
        if self.pending is None:
            self.pending = (foreground, stamped)
            return
        previous, before = self.pending
        if stamped - before >= DOUBLE_PRESS_NS:
            self.pending = (foreground, stamped)
            self.app.remote_capture(previous, dictation=False)
            self.pending = None
            return
        self.pending = None
        if previous != foreground or user.GetForegroundWindow() != foreground:
            self.app.remote_notice(foreground, "双按期间活动窗口已变化。")
            return
        self.app.remote_capture(foreground, dictation=True)

    def close(self):
        if self.listener is not None:
            self.listener.close()
            self.listener = None
        if self.activity is not None:
            self.activity.close()
            self.activity = None
        self.legacy = None
        self.handles.close()
