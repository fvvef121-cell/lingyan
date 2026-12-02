import ctypes as ct
from ctypes import wintypes as wt
from dataclasses import dataclass
import struct
import unicodedata


INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
GA_ROOT = 2
GUI_MENU_OR_MOVE = 0x001E
MODIFIER_KEYS = (0x10, 0x11, 0x12, 0x5B, 0x5C)  # Shift, Ctrl, Alt, left/right Windows
CONSOLE_CLASSES = {"consolewindowclass", "cascadia_hosting_window_class"}
LCMAP_SIMPLIFIED_CHINESE = 0x02000000


class _GuiThreadInfo(ct.Structure):
    _fields_ = [
        ("size", wt.DWORD), ("flags", wt.DWORD), ("active", wt.HWND), ("focus", wt.HWND),
        ("capture", wt.HWND), ("menu_owner", wt.HWND), ("move_size", wt.HWND),
        ("caret", wt.HWND), ("caret_rect", wt.RECT),
    ]


class _KeyboardInput(ct.Structure):
    _fields_ = [
        ("virtual_key", wt.WORD), ("scan", wt.WORD), ("flags", wt.DWORD),
        ("time", wt.DWORD), ("extra", ct.c_size_t),
    ]


class _MouseInput(ct.Structure):
    _fields_ = [
        ("x", wt.LONG), ("y", wt.LONG), ("data", wt.DWORD), ("flags", wt.DWORD),
        ("time", wt.DWORD), ("extra", ct.c_size_t),
    ]


class _HardwareInput(ct.Structure):
    _fields_ = [("message", wt.DWORD), ("low", wt.WORD), ("high", wt.WORD)]


class _InputData(ct.Union):
    _fields_ = [
        ("keyboard", _KeyboardInput), ("mouse", _MouseInput), ("hardware", _HardwareInput),
    ]


class _Input(ct.Structure):
    _fields_ = [("kind", wt.DWORD), ("data", _InputData)]


user = ct.WinDLL("user32", use_last_error=True)
user.GetForegroundWindow.argtypes = ()
user.GetForegroundWindow.restype = wt.HWND
user.GetWindowThreadProcessId.argtypes = (wt.HWND, ct.POINTER(wt.DWORD))
user.GetWindowThreadProcessId.restype = wt.DWORD
user.GetGUIThreadInfo.argtypes = (wt.DWORD, ct.POINTER(_GuiThreadInfo))
user.GetGUIThreadInfo.restype = wt.BOOL
user.GetAncestor.argtypes = (wt.HWND, wt.UINT)
user.GetAncestor.restype = wt.HWND
user.GetClassNameW.argtypes = (wt.HWND, wt.LPWSTR, ct.c_int)
user.GetClassNameW.restype = ct.c_int
user.GetAsyncKeyState.argtypes = (ct.c_int,)
user.GetAsyncKeyState.restype = ct.c_short
user.SendInput.argtypes = (wt.UINT, ct.POINTER(_Input), ct.c_int)
user.SendInput.restype = wt.UINT

kernel = ct.WinDLL("kernel32", use_last_error=True)
kernel.LCMapStringEx.argtypes = (
    wt.LPCWSTR, wt.DWORD, wt.LPCWSTR, ct.c_int, wt.LPWSTR, ct.c_int, ct.c_void_p, ct.c_void_p, wt.LPARAM,
)
kernel.LCMapStringEx.restype = ct.c_int


@dataclass(frozen=True)
class TypingTarget:
    window: int
    focus: int
    thread_id: int
    process_id: int


def current_typing_target():
    window = user.GetForegroundWindow()
    if not window:
        raise RuntimeError("未找到当前活动窗口。")

    window_class = ct.create_unicode_buffer(256)
    if user.GetClassNameW(window, window_class, len(window_class)):
        if window_class.value.casefold() in CONSOLE_CLASSES:
            raise RuntimeError("焦点仍在终端。请在倒计时结束前切换到目标应用的文本框。")

    process_id = wt.DWORD()
    thread_id = user.GetWindowThreadProcessId(window, ct.byref(process_id))
    info = _GuiThreadInfo(size=ct.sizeof(_GuiThreadInfo))
    if (
        not thread_id or not user.GetGUIThreadInfo(thread_id, ct.byref(info))
        or info.active != window or not info.focus or info.flags & GUI_MENU_OR_MOVE
        or user.GetAncestor(info.focus, GA_ROOT) != window
        or user.GetForegroundWindow() != window
    ):
        raise RuntimeError("无法确认活动窗口的输入焦点，请将光标放进目标文本框。")
    return TypingTarget(window, info.focus, thread_id, process_id.value)


def _simplified_chinese(text):
    source = ("zh-CN", LCMAP_SIMPLIFIED_CHINESE, text, -1)
    length = kernel.LCMapStringEx(*source, None, 0, None, None, 0)
    if not length:
        raise ct.WinError(ct.get_last_error())
    converted = ct.create_unicode_buffer(length)
    if not kernel.LCMapStringEx(*source, converted, length, None, None, 0):
        raise ct.WinError(ct.get_last_error())
    return converted.value


def type_text(text, target):
    text = "".join(
        " " if unicodedata.category(character) in {"Cc", "Zl", "Zp"} else character
        for character in text
    ).strip()
    if not text:
        raise ValueError("没有可输入的转写内容。")

    text = _simplified_chinese(text)
    units = [unit for (unit,) in struct.iter_unpack("<H", text.encode("utf-16-le"))]
    events = (_Input * (len(units) * 2))()
    for index, unit in enumerate(units):
        events[index * 2].kind = INPUT_KEYBOARD
        events[index * 2].data.keyboard = _KeyboardInput(0, unit, KEYEVENTF_UNICODE)
        events[index * 2 + 1].kind = INPUT_KEYBOARD
        events[index * 2 + 1].data.keyboard = _KeyboardInput(0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)

    if any(user.GetAsyncKeyState(key) & 0x8000 for key in MODIFIER_KEYS):
        raise RuntimeError("检测到组合键仍被按下，已取消输入。")
    try:
        current = current_typing_target()
    except RuntimeError as error:
        raise RuntimeError("输入焦点已变化或不可用，已取消语音打字。") from error
    if current != target:
        raise RuntimeError("输入焦点已变化，已取消语音打字。")

    sent = user.SendInput(len(events), events, ct.sizeof(_Input))
    if sent == 0:
        raise RuntimeError("Windows 未接收语音打字事件，请在同权限的应用中重试。")
    if sent != len(events):
        raise RuntimeError("Windows 只接收了部分输入，请检查目标窗口后再重试。")
    return len(text)
