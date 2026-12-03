import ctypes as ct
from ctypes import wintypes as wt

from windows_hotkeys import EVENT_NAME, SYNCHRONIZE, kernel


BUSY_EVENT = EVENT_NAME + "-Busy"
LISTENING_EVENT = EVENT_NAME + "-Listening"

kernel.ResetEvent.argtypes = (wt.HANDLE,)
kernel.ResetEvent.restype = wt.BOOL


class VoiceActivity:
    """Session-local state published by the resident voice assistant."""

    def __init__(self, base=EVENT_NAME):
        self.busy_name = base + "-Busy"
        self.listening_name = base + "-Listening"
        self.busy = None
        self.listening = None

    def open(self):
        self.busy = kernel.CreateEventW(None, True, False, self.busy_name)
        self.listening = kernel.CreateEventW(None, True, False, self.listening_name)
        if not self.busy or not self.listening:
            error = ct.get_last_error()
            self.close()
            raise ct.WinError(error)
        self.set_busy(False)
        self.set_listening(False)

    def close(self):
        for handle in (self.listening, self.busy):
            if handle:
                kernel.CloseHandle(handle)
        self.listening = self.busy = None

    def set_busy(self, value):
        _set_event(self.busy, value)

    def set_listening(self, value):
        _set_event(self.listening, value)


def _set_event(handle, value):
    if not (kernel.SetEvent if value else kernel.ResetEvent)(handle):
        raise ct.WinError(ct.get_last_error())


def read_voice_state(receiver_connected):
    busy = kernel.OpenEventW(SYNCHRONIZE, False, BUSY_EVENT)
    if not busy:
        return "offline"
    try:
        listening = kernel.OpenEventW(SYNCHRONIZE, False, LISTENING_EVENT)
        if listening:
            try:
                if kernel.WaitForSingleObject(listening, 0) == 0:
                    return "listening"
            finally:
                kernel.CloseHandle(listening)
        if kernel.WaitForSingleObject(busy, 0) == 0:
            return "busy"
        return "ready" if receiver_connected else "disconnected"
    finally:
        kernel.CloseHandle(busy)
