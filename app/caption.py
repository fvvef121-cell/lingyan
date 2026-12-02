"""Configurable caption adapted from windows_dictation_preview.py."""
import ctypes as ct
from ctypes import wintypes as wt
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from windows_hotkeys import kernel, user
from windows_overlay import (
    AC_SRC_ALPHA, ULW_ALPHA, BitmapHeader, Blend, MonitorInfo, Size,
    WS_EX_LAYERED, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_POPUP, gdi,
)


HWND_TOPMOST = -1
WS_EX_TRANSPARENT = 0x00000020
SWP_SHOW_NO_ACTIVATE = 0x0040 | 0x0010

user.MonitorFromWindow.argtypes = (wt.HWND, wt.DWORD)
user.MonitorFromWindow.restype = wt.HANDLE
user.GetDpiForWindow.argtypes = (wt.HWND,)
user.GetDpiForWindow.restype = wt.UINT
user.SetWindowTextW.argtypes = (wt.HWND, wt.LPCWSTR)
user.SetWindowTextW.restype = wt.BOOL


shcore = ct.WinDLL("shcore")
shcore.GetDpiForMonitor.argtypes = (wt.HANDLE, ct.c_int, ct.POINTER(wt.UINT), ct.POINTER(wt.UINT))
shcore.GetDpiForMonitor.restype = ct.c_long


def target_layout(target):
    monitor = user.MonitorFromWindow(target, 2)
    info = MonitorInfo(size=ct.sizeof(MonitorInfo))
    if not user.GetMonitorInfoW(monitor, ct.byref(info)):
        raise ct.WinError(ct.get_last_error())
    dx, dy = wt.UINT(), wt.UINT()
    status = shcore.GetDpiForMonitor(monitor, 0, ct.byref(dx), ct.byref(dy))
    dpi = dx.value if status == 0 else user.GetDpiForWindow(target) or 96
    work = info.work
    return work.left, work.top, work.right, work.bottom, dpi


class DictationPreview:
    def __init__(self, layout, config):
        left, top, right, bottom, dpi = layout
        scale = dpi / 96
        self.margin = min(round(18 * scale), max(1, (right - left) // 8))
        self.width = min(round(660 * scale), right - left - 2 * self.margin)
        self.top = round(10 * scale)
        self.line_height = round(config.size * 28 / 22 * scale)
        self.max_lines = min(3, max(1, (bottom - top - 2 * self.margin - 2 * self.top) // self.line_height))
        self.height = min(bottom - top - 2 * self.margin, 2 * self.top + self.line_height * self.max_lines - round(2 * scale))
        y = top + self.margin if config.position == "top" else bottom - self.height - self.margin
        self.bounds = (left + (right - left - self.width) // 2, y, self.width, self.height)
        self.font = ImageFont.truetype(str(Path(os.environ["WINDIR"]) / "Fonts" / "msyh.ttc"), round(config.size * scale))
        self.stroke = max(1, round(config.size / 22 * scale))
        self.color = config.color
        self.window = self.surface = self.bitmap = self.previous = None
        self.pixels = ct.c_void_p()
        self.text = None
        self.visible = False
        try:
            styles = WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT
            self.window = user.CreateWindowExW(
                styles, "STATIC", "", WS_POPUP, *self.bounds, None, None, kernel.GetModuleHandleW(None), None,
            )
            if not self.window:
                raise ct.WinError(ct.get_last_error())
            self.surface = gdi.CreateCompatibleDC(None)
            if not self.surface:
                raise ct.WinError(ct.get_last_error())
            header = BitmapHeader(size=ct.sizeof(BitmapHeader), width=self.width, height=-self.height, planes=1, bits=32)
            self.bitmap = gdi.CreateDIBSection(self.surface, ct.byref(header), 0, ct.byref(self.pixels), None, 0)
            if not self.bitmap or not self.pixels:
                raise ct.WinError(ct.get_last_error())
            self.previous = gdi.SelectObject(self.surface, self.bitmap)
            if not self.previous:
                raise ct.WinError(ct.get_last_error())
        except OSError:
            self.close()
            raise

    def caption_lines(self, text):
        remaining = " ".join(text.split())
        width = self.width - 2 * self.margin
        lines = []
        for _ in range(self.max_lines):
            if not remaining:
                break
            start = len(remaining) - 1
            while start > 0 and self.font.getlength(remaining[start - 1:]) <= width:
                start -= 1
            lines.append(remaining[start:].lstrip())
            remaining = remaining[:start].rstrip()
        if remaining:
            first = lines[-1]
            while first and self.font.getlength("…" + first) > width:
                first = first[1:]
            lines[-1] = "…" + first
        return list(reversed(lines))

    def render(self, lines):
        image = Image.new("RGBA", (self.width, self.height))
        draw = ImageDraw.Draw(image)
        for index, line in enumerate(lines):
            draw.text((self.width // 2, self.top + index * self.line_height), line, font=self.font,
                      anchor="mt", fill=self.color, stroke_width=self.stroke, stroke_fill="#202024")
        return image

    def show(self, text):
        if text != self.text:
            lines = self.caption_lines(text)
            image = self.render(lines)
            red, green, blue, alpha = image.convert("RGBa").split()
            pixels = Image.merge("RGBA", (blue, green, red, alpha)).tobytes()
            ct.memmove(self.pixels, pixels, len(pixels))
            size = Size(self.width, self.height)
            source = wt.POINT(0, 0)
            blend = Blend(0, 0, 255, AC_SRC_ALPHA)
            if not user.UpdateLayeredWindow(self.window, None, None, ct.byref(size), self.surface,
                                            ct.byref(source), 0, ct.byref(blend), ULW_ALPHA):
                raise ct.WinError(ct.get_last_error())
            if not user.SetWindowTextW(self.window, "".join(lines)):
                raise ct.WinError(ct.get_last_error())
            self.text = text
        if not self.visible:
            if not user.SetWindowPos(self.window, HWND_TOPMOST, *self.bounds, SWP_SHOW_NO_ACTIVATE):
                raise ct.WinError(ct.get_last_error())
            self.visible = True

    def hide(self):
        if self.visible:
            user.ShowWindow(self.window, 0)
            self.visible = False

    def close(self):
        if self.window:
            user.DestroyWindow(self.window)
            self.window = None
        if self.surface:
            if self.previous:
                gdi.SelectObject(self.surface, self.previous)
            if self.bitmap:
                gdi.DeleteObject(self.bitmap)
            gdi.DeleteDC(self.surface)
            self.surface = None
