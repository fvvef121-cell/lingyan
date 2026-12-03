import ctypes as ct
from ctypes import wintypes as wt
from dataclasses import dataclass
from pathlib import Path
import subprocess
import time

from parse_command import validate_commands, validate_preview
from windows_audio import default_output_volume
from windows_app_catalog import AppCatalog


NOTEPAD_ALIASES = {"记事本", "記事本", "notepad", "microsoft notepad", "windows 记事本"}
NOTEPAD_PACKAGE = "Microsoft.WindowsNotepad_8wekyb3d8bbwe"
WM_CLOSE = 0x0010
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

kernel = ct.WinDLL("kernel32", use_last_error=True)
user = ct.WinDLL("user32", use_last_error=True)
ENUM_CALLBACK = ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

kernel.GetSystemDirectoryW.argtypes = (wt.LPWSTR, wt.UINT)
kernel.GetSystemDirectoryW.restype = wt.UINT
kernel.OpenProcess.argtypes = (wt.DWORD, wt.BOOL, wt.DWORD)
kernel.OpenProcess.restype = wt.HANDLE
kernel.GetPackageFamilyName.argtypes = (wt.HANDLE, ct.POINTER(wt.UINT), wt.LPWSTR)
kernel.GetPackageFamilyName.restype = wt.LONG
kernel.QueryFullProcessImageNameW.argtypes = (wt.HANDLE, wt.DWORD, wt.LPWSTR, ct.POINTER(wt.DWORD))
kernel.QueryFullProcessImageNameW.restype = wt.BOOL
kernel.CloseHandle.argtypes = (wt.HANDLE,)

user.EnumWindows.argtypes = (ENUM_CALLBACK, wt.LPARAM)
user.EnumWindows.restype = wt.BOOL
user.GetClassNameW.argtypes = (wt.HWND, wt.LPWSTR, ct.c_int)
user.IsWindowVisible.argtypes = (wt.HWND,)
user.GetWindowTextW.argtypes = (wt.HWND, wt.LPWSTR, ct.c_int)
user.GetWindowThreadProcessId.argtypes = (wt.HWND, ct.POINTER(wt.DWORD))
user.GetWindowThreadProcessId.restype = wt.DWORD
user.PostMessageW.argtypes = (wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
user.PostMessageW.restype = wt.BOOL
user.IsWindow.argtypes = (wt.HWND,)


@dataclass(frozen=True)
class NotepadWindow:
    handle: int
    process_id: int
    title: str


def system_notepad():
    path = ct.create_unicode_buffer(32768)
    length = kernel.GetSystemDirectoryW(path, len(path))
    if not 0 < length < len(path):
        raise OSError("无法获取 Windows 系统目录。")
    return Path(path.value) / "notepad.exe"


def _is_notepad_process(process_id, legacy_path):
    process = kernel.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, process_id)
    if not process:
        return False
    try:
        family = ct.create_unicode_buffer(128)
        family_size = wt.UINT(len(family))
        if kernel.GetPackageFamilyName(process, ct.byref(family_size), family) == 0:
            return family.value == NOTEPAD_PACKAGE

        image = ct.create_unicode_buffer(32768)
        size = wt.DWORD(len(image))
        if not kernel.QueryFullProcessImageNameW(process, 0, image, ct.byref(size)):
            return False
        return Path(image.value) in (legacy_path, legacy_path.parent.parent / "notepad.exe")
    finally:
        kernel.CloseHandle(process)


def notepad_windows():
    windows = []

    @ENUM_CALLBACK
    def visit(handle, _):
        name = ct.create_unicode_buffer(64)
        if not user.IsWindowVisible(handle):
            return True
        if not user.GetClassNameW(handle, name, len(name)) or name.value != "Notepad":
            return True
        process_id = wt.DWORD()
        if user.GetWindowThreadProcessId(handle, ct.byref(process_id)):
            title = ct.create_unicode_buffer(256)
            user.GetWindowTextW(handle, title, len(title))
            windows.append(NotepadWindow(handle, process_id.value, title.value))
        return True

    if not user.EnumWindows(visit, 0):
        raise ct.WinError(ct.get_last_error())
    executable = system_notepad()
    return [window for window in windows if _is_notepad_process(window.process_id, executable)]


