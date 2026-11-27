"""Windows background slide controls (Raw Input + RegisterHotKey).

No keyboard injection or key suppression. A chosen keyboard-like HID device
is required for clicker mode, so normal keyboards cannot accidentally page
through a show while another application has focus.
"""
import ctypes
from ctypes import wintypes as wt
import os
import queue
import threading
import time

IS_WINDOWS = os.name == 'nt'
WM_INPUT = 0x00FF
WM_HOTKEY = 0x0312
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_APP_CONFIG = 0x8001
RID_INPUT = 0x10000003
RIDI_DEVICENAME = 0x20000007
RIM_TYPEKEYBOARD = 1
RIDEV_INPUTSINK = 0x00000100
RI_KEY_BREAK = 1
MOD_CONTROL = 0x0002
MOD_ALT = 0x0001
VK_PRIOR = 0x21
VK_NEXT = 0x22
VK_LEFT = 0x25
VK_RIGHT = 0x27

if IS_WINDOWS:
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    LRESULT = ctypes.c_ssize_t
    WPARAM = ctypes.c_size_t
    LPARAM = ctypes.c_ssize_t
    HWND = wt.HWND
    HRAWINPUT = wt.HANDLE

    class RAWINPUTDEVICE(ctypes.Structure):
        _fields_ = [('usUsagePage', wt.USHORT), ('usUsage', wt.USHORT),
                    ('dwFlags', wt.DWORD), ('hwndTarget', HWND)]

    class RAWINPUTDEVICELIST(ctypes.Structure):
        _fields_ = [('hDevice', wt.HANDLE), ('dwType', wt.DWORD)]

    class RAWINPUTHEADER(ctypes.Structure):
        _fields_ = [('dwType', wt.DWORD), ('dwSize', wt.DWORD),
                    ('hDevice', wt.HANDLE), ('wParam', WPARAM)]

    class RAWKEYBOARD(ctypes.Structure):
        _fields_ = [('MakeCode', wt.USHORT), ('Flags', wt.USHORT),
                    ('Reserved', wt.USHORT), ('VKey', wt.USHORT),
                    ('Message', wt.UINT), ('ExtraInformation', wt.ULONG)]

    class RAWINPUT(ctypes.Structure):
        _fields_ = [('header', RAWINPUTHEADER), ('keyboard', RAWKEYBOARD)]

    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, HWND, wt.UINT, WPARAM, LPARAM)

    class WNDCLASS(ctypes.Structure):
        _fields_ = [('style', wt.UINT), ('lpfnWndProc', WNDPROC),
                    ('cbClsExtra', ctypes.c_int), ('cbWndExtra', ctypes.c_int),
                    ('hInstance', wt.HINSTANCE), ('hIcon', wt.HICON),
                    ('hCursor', wt.HANDLE), ('hbrBackground', wt.HBRUSH),
                    ('lpszMenuName', wt.LPCWSTR), ('lpszClassName', wt.LPCWSTR)]

    # Declare pointer-sized signatures; defaults would truncate 64-bit handles.
    user32.GetRawInputDeviceList.argtypes = [ctypes.POINTER(RAWINPUTDEVICELIST),
                                            ctypes.POINTER(wt.UINT), wt.UINT]
    user32.GetRawInputDeviceList.restype = wt.UINT
    user32.GetRawInputDeviceInfoW.argtypes = [wt.HANDLE, wt.UINT, ctypes.c_void_p,
                                            ctypes.POINTER(wt.UINT)]
    user32.GetRawInputDeviceInfoW.restype = wt.UINT
    user32.GetRawInputData.argtypes = [HRAWINPUT, wt.UINT, ctypes.c_void_p,
                                     ctypes.POINTER(wt.UINT), wt.UINT]
    user32.GetRawInputData.restype = wt.UINT
    user32.RegisterRawInputDevices.argtypes = [ctypes.POINTER(RAWINPUTDEVICE), wt.UINT, wt.UINT]
    user32.RegisterRawInputDevices.restype = wt.BOOL
    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASS)]
    user32.RegisterClassW.restype = wt.ATOM
    user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
                                      ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                      HWND, wt.HMENU, wt.HINSTANCE, ctypes.c_void_p]
    user32.CreateWindowExW.restype = HWND
    user32.DefWindowProcW.argtypes = [HWND, wt.UINT, WPARAM, LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.RegisterHotKey.argtypes = [HWND, ctypes.c_int, wt.UINT, wt.UINT]
    user32.RegisterHotKey.restype = wt.BOOL
    user32.UnregisterHotKey.argtypes = [HWND, ctypes.c_int]
    user32.UnregisterHotKey.restype = wt.BOOL
    user32.PostMessageW.argtypes = [HWND, wt.UINT, WPARAM, LPARAM]
    user32.PostMessageW.restype = wt.BOOL
    user32.GetForegroundWindow.restype = HWND
    user32.GetWindowThreadProcessId.argtypes = [HWND, ctypes.POINTER(wt.DWORD)]
    user32.GetWindowThreadProcessId.restype = wt.DWORD
    user32.DestroyWindow.argtypes = [HWND]
    user32.DestroyWindow.restype = wt.BOOL
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
    user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), HWND, wt.UINT, wt.UINT]
    user32.GetMessageW.restype = ctypes.c_int
    kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wt.HMODULE


