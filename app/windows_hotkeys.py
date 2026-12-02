import ctypes as ct
from ctypes import wintypes as wt
from contextlib import contextmanager
from hashlib import sha256
import logging
from pathlib import Path
import queue
import struct
import threading
import time


SYNCHRONIZE = 0x00100000
EVENT_MODIFY_STATE = 0x0002
ERROR_ALREADY_EXISTS = 183
EVENT_NAME = "Local\\ProjectVoiceAssistant-" + sha256(
    str(Path(__file__).resolve().parent).casefold().encode("utf-8")
).hexdigest()[:16]

WM_QUIT = 0x0012
WM_INPUT = 0x00FF
WM_INPUT_DEVICE_CHANGE = 0x00FE
RID_INPUT = 0x10000003
RID_HEADER = 0x10000005
RIDI_DEVICENAME = 0x20000007
RIDEV_REMOVE = 0x0001
RIDEV_INPUTSINK = 0x0100
RIDEV_DEVNOTIFY = 0x2000
RIM_TYPEHID = 2
HID_CONSUMER_PAGE = 0x0C
HID_CONSUMER_CONTROL = 0x01
G10S_CONTROL_PATH = r"\\?\HID#VID_1915&PID_1025&MI_03&COL02#"
G10S_VOICE_PRESS = bytes.fromhex("02 CF 00")
WINDOW_CLASS = "ProjectVoiceAssistantG10S"

LRESULT = ct.c_ssize_t
WNDPROC = ct.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


class WindowClass(ct.Structure):
    _fields_ = [
        ("style", wt.UINT), ("wndproc", WNDPROC),
        ("class_extra", ct.c_int), ("window_extra", ct.c_int),
        ("instance", wt.HINSTANCE), ("icon", wt.HANDLE),
        ("cursor", wt.HANDLE), ("background", wt.HANDLE),
        ("menu_name", wt.LPCWSTR), ("class_name", wt.LPCWSTR),
    ]


class RawInputDevice(ct.Structure):
    _fields_ = [
        ("usage_page", wt.USHORT), ("usage", wt.USHORT),
        ("flags", wt.DWORD), ("window", wt.HWND),
    ]


class RawInputDeviceList(ct.Structure):
    _fields_ = [("handle", wt.HANDLE), ("kind", wt.DWORD)]


class RawInputHeader(ct.Structure):
    _fields_ = [
        ("kind", wt.DWORD), ("size", wt.DWORD),
        ("device", wt.HANDLE), ("param", wt.WPARAM),
    ]


