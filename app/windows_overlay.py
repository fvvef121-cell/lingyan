import ctypes as ct
from ctypes import wintypes as wt
import logging

from PIL import Image

from windows_hotkeys import WNDPROC, WindowClass, kernel, user


WINDOW_CLASS = "ProjectQwenDesktopPet"
FRAME_MS = 16
WM_CLOSE, WM_DESTROY, WM_QUIT = 0x0010, 0x0002, 0x0012
WM_MOUSEACTIVATE, WM_CAPTURECHANGED = 0x0021, 0x0215
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_RBUTTONUP = 0x0200, 0x0201, 0x0202, 0x0205
WS_EX_LAYERED, WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80000, 0x8, 0x80, 0x08000000
WS_POPUP = 0x80000000
SW_SHOWNOACTIVATE, MA_NOACTIVATE = 4, 3
SWP_NOSIZE, SWP_NOZORDER, SWP_NOACTIVATE = 0x0001, 0x0004, 0x0010
ULW_ALPHA, AC_SRC_ALPHA = 2, 1
MONITOR_DEFAULTTONULL, MONITOR_DEFAULTTOPRIMARY, MONITOR_DEFAULTTONEAREST = 0, 1, 2
SM_CXDRAG, SM_CYDRAG = 68, 69
MF_POPUP = 0x0010
EXIT_MENU_ID = 1
FIRST_ACTION_ID = 2
CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_ACCESS = 0x2, 0x00100002
QS_ALLINPUT, MWMO_INPUTAVAILABLE, PM_REMOVE = 0x04FF, 0x0004, 0x0001
logger = logging.getLogger(__name__)
gdi = ct.WinDLL("gdi32", use_last_error=True)


class Size(ct.Structure):
    _fields_ = [("cx", wt.LONG), ("cy", wt.LONG)]


class Blend(ct.Structure):
    _fields_ = [(name, wt.BYTE) for name in ("operation", "flags", "opacity", "format")]


class BitmapHeader(ct.Structure):
    _fields_ = [
        ("size", wt.DWORD), ("width", wt.LONG), ("height", wt.LONG),
        ("planes", wt.WORD), ("bits", wt.WORD), ("compression", wt.DWORD),
        ("image_size", wt.DWORD), ("x_resolution", wt.LONG), ("y_resolution", wt.LONG),
        ("colors_used", wt.DWORD), ("colors_important", wt.DWORD),
    ]


class MonitorInfo(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("monitor", wt.RECT), ("work", wt.RECT), ("flags", wt.DWORD)]