def raw_devices():
    """Keyboard-like Raw Input devices as (stable device path, friendly suffix)."""
    if not IS_WINDOWS:
        return []
    count = wt.UINT(0)
    user32.GetRawInputDeviceList(None, ctypes.byref(count), ctypes.sizeof(RAWINPUTDEVICELIST))
    if count.value == 0 or count.value > 256:
        return []
    devices = (RAWINPUTDEVICELIST * count.value)()
    result = user32.GetRawInputDeviceList(devices, ctypes.byref(count),
                                          ctypes.sizeof(RAWINPUTDEVICELIST))
    if result == 0xFFFFFFFF:
        return []
    found = []
    for entry in devices[:result]:
        if entry.dwType != RIM_TYPEKEYBOARD:
            continue
        needed = wt.UINT(0)
        user32.GetRawInputDeviceInfoW(entry.hDevice, RIDI_DEVICENAME, None,
                                      ctypes.byref(needed))
        if not 0 < needed.value < 8192:
            continue
        buf = ctypes.create_unicode_buffer(needed.value)
        if user32.GetRawInputDeviceInfoW(entry.hDevice, RIDI_DEVICENAME, buf,
                                         ctypes.byref(needed)) != 0xFFFFFFFF:
            path = buf.value
            if path:
                found.append((path, path.split('#')[1] if '#' in path else path))
    return found