user = ct.WinDLL("user32", use_last_error=True)
kernel = ct.WinDLL("kernel32", use_last_error=True)
user.RegisterClassW.argtypes = (ct.POINTER(WindowClass),)
user.RegisterClassW.restype = wt.ATOM
user.UnregisterClassW.argtypes = (wt.LPCWSTR, wt.HINSTANCE)
user.CreateWindowExW.argtypes = (
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ct.c_int, ct.c_int,
    ct.c_int, ct.c_int, wt.HWND, wt.HANDLE, wt.HINSTANCE, ct.c_void_p,
)
user.CreateWindowExW.restype = wt.HWND
user.DestroyWindow.argtypes = (wt.HWND,)
user.GetMessageW.argtypes = (ct.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT)
user.GetMessageW.restype = ct.c_int
user.DispatchMessageW.argtypes = (ct.POINTER(wt.MSG),)
user.DispatchMessageW.restype = LRESULT
user.PostThreadMessageW.argtypes = (wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM)
user.PostThreadMessageW.restype = wt.BOOL
user.DefWindowProcW.argtypes = (wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
user.DefWindowProcW.restype = LRESULT
user.RegisterRawInputDevices.argtypes = (ct.POINTER(RawInputDevice), wt.UINT, wt.UINT)
user.GetRawInputDeviceList.argtypes = (ct.POINTER(RawInputDeviceList), ct.POINTER(wt.UINT), wt.UINT)
user.GetRawInputDeviceList.restype = wt.UINT
user.GetRawInputDeviceInfoW.argtypes = (wt.HANDLE, wt.UINT, ct.c_void_p, ct.POINTER(wt.UINT))
user.GetRawInputDeviceInfoW.restype = wt.UINT
user.GetRawInputData.argtypes = (wt.HANDLE, wt.UINT, ct.c_void_p, ct.POINTER(wt.UINT), wt.UINT)
user.GetRawInputData.restype = wt.UINT
user.GetForegroundWindow.argtypes = ()
user.GetForegroundWindow.restype = wt.HWND
kernel.GetModuleHandleW.argtypes = (wt.LPCWSTR,)
kernel.GetModuleHandleW.restype = wt.HMODULE
kernel.CreateEventW.argtypes = (ct.c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR)
kernel.CreateEventW.restype = wt.HANDLE
kernel.OpenEventW.argtypes = (wt.DWORD, wt.BOOL, wt.LPCWSTR)
kernel.OpenEventW.restype = wt.HANDLE
kernel.SetEvent.argtypes = (wt.HANDLE,)
kernel.CloseHandle.argtypes = (wt.HANDLE,)
kernel.WaitForSingleObject.argtypes = (wt.HANDLE, wt.DWORD)
kernel.WaitForSingleObject.restype = wt.DWORD

ERROR_UINT = 0xFFFFFFFF
HEADER_SIZE = ct.sizeof(RawInputHeader)
logger = logging.getLogger(__name__)


@contextmanager
def resident_event():
    ct.set_last_error(0)
    handle = kernel.CreateEventW(None, True, False, EVENT_NAME)
    if not handle:
        raise ct.WinError(ct.get_last_error())
    already_running = ct.get_last_error() == ERROR_ALREADY_EXISTS
    try:
        yield None if already_running else handle
    finally:
        kernel.CloseHandle(handle)


def signal_resident(stop=False):
    access = SYNCHRONIZE | (EVENT_MODIFY_STATE if stop else 0)
    handle = kernel.OpenEventW(access, False, EVENT_NAME)
    if not handle:
        error = ct.get_last_error()
        if error == 2:  # ERROR_FILE_NOT_FOUND
            return False
        raise ct.WinError(error)
    try:
        if stop and not kernel.SetEvent(handle):
            raise ct.WinError(ct.get_last_error())
        return True
    finally:
        kernel.CloseHandle(handle)


def stop_requested(event):
    return kernel.WaitForSingleObject(event, 0) == 0


def _matches_g10s(device):
    length = wt.UINT()
    result = user.GetRawInputDeviceInfoW(device, RIDI_DEVICENAME, None, ct.byref(length))
    if result == ERROR_UINT or not length.value:
        return False
    name = ct.create_unicode_buffer(length.value)
    result = user.GetRawInputDeviceInfoW(device, RIDI_DEVICENAME, name, ct.byref(length))
    return result != ERROR_UINT and name.value.upper().startswith(G10S_CONTROL_PATH)


def g10s_connected():
    count = wt.UINT()
    stride = ct.sizeof(RawInputDeviceList)
    if user.GetRawInputDeviceList(None, ct.byref(count), stride) == ERROR_UINT or not count.value:
        return False
    devices = (RawInputDeviceList * count.value)()
    found = user.GetRawInputDeviceList(devices, ct.byref(count), stride)
    if found == ERROR_UINT:
        return False
    return any(item.kind == RIM_TYPEHID and _matches_g10s(item.handle) for item in devices[:found])


class G10SListener:
    """Read receiver reports on a Win32 message thread independent of Tk."""

    def __init__(self, on_press):
        self.on_press = on_press
        self.instance = kernel.GetModuleHandleW(None)
        self.window = None
        self.registered_class = False
        self.registered_input = False
        self.devices = {}
        self.window_proc = WNDPROC(self._window_proc)
        self.ready = queue.SimpleQueue()
        self.thread = threading.Thread(target=self._run, name="g10s-raw-input", daemon=True)

    def start(self):
        self.thread.start()
        error = self.ready.get(timeout=5)
        if error is not None:
            raise error

    def _run(self):
        try:
            try:
                self._register()
            except OSError as error:
                self.ready.put(error)
                return
            self.ready.put(None)
            message = wt.MSG()
            while (result := user.GetMessageW(ct.byref(message), None, 0, 0)) > 0:
                user.DispatchMessageW(ct.byref(message))
            if result < 0:
                logger.error("G10S 消息循环失败。%s", ct.WinError(ct.get_last_error()))
        finally:
            self._unregister()

    def _register(self):
        window_class = WindowClass(instance=self.instance, class_name=WINDOW_CLASS, wndproc=self.window_proc)
        if not user.RegisterClassW(ct.byref(window_class)):
            raise ct.WinError(ct.get_last_error())
        self.registered_class = True
        self.window = user.CreateWindowExW(
            0, WINDOW_CLASS, "", 0, 0, 0, 0, 0, None, None, self.instance, None,
        )
        if not self.window:
            raise ct.WinError(ct.get_last_error())
        registration = RawInputDevice(
            HID_CONSUMER_PAGE, HID_CONSUMER_CONTROL, RIDEV_INPUTSINK | RIDEV_DEVNOTIFY, self.window,
        )
        if not user.RegisterRawInputDevices(ct.byref(registration), 1, ct.sizeof(registration)):
            raise ct.WinError(ct.get_last_error())
        self.registered_input = True

    def _window_proc(self, window, message, wparam, lparam):
        try:
            if message == WM_INPUT_DEVICE_CHANGE:
                self.devices.pop(lparam, None)
            elif message == WM_INPUT and self._voice_press(lparam):
                self.on_press((user.GetForegroundWindow(), time.monotonic_ns()))
        except Exception:
            logger.exception("处理 G10S 语音键失败。")
        return user.DefWindowProcW(window, message, wparam, lparam)

    def _voice_press(self, message_handle):
        header = RawInputHeader()
        size = wt.UINT(HEADER_SIZE)
        result = user.GetRawInputData(message_handle, RID_HEADER, ct.byref(header), ct.byref(size), HEADER_SIZE)
        if result != HEADER_SIZE or header.kind != RIM_TYPEHID or not header.device:
            return False
        if header.device not in self.devices:
            self.devices[header.device] = _matches_g10s(header.device)
        if not self.devices[header.device]:
            return False

        size = wt.UINT()
        result = user.GetRawInputData(message_handle, RID_INPUT, None, ct.byref(size), HEADER_SIZE)
        if result == ERROR_UINT or size.value < HEADER_SIZE + 8:
            return False
        data = ct.create_string_buffer(size.value)
        result = user.GetRawInputData(message_handle, RID_INPUT, data, ct.byref(size), HEADER_SIZE)
        if result != len(data):
            return False
        width, count = struct.unpack_from("<II", data, HEADER_SIZE)
        start = HEADER_SIZE + 8
        if width != len(G10S_VOICE_PRESS) or count > (len(data) - start) // width:
            return False
        raw = data.raw
        return any(raw[offset:offset + width] == G10S_VOICE_PRESS
                   for offset in range(start, start + width * count, width))

    def close(self):
        if self.thread.is_alive():
            user.PostThreadMessageW(self.thread.native_id, WM_QUIT, 0, 0)
            self.thread.join(timeout=3)

    def _unregister(self):
        if self.registered_input:
            registration = RawInputDevice(HID_CONSUMER_PAGE, HID_CONSUMER_CONTROL, RIDEV_REMOVE, None)
            user.RegisterRawInputDevices(ct.byref(registration), 1, ct.sizeof(registration))
            self.registered_input = False
        if self.window:
            user.DestroyWindow(self.window)
            self.window = None
        if self.registered_class:
            user.UnregisterClassW(WINDOW_CLASS, self.instance)
            self.registered_class = False