def open_notepad():
    existing_handles = {window.handle for window in notepad_windows()}
    subprocess.Popen(
        [str(system_notepad())], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, close_fds=True,
    )
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        windows = notepad_windows()
        if any(window.handle not in existing_handles for window in windows):
            return "已打开记事本。"
        time.sleep(0.1)
    if notepad_windows():
        return "已请求打开记事本，现有记事本窗口可用。"
    raise RuntimeError("已启动记事本，但尚未检测到可用窗口。")


def confirm_in_terminal(candidates):
    for index, window in enumerate(candidates, start=1):
        title = "".join(character for character in window.title if character.isprintable())
        print(f"  {index}. {title or '记事本'}")
    prompt = ("输入 YES 确认关闭当前记事本窗口，其他输入取消："
              if len(candidates) == 1 else
              "输入 YES 和窗口序号确认关闭（例如 YES 1），其他输入取消：")
    try:
        answer = input(prompt).strip().split()
    except EOFError:
        answer = []
    choices = {("yes", str(index)): window for index, window in enumerate(candidates, start=1)}
    key = tuple(word.casefold() for word in answer)
    if len(candidates) == 1 and key == ("yes",):
        key = ("yes", "1")
    return choices.get(key)


def _close_notepad(confirm):
    candidates = notepad_windows()
    if not candidates:
        return "当前没有可关闭的记事本窗口。", False

    target = confirm(candidates)
    if target is None:
        return "已取消关闭记事本。", False

    if target not in candidates or target not in notepad_windows():
        raise RuntimeError("待关闭的记事本窗口已变化，请重新发出指令。")
    if not user.PostMessageW(target.handle, WM_CLOSE, 0, 0):
        raise ct.WinError(ct.get_last_error())

    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if not user.IsWindow(target.handle):
            return "已关闭选中的记事本窗口。", True
        time.sleep(0.1)
    return "已发送关闭请求。若记事本显示保存提示，请在记事本窗口中处理。", False


def close_notepad(confirm=confirm_in_terminal):
    message, _ = _close_notepad(confirm)
    return message


def change_volume(action, preview):
    with default_output_volume() as endpoint:
        previous = endpoint.read()
        if action == "set_volume":
            target = preview["volume_percent"] / 100
        else:
            target = max(0, min(1, previous + preview["volume_delta_percent"] / 100))
        endpoint.write(target)
        current = endpoint.read()
    return f"默认播放设备音量 {round(previous * 100)}% → {round(current * 100)}%。"


def prepare_commands(steps, catalog):
    prepared = []
    for step in validate_commands(steps):
        kind = step["action"]
        app = None
        if kind in ("open_app", "close_app"):
            catalog.check_request(step["app"])
            if step["app"].strip().casefold() not in NOTEPAD_ALIASES:
                if kind == "close_app":
                    raise ValueError("当前语音关闭操作支持记事本。")
                app = catalog.resolve(step["app"])
        prepared.append((step, app))
    return prepared


def execute_prepared_commands(prepared, catalog, confirm_close=confirm_in_terminal):
    for step, app in prepared:
        kind = step["action"]
        if kind == "needs_clarification":
            yield "请说明要操作的软件，或给出有效的音量数值。"
            return
        if kind == "unsupported":
            yield "未执行。请明确说出要打开的软件，或要调整的系统音量。"
            return
        if kind in ("set_volume", "adjust_volume"):
            yield change_volume(kind, step)
        elif kind == "open_app":
            catalog.check_request(step["app"])
            yield open_notepad() if app is None else catalog.launch(app)
        else:
            catalog.check_request(step["app"])
            message, completed = _close_notepad(confirm_close)
            yield message
            if not completed:
                return


def execute_commands(steps, confirm_close=confirm_in_terminal):
    catalog = AppCatalog()
    yield from execute_prepared_commands(prepare_commands(steps, catalog), catalog, confirm_close)


def execute_preview(preview, confirm_close=confirm_in_terminal):
    return next(execute_commands([preview], confirm_close))