user.GetDC.argtypes = (wt.HWND,)
user.GetDC.restype = wt.HDC
user.ReleaseDC.argtypes = (wt.HWND, wt.HDC)
user.UpdateLayeredWindow.argtypes = (
    wt.HWND, wt.HDC, ct.POINTER(wt.POINT), ct.POINTER(Size), wt.HDC, ct.POINTER(wt.POINT),
    wt.DWORD, ct.POINTER(Blend), wt.DWORD,
)
user.UpdateLayeredWindow.restype = wt.BOOL
user.SetProcessDpiAwarenessContext.argtypes = (ct.c_void_p,)
user.SetProcessDpiAwarenessContext.restype = wt.BOOL
user.GetDpiForSystem.argtypes = ()
user.GetDpiForSystem.restype = wt.UINT
user.GetCursorPos.argtypes = (ct.POINTER(wt.POINT),)
user.GetSystemMetrics.argtypes = (ct.c_int,)
user.SetCapture.argtypes = (wt.HWND,)
user.SetCapture.restype = wt.HWND
user.ReleaseCapture.argtypes = ()
user.SetWindowPos.argtypes = (wt.HWND, wt.HWND, ct.c_int, ct.c_int, ct.c_int, ct.c_int, wt.UINT)
user.ShowWindow.argtypes = (wt.HWND, ct.c_int)
user.PostQuitMessage.argtypes = (ct.c_int,)
user.PeekMessageW.argtypes = (ct.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT)
user.PeekMessageW.restype = wt.BOOL
user.MsgWaitForMultipleObjectsEx.argtypes = (wt.DWORD, ct.POINTER(wt.HANDLE), wt.DWORD, wt.DWORD, wt.DWORD)
user.MsgWaitForMultipleObjectsEx.restype = wt.DWORD
user.DispatchMessageW.argtypes = (ct.POINTER(wt.MSG),)
user.DispatchMessageW.restype = ct.c_ssize_t
user.MonitorFromPoint.argtypes = (wt.POINT, wt.DWORD)
user.MonitorFromPoint.restype = wt.HANDLE
user.GetMonitorInfoW.argtypes = (wt.HANDLE, ct.POINTER(MonitorInfo))
user.CreatePopupMenu.argtypes = ()
user.CreatePopupMenu.restype = wt.HMENU
user.AppendMenuW.argtypes = (wt.HMENU, wt.UINT, ct.c_size_t, wt.LPCWSTR)
user.TrackPopupMenu.argtypes = (wt.HMENU, wt.UINT, ct.c_int, ct.c_int, ct.c_int, wt.HWND, ct.c_void_p)
user.TrackPopupMenu.restype = wt.UINT
user.DestroyMenu.argtypes = (wt.HMENU,)
user.SetForegroundWindow.argtypes = (wt.HWND,)
user.PostMessageW.argtypes = (wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
kernel.CreateWaitableTimerExW.argtypes = (ct.c_void_p, wt.LPCWSTR, wt.DWORD, wt.DWORD)
kernel.CreateWaitableTimerExW.restype = wt.HANDLE
kernel.SetWaitableTimer.argtypes = (wt.HANDLE, ct.POINTER(ct.c_longlong), wt.LONG, ct.c_void_p, ct.c_void_p, wt.BOOL)
kernel.SetWaitableTimer.restype = wt.BOOL
gdi.CreateCompatibleDC.argtypes = (wt.HDC,)
gdi.CreateCompatibleDC.restype = wt.HDC
gdi.DeleteDC.argtypes = (wt.HDC,)
gdi.CreateDIBSection.argtypes = (
    wt.HDC, ct.POINTER(BitmapHeader), wt.UINT, ct.POINTER(ct.c_void_p), wt.HANDLE, wt.DWORD,
)
gdi.CreateDIBSection.restype = wt.HANDLE
gdi.SelectObject.argtypes = (wt.HDC, wt.HANDLE)
gdi.SelectObject.restype = wt.HANDLE
gdi.DeleteObject.argtypes = (wt.HANDLE,)


def system_scale():
    user.SetProcessDpiAwarenessContext(ct.c_void_p(-4))
    return (user.GetDpiForSystem() or 96) / 96


def initial_position(saved, width, height):
    point = wt.POINT(saved[0] + width // 2, saved[1] + height // 2) if saved else wt.POINT(0, 0)
    if saved and user.MonitorFromPoint(point, MONITOR_DEFAULTTONULL):
        return saved
    monitor = user.MonitorFromPoint(point, MONITOR_DEFAULTTONEAREST if saved else MONITOR_DEFAULTTOPRIMARY)
    info = MonitorInfo(size=ct.sizeof(MonitorInfo))
    if not monitor or not user.GetMonitorInfoW(monitor, ct.byref(info)):
        return saved or (20, 20)
    work = info.work
    if not saved:
        return max(work.left, work.right - width - 20), max(work.top, work.bottom - height - 16)
    return (
        max(work.left, min(saved[0], work.right - width)),
        max(work.top, min(saved[1], work.bottom - height)),
    )


class LayeredOverlay:
    """A per-pixel transparent Win32 window that keeps the text editor focused."""

    def __init__(self, size, position, render, save_position, actions, play_action):
        self.width, self.height = size
        self.x, self.y = position
        self.render = render
        self.save_position = save_position
        self.actions = actions
        self.play_action = play_action
        self.drag_offset = None
        self.dragging = False
        self.drag_threshold = (user.GetSystemMetrics(SM_CXDRAG), user.GetSystemMetrics(SM_CYDRAG))
        self.window = self.screen = self.surface = self.bitmap = self.previous = None
        self.pixels = ct.c_void_p()
        self.instance = kernel.GetModuleHandleW(None)
        self.window_proc = WNDPROC(self._window_proc)
        self.registered = False

    def run(self):
        timer = None
        try:
            self._create()
            timer = self._frame_timer()
            self._refresh()
            user.ShowWindow(self.window, SW_SHOWNOACTIVATE)
            self._message_loop(timer)
        finally:
            if timer:
                kernel.CloseHandle(timer)
            self._close()

    def _frame_timer(self):
        timer = kernel.CreateWaitableTimerExW(None, None, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_ACCESS)
        if not timer:
            timer = kernel.CreateWaitableTimerExW(None, None, 0, TIMER_ACCESS)
        if not timer:
            raise ct.WinError(ct.get_last_error())
        due = ct.c_longlong(-FRAME_MS * 10_000)
        if not kernel.SetWaitableTimer(timer, ct.byref(due), FRAME_MS, None, None, False):
            error = ct.WinError(ct.get_last_error())
            kernel.CloseHandle(timer)
            raise error
        return timer

    def _message_loop(self, timer):
        handles = (wt.HANDLE * 1)(timer)
        message = wt.MSG()
        while self.window:
            result = user.MsgWaitForMultipleObjectsEx(1, handles, 0xFFFFFFFF, QS_ALLINPUT, MWMO_INPUTAVAILABLE)
            if result not in (0, 1):
                raise ct.WinError(ct.get_last_error())
            while user.PeekMessageW(ct.byref(message), None, 0, 0, PM_REMOVE):
                if message.message == WM_QUIT:
                    return
                user.DispatchMessageW(ct.byref(message))
            if result == 0 and self.window:
                self._refresh()

    def _create(self):
        window_class = WindowClass(instance=self.instance, class_name=WINDOW_CLASS, wndproc=self.window_proc)
        if not user.RegisterClassW(ct.byref(window_class)):
            raise ct.WinError(ct.get_last_error())
        self.registered = True
        self.window = user.CreateWindowExW(
            WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
            WINDOW_CLASS, "Qwen 桌宠", WS_POPUP, self.x, self.y, self.width, self.height,
            None, None, self.instance, None,
        )
        if not self.window:
            raise ct.WinError(ct.get_last_error())
        self.screen = user.GetDC(None)
        if not self.screen:
            raise ct.WinError(ct.get_last_error())
        self.surface = gdi.CreateCompatibleDC(self.screen)
        if not self.surface:
            raise ct.WinError(ct.get_last_error())
        header = BitmapHeader(size=ct.sizeof(BitmapHeader), width=self.width, height=-self.height, planes=1, bits=32)
        self.bitmap = gdi.CreateDIBSection(self.screen, ct.byref(header), 0, ct.byref(self.pixels), None, 0)
        if not self.bitmap or not self.pixels:
            raise ct.WinError(ct.get_last_error())
        self.previous = gdi.SelectObject(self.surface, self.bitmap)
        if not self.previous:
            raise ct.WinError(ct.get_last_error())

    def present(self, image):
        r, g, b, a = image.convert("RGBa").split()
        pixels = Image.merge("RGBA", (b, g, r, a)).tobytes()
        ct.memmove(self.pixels, pixels, len(pixels))
        size = Size(self.width, self.height)
        source = wt.POINT(0, 0)
        blend = Blend(0, 0, 255, AC_SRC_ALPHA)
        if not user.UpdateLayeredWindow(
            self.window, self.screen, None, ct.byref(size), self.surface,
            ct.byref(source), 0, ct.byref(blend), ULW_ALPHA,
        ):
            raise ct.WinError(ct.get_last_error())

    def _refresh(self):
        image = self.render(dragging=self.dragging)
        if image is not None:
            self.present(image)

    def _window_proc(self, window, message, wparam, lparam):
        try:
            if message == WM_MOUSEACTIVATE:
                return MA_NOACTIVATE
            if message == WM_LBUTTONDOWN:
                point = wt.POINT()
                if user.GetCursorPos(ct.byref(point)):
                    self.drag_offset = point.x - self.x, point.y - self.y
                    user.SetCapture(window)
                return 0
            if message == WM_MOUSEMOVE and self.drag_offset is not None:
                self._drag()
                return 0
            if message in (WM_LBUTTONUP, WM_CAPTURECHANGED) and self.drag_offset is not None:
                if message == WM_LBUTTONUP:
                    self._drag()
                dragged = self.dragging
                self.dragging = False
                self.drag_offset = None
                if message == WM_LBUTTONUP:
                    user.ReleaseCapture()
                if dragged:
                    self.save_position(self.x, self.y)
                elif message == WM_LBUTTONUP:
                    self.play_action()
                self._refresh()
                return 0
            if message == WM_RBUTTONUP:
                self._menu(window)
                return 0
            if message == WM_DESTROY:
                self.window = None
                user.PostQuitMessage(0)
                return 0
        except Exception:
            logger.exception("桌宠窗口处理失败。")
        return user.DefWindowProcW(window, message, wparam, lparam)

    def _drag(self):
        point = wt.POINT()
        if user.GetCursorPos(ct.byref(point)):
            x, y = point.x - self.drag_offset[0], point.y - self.drag_offset[1]
            if not self.dragging:
                limit_x, limit_y = self.drag_threshold
                if abs(x - self.x) <= limit_x and abs(y - self.y) <= limit_y:
                    return
                self.dragging = True
                self._refresh()
            self.x, self.y = x, y
            user.SetWindowPos(
                self.window, None, self.x, self.y, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
            )

    def _menu(self, window):
        point = wt.POINT()
        menu = user.CreatePopupMenu()
        if not menu:
            return
        try:
            actions = user.CreatePopupMenu()
            if actions:
                if user.AppendMenuW(menu, MF_POPUP, actions, "播放动作"):
                    for command_id, (_, label) in enumerate(self.actions, FIRST_ACTION_ID):
                        user.AppendMenuW(actions, 0, command_id, label)
                else:
                    user.DestroyMenu(actions)
            user.AppendMenuW(menu, 0, EXIT_MENU_ID, "退出桌宠")
            if not user.GetCursorPos(ct.byref(point)):
                return
            user.SetForegroundWindow(window)
            selected = user.TrackPopupMenu(menu, 0x0100 | 0x0080 | 0x0002, point.x, point.y, 0, window, None)
            if selected == EXIT_MENU_ID:
                user.PostMessageW(window, WM_CLOSE, 0, 0)
            elif FIRST_ACTION_ID <= selected < FIRST_ACTION_ID + len(self.actions):
                self.play_action(self.actions[selected - FIRST_ACTION_ID][0])
                self._refresh()
            user.PostMessageW(window, 0, 0, 0)
        finally:
            user.DestroyMenu(menu)

    def _close(self):
        if self.window:
            user.DestroyWindow(self.window)
        if self.previous:
            gdi.SelectObject(self.surface, self.previous)
        if self.bitmap:
            gdi.DeleteObject(self.bitmap)
        if self.surface:
            gdi.DeleteDC(self.surface)
        if self.screen:
            user.ReleaseDC(None, self.screen)
        if self.registered:
            user.UnregisterClassW(WINDOW_CLASS, self.instance)