class BackgroundControls:
    """Owns a Win32 message loop on a worker thread; Tk consumes event_queue."""
    def __init__(self):
        self.events = queue.Queue()
        self.mode = 'clicker'
        self.enabled = False
        self.device = ''
        self.learn = False
        self.hwnd = None
        self.thread = None
        self.error = ''
        self._registered = False
        self._ready = threading.Event()
        self._last_press = {}

    def start(self):
        if not IS_WINDOWS:
            self.error = 'Background input requires Windows.'
            return False
        if self.thread and self.thread.is_alive():
            return True
        self.thread = threading.Thread(target=self._run, daemon=True, name='PDF Background Input')
        self.thread.start()
        self._ready.wait(3.0)
        return bool(self.hwnd)

    def configure(self, enabled, mode, device):
        self.enabled = bool(enabled)
        self.mode = mode if mode in ('clicker', 'hotkeys') else 'clicker'
        self.device = str(device or '')
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_APP_CONFIG, 0, 0)

    def _foreign_foreground(self):
        foreground = user32.GetForegroundWindow()
        pid = wt.DWORD(0)
        if foreground:
            user32.GetWindowThreadProcessId(foreground, ctypes.byref(pid))
        return pid.value != os.getpid()

    def _update_hotkeys(self):
        if self._registered:
            user32.UnregisterHotKey(self.hwnd, 6701)
            user32.UnregisterHotKey(self.hwnd, 6702)
            self._registered = False
        if self.enabled and self.mode == 'hotkeys':
            one = bool(user32.RegisterHotKey(self.hwnd, 6701,
                                            MOD_CONTROL | MOD_ALT, VK_PRIOR))
            two = bool(user32.RegisterHotKey(self.hwnd, 6702,
                                            MOD_CONTROL | MOD_ALT, VK_NEXT))
            if not (one and two):
                self.error = 'Ctrl+Alt+PageUp / Ctrl+Alt+PageDown already in use.'
                if one: user32.UnregisterHotKey(self.hwnd, 6701)
                if two: user32.UnregisterHotKey(self.hwnd, 6702)
            else:
                self.error = ''
                self._registered = True

    def _read_raw_input(self, handle):
        size = wt.UINT(0)
        hdr = ctypes.sizeof(RAWINPUTHEADER)
        if user32.GetRawInputData(handle, RID_INPUT, None, ctypes.byref(size), hdr) == 0xFFFFFFFF:
            return
        if size.value < ctypes.sizeof(RAWINPUT) or size.value > 16384:
            return
        raw = ctypes.create_string_buffer(size.value)
        if user32.GetRawInputData(handle, RID_INPUT, raw, ctypes.byref(size), hdr) == 0xFFFFFFFF:
            return
        ri = ctypes.cast(raw, ctypes.POINTER(RAWINPUT)).contents
        if ri.header.dwType != RIM_TYPEKEYBOARD or ri.keyboard.Flags & RI_KEY_BREAK:
            return
        vkey = ri.keyboard.VKey
        if vkey not in (VK_PRIOR, VK_NEXT, VK_LEFT, VK_RIGHT):
            return
        device_handle = ri.header.hDevice
        required = wt.UINT(0)
        user32.GetRawInputDeviceInfoW(device_handle, RIDI_DEVICENAME, None,
                                      ctypes.byref(required))
        if not 0 < required.value < 8192:
            return
        name_buf = ctypes.create_unicode_buffer(required.value)
        if user32.GetRawInputDeviceInfoW(device_handle, RIDI_DEVICENAME, name_buf,
                                         ctypes.byref(required)) == 0xFFFFFFFF:
            return
        device_path = name_buf.value
        if self.learn:
            self.learn = False
            self.events.put(('learn', device_path))
            return
        if not (self.enabled and self.mode == 'clicker' and self.device == device_path):
            return
        if not self._foreign_foreground():
            return  # Tk handles presses while the app itself is focused.
        delta = -1 if vkey in (VK_PRIOR, VK_LEFT) else 1
        now = time.monotonic()
        previous = self._last_press.get((device_path, delta), 0)
        if now - previous < .08:
            return  # Ignore extremely fast key repeat while held.
        self._last_press[(device_path, delta)] = now
        self.events.put(('move', delta))

    def _run(self):
        instance = kernel32.GetModuleHandleW(None)
        klass = 'PdfPresenterBackgroundInput_' + str(os.getpid())

        @WNDPROC
        def proc(hwnd, msg, wp, lp):
            try:
                if msg == WM_INPUT:
                    self._read_raw_input(lp)
                elif msg == WM_HOTKEY:
                    if (self.enabled and self.mode == 'hotkeys'
                            and self._foreign_foreground()):
                        self.events.put(('move', -1 if wp == 6701 else 1))
                    return 0
                elif msg == WM_APP_CONFIG:
                    self._update_hotkeys()
                    return 0
                elif msg == WM_CLOSE:
                    user32.DestroyWindow(hwnd)
                    return 0
                elif msg == WM_DESTROY:
                    if self._registered:
                        user32.UnregisterHotKey(hwnd, 6701)
                        user32.UnregisterHotKey(hwnd, 6702)
                    user32.PostQuitMessage(0)
                    return 0
            except Exception as exc:
                self.error = str(exc)
            return user32.DefWindowProcW(hwnd, msg, wp, lp)

        self._proc = proc  # Keep WNDPROC alive while messages can arrive.
        wc = WNDCLASS()
        wc.lpfnWndProc = proc
        wc.hInstance = instance
        wc.lpszClassName = klass
        if not user32.RegisterClassW(ctypes.byref(wc)):
            self.error = 'Cannot register Raw Input window class.'
            self._ready.set()
            return
        # Hidden *top-level* window: reliable RIDEV_INPUTSINK delivery.
        hwnd = user32.CreateWindowExW(0, klass, klass, 0, 0, 0, 0, 0,
                                      None, None, instance, None)
        if not hwnd:
            self.error = 'Cannot create Raw Input window.'
            self._ready.set()
            return
        self.hwnd = hwnd
        rid = RAWINPUTDEVICE(1, 6, RIDEV_INPUTSINK, hwnd)
        if not user32.RegisterRawInputDevices(ctypes.byref(rid), 1,
                                              ctypes.sizeof(RAWINPUTDEVICE)):
            self.error = 'RegisterRawInputDevices failed.'
        self._update_hotkeys()
        self._ready.set()
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        self.hwnd = None

    def stop(self):
        if IS_WINDOWS and self.hwnd:
            user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
