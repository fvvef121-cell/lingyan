import ctypes as ct
from contextlib import contextmanager
from ctypes import wintypes as wt
from uuid import UUID


CLSID_DEVICE_ENUMERATOR = UUID("bcde0395-e52f-467c-8e3d-c4579291692e")
IID_DEVICE_ENUMERATOR = UUID("a95664d2-9614-4f35-a746-de8db63617e6")
IID_ENDPOINT_VOLUME = UUID("5cdf2c82-841e-4546-9722-0cf74078229a")


def _guid_bytes(value):
    return (ct.c_ubyte * 16).from_buffer_copy(value.bytes_le)


def _method(pointer, slot, result, *types):
    vtable = ct.cast(pointer, ct.POINTER(ct.POINTER(ct.c_void_p))).contents
    function = ct.WINFUNCTYPE(result, ct.c_void_p, *types)(vtable[slot])
    return function


def _checked(result, operation):
    if result < 0:
        raise OSError(f"{operation}失败（HRESULT 0x{result & 0xFFFFFFFF:08X}）。")


class EndpointVolume:
    def __init__(self, pointer):
        self.pointer = pointer

    def read(self):
        level = ct.c_float()
        get_master_level = _method(self.pointer, 9, ct.c_long, ct.POINTER(ct.c_float))
        _checked(get_master_level(self.pointer, ct.byref(level)), "读取系统音量")
        return level.value

    def write(self, scalar):
        set_master_level = _method(self.pointer, 7, ct.c_long, ct.c_float, ct.c_void_p)
        _checked(set_master_level(self.pointer, scalar, None), "设置系统音量")


@contextmanager
def default_output_volume():
    ole = ct.OleDLL("ole32")
    ole.CoInitializeEx.argtypes = (ct.c_void_p, wt.DWORD)
    ole.CoCreateInstance.argtypes = (
        ct.c_void_p, ct.c_void_p, wt.DWORD, ct.c_void_p, ct.POINTER(ct.c_void_p),
    )
    ole.CoUninitialize.restype = None

    enum = ct.c_void_p()
    device = ct.c_void_p()
    volume = ct.c_void_p()
    ole.CoInitializeEx(None, 2)  # COINIT_APARTMENTTHREADED
    try:
        ole.CoCreateInstance(
            ct.byref(_guid_bytes(CLSID_DEVICE_ENUMERATOR)), None, 1,
            ct.byref(_guid_bytes(IID_DEVICE_ENUMERATOR)), ct.byref(enum),
        )
        get_default_endpoint = _method(enum, 4, ct.c_long, ct.c_int, ct.c_int, ct.POINTER(ct.c_void_p))
        _checked(get_default_endpoint(enum, 0, 0, ct.byref(device)), "获取默认播放设备")

        activate = _method(device, 3, ct.c_long, ct.c_void_p, wt.DWORD, ct.c_void_p, ct.POINTER(ct.c_void_p))
        _checked(
            activate(device, ct.byref(_guid_bytes(IID_ENDPOINT_VOLUME)), 1, None, ct.byref(volume)),
            "打开播放设备音量控制",
        )
        yield EndpointVolume(volume)
    finally:
        for pointer in (volume, device, enum):
            if pointer:
                _method(pointer, 2, wt.ULONG)(pointer)
        ole.CoUninitialize()
