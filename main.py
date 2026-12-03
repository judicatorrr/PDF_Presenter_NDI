"""PDF Presenter NDI - Windows presentation controller v0.6.11."""
import ctypes
import datetime as dt
import importlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from background_input import BackgroundControls, raw_devices
import tkinter as tk
from tkinter import filedialog, messagebox, ttk


APP_TITLE = 'PDF Presenter / NDI v0.6.11'
BASE_PATH = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
BG = '#171920'
PANEL = '#22252f'
PANEL_2 = '#1d2028'
FG = '#eff0f5'
ACCENT = '#a881ff'
MUTED = '#a0a4b4'
DROP_BG = '#14161d'
DROP_BORDER = '#4b3f6e'
BUTTON_BG = '#323544'
BUTTON_ACTIVE = '#4b4f65'
NDI_URLS = [
    'https://github.com/UnveilStudio/NDIForPython/archive/refs/heads/master.zip',
    'https://github.com/UnveilStudio/NDIForPython/archive/refs/heads/main.zip',
]


def ensure_python_package(module_name, install_specs, friendly_name=None):
    """Import a module, and if missing, install it from the internet."""
    try:
        return importlib.import_module(module_name)
    except Exception:
        pass

    if not isinstance(install_specs, (list, tuple)):
        install_specs = [install_specs]
    if getattr(sys, 'frozen', False):
        raise RuntimeError(f'Пакет {friendly_name or module_name} отсутствует в EXE. Пересоберите приложение.')
    last_error = None
    for spec in install_specs:
        try:
            subprocess.check_call([sys.executable, '-m', 'pip', 'install', spec])
            return importlib.import_module(module_name)
        except Exception as exc:
            last_error = exc

    nice = friendly_name or module_name
    raise RuntimeError(
        f'Не удалось автоматически установить зависимость "{nice}". '
        f'Проверьте интернет и права доступа.\n\nПоследняя ошибка: {last_error}'
    )


PIL_Image = ensure_python_package('PIL.Image', 'Pillow>=10.0', 'Pillow')
PIL_ImageTk = ensure_python_package('PIL.ImageTk', 'Pillow>=10.0', 'Pillow')
PIL_ImageOps = ensure_python_package('PIL.ImageOps', 'Pillow>=10.0', 'Pillow')
fitz = ensure_python_package('pymupdf', 'PyMuPDF>=1.24', 'PyMuPDF')

Image = PIL_Image
ImageTk = PIL_ImageTk
ImageOps = PIL_ImageOps

try:
    psutil = ensure_python_package('psutil', 'psutil>=5.9', 'psutil')
except Exception:
    psutil = None  # App still works; performance indicators are unavailable.
from PIL import ImageDraw, ImageFont

try:
    tkinterdnd2 = ensure_python_package('tkinterdnd2', 'tkinterdnd2>=0.4.7', 'tkinterdnd2')
    from tkinterdnd2 import DND_FILES, TkinterDnD
    DND_AVAILABLE = True
except Exception:
    tkinterdnd2 = None
    DND_FILES = None
    TkinterDnD = None
    DND_AVAILABLE = False



NDI_DOWNLOAD_URL = 'https://ndi.video/tools/'


def ndi_runtime_probe():
    """Verify native NDI DLL is loadable, not merely that NDI Tools are installed.

    Return (available, diagnostic). Only Windows is supported by current sender.
    The separately installed NDI Runtime cannot be redistributed with this EXE.
    """
    if os.name != 'nt':
        return False, 'NDIForPython requires Windows x64 in this build.'
    dll_name = 'Processing.NDI.Lib.x64.dll'
    roots = []
    for key in ('NDI_RUNTIME_DIR_V6', 'NDI_RUNTIME_DIR_V5'):
        value = os.environ.get(key)
        if value:
            roots.append(value)
    program_files = [os.environ.get('ProgramFiles'),
                     os.environ.get('ProgramW6432'),
                     r'C:\Program Files']
    for base in filter(None, program_files):
        for version, sub in (('NDI 6 Runtime', 'v6'),
                             ('NDI 5 Runtime', 'v5'),
                             ('NDI 6 SDK', os.path.join('Lib', 'x64')),
                             ('NDI 5 SDK', os.path.join('Lib', 'x64'))):
            roots.append(os.path.join(base, 'NDI', version, sub))
    seen = set()
    diagnostics = []
    for directory in roots:
        full = os.path.join(directory, dll_name)
        key = os.path.normcase(os.path.normpath(full))
        if key in seen:
            continue
        seen.add(key)
        if not os.path.isfile(full):
            continue
        try:
            # Load the same native runtime dependency used by NDIForPython.
            ctypes.WinDLL(full)
            return True, full
        except (OSError, AttributeError) as exc:
            diagnostics.append(f'{full}: {exc}')
    try:
        # Also support installations where the DLL is on the loader path.
        ctypes.WinDLL(dll_name)
        return True, dll_name
    except (OSError, AttributeError) as exc:
        diagnostics.append(str(exc))
    return False, '; '.join(diagnostics[-2:]) if diagnostics else 'NDI Runtime DLL not found'


def clean_drop_path(raw):
    if not raw:
        return ''
    value = raw.strip()
    if value.startswith('{') and value.endswith('}'):
        value = value[1:-1]
    if ' ' in value and os.path.exists(value):
        return value
    parts = [p.strip('{}') for p in value.split()]
    for part in parts:
        if part.lower().endswith('.pdf') and os.path.exists(part):
            return part
    return value.strip('{}')


def monitor_name_for_device(display_device):
    """Resolve EDID descriptor name for display device, fallback to Windows name."""
    if os.name != 'nt': return ''
    try:
        from ctypes import wintypes
        import winreg
        class DISPLAY_DEVICE(ctypes.Structure):
            _fields_ = [('cb', wintypes.DWORD), ('DeviceName', wintypes.WCHAR*32),
                        ('DeviceString', wintypes.WCHAR*128), ('StateFlags', wintypes.DWORD),
                        ('DeviceID', wintypes.WCHAR*128), ('DeviceKey', wintypes.WCHAR*128)]
        user=ctypes.WinDLL('user32',use_last_error=True)
        user.EnumDisplayDevicesW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,
                                         ctypes.POINTER(DISPLAY_DEVICE),wintypes.DWORD]
        user.EnumDisplayDevicesW.restype=wintypes.BOOL
        found=''
        for i in range(8):
            item=DISPLAY_DEVICE();item.cb=ctypes.sizeof(item)
            if not user.EnumDisplayDevicesW(display_device,i,ctypes.byref(item),0):break
            if not (item.StateFlags & 1):continue
            found=item.DeviceString or found
            # DeviceID usually MONITOR\ABC1234\instance\{...}; match monitor registry EDID.
            parts=item.DeviceID.split('\\')
            if len(parts)<3:continue
            key_path=r'SYSTEM\CurrentControlSet\Enum\DISPLAY'+'\\'+parts[1]+'\\'+parts[2]+'\\Device Parameters'
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,key_path) as key:
                    edid=winreg.QueryValueEx(key,'EDID')[0]
                if len(edid)>=128:
                    for j in range(54,126,18):
                        desc=edid[j:j+18]
                        if desc[:5]==b'\x00\x00\x00\xfc\x00':
                            value=desc[5:18].split(b'\x0a')[0].strip(b'\x00 ').decode('ascii','ignore')
                            if value:return value
            except OSError:pass
        return found if found and 'Generic' not in found else ''
    except Exception:
        return ''


def get_monitors():
    """Query physical monitor rectangles in DPI-aware physical pixels."""
    if os.name != 'nt':
        return [('Display 1 (1920×1080)', 0, 0, 1920, 1080)]
    from ctypes import wintypes

    user32 = ctypes.WinDLL('user32', use_last_error=True)
    try:
        # Awareness must be set before Tk initializes. PER_MONITOR_AWARE_V2.
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError):
            try:
                user32.SetProcessDPIAware()
            except (AttributeError, OSError):
                pass

    class RECT(ctypes.Structure):
        _fields_ = [('left', wintypes.LONG), ('top', wintypes.LONG),
                    ('right', wintypes.LONG), ('bottom', wintypes.LONG)]

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [('cbSize', wintypes.DWORD), ('rcMonitor', RECT),
                    ('rcWork', RECT), ('dwFlags', wintypes.DWORD),
                    ('szDevice', wintypes.WCHAR * 32)]

    cbtype = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR,
                               wintypes.HDC, ctypes.POINTER(RECT), wintypes.LPARAM)
    user32.EnumDisplayMonitors.argtypes = [
        wintypes.HDC, ctypes.c_void_p, cbtype, wintypes.LPARAM]
    user32.EnumDisplayMonitors.restype = wintypes.BOOL
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL
    monitors = []

    def callback(handle, hdc, rc, data):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            r = info.rcMonitor
            monitors.append((bool(info.dwFlags & 1), info.szDevice,
                             r.left, r.top, r.right, r.bottom))
        return 1

    callback_ref = cbtype(callback)
    user32.EnumDisplayMonitors(None, None, callback_ref, 0)
    # Primary first, matching the Windows screen numbering users expect.
    monitors.sort(key=lambda item: not item[0])
    return [(f'Display {i} — {monitor_name_for_device(dev) or "Монитор"} ({right-left}×{bottom-top})', left, top, right, bottom)
            for i, (_, dev, left, top, right, bottom) in enumerate(monitors, 1)] or [
                ('Display 1 (1920×1080)', 0, 0, 1920, 1080)]





def place_output_window_native(window, left, top, width, height):
    """Position the actual Windows top-level HWND in virtual-screen PHYSICAL pixels.

    Tk geometry '-1920+0' is a right-edge offset, NOT a negative X coordinate.
    Bypass Tk's string geometry parser and DPI coordinate virtualization.
    Return the physical window rectangle for diagnostics.
    """
    if os.name != 'nt':
        window.geometry(f'{width}x{height}+{max(0,left)}+{max(0,top)}')
        return (left, top, left + width, top + height)

    from ctypes import wintypes
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    class RECT(ctypes.Structure):
        _fields_ = [('left', wintypes.LONG), ('top', wintypes.LONG),
                    ('right', wintypes.LONG), ('bottom', wintypes.LONG)]

    user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
    user32.GetAncestor.restype = wintypes.HWND
    user32.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    wintypes.UINT)
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(RECT))
    user32.GetWindowRect.restype = wintypes.BOOL
    try:
        user32.SetThreadDpiAwarenessContext.argtypes = (ctypes.c_void_p,)
        user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    except AttributeError:
        pass

    # Root HWND of a Tk Toplevel is its Windows wrapper, not the Tk client HWND.
    hwnd = user32.GetAncestor(wintypes.HWND(window.winfo_id()), 2)  # GA_ROOT
    if not hwnd:
        raise OSError('Cannot resolve presentation window HWND')

    previous_context = None
    try:
        try:
            previous_context = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except (AttributeError, OSError):
            pass
        # HWND_TOPMOST (-1) keeps the content above the taskbar on that display.
        # SWP_NOACTIVATE avoids stealing focus from the PDF controller.
        if not user32.SetWindowPos(hwnd, wintypes.HWND(-1),
                                   int(left), int(top), int(width), int(height),
                                   0x0010 | 0x0040):
            raise ctypes.WinError(ctypes.get_last_error())
        rect = RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            raise ctypes.WinError(ctypes.get_last_error())
        return rect.left, rect.top, rect.right, rect.bottom
    finally:
        if previous_context:
            try:
                user32.SetThreadDpiAwarenessContext(previous_context)
            except (AttributeError, OSError):
                pass


def image_for_output(page, width, height, black=False, transparent_bars=False):
    """Fit PDF with opaque page. Optional transparent letterbox for main NDI only.

    PDF page content is deliberately opaque (including white margins inside
    the PDF). Only the external, aspect-ratio padding gets alpha=0.
    """
    use_alpha = bool(transparent_bars and not black)
    canvas = (Image.new('RGBA', (width, height), (0, 0, 0, 0)) if use_alpha
              else Image.new('RGB', (width, height), (0, 0, 0)))
    if black or page is None:
        return canvas
    rect = page.rect
    scale = min(width / rect.width, height / rect.height)
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, alpha=False)
    slide = Image.frombytes('RGB', [pix.width, pix.height], pix.samples)
    if slide.size[0] > width or slide.size[1] > height:
        slide.thumbnail((width, height), Image.Resampling.LANCZOS)
    if use_alpha:
        slide = slide.convert('RGBA')  # RGB -> RGBA, alpha=255 for the PDF.
    canvas.paste(slide, ((width - slide.width) // 2, (height - slide.height) // 2))
    return canvas


def ui_font(size, bold=False):
    """Segoe UI font for NDI raster composition, with safe platform fallback."""
    family = 'segoeuib.ttf' if bold else 'segoeui.ttf'
    fonts = [os.path.join(os.environ.get('WINDIR', 'C:/Windows'), 'Fonts', family),
             'DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf']
    for path in fonts:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def presenter_canvas(current, following, number, total, started_at,
                     width=1920, height=1080, english=False, show_timer=True, paused_elapsed=0, idle=False):
    """Produce a second, standalone NDI feed. Never embeds the Tk desktop."""
    w, h = width, height
    k = w / 1920.0
    canvas = Image.new('RGB', (w, h), '#171920')
    d = ImageDraw.Draw(canvas)
    left = (48, 162, 1218, 828)
    right = (1254, 162, 1872, 514)
    green = '#37c878'
    light = '#e9edf4'
    muted = '#a8adbc'
    violet = '#a881ff'
    def S(x): return int(x*k)
    def rect(box, color, outline=None, radius=12, border=2):
        d.rounded_rectangle(tuple(S(x) for x in box), radius=S(radius),
                            fill=color, outline=outline, width=max(1, S(border)))
    def write(pos, txt, sz, color=light, bold=False):
        d.text((S(pos[0]), S(pos[1])), txt,
               font=ui_font(max(11,S(sz)), bold), fill=color)
    def fit(img, box):
        x1,y1,x2,y2 = [S(x) for x in box]
        img = img.copy()
        img.thumbnail((x2-x1, y2-y1), Image.Resampling.LANCZOS)
        canvas.paste(img, (x1+(x2-x1-img.width)//2, y1+(y2-y1-img.height)//2))

    title = 'PRESENTER VIEW' if english else 'РЕЖИМ ДОКЛАДЧИКА'
    current_text = 'CURRENT' if english else 'ТЕКУЩИЙ'
    next_text = 'NEXT' if english else 'СЛЕДУЮЩИЙ'
    end_text = 'END OF PRESENTATION' if english else 'КОНЕЦ ПРЕЗЕНТАЦИИ'
    write((48, 29), title, 35, violet, True)
    write((48, 106), (current_text + (f'  {number} / {total}' if not idle else '')), 31, light, True)
    write((1254, 106), next_text, 31, light, True)
    rect(left, '#090b12', '#6c7080', 12)
    rect(right, '#090b12', '#6c7080', 12)
    if idle:
        write((220, 470), 'WAITING FOR PRESENTATION' if english else
              'ОЖИДАНИЕ ПРЕЗЕНТАЦИИ', 35, violet, True)
        write((1320, 318), 'NO NEXT SLIDE' if english else
              'НЕТ СЛЕДУЮЩЕГО СЛАЙДА', 23, muted, True)
    else:
        fit(current, (58, 172, 1208, 818))
        if following is not None:
            fit(following, (1265, 173, 1861, 503))
        else:
            write((1320, 318), end_text, 25, violet, True)
    # Compact large current slide number / elapsed time / clock.
    rect((48, 858, 1872, 1022), '#22252f', '#45495a', 12)
    write((77, 885), (('STANDBY' if english else 'ОЖИДАНИЕ') if idle else
                      ('SLIDE' if english else 'СЛАЙД') + f'  {number} / {total}'),
          42, light, True)
    elapsed = max(0, int(time.time()-started_at)) if started_at else int(paused_elapsed)
    hours, minutes, seconds = elapsed//3600, elapsed//60%60, elapsed%60
    # Labels make the two time measurements unambiguous at a distance.
    if show_timer:
        write((925, 872), 'TIMER' if english else 'ТАЙМЕР', 23, muted, True)
        write((925, 909), f'{hours:02d}:{minutes:02d}:{seconds:02d}', 36, violet, True)
    write((1540, 872), 'CURRENT TIME' if english else 'ТЕКУЩЕЕ ВРЕМЯ', 23, muted, True)
    write((1600, 909), dt.datetime.now().strftime('%H:%M'), 36, light, True)
    rect((77, 980, 1840, 995), '#101218', None, 6)
    if total:
        rect((77, 980, 77+int((1840-77)*number/total), 995), green, None, 6)
    return canvas


class NDIWorker:
    """NDI sender thread: owns sender and buffers and reads immutable PIL snapshots."""

    def __init__(self, status_callback):
        self.status_callback = status_callback
        self.thread = None
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.image = None
        self.settings = ('PDF Presenter NDI', 1920, 1080, 25)
        self.idle_fps = 5
        self.send_mode = 'adaptive'
        self.cache_frames = True
        self.active_until = 0.0
        self.changed_event = threading.Event()
        self.force_send = False

    def start(self, name, width, height, fps):
        if self.thread and self.thread.is_alive():
            return
        self.settings = (name, width, height, fps)
        self.stop_event.clear()
        self.active_until = time.monotonic() + 1.0
        self.changed_event.set()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def update(self, img, urgent=True):
        with self.lock:
            self.image = img
            if urgent:
                # Keep the NDI transport at its advertised FPS during navigation.
                self.active_until = time.monotonic() + 1.0
                self.force_send = True
        self.changed_event.set()

    def stop(self):
        self.stop_event.set()
        self.changed_event.set()
        if self.thread and threading.current_thread() != self.thread:
            self.thread.join(timeout=3)
        self.thread = None
        self.status_callback('NDI выключен')

    def _run(self):
        try:
            ensure_python_package('ndi', NDI_URLS, 'NDIForPython')
            from ndi import FOURCC_BGRA, NDISender

            name, w, h, fps = self.settings
            self.status_callback('Подключение NDI…')
            last_img = None
            last_buf = None
            with NDISender(name, fps_n=fps) as sender:
                self.status_callback(f'NDI работает: {name} · {w}×{h} / {fps} fps')
                # Sender advertises a stable FPS (receiver compatibility).
                # In a still scene we only submit 5 frames/s, avoiding encoding
                # 25 identical full-HD images each second. On interactions the
                # normal cadence resumes for one second. Clock updates wake the
                # worker without changing the high-rate window.
                next_send = 0.0
                while not self.stop_event.is_set():
                    now = time.monotonic()
                    with self.lock:
                        img = self.image
                        high_rate = now < self.active_until
                    interval = 1.0 / (fps if self.send_mode == 'constant' or high_rate else min(self.idle_fps, fps))
                    with self.lock:
                        send_urgent = self.force_send
                        if send_urgent:
                            self.force_send = False
                    if send_urgent:
                        # Navigation bypasses the remaining 5-fps idle gap.
                        next_send = now
                    if now < next_send:
                        self.changed_event.wait(timeout=min(next_send-now, 0.20))
                        self.changed_event.clear()
                        continue
                    tick = time.monotonic()
                    if img is not None and (img is not last_img or not self.cache_frames):
                        if img.size != (w, h):
                            img = ImageOps.pad(img, (w, h), color='black')
                        raw = img.convert('RGBA').tobytes('raw', 'BGRA')
                        last_buf = ctypes.create_string_buffer(raw)
                        last_img = self.image
                    if last_buf is not None:
                        sender.send_frame(ctypes.addressof(last_buf), w, h, FOURCC_BGRA)
                    next_send = tick + interval
        except Exception as exc:
            self.status_callback('Ошибка NDI: ' + str(exc))


class RoundedButton(tk.Canvas):
    """Small-radius rectangle, slight raised rim; no pill or glossy effect."""
    def __init__(self, parent, text='', command=None, button_width=None, button_height=44, font_size=11, **kwargs):
        self._fixed_width = button_width
        self._font_size = font_size
        super().__init__(parent, bg=BG, highlightthickness=0,
                         bd=0, cursor='hand2')
        self._text, self._command = text, command
        self._hover = self._pressed = False
        self._active = False
        self._enabled = True
        self.configure(width=button_width or max(142, len(text)*9+52), height=button_height)
        self.bind('<Configure>', lambda e: self._paint())
        self.bind('<Enter>', lambda e: self._state(True, self._pressed))
        self.bind('<Leave>', lambda e: self._state(False, False))
        self.bind('<ButtonPress-1>', lambda e: self._state(self._hover, True))
        self.bind('<ButtonRelease-1>', self._release)

    def _state(self, hover, pressed):
        self._hover, self._pressed = hover, pressed
        self._paint()

    def _release(self, e):
        active=self._pressed
        self._state(self._hover,False)
        if not self._enabled:
            return
        if active and 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height():
            if self._command: self._command()

    def _paint(self):
        self.delete('all')
        w,h=self.winfo_width(),self.winfo_height()
        if w<10 or h<10:return
        # 4 px corner approximation with straight lines and a quiet bottom shadow.
        fill_color = '#2a2d39' if not self._enabled else ('#35394a' if not self._hover else '#41475a')
        outline_color = '#474b59' if not self._enabled else ('#4ee396' if self._active else '#565c70')
        text_color = '#7c8190' if not self._enabled else FG
        self.create_polygon(5,2,w-5,2,w-2,5,w-2,h-5,w-5,h-2,5,h-2,2,h-5,2,5,
                            fill=fill_color,
                            outline=outline_color,width=2 if self._active and self._enabled else 1,smooth=False)
        self.create_line(6,h-3,w-6,h-3,fill='#22252f' if not self._enabled else ('#1d5440' if self._active else '#232633'),width=1)
        # Draw arrows geometrically rather than as font glyphs. Their optical
        # centering must not depend on Segoe UI's asymmetric glyph bearings.
        if self._text in ('◀', '▶', '❮', '❯'):
            cx, cy = w / 2, h / 2 + (1 if self._pressed else 0)
            half_w = min(12, max(7, w * 0.17))
            half_h = min(13, max(8, h * 0.22))
            if self._text in ('◀', '❮'):
                vertices = (cx - half_w, cy, cx + half_w, cy - half_h,
                            cx + half_w, cy + half_h)
            else:
                vertices = (cx + half_w, cy, cx - half_w, cy - half_h,
                            cx - half_w, cy + half_h)
            self.create_polygon(*vertices, fill=text_color, outline='')
        elif self._text.startswith(('▴  ', '▾  ')):
            # A proper canvas triangle stays readable at Windows DPI 100-150%.
            # Center the triangle and caption as one group, independently of the font glyph.
            from tkinter import font as tkfont
            caption = self._text[3:]
            font = tkfont.Font(family='Segoe UI', size=self._font_size)
            label_width = font.measure(caption)
            spacing, triangle_width = 9, 17
            total_width = label_width + spacing + triangle_width
            tx = (w - total_width) / 2
            cy = h / 2 + (1 if self._pressed else 0)
            # The down arrow denotes "Show thumbnails"; up means "Hide".
            if self._text.startswith('▾'):
                pts = (tx, cy - 5, tx + triangle_width, cy - 5,
                       tx + triangle_width / 2, cy + 6)
            else:
                pts = (tx, cy + 5, tx + triangle_width, cy + 5,
                       tx + triangle_width / 2, cy - 6)
            self.create_polygon(*pts, fill=text_color, outline='')
            self.create_text(tx + triangle_width + spacing, cy, text=caption,
                             anchor='w', fill=text_color, font=font)
        else:
            self.create_text(w//2,h//2+(1 if self._pressed else 0),text=self._text,
                             fill=text_color,font=('Segoe UI',self._font_size,
                                           'bold' if self._font_size >= 16 else 'normal'),anchor='center')

    def configure(self, cnf=None, **kwargs):
        # Variable observers may be queued when a dialog closes. Avoid
        # Tcl calls to an already-destroyed custom canvas.
        if not self.winfo_exists():
            return
        if 'active' in kwargs:
            self._active=bool(kwargs.pop('active'))
        if 'enabled' in kwargs:
            self._enabled=bool(kwargs.pop('enabled'))
            super().configure(cursor='hand2' if self._enabled else 'arrow')
        if 'text' in kwargs:
            self._text=kwargs.pop('text')
            kwargs.setdefault('width',self._fixed_width or max(142,len(self._text)*9+52))
        if kwargs: super().configure(cnf,**kwargs)
        if hasattr(self,'_text'):self._paint()



class AdwaitaGearButton(RoundedButton):
    """Standard application button with an icon from the packaged Adwaita set."""
    def __init__(self, parent, icon, **kwargs):
        self._button_icon = icon
        super().__init__(parent, text='', **kwargs)

    def _paint(self):
        super()._paint()
        icon = getattr(self, '_button_icon', None)
        if icon and self.winfo_width() >= 10 and self.winfo_height() >= 10:
            self.create_image(self.winfo_width() // 2,
                              self.winfo_height() // 2 + (1 if self._pressed else 0),
                              image=icon, anchor='center')


def paint_antialiased_checkbox(canvas, x, y, selected, background, size=22):
    """Paint a crisp, 4x supersampled checkbox (including smooth checkmark)."""
    scale = 4
    extent = size * scale
    img = Image.new('RGB', (extent, extent), background)
    draw = ImageDraw.Draw(img)
    fill = ACCENT if selected else '#101014'
    border = ACCENT if selected else '#696a7a'
    inset = 1 * scale
    draw.rounded_rectangle((inset, inset, extent-inset-1, extent-inset-1),
                           radius=5*scale, fill=fill, outline=border, width=scale)
    if selected:
        pts = [(5.5*scale, 11.2*scale), (9.4*scale, 15.0*scale),
               (16.7*scale, 7.3*scale)]
        draw.line(pts, fill='#171920', width=round(2.6*scale), joint='curve')
        for px, py in (pts[0], pts[-1]):
            r=1.3*scale
            draw.ellipse((px-r,py-r,px+r,py+r),fill='#171920')
    img = img.resize((size,size), Image.Resampling.LANCZOS)
    photo = ImageTk.PhotoImage(img, master=canvas)
    # Canvas keeps the PhotoImage alive between repaints.
    canvas._checkbox_image = photo
    canvas.create_image(x, y, image=photo, anchor='nw')


class RoundedEntry(tk.Frame):
    """Editable NDI name with the same 46px dark rounded frame as dropdowns."""
    def __init__(self, master, textvariable, font_size=12):
        super().__init__(master, bg=master.cget('bg'), height=46)
        self.grid_propagate(False)
        self.canvas = tk.Canvas(self, bg=master.cget('bg'),
                                highlightthickness=0, bd=0)
        self.canvas.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.entry = tk.Entry(self, textvariable=textvariable,
                              font=('Segoe UI', font_size), bg='#101014', fg=FG,
                              insertbackground=FG, relief='flat', borderwidth=0,
                              highlightthickness=0)
        self.entry.place(x=17, y=9, relwidth=1, width=-34, height=28)
        self.canvas.bind('<Configure>', self._paint)
        self.entry.bind('<FocusIn>', lambda e: self._paint())
        self.entry.bind('<FocusOut>', lambda e: self._paint())
    def _paint(self, event=None):
        w,h = self.canvas.winfo_width(), self.canvas.winfo_height()
        if w<10 or h<10:return
        scale=3
        img=Image.new('RGB',(w*scale,h*scale),self.cget('bg'))
        dr=ImageDraw.Draw(img)
        dr.rounded_rectangle((scale,scale,(w-2)*scale,(h-2)*scale),
                             radius=10*scale, fill='#101014',
                             outline=ACCENT if self.focus_get() == self.entry else '#55545a',
                             width=scale)
        photo=ImageTk.PhotoImage(img.resize((w,h),Image.Resampling.LANCZOS),master=self.canvas)
        self._border_photo=photo
        self.canvas.delete('all')
        self.canvas.create_image(0,0,anchor='nw',image=photo)
    def focus_set(self):
        self.entry.focus_set()


class StyledDropdown(tk.Frame):
    """A consistent canvas-drawn dark dropdown with a dismissible overlay."""
    BG_MENU = '#303030'
    BG_HOVER = '#484848'
    BG_INPUT = '#101014'
    FG_TEXT = '#f2f2f4'
    BORDER = '#55545a'

    @staticmethod
    def _round_rect(canvas, x1, y1, x2, y2, radius, fill, outline=''):
        radius = max(0, min(radius, (x2 - x1) / 2, (y2 - y1) / 2))
        if not radius:
            return canvas.create_rectangle(x1, y1, x2, y2, fill=fill, outline=outline)
        # Straight sides and quarter circles, not smoothed polygons that bulge.
        pieces = []
        pieces.append(canvas.create_rectangle(x1 + radius, y1, x2 - radius, y2, fill=fill, outline=''))
        pieces.append(canvas.create_rectangle(x1, y1 + radius, x2, y2 - radius, fill=fill, outline=''))
        for x, y, start in ((x1, y1, 90), (x2 - 2*radius, y1, 0),
                            (x2 - 2*radius, y2 - 2*radius, 270),
                            (x1, y2 - 2*radius, 180)):
            pieces.append(canvas.create_arc(x, y, x+2*radius, y+2*radius,
                                            start=start, extent=90, style='pieslice',
                                            fill=fill, outline=''))
        if outline:
            pieces.append(canvas.create_arc(x1, y1, x1+2*radius, y1+2*radius,
                                             start=90, extent=90, style='arc', outline=outline))
            pieces.append(canvas.create_arc(x2-2*radius, y1, x2, y1+2*radius,
                                             start=0, extent=90, style='arc', outline=outline))
            pieces.append(canvas.create_arc(x2-2*radius, y2-2*radius, x2, y2,
                                             start=270, extent=90, style='arc', outline=outline))
            pieces.append(canvas.create_arc(x1, y2-2*radius, x1+2*radius, y2,
                                             start=180, extent=90, style='arc', outline=outline))
            for coords in ((x1+radius,y1,x2-radius,y1), (x2,y1+radius,x2,y2-radius),
                           (x1+radius,y2,x2-radius,y2), (x1,y1+radius,x1,y2-radius)):
                pieces.append(canvas.create_line(*coords, fill=outline))
        return pieces

    def __init__(self, master, values=(), textvariable=None, width=330,
                 font_size=12, on_change=None, **kwargs):
        super().__init__(master, bg=master.cget('bg'), width=width, height=46, **kwargs)
        self.values = [str(x) for x in values]
        self.variable = textvariable if textvariable is not None else tk.StringVar(self)
        self.on_change = on_change
        self._popup = None
        self._previous_grab = None
        self._hover_index = -1
        self._first_row = 0
        self._menu_row_height = 44
        self._menu_margin = 10
        self._visible_rows = 0
        self._font = ('Segoe UI', font_size)
        self._disabled = False
        self._popup_canvas = None
        self._event_check_id = None
        self.pack_propagate(False)
        self.canvas = tk.Canvas(self, bg=master.cget('bg'), highlightthickness=0,
                                borderwidth=0, cursor='hand2')
        self.canvas.pack(fill='both', expand=True)
        self.canvas.bind('<Configure>', lambda e: self._draw_input())
        self.canvas.bind('<Button-1>', self.toggle)
        self.canvas.bind('<Return>', self.toggle)
        self.canvas.bind('<space>', self.toggle)
        self.canvas.bind('<Down>', self.toggle)
        self.canvas.bind('<Escape>', self._hide)
        self._variable_trace_id = self.variable.trace_add('write', lambda *_: self._draw_input())
        self.bind('<Destroy>', self._on_destroy, add='+')

    def _draw_input(self):
        c = self.canvas
        if not c.winfo_exists():
            return
        w, h = c.winfo_width(), c.winfo_height()
        if w <= 1 or h <= 1:
            return
        c.delete('all')
        self._round_rect(c, 1, 1, w-2, h-2, 10, self.BG_INPUT, self.BORDER)
        displayed = str(self.variable.get())
        # Limit long monitor descriptions to the visible width.
        import tkinter.font as tkfont
        f = tkfont.Font(family='Segoe UI', size=self._font[1])
        max_text_width = max(40, w-66)
        while displayed and f.measure(displayed) > max_text_width:
            displayed = displayed[:-1]
        if displayed != str(self.variable.get()):
            displayed = displayed[:-2] + '…' if len(displayed) > 2 else '…'
        c.create_text(17, h/2, text=displayed, anchor='w',
                      fill='#747783' if self._disabled else self.FG_TEXT, font=self._font)
        # Simple chevron, no native duplicated dropdown triangle.
        cx, cy = w-26, h/2
        c.create_line(cx-6, cy-3, cx, cy+3, cx+6, cy-3,
                      width=2, fill='#666a75' if self._disabled else '#d9d9dd',
                      capstyle='round', joinstyle='round')

    def _on_destroy(self, event):
        if event.widget is self:
            self._hide()
            token = getattr(self, '_variable_trace_id', None)
            if token:
                self._variable_trace_id = None
                try:
                    self.variable.trace_remove('write', token)
                except tk.TclError:
                    pass

    def configure(self, cnf=None, **kwargs):
        if 'values' in kwargs:
            self.values = [str(x) for x in kwargs.pop('values')]
        if 'state' in kwargs:
            self.set_enabled(kwargs.pop('state') != 'disabled')
        if cnf is not None or kwargs:
            return super().configure(cnf, **kwargs)

    config = configure

    def set_enabled(self, enabled):
        """Disable mouse/keyboard interaction and visually dim this dropdown."""
        self._disabled = not bool(enabled)
        if self._disabled and self._popup is not None:
            self._hide()
        if hasattr(self, 'canvas') and self.canvas.winfo_exists():
            self.canvas.configure(cursor='hand2' if enabled else 'arrow')
            self._draw_input()

    def get(self):
        return self.variable.get()

    def current(self, index=None):
        if index is None:
            try:
                return self.values.index(str(self.variable.get()))
            except ValueError:
                return -1
        index = int(index)
        if 0 <= index < len(self.values):
            self._set(index)

    def _set(self, index):
        self.variable.set(self.values[index])
        if self.on_change:
            self.on_change(self.values[index])
        self.event_generate('<<ComboboxSelected>>')
        self._hide()

    def _hide(self, event=None):
        popup = self._popup
        self._popup = None
        self._popup_canvas = None
        if popup is not None:
            try:
                if popup.grab_current() is popup:
                    popup.grab_release()
                popup.destroy()
            except tk.TclError:
                pass
        previous = self._previous_grab
        self._previous_grab = None
        if previous is not None and previous is not popup:
            try:
                if previous.winfo_exists():
                    previous.grab_set()
            except tk.TclError:
                pass
        return 'break'

    def _event_outside(self, event):
        popup = self._popup
        if popup is None:
            return False
        x, y = event.x_root, event.y_root
        return not (popup.winfo_rootx() <= x < popup.winfo_rootx() + popup.winfo_width()
                    and popup.winfo_rooty() <= y < popup.winfo_rooty() + popup.winfo_height())

    def _on_popup_click(self, event):
        if self._event_outside(event):
            self._hide()
            return 'break'
        rel_y = event.y_root - self._popup.winfo_rooty()
        index = self._first_row + int((rel_y - self._menu_margin) // self._menu_row_height)
        if 0 <= index < len(self.values) and rel_y >= self._menu_margin:
            self._set(index)
        return 'break'

    def _on_motion(self, event):
        if self._popup is None:
            return
        rel_y = event.y_root - self._popup.winfo_rooty() - self._menu_margin
        index = self._first_row + (int(rel_y // self._menu_row_height) if rel_y >= 0 else -1)
        if index != self._hover_index:
            self._hover_index = index
            self._draw_menu()

    def _on_wheel(self, event):
        if len(self.values) <= self._visible_rows:
            return 'break'
        delta = -1 if event.delta > 0 else 1
        self._first_row = max(0, min(len(self.values)-self._visible_rows,
                                      self._first_row + delta))
        self._draw_menu()
        return 'break'

    def _draw_menu(self):
        c = self._popup_canvas
        if c is None:
            return
        w, h = c.winfo_width(), c.winfo_height()
        if w < 2 or h < 2:
            return
        c.delete('all')
        self._round_rect(c, 1, 1, w-2, h-2, 17, self.BG_MENU)
        for displayed_index in range(self._visible_rows):
            i = displayed_index + self._first_row
            if i >= len(self.values):
                break
            y1 = self._menu_margin + displayed_index*self._menu_row_height
            y2 = y1+self._menu_row_height-1
            selected = self.values[i] == str(self.variable.get())
            hovered = i == self._hover_index
            if selected or hovered:
                self._round_rect(c, 10, y1+1, w-10, y2-2, 10,
                                 self.BG_HOVER if selected else '#404040')
            if selected:
                c.create_line(27, y1+21, 32, y1+26, 40, y1+16,
                              fill='#ededf1', width=2, capstyle='round', joinstyle='round')
            c.create_text(51, (y1+y2)/2, text=self.values[i], anchor='w',
                          fill=self.FG_TEXT, font=self._font)

    def toggle(self, event=None):
        if self._disabled:
            return 'break'
        if self._popup is not None:
            return self._hide()
        if not self.values:
            return 'break'
        popup = tk.Toplevel(self)
        self._popup = popup
        popup.withdraw()
        popup.overrideredirect(True)
        # Windows supports transparent-colored toplevel corners. This makes
        # the popup actually rounded instead of a rectangle around the paint.
        transparent_key = '#010203'
        if os.name == 'nt':
            popup.configure(bg=transparent_key)
            try:
                popup.attributes('-transparentcolor', transparent_key)
            except tk.TclError:
                popup.configure(bg=self.BG_MENU)
                transparent_key = self.BG_MENU
        else:
            popup.configure(bg=self.BG_MENU)
            transparent_key = self.BG_MENU
        popup.transient(self.winfo_toplevel())
        self._previous_grab = self.grab_current()
        self._first_row = 0
        self._hover_index = -1
        self._visible_rows = min(len(self.values), 7)
        width = max(180, self.winfo_width())
        height = self._visible_rows*self._menu_row_height + 2*self._menu_margin
        x = self.winfo_rootx()
        y = self.winfo_rooty() + self.winfo_height() + 5
        if y + height > self.winfo_screenheight()-8:
            y = max(5, self.winfo_rooty() - height - 5)
        popup.geometry(f'{width}x{height}+{x}+{y}')
        c = tk.Canvas(popup, width=width, height=height, bg=transparent_key,
                      highlightthickness=0, borderwidth=0)
        c.pack(fill='both', expand=True)
        self._popup_canvas = c
        c.bind('<Configure>', lambda e: self._draw_menu())
        c.bind('<Motion>', self._on_motion)
        c.bind('<ButtonPress-1>', self._on_popup_click)
        popup.bind('<ButtonPress-1>', self._on_popup_click)
        popup.bind('<MouseWheel>', self._on_wheel)
        popup.bind('<Escape>', self._hide)
        # A Tk grab sends clicks outside this menu to the popup, where the
        # root-coordinate test closes it. FocusOut is secondary protection.
        popup.bind('<FocusOut>', self._focusout)
        popup.deiconify()
        popup.lift()
        self._draw_menu()
        try:
            popup.grab_set()
        except tk.TclError:
            pass
        popup.focus_force()
        return 'break'

    def _focusout(self, event=None):
        if self._popup is None:
            return
        self.after(75, lambda: self._hide() if self._popup is not None and
                   self._popup.focus_get() is None else None)


class RoundedIconButton(tk.Canvas):
    """Compact icon control with the same rounded border as text buttons."""
    def __init__(self, parent, image, command):
        super().__init__(parent, width=48, height=44, bg=BG, bd=0,
                         highlightthickness=0, cursor='hand2')
        self.icon = image
        self.command = command
        self.is_hover = False
        self.bind('<Configure>', lambda event: self.redraw())
        self.bind('<Enter>', lambda event: self._hover(True))
        self.bind('<Leave>', lambda event: self._hover(False))
        self.bind('<Button-1>', lambda event: self.command())
        self.redraw()

    def _hover(self, state):
        self.is_hover = state
        self.redraw()

    def redraw(self):
        self.delete('all')
        width, height = max(48, self.winfo_width()), max(44, self.winfo_height())
        self.create_polygon(6,2,width-6,2,width-2,6,width-2,height-6,
                            width-6,height-2,6,height-2,2,height-6,2,6,
                            fill=BUTTON_ACTIVE if self.is_hover else BUTTON_BG,
                            outline=ACCENT if self.is_hover else '#565c70')
        self.create_image(width//2, height//2, image=self.icon)


class RoundedBrand(tk.Canvas):
    """Minimal border-radius brand link, no background glow or font changes."""
    def __init__(self, parent, command):
        super().__init__(parent, bg=BG, bd=0, highlightthickness=0,
                         width=360, height=47, cursor='hand2')
        self.command = command
        self.border_color = '#55556b'
        self.bind('<Configure>', lambda e: self._draw())
        self.bind('<Enter>', lambda e: self._hover(True))
        self.bind('<Leave>', lambda e: self._hover(False))
        self.bind('<Button-1>', lambda e: self.command())
        from tkinter import font as tkfont
        font = tkfont.Font(family='Segoe UI', size=18, weight='bold')
        self.configure(width=max(325, font.measure('PDF PRESENTER / NDI') + 28))
        self._draw()

    def _hover(self, active):
        self.border_color = '#a881ff' if active else '#55556b'
        self._draw()

    def set_border(self, color):
        self.border_color = color
        self._draw()

    def _draw(self):
        c = self
        c.delete('all')
        w, h = self.winfo_width(), self.winfo_height()
        if w < 20 or h < 20:
            w, h = 360, 47
        StyledDropdown._round_rect(c, 1, 1, w-2, h-2, 6, BG, self.border_color)
        from tkinter import font as tkfont
        face = tkfont.Font(family='Segoe UI', size=18, weight='bold')
        first = 'PDF PRESENTER'
        x = 13
        c.create_text(x, h/2, text=first, anchor='w', fill=ACCENT, font=face)
        c.create_text(x + face.measure(first) + 6, h/2, text=' / NDI',
                      anchor='w', fill=FG, font=face)


class DarkNumberField(tk.Frame):
    """Dark numeric field with subtle rounded border and integrated suffix / +/- controls."""
    def __init__(self, parent, variable, minimum=.1, maximum=3.0, increment=.1,
                 decimals=1, suffix='', enabled=True):
        super().__init__(parent, bg=parent.cget('bg'), height=44)
        self.variable = variable
        self.minimum, self.maximum = minimum, maximum
        self.increment, self.decimals = increment, decimals
        self.suffix = suffix
        self.enabled = bool(enabled)
        self.pack_propagate(False)
        canvas = tk.Canvas(self, bg=parent.cget('bg'), highlightthickness=0, bd=0,
                           cursor='hand2')
        canvas.pack(fill='both', expand=True)
        self.canvas = canvas
        self.entry = tk.Entry(self, textvariable=variable,
                              bg='#101014' if self.enabled else '#161922',
                              fg=FG if self.enabled else '#8a8f9f',
                              insertbackground=FG, font=('Segoe UI',12),
                              highlightthickness=0, bd=0, relief='flat', justify='left')
        self.entry.bind('<FocusOut>', lambda e: self.normalize())
        self.entry.bind('<Return>', lambda e: self.normalize())
        canvas.bind('<Configure>', lambda e:self._draw())
        canvas.bind('<Button-1>', self._click)
        self._draw()

    def set_enabled(self, enabled):
        self.enabled = bool(enabled)
        self.entry.configure(state='normal' if self.enabled else 'disabled',
                             disabledbackground='#161922', disabledforeground='#8a8f9f',
                             bg='#101014' if self.enabled else '#161922',
                             fg=FG if self.enabled else '#8a8f9f')
        self.canvas.configure(cursor='hand2' if self.enabled else 'arrow')
        self._draw()

    def normalize(self):
        try:
            value = float(str(self.variable.get()).replace(',', '.'))
        except (ValueError, tk.TclError):
            value = self.minimum
        value = max(self.minimum, min(self.maximum, value))
        self.variable.set(round(value, self.decimals))

    def _adjust(self, factor):
        try:
            val = float(str(self.variable.get()).replace(',', '.'))
        except (ValueError, tk.TclError):
            val = self.minimum
        self.variable.set(round(max(self.minimum,min(self.maximum,val + factor*self.increment)),self.decimals))

    def _draw(self):
        c = self.canvas
        if not c.winfo_exists(): return
        w, h = c.winfo_width(), c.winfo_height()
        if w < 4 or h < 4: return
        c.delete('all')
        border = ACCENT if (self.enabled and self.focus_get() == self.entry) else ('#55545a' if self.enabled else '#454958')
        StyledDropdown._round_rect(c, 1,1,w-2,h-2,9,'#101014' if self.enabled else '#161922', border)
        suffix_w = 26 if self.suffix else 0
        c.create_line(w-90,9,w-90,h-9,fill='#393a44' if self.enabled else '#30333d')
        c.create_line(w-45,9,w-45,h-9,fill='#393a44' if self.enabled else '#30333d')
        c.create_text(w-68,h/2,text='−',fill='#dedde6' if self.enabled else '#7b8090',font=('Segoe UI',17,'bold'))
        c.create_text(w-23,h/2,text='+',fill='#dedde6' if self.enabled else '#7b8090',font=('Segoe UI',17,'bold'))
        if self.suffix:
            c.create_line(w-90-suffix_w,9,w-90-suffix_w,h-9,fill='#393a44' if self.enabled else '#30333d')
            c.create_text(w-90-suffix_w/2, h/2, text=self.suffix,
                          fill=MUTED if self.enabled else '#7b8090', font=('Segoe UI',10,'bold'))
        self.entry.place(x=16,y=9,width=max(35,w-119-suffix_w),height=max(25,h-18))

    def _click(self, event):
        if not self.enabled:
            return
        w=self.canvas.winfo_width()
        if event.x > w-90:
            self._adjust(1 if event.x > w-45 else -1)


class App:
    def __init__(self, root):
        self.root = root
        self.doc = None
        self.pdf_path = ''
        self.live_index = 0
        self.selected_index = 0
        self.black = False
        self.broadcast = None
        self.broadcast_label = None
        self.screen_on = False
        self.screen_image = None
        self.live_preview_img = None
        self.next_preview_img = None
        self.worker = NDIWorker(lambda s: self._safe_after(lambda: self.on_ndi_status(s)))
        self.presenter_worker = NDIWorker(lambda s: self._safe_after(lambda: self.on_presenter_status(s)))
        self.presenter_enabled = tk.BooleanVar(value=False)
        self.presenter_status = tk.StringVar(value='')
        self._presenter_slide_cache = {}
        self.ndi_status = tk.StringVar(value='NDI выключен')
        self._metrics_prev_sent = None
        self._metrics_prev_time = None
        self._metrics_primed = False
        self._metrics_smooth_cpu = None
        self._metrics_smooth_mbps = None
        self.monitor_list = get_monitors()
        self.thumb_cache = {}
        self.thumb_images = []
        self.show_thumbnails = tk.BooleanVar(value=True)
        self.language = tk.StringVar(value='RU')
        self.timer_enabled = tk.BooleanVar(value=True)
        self._timer_paused_elapsed = 0.0
        self.thumbnail_start = 0
        self._thumb_follow_live = True
        self._thumb_job = None
        self.presentation_started_at = None
        self.transition_enabled = tk.BooleanVar(value=False)
        self.transition_duration = tk.DoubleVar(value=0.5)
        self._settings_last_section = 'ndi'
        self.background_enabled = tk.BooleanVar(value=self._load_background_value('enabled', False))
        self.background_mode = tk.StringVar(value=self._load_background_value('mode', 'clicker'))
        self.background_device = tk.StringVar(value=self._load_background_value('device', ''))
        self._background_controls = BackgroundControls()

        self.heading_size = tk.IntVar(value=26)
        self.preview_ratio = 0.63
        self._fade_token = 0
        self._fade_frames = []
        self._last_output_image = None
        self.ndi_fps = tk.IntVar(value=self._load_performance_value('fps', 25))
        self.ndi_res_setting = tk.StringVar(value='1920×1080')
        self.ndi_name_setting = tk.StringVar(value='PDF Presenter NDI')
        self.ndi_placeholder_path = tk.StringVar(value=self._load_placeholder_path())
        self.ndi_alpha_enabled = tk.BooleanVar(value=self._load_ndi_alpha())
        self.color_gamma = tk.DoubleVar(value=self._load_color_value('gamma', 1.0))
        self.color_black = tk.IntVar(value=self._load_color_value('black', 0))
        self.color_white = tk.IntVar(value=self._load_color_value('white', 255))
        self.color_monitor = tk.BooleanVar(value=self._load_color_value('monitor', True))
        self.color_ndi = tk.BooleanVar(value=self._load_color_value('ndi', True))
        self.color_presenter = tk.BooleanVar(value=self._load_color_value('presenter', False))
        self.ndi_send_mode = tk.StringVar(value=self._load_performance_value('mode', 'adaptive'))
        self.ndi_cache_enabled = tk.BooleanVar(value=self._load_performance_value('cache', True))
        if self.ndi_send_mode.get() not in ('adaptive', 'constant'):
            self.ndi_send_mode.set('adaptive')
        self._configure_ndi_workers()
        self._color_lut_key = None
        self._color_lut = None
        self.output_offset_x = tk.IntVar(value=self._load_output_offset('x'))
        self.output_offset_y = tk.IntVar(value=self._load_output_offset('y'))
        self._resize_job = None
        self._preview_dims = None
        self.is_empty_state = True
        self.build()
        self._enable_drop_on_loaded_view()
        self.root.protocol('WM_DELETE_WINDOW', self.quit)
        self._background_controls.start()
        self._sync_background_controls()
        self.root.after(40, self._poll_background_controls)

        self.root.bind('<Control-o>', lambda e: self.open_pdf())
        self.root.bind('<Right>', lambda e: self.move_selection(1))
        self.root.bind('<Next>', lambda e: self.move_selection(1))
        self.root.bind('<Prior>', lambda e: self.move_selection(-1))
        self.root.bind('<Left>', lambda e: self.move_selection(-1))
        self.root.bind('<space>', lambda e: self.take_slide())
        self.root.bind('<Return>', lambda e: self.take_slide())
        self.root.bind('b', lambda e: self.toggle_black())
        self.root.bind('<F5>', lambda e: self.start_screen())
        self.root.bind('<Escape>', lambda e: self.stop_screen())
        self.start_clock_timer()
        # Check after UI initialization; PDF and monitor outputs remain available.
        if os.name == 'nt':
            self.root.after(800, self._check_ndi_runtime_on_launch)

    @staticmethod
    def _config_path():
        root = (os.environ.get('APPDATA') if os.name == 'nt'
                else os.path.join(os.path.expanduser('~'), '.config'))
        return os.path.join(root or os.path.expanduser('~'),
                            'PDF Presenter NDI', 'settings.json')

    def _load_background_value(self, key, default):
        try:
            with open(self._config_path(), 'r', encoding='utf-8') as stream:
                return json.load(stream).get('background_' + key, default)
        except (OSError, ValueError, TypeError):
            return default

    def _sync_background_controls(self):
        self._background_controls.configure(self.background_enabled.get(),
                                            self.background_mode.get(),
                                            self.background_device.get())
        if hasattr(self, 'background_button'):
            en = self.language.get() == 'ENG'
            active = self.background_enabled.get()
            self.background_button.configure(
                text=('BG: ON' if active else 'BG: OFF') if en else
                     ('Фон: ВКЛ' if active else 'Фон: ВЫКЛ'))

    def _toggle_background(self):
        self.background_enabled.set(not self.background_enabled.get())
        self._sync_background_controls()
        self._save_user_settings()

    def _poll_background_controls(self):
        import queue
        try:
            while True:
                event_type, value = self._background_controls.events.get_nowait()
                if event_type == 'move' and self.background_enabled.get():
                    self.move_selection(value)
                elif event_type == 'learn':
                    callback = getattr(self, '_background_learn_callback', None)
                    if callback:
                        self._background_learn_callback = None
                        callback(value)
        except queue.Empty:
            pass
        try:
            self.root.after(40, self._poll_background_controls)
        except tk.TclError:
            pass

    def _load_placeholder_path(self):
        try:
            with open(self._config_path(), 'r', encoding='utf-8') as stream:
                return str(json.load(stream).get('ndi_placeholder_path', ''))
        except (OSError, ValueError, TypeError):
            return ''

    def _load_ndi_alpha(self):
        try:
            with open(self._config_path(), 'r', encoding='utf-8') as stream:
                return bool(json.load(stream).get('ndi_alpha_enabled', False))
        except (OSError, ValueError, TypeError):
            return False

    def _load_color_value(self, key, default):
        try:
            with open(self._config_path(), 'r', encoding='utf-8') as stream:
                return json.load(stream).get('color_' + key, default)
        except (OSError, ValueError, TypeError):
            return default

    def _load_performance_value(self, key, default):
        try:
            with open(self._config_path(), 'r', encoding='utf-8') as stream:
                return json.load(stream).get('ndi_performance_' + key, default)
        except (OSError, ValueError, TypeError):
            return default

    def _configure_ndi_workers(self):
        mode = self.ndi_send_mode.get()
        cache = self.ndi_cache_enabled.get()
        for worker in (self.worker, self.presenter_worker):
            worker.send_mode = mode
            worker.cache_frames = cache
            worker.changed_event.set()

    def open_performance_settings(self, parent=None):
        self.open_unified_settings('performance')

    def _get_color_lut(self):
        gamma = float(self.color_gamma.get())
        black = int(self.color_black.get())
        white = int(self.color_white.get())
        key = (gamma, black, white)
        if key == (1.0, 0, 255):
            return None
        if key != self._color_lut_key:
            # Levels clamp and remap input to 0..1; gamma alters midtones.
            # A single LUT is used by the monitor and primary NDI output.
            scale = max(1, white - black)
            self._color_lut = [round(255 * (max(0.0, min(1.0, (i-black)/scale)) ** (1.0/gamma)))
                               for i in range(256)]
            self._color_lut_key = key
        return self._color_lut

    def _colorize(self, image):
        lut = self._get_color_lut()
        if lut is None:
            return image
        if image.mode == 'RGBA':
            # Preserve the NDI alpha channel exactly (including clear bars).
            r, g, b, a = image.split()
            return Image.merge('RGBA', (r.point(lut), g.point(lut), b.point(lut), a))
        return image.convert('RGB').point(lut * 3)

    def refresh_color_outputs(self):
        self._fade_token += 1
        if self.screen_on and self.broadcast is not None and self.doc is not None:
            self.update_broadcast()
        if self.worker.thread and self.worker.thread.is_alive():
            _, w, h, _ = self.worker.settings
            frame = (self.render(self.live_index, w, h, self.black,
                     ndi_alpha=self.ndi_alpha_enabled.get(), color_target='ndi')
                     if self.doc else self._make_ndi_placeholder(w, h))
            if self.doc is None and self.color_ndi.get():
                frame = self._colorize(frame)
            self.worker.update(frame)
        self._presenter_slide_cache.clear()
        self.update_presenter_frame(urgent=True)

    def open_color_settings(self, parent=None):
        self.open_unified_settings('color')

    def _load_output_offset(self, axis):
        try:
            with open(self._config_path(), 'r', encoding='utf-8') as stream:
                return max(-8192, min(8192, int(json.load(stream).get(
                    'monitor_offset_' + axis, 0))))
        except (OSError, ValueError, TypeError):
            return 0

    def _save_user_settings(self):
        try:
            config_path = self._config_path()
            os.makedirs(os.path.dirname(config_path), exist_ok=True)
            with open(config_path, 'w', encoding='utf-8') as stream:
                json.dump({'ndi_placeholder_path': self.ndi_placeholder_path.get(),
                           'ndi_alpha_enabled': self.ndi_alpha_enabled.get(),
                           'color_gamma': self.color_gamma.get(),
                           'color_black': self.color_black.get(),
                           'color_white': self.color_white.get(),
                           'color_monitor': self.color_monitor.get(),
                           'color_ndi': self.color_ndi.get(),
                           'color_presenter': self.color_presenter.get(),
                           'ndi_performance_mode': self.ndi_send_mode.get(),
                           'ndi_performance_cache': self.ndi_cache_enabled.get(),
                           'ndi_performance_fps': self.ndi_fps.get(),
                           'monitor_offset_x': self.output_offset_x.get(),
                           'monitor_offset_y': self.output_offset_y.get(),
                           'background_enabled': self.background_enabled.get(),
                           'background_mode': self.background_mode.get(),
                           'background_device': self.background_device.get()},
                          stream, ensure_ascii=False, indent=2)
        except (OSError, ValueError, tk.TclError) as exc:
            messagebox.showwarning('PDF Presenter NDI',
                                   f'Cannot save settings: {exc}', parent=self.root)

    def _save_placeholder_path(self):
        self._save_user_settings()

    def _make_ndi_placeholder(self, width, height, path=None):
        """Generate a black frame or aspect-fit user's still image for NDI."""
        selected = self.ndi_placeholder_path.get() if path is None else path
        if selected and os.path.isfile(selected):
            try:
                with Image.open(selected) as original:
                    image = ImageOps.exif_transpose(original).convert('RGB')
                    return ImageOps.pad(image, (width, height),
                                        method=Image.Resampling.LANCZOS, color='#000000')
            except (OSError, ValueError):
                pass
        return Image.new('RGB', (width, height), '#000000')

    def _update_ndi_placeholder_if_idle(self):
        if self.doc is None and self.worker.thread and self.worker.thread.is_alive():
            _, w, h, _ = self.worker.settings
            frame = self._make_ndi_placeholder(w, h)
            self.worker.update(self._colorize(frame) if self.color_ndi.get() else frame)

    def build(self):
        self.root.title(APP_TITLE)
        # Segoe UI is applied to Tk's named fonts as well as explicit labels.
        from tkinter import font as tkfont
        for font_name in ('TkDefaultFont', 'TkTextFont', 'TkMenuFont', 'TkHeadingFont'):
            try:
                tkfont.nametofont(font_name).configure(family='Segoe UI')
            except tk.TclError:
                pass
        self.root.configure(bg=BG)
        self.root.geometry('1400x860')
        self.root.minsize(1000, 700)
        style = ttk.Style(self.root)
        style.theme_use('clam')
        style.configure('TFrame', background=BG)
        style.configure('TLabel', background=BG, foreground=FG, font=('Segoe UI', 10))
        style.configure('TButton', font=('Segoe UI', 10), padding=(12, 8), background=BUTTON_BG, foreground=FG, borderwidth=2, relief='raised')
        style.map('TButton', background=[('active', BUTTON_ACTIVE), ('pressed', '#45405b')], relief=[('pressed','sunken'), ('!pressed','raised')])
        style.configure('TCombobox', fieldbackground=PANEL, foreground=FG, background=PANEL)
        style.configure('Visible.TCombobox', fieldbackground='#858b99', background='#858b99', foreground='#141922', padding=(8,5), font=('Segoe UI',12),
                        selectforeground='#141922', selectbackground='#858b99')
        style.map('Visible.TCombobox', fieldbackground=[('readonly','#858b99')], foreground=[('readonly','#141922')], background=[('readonly','#858b99')])

        header = ttk.Frame(self.root)
        header.pack(fill='x', padx=18, pady=(16, 10))
        self.brand = RoundedBrand(header, command=self.show_about)
        self.brand.pack(side='left', pady=0)
        self._brand_active = False
        self._brand_cycle = 0

        self.progress_var = tk.StringVar(value='— / —')
        # pack(right): first inserted item is rightmost. Desired visual order:
        # page count, settings gear, PDF folder.
        self.top_icons = {}
        self.top_icons['settings'] = ImageTk.PhotoImage(
            Image.open(os.path.join(BASE_PATH, 'icons', 'nav_settings_normal.png'))
                 .resize((22, 22), Image.Resampling.LANCZOS))
        self.progress_badge = tk.Canvas(header, width=120, height=40, bg=BG,
                                        highlightthickness=0, bd=0)
        self.progress_badge.pack(side='right', padx=(5, 0), pady=3)
        def draw_progress(*_):
            canvas = self.progress_badge
            canvas.delete('all')
            StyledDropdown._round_rect(canvas, 2, 2, 118, 38, 7,
                                       '#252833', '#63687a')
            canvas.create_text(60, 20, text=self.progress_var.get(),
                               fill=ACCENT, font=('Segoe UI', 12, 'bold'))
        self.progress_var.trace_add('write', draw_progress)
        draw_progress()
        self.settings_button = AdwaitaGearButton(header, icon=self.top_icons['settings'],
                                                 command=self.open_settings,
                                                 button_width=43, button_height=40)
        self.settings_button.pack(side='right', padx=(3, 3), pady=3)
        self.lang_button = RoundedButton(header, text='RU', command=self.toggle_language,
                                         button_width=62, button_height=40)
        self.lang_button.pack(side='right', padx=(4, 4), pady=3)
        self.timer_switch = tk.Canvas(header, width=120, height=40, bg=BG,
                                      highlightthickness=0, bd=0, cursor='hand2')
        self.timer_switch.pack(side='right', padx=(3, 5), pady=3)
        self.timer_switch.bind('<Button-1>', self.toggle_timer)
        self._paint_timer_switch()
        # Keep the checkbox, time field, arrows, and units vertically centered
        # in a single aligned 40px toolbar group.
        self.fade_controls = tk.Frame(header, bg=BG, height=40)
        self.fade_controls.pack(side='right', padx=(4, 5), pady=3)
        self.fade_controls.pack_propagate(False)
        self.fade_controls.configure(width=402)
        self.fade_switch = tk.Canvas(self.fade_controls, height=40, width=210, bg=BG,
                                     highlightthickness=0, bd=0, cursor='hand2')
        self.fade_switch.pack(side='left', pady=0)
        self.fade_switch.bind('<Button-1>', self._toggle_transition)
        self.fade_duration_box = tk.Frame(self.fade_controls, bg=BG, width=186, height=40)
        self.fade_duration_box.pack(side='left', padx=(6,0))
        self.fade_duration_box.pack_propagate(False)
        self.fade_duration_control = DarkNumberField(
            self.fade_duration_box, self.transition_duration,
            minimum=0.1, maximum=3.0, increment=0.1, decimals=1,
            suffix='с' if self.language.get() == 'RU' else 's')
        self.fade_duration_control.place(x=0, y=0, width=186, height=40)
        self.fade_duration_control.entry.bind(
            '<FocusOut>', self._validate_fade_duration, add='+')
        self.fade_duration_control.entry.bind(
            '<Return>', self._validate_fade_duration, add='+')
        self.transition_enabled.trace_add('write', lambda *_: self._draw_fade_switch())
        self._draw_fade_switch()
        # Quick arming/disarming during a live show; no global hook is needed
        # just to click this button.
        # Closing PDF remains available from the small filename row.

        self.filename_label = ttk.Label(self.root, text='PDF не загружен', foreground=MUTED, font=('Segoe UI', 11))
        self.file_line = tk.Frame(self.root,bg=BG)
        self.file_line.pack(fill='x',padx=20)
        self.filename_label.pack(in_=self.file_line,side='left')
        self.close_button = RoundedButton(self.file_line, text='✕',
                                          command=self.confirm_close_pdf,
                                          button_width=44, button_height=39)
        self.close_button.pack(side='right')
        self.background_button = RoundedButton(self.file_line, text='',
                                               command=self._toggle_background,
                                               button_width=120, button_height=39,
                                               font_size=10)
        self.background_button.pack(side='right', padx=(0, 8))
        self._sync_background_controls()


        self.center = tk.Frame(self.root, bg=BG)
        self.center.pack(fill='both', expand=True, padx=18, pady=(8, 5))

        self.build_empty_state()
        self.build_loaded_state()

        output = tk.Frame(self.root, bg=BG)
        output.pack(fill='x', padx=18, pady=(0, 8))

        left_block = tk.Frame(output, bg=PANEL, highlightbackground='#626675', highlightthickness=1)
        left_block.pack(side='left', fill='both', expand=True, padx=(0, 7), pady=6, ipadx=14, ipady=12)
        monitor_heading=tk.Frame(left_block,bg=PANEL)
        monitor_heading.pack(anchor='w', padx=(14,0), pady=(8,4))
        self.monitor_icon=self._contrasted_icon('monitor.png', (36, 36), '#f0e9ff')
        tk.Label(monitor_heading,image=self.monitor_icon,bg=PANEL).pack(side='left',padx=(0,9))
        self.monitor_heading_label = tk.Label(monitor_heading,text='МОНИТОР',bg=PANEL,fg=FG,font=('Segoe UI',13,'bold'))
        self.monitor_heading_label.pack(side='left')
        left_line = tk.Frame(left_block, bg=PANEL)
        left_line.pack(fill='x', padx=14, pady=(10, 2))
        self.monitor = StyledDropdown(left_line, values=[m[0] for m in self.monitor_list], font_size=12, width=460)
        self.monitor.pack(fill='x', pady=(0, 12))
        if self.monitor_list:
            self.monitor.current(min(1, len(self.monitor_list) - 1))
        self.monitor_choice = tk.StringVar(value=self.monitor.get())
        self.monitor.bind('<<ComboboxSelected>>',lambda e:self.monitor_choice.set(self.monitor.get()))
        self.screen_button = RoundedButton(left_line, text='Запустить демонстрацию на экран', command=self.toggle_screen)
        self.screen_button.pack(anchor='w', pady=(0, 4))
        self.screen_status = tk.Label(left_block, text='● Выключен', bg=PANEL, fg=MUTED,
                                      font=('Segoe UI', 12, 'bold'))
        self.screen_status.pack(anchor='w', padx=14, pady=(10, 8))

        right_block = tk.Frame(output, bg=PANEL, highlightbackground='#626675', highlightthickness=1)
        right_block.pack(side='left', fill='both', expand=True, padx=(7, 0), pady=6, ipadx=14, ipady=12)
        ndi_heading=tk.Frame(right_block,bg=PANEL)
        ndi_heading.pack(anchor='w', padx=(14,0), pady=(8,4))
        self.network_icon=self._contrasted_icon('network.png', (36, 36), '#6ce8ff')
        tk.Label(ndi_heading,image=self.network_icon,bg=PANEL).pack(side='left',padx=(0,9))
        self.ndi_heading_label = tk.Label(ndi_heading,text='СЕТЕВОЙ ВЫВОД NDI',bg=PANEL,fg='#53c9e9',font=('Segoe UI',13,'bold'))
        self.ndi_heading_label.pack(side='left')
        right_line = tk.Frame(right_block, bg=PANEL)
        right_line.pack(fill='x', padx=14, pady=(10, 2))
        self.source_name = self.ndi_name_setting
        self.res = self.ndi_res_setting
        self.ndi_summary = tk.StringVar()
        self.update_ndi_summary()
        tk.Label(right_line, textvariable=self.ndi_summary, bg=PANEL, fg=FG,
                 font=('Segoe UI', 11)).pack(anchor='w', pady=(0, 8))
        ndi_actions = tk.Frame(right_line, bg=PANEL)
        ndi_actions.pack(anchor='w')
        self.ndi_button = RoundedButton(ndi_actions, text='Старт NDI', command=self.toggle_ndi)
        self.ndi_button.pack(side='left')
        self.ndi_dot = tk.Label(right_block, text='● NDI выключен', bg=PANEL,
                                fg=MUTED, font=('Segoe UI', 12, 'bold'))
        self.ndi_dot.pack(anchor='w', padx=14, pady=(10, 8))

        # Whole-PC network upload, not per-NDI-stream bitrate; see README.
        self.performance_bar = tk.Frame(self.root, bg=BG)
        self.performance_bar.pack(fill='x', padx=23, pady=(0, 5))
        self.performance_label = tk.Label(self.performance_bar, bg=BG, fg=MUTED,
                                          font=('Segoe UI', 11), anchor='e',
                                          text='Сеть ↑ (ПК): — Мбит/с   •   CPU: — %')
        self.performance_label.pack(side='right')

        self.clock_label = tk.Label(self.navigation, text='Текущее время: --:--', bg=BG, fg=FG, font=('Segoe UI', 18, 'bold'))
        self.clock_label.pack(side='left', padx=(8, 12), pady=(8, 0))
        nav = tk.Frame(self.navigation, bg=BG)
        self.nav = nav
        self.slide_nav_prev = RoundedButton(nav, text='◀', command=lambda: self.move_selection(-1),
                                            button_width=82, button_height=58, font_size=20)
        self.slide_nav_prev.pack(side='left', padx=(4, 20))
        self.slide_nav_center = tk.Frame(nav, bg=BG)
        self.slide_nav_center.pack(side='left', padx=(2, 2))
        self.slide_nav_label = tk.Label(self.slide_nav_center, text='Слайд — / —', bg=BG,
                                        fg=FG, font=('Segoe UI', 16, 'bold'), width=17,
                                        anchor='center')
        self.slide_nav_label.pack(side='top', pady=(0, 3))
        self.slide_progress = tk.Canvas(self.slide_nav_center, width=200, height=14,
                                        bg=BG, highlightthickness=0, bd=0)
        self.slide_progress.pack(side='top')
        self.slide_nav_next = RoundedButton(nav, text='▶', command=lambda: self.move_selection(1),
                                            button_width=82, button_height=58, font_size=20)
        self.slide_nav_next.pack(side='left', padx=(20, 4))
        self._draw_slide_progress(0, 1)

        self.elapsed_label = tk.Label(self.navigation, text='Таймер: 00:00', bg=BG, fg=FG, font=('Segoe UI', 18, 'bold'))
        self.elapsed_label.pack(side='right', padx=(12, 8), pady=(8, 0))

        self.show_empty_state()

    def build_empty_state(self):
        self.empty_frame = tk.Frame(self.center, bg=DROP_BG, highlightbackground=DROP_BORDER, highlightthickness=2)
        self.drop_label = tk.Label(
            self.empty_frame,
            text='Перетащите PDF сюда\n\nили кликните для выбора файла',
            bg=DROP_BG,
            fg=FG,
            justify='center',
            font=('Segoe UI', 22, 'bold'),
            cursor='hand2',
        )
        self.drop_label.pack(expand=True, fill='both', padx=30, pady=6)
        self.drop_icon = ImageTk.PhotoImage(Image.open(os.path.join(BASE_PATH, 'icons', 'file_add.png')).resize((96, 96), Image.Resampling.LANCZOS))
        self.drop_label.configure(image=self.drop_icon, compound='top', pady=20)
        self.empty_hint = tk.Label(
            self.empty_frame,
            text='Поддерживается drag & drop и обычное открытие PDF.',
            bg=DROP_BG,
            fg=MUTED,
            font=('Segoe UI', 11),
        )
        self.empty_hint.pack(pady=(0, 22))
        self.empty_frame.bind('<Button-1>', lambda e: self.open_pdf())
        self.drop_label.bind('<Button-1>', lambda e: self.open_pdf())
        self.empty_hint.bind('<Button-1>', lambda e: self.open_pdf())

        if DND_AVAILABLE:
            try:
                self.empty_frame.drop_target_register(DND_FILES)
                self.drop_label.drop_target_register(DND_FILES)
                self.empty_frame.dnd_bind('<<Drop>>', self.on_drop)
                self.drop_label.dnd_bind('<<Drop>>', self.on_drop)
            except Exception:
                pass

    def build_loaded_state(self):
        self.loaded_frame = tk.Frame(self.center, bg=BG)
        self.panes = tk.PanedWindow(self.loaded_frame, orient='horizontal', bg=BG,
                                    sashwidth=10, sashrelief='flat', showhandle=False,
                                    opaqueresize=False, borderwidth=0)
        self.panes.pack(fill='both', expand=True)
        self.live_pane = tk.Frame(self.panes, bg=BG, width=730, highlightbackground='#c9ceda', highlightthickness=1)
        self.next_pane = tk.Frame(self.panes, bg=BG, width=470, highlightbackground='#c9ceda', highlightthickness=1)
        self.panes.add(self.live_pane, minsize=230, stretch='always')
        self.panes.add(self.next_pane, minsize=180, stretch='always')
        self.live_title = tk.Label(self.live_pane, text='Текущий', bg=BG, fg=ACCENT,
                                   font=('Segoe UI', self.heading_size.get(), 'bold'))
        self.live_title.pack(anchor='w', pady=(0, 8))
        self.next_title = tk.Label(self.next_pane, text='Следующий', bg=BG, fg=ACCENT,
                                   font=('Segoe UI', max(15,self.heading_size.get()-6), 'bold'))
        self.next_title.pack(anchor='w', pady=(0, 8))
        live_wrap = tk.Frame(self.live_pane, bg='#0a0b0f')
        live_wrap.pack(fill='both', expand=True)
        live_wrap.pack_propagate(False)
        next_wrap = tk.Frame(self.next_pane, bg='#0a0b0f')
        next_wrap.pack(fill='both', expand=True)
        next_wrap.pack_propagate(False)
        self.live_preview = tk.Label(live_wrap, bg='#0a0b0f', fg=MUTED)
        self.live_preview.pack(fill='both', expand=True, padx=10, pady=10)
        self.next_preview = tk.Label(next_wrap, bg='#0a0b0f', fg=MUTED)
        self.next_preview.pack(fill='both', expand=True, padx=10, pady=10)
        self.live_preview.bind('<Configure>', self.schedule_previews)
        self.next_preview.bind('<Configure>', self.schedule_previews)
        self.next_preview.bind('<Double-Button-1>', lambda e: self.take_slide())
        self.loaded_frame.bind('<Configure>', self._initial_sash)
        self.navigation = tk.Frame(self.loaded_frame, bg=BG, height=84)
        self.navigation.pack_propagate(False)
        self.navigation.pack(side='bottom', fill='x', pady=(5, 0))
        self.thumbnail_toolbar = tk.Frame(self.loaded_frame, bg=BG, height=48)
        self.thumbnail_toolbar.pack_propagate(False)
        self.thumbnail_container = tk.Frame(self.loaded_frame, bg=PANEL_2, height=118)
        self.thumbnail_container.pack(side='bottom', fill='x', pady=(6, 0))
        self.thumbnail_container.pack_propagate(False)
        self.thumbnail_toolbar.pack(side='bottom', fill='x', pady=(3, 0))
        self.thumbnail_left = RoundedButton(self.thumbnail_container, text='◀',
                                           command=lambda:self.scroll_thumbs(-5),
                                           button_width=58, button_height=66, font_size=17)
        self.thumbnail_left.pack(side='left', padx=(7, 5), pady=13)
        self.thumbnail_right = RoundedButton(self.thumbnail_container, text='▶',
                                            command=lambda:self.scroll_thumbs(5),
                                            button_width=58, button_height=66, font_size=17)
        self.thumbnail_right.pack(side='right', padx=(5, 7), pady=13)
        self.thumb_strip = tk.Frame(self.thumbnail_container, bg=PANEL_2)
        self.thumb_strip.pack(side='left', fill='both', expand=True)
        self.thumb_strip.bind('<Configure>', lambda e:self.schedule_thumbs())
        for wheel_widget in (self.thumb_strip, self.thumbnail_container, self.thumbnail_left, self.thumbnail_right):
            wheel_widget.bind('<MouseWheel>', self.on_thumb_wheel)
            wheel_widget.bind('<Button-4>', self.on_thumb_wheel)
            wheel_widget.bind('<Button-5>', self.on_thumb_wheel)
        self.show_thumbs_btn = RoundedButton(self.thumbnail_toolbar, text='▴  Скрыть миниатюры', command=self.toggle_thumbnails)
        self.show_thumbs_btn.pack(side='right', padx=12, pady=2)
        self.close_overlay = RoundedButton(self.loaded_frame, text='✕',
                                           command=self.confirm_close_pdf,
                                           button_width=44, button_height=39)

    def _initial_sash(self, event=None):
        if not getattr(self, '_sash_set', False):
            try:
                if self.panes.winfo_width() > 450:
                    self.panes.sash_place(0, int(self.panes.winfo_width()*self.preview_ratio), 0)
                    self._sash_set = True
            except tk.TclError:
                pass

    def _is_on_air(self):
        return bool(self.screen_on or (self.worker.thread and self.worker.thread.is_alive()))

    def update_preview_borders(self):
        on_air = self._is_on_air()
        if hasattr(self, 'live_pane'):
            self.live_pane.configure(highlightbackground='#37c878' if on_air else '#c9ceda',
                                     highlightthickness=2 if on_air else 1)
        if hasattr(self, 'next_pane'):
            self.next_pane.configure(highlightbackground='#c9ceda', highlightthickness=1)

    def _draw_slide_progress(self, current, total):
        if not hasattr(self, 'slide_progress'):
            return
        total = max(1, int(total))
        current = max(0, min(int(current), total))
        c = self.slide_progress
        c.delete('all')
        # Wide, readable progress with soft corners; use the actual canvas size.
        width = max(120, int(c.winfo_width())) if c.winfo_width() > 1 else 200
        c.create_rectangle(2, 3, width - 2, 11, fill='#13151c', outline='#5d6170', width=1)
        if current > 0:
            right = 3 + (width - 6) * (current / total)
            c.create_rectangle(3, 4, max(6, right), 10, fill=ACCENT, outline='')

    def show_empty_state(self):
        self.is_empty_state = True
        self.loaded_frame.pack_forget()
        self.nav.place_forget()
        self.file_line.pack(fill='x', padx=20, before=self.center)
        self.empty_frame.pack(fill='both', expand=True)
        self.filename_label.configure(text=self.tr('file_empty'))

    def show_loaded_state(self):
        self.is_empty_state = False
        self.empty_frame.pack_forget()
        self.file_line.pack_forget()
        self.loaded_frame.pack(fill='both', expand=True)
        self.close_overlay.place(relx=1.0, x=-2, y=6, anchor='ne')
        self.nav.place(relx=0.5, rely=0.5, anchor='center')
        self.show_thumbs_btn.configure(text=self.tr('hide_thumbs') if self.show_thumbnails.get() else self.tr('show_thumbs'))
        self.update_preview_borders()
        self.schedule_thumbs()

    @staticmethod
    def _contrasted_icon(filename, size, color):
        from PIL import ImageColor
        image = Image.open(os.path.join(BASE_PATH, 'icons', filename)).convert('RGBA')
        alpha = image.getchannel('A')
        # Treat original icon as an alpha silhouette; preserve transparency.
        out = Image.new('RGBA', image.size, ImageColor.getrgb(color) + (0,))
        out.putalpha(alpha)
        return ImageTk.PhotoImage(out.resize(size, Image.Resampling.LANCZOS))

    def _brand_hover(self, active):
        self._brand_active = active
        if not active:
            self._brand_cycle += 1
            self.brand.set_border('#55556b')
            return
        self._brand_cycle += 1
        token = self._brand_cycle
        colors = ['#9d79eb', '#7d9be8', '#5fc9e5', '#a37ff5']
        def pulse(step=0):
            if token != self._brand_cycle or not self._brand_active:
                return
            self.brand.set_border(colors[step % len(colors)])
            self.root.after(170, lambda: pulse(step + 1))
        pulse()

    def confirm_close_pdf(self):
        if self.doc is None:
            return
        english = self.language.get() == 'ENG'
        title = 'Close presentation' if english else 'Закрытие презентации'
        question = ('Close the PDF? Active NDI streams will show standby screens.' if english else
                    'Закрыть PDF? Активные потоки NDI продолжат работу с заглушками.')
        if messagebox.askyesno(title, question, parent=self.root):
            self.close_pdf()

    def close_pdf(self):
        if self.doc is None:
            return
        self._fade_token += 1
        if self._resize_job is not None:
            self.root.after_cancel(self._resize_job)
            self._resize_job = None
        self.stop_screen()
        self.doc.close()
        self.doc = None
        self._update_ndi_placeholder_if_idle()
        # Keep presenter NDI source alive: switch to its standby frame.
        self.sync_presenter_stream()
        self.pdf_path = ''
        self.thumb_cache.clear()
        self._presenter_slide_cache.clear()
        self.thumb_images.clear()
        self.progress_var.set('— / —')
        self.slide_nav_label.configure(text=self.tr('slide_empty'))
        self._draw_slide_progress(0, 1)
        self.presentation_started_at = None
        self._timer_paused_elapsed = 0.0
        self.live_index = self.selected_index = 0
        self.close_overlay.place_forget()
        self.live_preview.configure(image='', text='')
        self.next_preview.configure(image='', text='')
        self.live_preview_img = None
        self.next_preview_img = None
        self.show_empty_state()

    def _register_pdf_drop(self, widget):
        if not DND_AVAILABLE:
            return
        try:
            widget.drop_target_register(DND_FILES)
            widget.dnd_bind('<<Drop>>', self.on_drop)
        except (tk.TclError, AttributeError):
            pass

    def _enable_drop_on_loaded_view(self):
        # Register both the outer window and visible surfaces when a PDF is open.
        # tkinterdnd2 targets the widget below the pointer, not hidden siblings.
        for widget in (self.root, self.center, self.loaded_frame, self.panes,
                       self.live_pane, self.next_pane, self.live_preview,
                       self.next_preview, self.thumbnail_container,
                       self.thumb_strip, self.thumbnail_toolbar, self.navigation,
                       self.file_line, self.filename_label):
            self._register_pdf_drop(widget)

    def on_drop(self, event):
        raw = getattr(event, 'data', '')
        try:
            entries = self.root.tk.splitlist(raw)
            path = next((entry for entry in entries
                         if entry.lower().endswith('.pdf') and os.path.isfile(entry)), '')
        except (tk.TclError, TypeError):
            path = ''
        if not path:
            path = clean_drop_path(raw)
        if path.lower().endswith('.pdf'):
            self.open_pdf_path(path)
        else:
            messagebox.showwarning('PDF Presenter NDI', 'Перетащите PDF-файл.')

    def open_pdf(self):
        path = filedialog.askopenfilename(title='Выбрать PDF', filetypes=[('PDF файлы', '*.pdf')])
        if path:
            self.open_pdf_path(path)

    def open_pdf_path(self, path):
        if self.doc is not None and os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(self.pdf_path)):
            return
        try:
            doc = fitz.open(path)
            if not doc.page_count:
                raise ValueError('В файле нет страниц')
            if doc.needs_pass:
                raise ValueError('PDF защищён паролем')
        except Exception as exc:
            messagebox.showerror('Ошибка PDF', str(exc))
            return

        if self.doc:
            # Keep an active monitor/NDI session alive while replacing the PDF.
            self._fade_token += 1
            self.doc.close()
        self.doc = doc
        self.thumb_cache.clear()
        self._presenter_slide_cache.clear()
        self.thumbnail_start = 0
        self._thumb_follow_live = True
        self.pdf_path = path
        self.live_index = 0
        self.selected_index = 1 if doc.page_count > 1 else 0
        self.black = False
        self._timer_paused_elapsed = 0.0
        self.presentation_started_at = time.time() if self.timer_enabled.get() else None
        self.filename_label.configure(text=f'{os.path.basename(path)}   •   {doc.page_count} ' + ('pages' if self.language.get() == 'ENG' else 'стр.'))
        self.show_loaded_state()
        self.update_previews()
        self.update_live_outputs()
        self.sync_presenter_stream()
        self.schedule_thumbs()

    def render(self, index, width, height, black=False, ndi_alpha=False, color_target=None):
        if width < 2 or height < 2:
            width, height = 2, 2
        if black:
            return Image.new('RGB', (width, height), 'black')
        if self.doc is None or index is None:
            return Image.new('RGB', (width, height), '#0a0b0f')
        image = image_for_output(self.doc[index], width, height,
                                 transparent_bars=ndi_alpha)
        if ((color_target == 'monitor' and self.color_monitor.get()) or
                (color_target == 'ndi' and self.color_ndi.get()) or
                (color_target == 'presenter' and self.color_presenter.get())):
            image = self._colorize(image)
        return image

    def get_selected_or_next_index(self):
        if self.doc is None:
            return None
        if 0 <= self.selected_index < self.doc.page_count:
            return self.selected_index
        return None

    def move_selection(self, delta):
        """Arrow navigation immediately updates PROGRAM and both active outputs."""
        if self.doc is None:
            return
        new_index = max(0, min(self.doc.page_count - 1, self.live_index + delta))
        if new_index == self.live_index:
            return
        old_index = self.live_index
        self.live_index = new_index
        self.selected_index = min(self.live_index + 1, self.doc.page_count - 1)
        self.black = False
        self._thumb_follow_live = True
        self.update_previews()
        self.update_presenter_frame()
        self.transition_to_slide(old_index)
        self.schedule_thumbs()

    def take_slide(self):
        """Output button sends the currently previewed next page to PROGRAM."""
        if self.doc is None:
            return
        old_index = self.live_index
        self.live_index = self.selected_index
        self.selected_index = min(self.live_index + 1, self.doc.page_count - 1)
        self.black = False
        self._thumb_follow_live = True
        self.update_previews()
        self.update_presenter_frame()
        self.transition_to_slide(old_index)
        self.schedule_thumbs()

    def toggle_black(self):
        if self.doc is None:
            return
        self.black = not self.black
        self.update_previews()
        self.update_live_outputs()

    def schedule_previews(self, event=None):
        """Coalesce resize events so rendering cannot feed a geometry oscillation."""
        if self._resize_job is not None:
            self.root.after_cancel(self._resize_job)
        self._resize_job = self.root.after(130, self.update_previews)

    def _preview_picture(self, index, widget, max_size):
        # Avoid excessive 4K rendering while geometry is being computed.
        w = max(120, min(max_size[0], widget.winfo_width() - 20))
        h = max(90, min(max_size[1], widget.winfo_height() - 20))
        page = self.doc[index]
        ratio = page.rect.width / max(page.rect.height, 1)
        if w / h > ratio:
            w = max(1, int(h * ratio))
        else:
            h = max(1, int(w / ratio))
        return ImageTk.PhotoImage(image_for_output(page, w, h))

    def update_previews(self):
        self._resize_job = None
        if self.doc is None or self.is_empty_state:
            return
        total = self.doc.page_count
        self.progress_var.set(f'{self.live_index + 1} / {total}')
        self.live_title.configure(text=self.tr('current'))
        self.slide_nav_label.configure(text=self.tr('slide_counter').format(current=self.live_index + 1, total=total))
        self._draw_slide_progress(self.live_index + 1, total)
        self.next_title.configure(text=self.tr('next'))
        self.live_preview_img = self._preview_picture(
            self.live_index, self.live_preview, (1400, 850))
        self.live_preview.configure(image=self.live_preview_img, text='')
        if self.live_index == total - 1:
            self.next_preview.configure(image='', text=self.tr('end_presentation'),
                                        fg=ACCENT, font=('Segoe UI', 23, 'bold'),
                                        anchor='center', justify='center')
            self.next_preview_img = None
        else:
            self.next_preview_img = self._preview_picture(
                self.selected_index, self.next_preview, (860, 550))
            self.next_preview.configure(image=self.next_preview_img, text='',
                                        anchor='center', fg=MUTED)

    def transition_to_slide(self, old_index):
        self._fade_token += 1
        token = self._fade_token
        try:
            duration = min(3.0, max(0.1, float(self.transition_duration.get())))
        except (ValueError, tk.TclError):
            duration = 0.5
        if not self.transition_enabled.get() or old_index == self.live_index:
            self.update_live_outputs()
            return
        targets = []
        if self.screen_on and self.broadcast is not None and self.broadcast.winfo_exists():
            w, h = max(16, self.broadcast.winfo_width()), max(16, self.broadcast.winfo_height())
            targets.append(('screen', self.render(old_index,w,h,color_target='monitor'), self.render(self.live_index,w,h,color_target='monitor')))
        if self.worker.thread and self.worker.thread.is_alive():
            _,w,h,_ = self.worker.settings
            targets.append(('ndi', self.render(old_index,w,h, ndi_alpha=self.ndi_alpha_enabled.get(), color_target='ndi'),
                                   self.render(self.live_index,w,h, ndi_alpha=self.ndi_alpha_enabled.get(), color_target='ndi')))
        if not targets:
            return
        start = time.monotonic()
        def tick():
            if token != self._fade_token or self.doc is None:
                return
            alpha = min(1.0, (time.monotonic()-start)/duration)
            for dest, old, new in targets:
                image = Image.blend(old, new, alpha)
                if dest == 'screen' and self.screen_on and self.broadcast is not None:
                    self.screen_image = ImageTk.PhotoImage(image)
                    self.broadcast_label.configure(image=self.screen_image)
                elif dest == 'ndi' and self.worker.thread and self.worker.thread.is_alive():
                    self.worker.update(image)
            if alpha < 1:
                self.root.after(40, tick)
        tick()

    def _validate_fade_duration(self, event=None):
        try:
            raw = float(self.transition_duration.get())
            if not 0.1 <= raw <= 3.0:
                self.transition_duration.set(min(3.0, max(0.1, raw)))
        except (ValueError, tk.TclError):
            self.transition_duration.set(0.5)
        self._save_user_settings()
        if event is not None and getattr(event, 'keysym', '') == 'Return':
            self.root.focus_set()

    def _toggle_transition(self, event=None):
        self.transition_enabled.set(not self.transition_enabled.get())

    def _draw_fade_switch(self):
        if not hasattr(self, 'fade_switch') or not self.fade_switch.winfo_exists():
            return
        c = self.fade_switch
        c.delete('all')
        active = self.transition_enabled.get()
        paint_antialiased_checkbox(c, 2, 9, active, BG, size=22)
        c.create_text(31, 21,
                      text='Smooth transition' if self.language.get() == 'ENG'
                           else 'Плавный переход',
                      anchor='w', fill=ACCENT if active else FG,
                      font=('Segoe UI', 11, 'bold'))

    def toggle_thumbnails(self):
        value = not self.show_thumbnails.get()
        self.show_thumbnails.set(value)
        if value:
            self.thumbnail_container.pack(side='bottom', fill='x', pady=(6, 0), before=self.thumbnail_toolbar)
            self.show_thumbs_btn.configure(text=self.tr('hide_thumbs'))
            self.schedule_thumbs()
        else:
            self.thumbnail_container.pack_forget()
            self.show_thumbs_btn.configure(text=self.tr('show_thumbs'))

    def thumb_capacity(self):
        return max(3, (self.thumb_strip.winfo_width() or 800) // 133)

    def scroll_thumbs(self, offset):
        """Scroll thumbnails independently from the live slide."""
        if self.doc is None:
            return
        capacity = self.thumb_capacity()
        limit = max(0, len(self.doc) - capacity)
        self._thumb_follow_live = False
        self.thumbnail_start = max(0, min(limit, self.thumbnail_start + offset))
        self.schedule_thumbs()

    def on_thumb_wheel(self, event):
        if getattr(event, 'num', None) == 4:
            delta = -1
        elif getattr(event, 'num', None) == 5:
            delta = 1
        else:
            wheel = getattr(event, 'delta', 0)
            delta = -1 if wheel > 0 else (1 if wheel < 0 else 0)
        if delta:
            self.scroll_thumbs(delta * 2)
        return 'break'

    def schedule_thumbs(self):
        if self._thumb_job is not None:
            self.root.after_cancel(self._thumb_job)
        self._thumb_job = self.root.after(100, self.refresh_thumbs)

    def refresh_thumbs(self):
        self._thumb_job = None
        if self.doc is None or not self.show_thumbnails.get() or self.is_empty_state:
            return
        for child in self.thumb_strip.winfo_children():
            child.destroy()
        self.thumb_images.clear()
        capacity = self.thumb_capacity()
        max_start = max(0, len(self.doc) - capacity)
        if self._thumb_follow_live:
            if self.live_index < self.thumbnail_start:
                self.thumbnail_start = self.live_index
            elif self.live_index >= self.thumbnail_start + capacity:
                self.thumbnail_start = self.live_index - capacity + 1
        self.thumbnail_start = max(0, min(max_start, self.thumbnail_start))
        start = self.thumbnail_start
        end = min(len(self.doc), start + capacity)
        for index in range(start, end):
            # Always mark the selected slide: purple before broadcast,
            # green once the screen or NDI output is actually active.
            selected_color = ('#37c878' if self._is_on_air() else ACCENT)
            frame = tk.Frame(self.thumb_strip,
                             bg=selected_color if index == self.live_index else PANEL,
                             padx=3 if index == self.live_index else 2,
                             pady=3 if index == self.live_index else 2)
            frame.pack(side='left', padx=3, pady=5, fill='y')
            if index not in self.thumb_cache:
                self.thumb_cache[index] = ImageTk.PhotoImage(
                    image_for_output(self.doc[index], 116, 65))
            photo = self.thumb_cache[index]
            tile = tk.Label(frame, image=photo, bg='#10131b', cursor='hand2')
            tile.pack()
            label = tk.Label(frame, text=str(index + 1), bg=frame['bg'], fg=FG,
                             font=('Segoe UI', 9))
            label.pack()
            for widget in (frame, tile, label):
                self._register_pdf_drop(widget)
                widget.bind('<Button-1>', lambda e, n=index: self.jump_to_slide(n))
                widget.bind('<MouseWheel>', self.on_thumb_wheel)
                widget.bind('<Button-4>', self.on_thumb_wheel)
                widget.bind('<Button-5>', self.on_thumb_wheel)
        if len(self.thumb_cache) > 90:
            self.thumb_cache = {k:v for k,v in self.thumb_cache.items()
                                if abs(k-self.live_index)<32 or start<=k<end}

    def jump_to_slide(self, index):
        if self.doc is None or index == self.live_index:
            return
        old_index = self.live_index
        self.live_index = index
        self.selected_index = min(index + 1, self.doc.page_count - 1)
        self.black = False
        self._thumb_follow_live = True
        self.update_previews()
        self.update_presenter_frame()
        self.transition_to_slide(old_index)
        self.schedule_thumbs()

    def update_live_outputs(self):
        self._fade_token += 1
        if self.doc is None:
            return
        if self.broadcast is not None:
            self.update_broadcast()
        if self.worker.thread and self.worker.thread.is_alive():
            _, w, h, _ = self.worker.settings
            self.worker.update(self.render(self.live_index, w, h, self.black,
                                                ndi_alpha=self.ndi_alpha_enabled.get(), color_target='ndi'))
        self.update_presenter_frame()

    def refresh_monitors(self, preserve_choice=False):
        previous = self.monitor.get() if preserve_choice else None
        self.monitor_list = get_monitors()
        self.monitor.configure(values=[m[0] for m in self.monitor_list])
        if self.monitor_list:
            choices = [m[0] for m in self.monitor_list]
            self.monitor.current(choices.index(previous) if previous in choices else min(1,len(choices)-1))
            self.monitor_choice.set(self.monitor.get())

    def toggle_screen(self):
        if self.screen_on:
            self.stop_screen()
        else:
            self.start_screen()

    def start_screen(self):
        if not self.doc:
            messagebox.showinfo('PDF', 'Сначала откройте PDF-файл')
            return
        if self.screen_on:
            return
        self.refresh_monitors(preserve_choice=True)
        index = self.monitor.current()
        if index < 0:
            index = 0
        _, left, top, right, bottom = self.monitor_list[index]
        # Windows monitor coordinates are physical pixels and may be NEGATIVE.
        # Tk geometry syntax cannot express negative desktop positions reliably.
        self._output_rect = (left + self.output_offset_x.get(),
                             top + self.output_offset_y.get(),
                             right + self.output_offset_x.get(),
                             bottom + self.output_offset_y.get())
        x, y, r, b = self._output_rect
        self.broadcast = tk.Toplevel(self.root)
        self.broadcast.withdraw()
        self.broadcast.configure(bg='black')
        self.broadcast.overrideredirect(True)
        self.broadcast.geometry(f'{r-x}x{b-y}+0+0')
        self.broadcast.update_idletasks()
        self.broadcast.deiconify()
        try:
            actual = place_output_window_native(self.broadcast, x, y, r-x, b-y)
            print(f'[Monitor output] requested={self._output_rect}, actual={actual}')
            if actual != self._output_rect:
                print('[Monitor output] WARNING: OS adjusted presentation rectangle')
        except (OSError, tk.TclError) as exc:
            self.broadcast.destroy()
            self.broadcast = None
            messagebox.showerror('PDF Presenter NDI',
                                 f'Не удалось разместить окно на выбранном мониторе:\n{exc}',
                                 parent=self.root)
            return
        self.broadcast_label = tk.Label(self.broadcast, bg='black', borderwidth=0, highlightthickness=0)
        self.broadcast_label.pack(fill='both', expand=True)
        self.broadcast.bind('<Escape>', lambda e: self.stop_screen())
        self.broadcast.bind('<Right>', lambda e: self.move_selection(1))
        self.broadcast.bind('<Next>', lambda e: self.move_selection(1))
        self.broadcast.bind('<Prior>', lambda e: self.move_selection(-1))
        self.broadcast.bind('<Left>', lambda e: self.move_selection(-1))
        self.broadcast.bind('<space>', lambda e: self.take_slide())
        self.broadcast.bind('<Return>', lambda e: self.take_slide())
        self.broadcast.bind('b', lambda e: self.toggle_black())
        self.broadcast.protocol('WM_DELETE_WINDOW', self.stop_screen)
        self.screen_on = True
        self.screen_status.configure(text=self.tr('screen_active'), fg='#62e0ae')
        self.screen_button.configure(text=self.tr('screen_stop'), active=True)
        self.update_preview_borders()
        self.schedule_thumbs()
        self.update_broadcast()
        self.root.focus_force()
        # Tk may reapply the initial (+0+0) geometry after mapping on some DPI setups.
        self.root.after(150, self._enforce_output_position)

    def _enforce_output_position(self):
        if not self.screen_on or not self.broadcast or not self.broadcast.winfo_exists():
            return
        if os.name == 'nt':
            x, y, r, b = self._output_rect
            try:
                actual = place_output_window_native(self.broadcast, x, y, r-x, b-y)
                if actual != self._output_rect:
                    print('[Monitor output] rectangle mismatch:', actual, self._output_rect)
            except (OSError, tk.TclError) as exc:
                print('[Monitor output] native positioning failed:', exc)

    def update_broadcast(self):
        if not self.screen_on or not self.broadcast or not self.broadcast.winfo_exists() or not self.doc:
            return
        # Keep rendering in the target monitor's physical pixel resolution,
        # rather than Tk's logical widget size (which can differ at 125/150% DPI).
        x, y, r, b = self._output_rect
        w, h = r-x, b-y
        im = self.render(self.live_index, w, h, self.black, color_target='monitor')
        self.screen_image = ImageTk.PhotoImage(im)
        self.broadcast_label.configure(image=self.screen_image)

    def stop_screen(self):
        if self.broadcast:
            try:
                self.broadcast.destroy()
            except tk.TclError:
                pass
        self.broadcast = None
        self.broadcast_label = None
        self.screen_on = False
        if hasattr(self, 'screen_status'):
            self.screen_status.configure(text=self.tr('screen_inactive'), fg=MUTED)
            self.screen_button.configure(text=self.tr('screen_start'), active=False)
            self.update_preview_borders()
            self.schedule_thumbs()

    def update_ndi_summary(self):
        detail = f'{self.ndi_res_setting.get()}  ·  {self.ndi_fps.get()} fps'
        if self.presenter_enabled.get():
            detail += '  + Presenter' if self.language.get() == 'ENG' else '  + Докладчик'
        self.ndi_summary.set(detail)

    TRANSLATIONS = {
        'clock': ('Текущее время', 'Current time'),
        'timer': ('Таймер', 'Timer'),
        'current': ('Текущий', 'Current'),
        'next': ('Следующий', 'Next'),
        'no_next': ('Следующий — нет', 'Next — none'),
        'hide_thumbs': ('▴  Скрыть миниатюры', '▴  Hide thumbnails'),
        'show_thumbs': ('▾  Показать миниатюры', '▾  Show thumbnails'),
        'slide_counter': ('Слайд {current} из {total}', 'Slide {current} of {total}'),
        'slide_empty': ('Слайд — / —', 'Slide — / —'),
        'end_presentation': ('Конец презентации', 'End of presentation'),
        'file_empty': ('PDF не загружен', 'No PDF loaded'),
        'drop_heading': ('Перетащите PDF сюда\n\nили кликните для выбора файла',
                         'Drop PDF here\n\nor click to browse'),
        'drop_hint': ('Поддерживается drag & drop и обычное открытие PDF.',
                       'Supports drag and drop, or browse for a PDF.'),
        'screen_start': ('Запустить демонстрацию на экран', 'Start screen presentation'),
        'screen_stop': ('Остановить демонстрацию', 'Stop screen presentation'),
        'screen_active': ('● Монитор активен', '● Screen active'),
        'screen_inactive': ('● Выключен', '● Off'),
        'ndi_active': ('● NDI активен', '● NDI active'),
        'ndi_inactive': ('● NDI выключен', '● NDI off'),
        'ndi_error': ('● Ошибка NDI', '● NDI error'),
        'ndi_start': ('Старт NDI', 'Start NDI'),
        'ndi_stop': ('Стоп NDI', 'Stop NDI'),
        'ndi_connect': ('Подключение…', 'Connecting…'),
        'ndi_settings': ('Настройки NDI', 'NDI settings'),
        'monitor_heading': ('МОНИТОР', 'MONITOR'),
        'ndi_heading': ('СЕТЕВОЙ ВЫВОД NDI', 'NDI NETWORK OUTPUT'),
    }

    UI_TRANSLATIONS = {
        'PDF не загружен': 'No PDF loaded',
        'МОНИТОР': 'MONITOR',
        'СЕТЕВОЙ ВЫВОД NDI': 'NDI NETWORK OUTPUT',
        'Обновить': 'Refresh',
        'Запустить демонстрацию на экран': 'Start monitor presentation',
        'Остановить демонстрацию': 'Stop presentation',
        'Остановить монитор': 'Stop monitor',
        'Настройки NDI': 'NDI settings',
        'Старт NDI': 'Start NDI',
        'Стоп NDI': 'Stop NDI',
        '● Выключен': '● Off',
        '● Включен': '● On',
        '● NDI выключен': '● NDI off',
        '● NDI активен': '● NDI active',
        'ВРЕМЯ ПРЕЗЕНТАЦИИ': 'PRESENTATION TIME',
        'ПРЕДПРОСМОТР': 'PREVIEW',
        'Перетащите PDF сюда': 'Drop PDF here',
        'или кликните для выбора файла': 'or click to browse',
        'Конец презентации': 'End of presentation',
        'НАСТРОЙКИ ПРЕЗЕНТАЦИИ': 'PRESENTATION SETTINGS',
        'ПЛАВНЫЙ ПЕРЕХОД МЕЖДУ СЛАЙДАМИ': 'SLIDE TRANSITION',
        'Плавный переход': 'Smooth transition',
        'Включить': 'Enable',
        'Длительность (сек)': 'Duration (sec)',
        'ВЫВОД ПРЕЗЕНТАЦИИ': 'PRESENTATION OUTPUT',
        'Монитор': 'Monitor',
        'ИНТЕРФЕЙС': 'INTERFACE',
        'Размер заголовка': 'Heading size',
        'Имя источника': 'Source name',
        'Разрешение': 'Resolution',
        'Кадров в секунду': 'Frame rate',
        'Сохранить и закрыть': 'Save and close',
        'Настройки NDI действуют после перезапуска NDI.': 'NDI settings apply after restarting NDI.',
    }

    def tr(self, key):
        pair = self.TRANSLATIONS.get(key)
        return pair[0 if self.language.get() == 'RU' else 1] if pair else key

    def _paint_timer_switch(self):
        """Draw our own checkbox, matching other dark purple controls."""
        c = self.timer_switch
        c.delete('all')
        selected = self.timer_enabled.get()
        paint_antialiased_checkbox(c, 4, 9, selected, BG, size=22)
        c.create_text(34, 21, text=self.tr('timer'), anchor='w', fill=FG,
                      font=('Segoe UI', 11))

    def toggle_timer(self, event=None):
        enabled = not self.timer_enabled.get()
        if not enabled and self.presentation_started_at is not None:
            self._timer_paused_elapsed = max(0, time.time() - self.presentation_started_at)
            self.presentation_started_at = None
        elif enabled and self.doc is not None:
            self.presentation_started_at = time.time() - self._timer_paused_elapsed
        self.timer_enabled.set(enabled)
        self._paint_timer_switch()
        if enabled:
            self.elapsed_label.pack(side='right', padx=(12, 8), pady=(8, 0))
        else:
            self.elapsed_label.pack_forget()
        self.update_presenter_frame()

    def toggle_language(self):
        self.apply_language('ENG' if self.language.get() == 'RU' else 'RU')

    def apply_language(self, new):
        """Refresh every visible piece of main-window UI, including custom buttons."""
        if new not in ('RU', 'ENG'):
            return
        self.language.set(new)
        self.lang_button.configure(text=new)
        self._paint_timer_switch()
        self.monitor_heading_label.configure(text=self.tr('monitor_heading'))
        self.ndi_heading_label.configure(text=self.tr('ndi_heading'))
        self.drop_label.configure(text=self.tr('drop_heading'))
        self.empty_hint.configure(text=self.tr('drop_hint'))
        if self.doc is None:
            self.filename_label.configure(text=self.tr('file_empty'))
            self.slide_nav_label.configure(text=self.tr('slide_empty'))
        else:
            self.filename_label.configure(
                text=f'{os.path.basename(self.pdf_path)}   •   {len(self.doc)} '
                     + ('pages' if new == 'ENG' else 'стр.'))
            self.update_previews()
        self.screen_button.configure(text=self.tr('screen_stop' if self.screen_on else 'screen_start'))
        self.screen_status.configure(text=self.tr('screen_active' if self.screen_on else 'screen_inactive'))
        worker_running = bool(self.worker.thread and self.worker.thread.is_alive())
        status = self.ndi_status.get()
        if status.startswith('Ошибка NDI'):
            self.ndi_dot.configure(text=self.tr('ndi_error'))
        elif status.startswith('NDI работает'):
            self.ndi_dot.configure(text=self.tr('ndi_active'))
        else:
            self.ndi_dot.configure(text=self.tr('ndi_inactive'))
        self.ndi_button.configure(text=self.tr('ndi_stop' if worker_running else 'ndi_start'))
        self.show_thumbs_btn.configure(
            text=self.tr('hide_thumbs') if self.show_thumbnails.get() else self.tr('show_thumbs'))
        self._draw_fade_switch()
        self._sync_background_controls()
        if hasattr(self, 'fade_duration_control'):
            self.fade_duration_control.suffix = 's' if self.language.get() == 'ENG' else 'с'
            self.fade_duration_control._draw()
        self.update_ndi_summary()
        self.update_presenter_frame()
        self.update_clock_labels()

    def center_dialog(self, dialog, width, height):
        """Center a dialog on the primary display."""
        dialog.update_idletasks()
        x = max(0, (dialog.winfo_screenwidth() - width) // 2)
        y = max(0, (dialog.winfo_screenheight() - height) // 2)
        dialog.geometry(f'{width}x{height}+{x}+{y}')

    def show_about(self):
        """Compact two-column dialog: all content visible without a scrollbar."""
        en = self.language.get() == 'ENG'
        dialog = tk.Toplevel(self.root)
        dialog.title('About PDF Presenter / NDI' if en else 'О программе PDF Presenter / NDI')
        dialog.configure(bg=BG)
        dialog.transient(self.root)

        # The main window uses Segoe UI; keep every part compact and predictable.
        canvas = tk.Frame(dialog, bg=BG)
        canvas.pack(fill='both', expand=True, padx=24, pady=(17, 12))

        header = tk.Frame(canvas, bg=BG)
        header.pack(fill='x')
        try:
            logo = Image.open(os.path.join(BASE_PATH, 'icons', 'app_icon.png')).convert('RGBA')
            logo.thumbnail((50, 50), Image.Resampling.LANCZOS)
            dialog.about_icon = ImageTk.PhotoImage(logo)
            tk.Label(header, image=dialog.about_icon, bg=BG).pack(
                side='left', padx=(0, 12))
        except (OSError, ValueError, tk.TclError):
            pass

        brand = tk.Frame(header, bg=BG)
        brand.pack(side='left', anchor='center')
        tk.Label(brand, text='PDF PRESENTER', bg=BG, fg=ACCENT,
                 font=('Segoe UI', 20, 'bold')).pack(side='left')
        tk.Label(brand, text=' / NDI', bg=BG, fg=FG,
                 font=('Segoe UI', 20, 'bold')).pack(side='left')
        tk.Label(header, text='v0.6.11', bg=BG, fg=ACCENT,
                 font=('Segoe UI', 12, 'bold')).pack(side='right')

        tk.Frame(canvas, bg='#545968', height=1).pack(
            fill='x', pady=(13, 12))

        columns = tk.Frame(canvas, bg=BG)
        columns.pack(fill='both', expand=True)
        columns.grid_columnconfigure(0, weight=5, uniform='aboutcol')
        columns.grid_columnconfigure(1, weight=3, uniform='aboutcol')
        left = tk.Frame(columns, bg=BG)
        left.grid(row=0, column=0, sticky='nwe', padx=(0, 23))
        right = tk.Frame(columns, bg=BG)
        right.grid(row=0, column=1, sticky='nwe', padx=(10, 0))

        def section(parent, label):
            tk.Label(parent, text=label, bg=BG, fg=ACCENT,
                     font=('Segoe UI', 12, 'bold'), anchor='w').pack(
                         anchor='w', pady=(14, 6))

        def paragraph(parent, value, size=11, color=FG, fixed_lines=False):
            label = tk.Label(parent, text=value, bg=BG, fg=color,
                             font=('Segoe UI', size), justify='left', anchor='nw',
                             wraplength=0 if fixed_lines else (430 if parent is left else 225))
            label.pack(fill='x', anchor='w')
            # Explicit line breaks must stay intact; do not rewrap them on resize.
            if not fixed_lines:
                label.bind('<Configure>', lambda event, widget=label:
                           widget.configure(wraplength=max(160, event.width - 4)))
            return label

        paragraph(left,
                  'Present PDF slides on an external display and stream them via NDI.'
                  if en else
                  'Демонстрация PDF на внешнем экране и передача\nизображения по сети NDI.',
                  fixed_lines=not en)

        section(left, 'SHORTCUTS' if en else 'ГОРЯЧИЕ КЛАВИШИ')
        shortcuts = [
            ('← / PageUp', 'Previous slide' if en else 'Предыдущий слайд'),
            ('→ / PageDown', 'Next slide' if en else 'Следующий слайд'),
            ('Ctrl+O', 'Open PDF' if en else 'Открыть PDF'),
            ('F5', 'Output to display' if en else 'Вывод на экран'),
        ]
        shortcut_grid = tk.Frame(left, bg=BG)
        shortcut_grid.pack(fill='x', padx=(4, 0))
        shortcut_grid.grid_columnconfigure(0, minsize=134)
        shortcut_grid.grid_columnconfigure(1, weight=1)
        for idx, (shortcut, description) in enumerate(shortcuts):
            tk.Label(shortcut_grid, text=shortcut, bg=BG, fg='#d4c4ff',
                     font=('Segoe UI', 11, 'bold'), anchor='e').grid(
                         row=idx, column=0, sticky='e', pady=3, padx=(0, 20))
            tk.Label(shortcut_grid, text=description, bg=BG, fg=FG,
                     font=('Segoe UI', 11), anchor='w').grid(
                         row=idx, column=1, sticky='w', pady=3)

        section(left, 'TECHNOLOGIES & LICENSES' if en else 'ТЕХНОЛОГИИ И ЛИЦЕНЗИИ')
        paragraph(left, 'Python · Tkinter · Pillow · PyMuPDF · tkinterdnd2 · '
                  'NDIForPython ·\nPyInstaller', size=10, fixed_lines=True)
        paragraph(left, 'Adwaita icons.' if en else 'Иконки Adwaita.',
                  size=10, color=MUTED, fixed_lines=True)

        section(right, 'SUPPORT THE PROJECT' if en else 'ПОДДЕРЖАТЬ ПРОЕКТ')
        paragraph(right,
                  'If you find this app useful,\nyou can support its development.'
                  if en else
                  'Если программа оказалась полезной,\nвы можете поддержать её развитие.',
                  size=11, fixed_lines=True)
        # User QR is included in the EXE; an external donation/qr.png can override it.
        donation_candidates = [
            os.path.join(os.path.dirname(os.path.abspath(
                sys.executable if getattr(sys, 'frozen', False) else __file__)),
                'donation', 'qr.png'),
            os.path.join(BASE_PATH, 'donation', 'qr.png'),
        ]
        donation_path = next(
            (path for path in donation_candidates if os.path.isfile(path)), None)
        if donation_path:
            try:
                qr = Image.open(donation_path).convert('RGB')
                qr = qr.resize((230, 230), Image.Resampling.NEAREST)
                dialog.donation_photo = ImageTk.PhotoImage(qr)
                tk.Label(right, image=dialog.donation_photo, bg=BG).pack(
                    anchor='w', pady=(12, 0))
            except (OSError, ValueError, tk.TclError):
                paragraph(right, 'QR code could not be loaded.' if en else
                          'Не удалось загрузить QR-код.', size=10)
        else:
            paragraph(right, 'QR code unavailable.' if en else
                      'QR-код не найден.', size=10)

        footer = tk.Frame(canvas, bg=BG)
        footer.pack(fill='x', pady=(14, 0))
        tk.Frame(footer, bg='#545968', height=1).pack(fill='x', pady=(0, 10))
        footer_row = tk.Frame(footer, bg=BG)
        footer_row.pack(fill='x')
        author = tk.Frame(footer_row, bg=BG)
        author.pack(side='left', anchor='sw')
        tk.Label(author, text='generated by', bg=BG, fg=MUTED,
                 font=('Segoe UI', 9)).pack(side='left')

        # Draw the Telegram paper plane in a compact accent-colored badge.
        telegram_icon = tk.Canvas(author, width=17, height=17,
                                  bg=BG, highlightthickness=0, bd=0,
                                  cursor='hand2')
        telegram_icon.pack(side='left', padx=(7, 4))
        telegram_icon.create_oval(1, 1, 16, 16, fill='#269bd7', outline='')
        telegram_icon.create_polygon(3.6, 8.0, 13.7, 4.1, 11.2, 13.0,
                                     8.1, 10.2, 6.5, 12.3, 6.8, 9.1,
                                     fill='white', outline='')
        telegram_icon.create_line(6.8, 9.1, 12.8, 5.1,
                                  fill='#269bd7', width=0.9)

        telegram_link = tk.Label(author, text='VJ Ostrov', bg=BG,
                                 fg='#a9ccff', cursor='hand2',
                                 font=('Segoe UI', 9, 'underline'))
        telegram_link.pack(side='left')

        def open_telegram(event=None):
            webbrowser.open('https://t.me/vj_Ostrov', new=2)

        telegram_icon.bind('<Button-1>', open_telegram)
        telegram_link.bind('<Button-1>', open_telegram)
        telegram_icon.bind('<Enter>', lambda event: telegram_link.config(fg='#d1e5ff'))
        telegram_icon.bind('<Leave>', lambda event: telegram_link.config(fg='#a9ccff'))
        telegram_link.bind('<Enter>', lambda event: telegram_link.config(fg='#d1e5ff'))
        telegram_link.bind('<Leave>', lambda event: telegram_link.config(fg='#a9ccff'))
        RoundedButton(footer_row, text='Close' if en else 'Закрыть',
                      command=dialog.destroy,
                      button_width=130, button_height=39).pack(side='right')

        # Size from actual requested widget heights. No scrollbars or hidden text.
        dialog.update_idletasks()
        required_w = max(820, canvas.winfo_reqwidth() + 48)
        required_h = canvas.winfo_reqheight() + 25
        screen_w = dialog.winfo_screenwidth()
        screen_h = dialog.winfo_screenheight()
        width = min(required_w, max(600, screen_w - 60))
        height = min(max(480, required_h), max(400, screen_h - 90))
        self.center_dialog(dialog, width, height)
        dialog.minsize(min(width, 700), min(height, 440))
        dialog.grab_set()

    def open_ndi_settings(self):
        self.open_unified_settings('ndi')

    def open_settings(self):
        self.open_unified_settings(self._settings_last_section)

    def open_unified_settings(self, initial='ndi'):
        """One non-modal-page settings workspace; edits are staged until Apply."""
        en = self.language.get() == 'ENG'
        tr = lambda ru, eng: eng if en else ru
        dialog = tk.Toplevel(self.root)
        dialog.title(tr('Настройки PDF Presenter / NDI', 'PDF Presenter / NDI Settings'))
        dialog.configure(bg=PANEL)
        dialog.transient(self.root)
        self.center_dialog(dialog, 1090, 720)
        dialog.minsize(1040, 680)
        # Non-modal: the main window stays interactive while settings are open.
        # A presentation clicker works even when this dialog has keyboard focus.
        previous_settings = getattr(self, '_settings_dialog', None)
        if previous_settings is not None and previous_settings.winfo_exists():
            previous_settings.lift()
            previous_settings.focus_set()
            dialog.destroy()
            return
        self._settings_dialog = dialog
        def navigate_while_settings_open(event, direction):
            focus = dialog.focus_get()
            if isinstance(focus, (tk.Entry, tk.Text, ttk.Entry, ttk.Combobox)):
                # Do not steal arrow keys from editable fields.
                if event.keysym in ('Left', 'Right'):
                    return None
            self.move_selection(direction)
            return 'break'
        for keysym, delta in (('Next',1), ('Prior',-1), ('Right',1), ('Left',-1)):
            dialog.bind('<'+keysym+'>',
                        lambda event, move=delta: navigate_while_settings_open(event, move))

        v = {
            'duration': tk.DoubleVar(value=self.transition_duration.get()),
            'background_enabled': tk.BooleanVar(value=self.background_enabled.get()),
            'background_mode': tk.StringVar(value=self.background_mode.get()),
            'background_device': tk.StringVar(value=self.background_device.get()),
            'monitor': tk.StringVar(value=self.monitor_choice.get()),
            'offset_x': tk.StringVar(value=str(self.output_offset_x.get())),
            'offset_y': tk.StringVar(value=str(self.output_offset_y.get())),
            'ndi_name': tk.StringVar(value=self.ndi_name_setting.get()),
            'ndi_res': tk.StringVar(value=self.ndi_res_setting.get()),
            'presenter': tk.BooleanVar(value=self.presenter_enabled.get()),
            'alpha': tk.BooleanVar(value=self.ndi_alpha_enabled.get()),
            'placeholder': tk.StringVar(value=self.ndi_placeholder_path.get()),
            'mode': tk.StringVar(value=self.ndi_send_mode.get()),
            'fps': tk.IntVar(value=self.ndi_fps.get()),
            'cache': tk.BooleanVar(value=self.ndi_cache_enabled.get()),
            'color_enabled': tk.BooleanVar(value=any((self.color_monitor.get(), self.color_ndi.get(), self.color_presenter.get()))),
            'color_monitor': tk.BooleanVar(value=self.color_monitor.get()),
            'color_ndi': tk.BooleanVar(value=self.color_ndi.get()),
            'color_presenter': tk.BooleanVar(value=self.color_presenter.get()),
            'gamma': tk.DoubleVar(value=self.color_gamma.get()),
            'black': tk.IntVar(value=self.color_black.get()),
            'white': tk.IntVar(value=self.color_white.get()),
        }
        # Color edits are staged, but previewed live on active outputs.
        # Cancel/X restores the original values; only Apply persists to settings.json.
        original_color = (
            self.color_gamma.get(), self.color_black.get(), self.color_white.get(),
            self.color_monitor.get(), self.color_ndi.get(), self.color_presenter.get())
        live_preview = {'job': None, 'committed': False, 'last': None}
        color_keys = ('color_enabled', 'color_monitor', 'color_ndi',
                      'color_presenter', 'gamma', 'black', 'white')

        def preview_values():
            return (round(float(v['gamma'].get()), 2), int(v['black'].get()),
                    int(v['white'].get()),
                    bool(v['color_enabled'].get() and v['color_monitor'].get()),
                    bool(v['color_enabled'].get() and v['color_ndi'].get()),
                    bool(v['color_enabled'].get() and v['color_presenter'].get()))

        def install_color(values):
            gamma, black, white, monitor, ndi, presenter = values
            self.color_gamma.set(gamma)
            self.color_black.set(black)
            self.color_white.set(white)
            self.color_monitor.set(monitor)
            self.color_ndi.set(ndi)
            self.color_presenter.set(presenter)
            self.refresh_color_outputs()

        def run_live_preview():
            live_preview['job'] = None
            if not dialog.winfo_exists() or live_preview['committed']:
                return
            try:
                values = preview_values()
                if not (0.5 <= values[0] <= 2.0 and 0 <= values[1] <= 64
                        and 192 <= values[2] <= 255 and values[1] < values[2]):
                    return
                if values != live_preview['last']:
                    live_preview['last'] = values
                    install_color(values)
            except (ValueError, tk.TclError):
                pass

        def queue_live_preview(*_):
            if not dialog.winfo_exists() or live_preview['committed']:
                return
            if live_preview['job'] is not None:
                dialog.after_cancel(live_preview['job'])
            live_preview['job'] = dialog.after(85, run_live_preview)

        live_color_traces = []
        for color_key in color_keys:
            token = v[color_key].trace_add('write', queue_live_preview)
            live_color_traces.append((v[color_key], token))

        def clear_color_traces():
            while live_color_traces:
                variable, token = live_color_traces.pop()
                try:
                    variable.trace_remove('write', token)
                except tk.TclError:
                    pass

        def cancel_settings():
            clear_page_traces()
            clear_color_traces()
            if live_preview['job'] is not None:
                dialog.after_cancel(live_preview['job'])
                live_preview['job'] = None
            if not live_preview['committed'] and live_preview['last'] is not None:
                install_color(original_color)
            self._settings_dialog = None
            self._background_controls.learn = False
            self._background_learn_callback = None
            dialog.destroy()

        dialog.protocol('WM_DELETE_WINDOW', cancel_settings)
        dialog.bind('<Escape>', lambda _event: cancel_settings())

        # Tk variable traces outlive widgets: a trace attached to a settings
        # variable remains registered even after its tab content is destroyed.
        # Unregister page observers before rebuilding a tab (or closing the
        # dialog) so callbacks can never configure dead Tk widgets.
        page_traces = []
        def page_trace(variable, callback):
            token = variable.trace_add('write', callback)
            page_traces.append((variable, token))
            return token

        def clear_page_traces():
            while page_traces:
                variable, token = page_traces.pop()
                try:
                    variable.trace_remove('write', token)
                except tk.TclError:
                    pass

        dialog._staged_settings = v  # dialog-scoped settings for diagnostics / GUI tests
        pages = [
            ('presentation', tr('Презентация','Presentation')),
            ('monitor', tr('Монитор','Monitor')),
            ('ndi', 'NDI'),
            ('performance', tr('Производительность','Performance')),
            ('color', tr('Цветокоррекция','Color correction')),
        ]
        workspace=tk.Frame(dialog,bg=PANEL)
        workspace.pack(fill='both',expand=True)
        sidebar=tk.Frame(workspace,bg='#171920',width=320)
        sidebar.pack(side='left',fill='y')
        sidebar.pack_propagate(False)
        tk.Label(sidebar,text='PDF PRESENTER / NDI',bg='#171920',fg=ACCENT,
                 font=('Segoe UI',10,'bold')).pack(anchor='w',padx=17,pady=(25,22))
        right=tk.Frame(workspace,bg=PANEL)
        right.pack(side='left',fill='both',expand=True)
        head=tk.Frame(right,bg=PANEL)
        head.pack(fill='x',padx=26,pady=(21,8))
        heading=tk.Label(head,bg=PANEL,fg=ACCENT,font=('Segoe UI',18,'bold'))
        heading.pack(side='left')
        border=tk.Frame(right,bg='#444858',height=1)
        border.pack(fill='x',padx=26,pady=(3,8))
        area=tk.Frame(right,bg=PANEL)
        area.pack(fill='both',expand=True,padx=26,pady=(3,0))
        bottom=tk.Frame(right,bg=PANEL)
        bottom.pack(fill='x',padx=26,pady=(8,18))
        state={'active':None,'buttons':{}}
        FONT=('Segoe UI',11)

        def title(parent,text):
            tk.Label(parent,text=text,bg=PANEL,fg=ACCENT,
                     font=('Segoe UI',12,'bold')).pack(anchor='w',pady=(15,8))
        def group(parent, caption, pady=(7, 7)):
            # A neutral outline separates related settings without boxing every control.
            outer = tk.Frame(parent, bg=PANEL, bd=0)
            outer.pack(fill='x', pady=pady)
            # Canvas behind the controls gives each section a genuinely rounded border.
            border_canvas = tk.Canvas(outer, bg=PANEL, highlightthickness=0, bd=0)
            border_canvas.place(x=0, y=0, relwidth=1, relheight=1)
            def draw_group_border(event):
                border_canvas.delete('all')
                w, h = event.width, event.height
                if w > 20 and h > 20:
                    StyledDropdown._round_rect(border_canvas, 1, 1, w-2, h-2,
                                               10, PANEL, '#4b4e60')
            outer.bind('<Configure>', draw_group_border)
            content = tk.Frame(outer, bg=PANEL)
            content.pack(fill='both', expand=True, padx=14, pady=(9, 12))
            tk.Label(content, text=caption, bg=PANEL, fg=ACCENT,
                     font=('Segoe UI', 11, 'bold')).pack(anchor='w', pady=(0, 5))
            return content

        def label(parent,text,muted=False,wrap=570):
            return tk.Label(parent,text=text,bg=PANEL,fg=MUTED if muted else FG,
                            font=('Segoe UI',10 if muted else 11),justify='left',
                            anchor='w',wraplength=wrap)
        def _enabled_value(source):
            if source is None:
                return True
            if callable(source):
                return bool(source())
            try:
                return bool(source.get())
            except Exception:
                return bool(source)
        def _set_label_enabled(widget, enabled, muted=False):
            if widget.winfo_exists():
                widget.configure(fg=(MUTED if muted else FG) if enabled else '#777c8b')
        def form_row(parent,caption):
            row=tk.Frame(parent,bg=PANEL)
            row.pack(fill='x',pady=5)
            tk.Label(row,text=caption,bg=PANEL,fg=FG,font=FONT,width=21,
                     anchor='w').pack(side='left')
            return row
        def entry(parent,var,width=40):
            widget=tk.Entry(parent,textvariable=var,font=FONT,bg='#101014',fg=FG,
                            insertbackground=FG,relief='flat',highlightthickness=1,
                            highlightbackground='#55545a',highlightcolor=ACCENT,width=width)
            widget.pack(side='left',fill='x',expand=True,ipady=10)
            return widget
        def checkbox(parent,caption,var,enabled_var=None):
            row=tk.Frame(parent,bg=PANEL)
            row.pack(anchor='w',fill='x',pady=3)
            canvas=tk.Canvas(row,width=26,height=26,bg=PANEL,
                             highlightthickness=0,cursor='hand2')
            canvas.pack(side='left',padx=(0,8))
            text=label(row,caption)
            text.configure(cursor='hand2')
            text.pack(side='left')
            def paint(*_):
                enabled = _enabled_value(enabled_var)
                if canvas.winfo_exists():
                    canvas.delete('all')
                    if enabled:
                        paint_antialiased_checkbox(canvas,2,2,bool(var.get()),PANEL)
                    else:
                        fill = '#262933' if bool(var.get()) else '#14161c'
                        border = '#5b5f70' if bool(var.get()) else '#434855'
                        canvas.create_round_rect = None
                        StyledDropdown._round_rect(canvas, 2, 2, 24, 24, 5, fill, border)
                        if bool(var.get()):
                            canvas.create_line(8,14,11,17,18,10, fill='#8e93a4', width=2.5,
                                               capstyle='round', joinstyle='round')
                _set_label_enabled(text, enabled)
                canvas.configure(cursor='hand2' if enabled else 'arrow')
                text.configure(cursor='hand2' if enabled else 'arrow')
            def toggle(event=None):
                if not _enabled_value(enabled_var):
                    return
                var.set(not var.get())
            canvas.bind('<Button-1>',toggle)
            text.bind('<Button-1>',toggle)
            page_trace(var, paint)
            if hasattr(enabled_var, 'trace_add'):
                page_trace(enabled_var, paint)
            paint()
            row._refresh_enabled = paint
            return row
        def dropdown(parent,variable,choices,width=335):
            w=StyledDropdown(parent,values=choices,textvariable=variable,
                             font_size=11,width=width)
            w.pack(side='left',fill='x',expand=True)
            return w
        def number_entry(parent,var,width=8):
            w=tk.Entry(parent,textvariable=var,width=width,font=FONT,
                       bg='#101014',fg=FG,insertbackground=FG,justify='center',
                       highlightthickness=1,highlightbackground='#55545a',
                       highlightcolor=ACCENT,relief='flat')
            w.pack(side='left',ipady=8,padx=(0,16))
            return w
        def slider(parent,caption,var,minimum,maximum,step,fmt,enabled_var=None):
            container=tk.Frame(parent,bg=PANEL)
            container.pack(fill='x',pady=(5,2))
            line=tk.Frame(container,bg=PANEL)
            line.pack(fill='x')
            cap=label(line,caption)
            cap.pack(side='left')
            value=tk.Label(line,bg=PANEL,fg=FG,font=('Segoe UI',11,'bold'),width=7,anchor='e')
            value.pack(side='right')
            track=tk.Canvas(container,bg=PANEL,height=28,width=240,highlightthickness=0,
                            cursor='hand2')
            track.pack(fill='x',pady=(2,0))
            def draw(*_):
                if not track.winfo_exists():return
                enabled = _enabled_value(enabled_var)
                width=max(100,track.winfo_width())
                x0,x1=10,width-10
                try:val=float(var.get())
                except (ValueError,tk.TclError):val=minimum
                val=max(minimum,min(maximum,val))
                percent=(val-minimum)/(maximum-minimum)
                pos=x0+(x1-x0)*percent
                track.delete('all')
                track.create_line(x0,14,x1,14,fill='#333743' if enabled else '#2b2f3a',width=7,capstyle='round')
                track.create_line(x0,14,pos,14,fill=ACCENT if enabled else '#666b7a',width=7,capstyle='round')
                track.create_oval(pos-9,5,pos+9,23,fill='#ece8f8' if enabled else '#979ba8',outline=ACCENT if enabled else '#666b7a',width=2)
                value.configure(text=fmt(val), fg=FG if enabled else '#7c8190')
                _set_label_enabled(cap, enabled)
                track.configure(cursor='hand2' if enabled else 'arrow')
            def set_from_event(event):
                if not _enabled_value(enabled_var):
                    return
                width=max(100,track.winfo_width())
                fraction=max(0,min(1,(event.x-10)/(width-20)))
                result=minimum+(maximum-minimum)*fraction
                var.set(round(result/step)*step if step != 1 else round(result))
            track.bind('<Configure>',draw)
            track.bind('<Button-1>',set_from_event)
            track.bind('<B1-Motion>',set_from_event)
            page_trace(var, draw)
            if hasattr(enabled_var, 'trace_add'):
                page_trace(enabled_var, draw)
            draw()
            container._refresh_enabled = draw
            return container
        def radio(parent,caption,variable,choice,enabled_var=None):
            row=tk.Frame(parent,bg=PANEL)
            row.pack(fill='x',pady=(8,4))
            c=tk.Canvas(row,bg=PANEL,width=27,height=25,
                        highlightthickness=0,cursor='hand2')
            c.pack(side='left',padx=(0,8))
            t=label(row,caption)
            t.pack(side='left')
            def paint(*_):
                if not c.winfo_exists():return
                enabled = _enabled_value(enabled_var)
                c.delete('all')
                chosen=variable.get()==choice
                outline=(ACCENT if chosen else '#777b89') if enabled else '#686d7b'
                fill=(ACCENT if chosen else PANEL) if enabled else '#2a2d38'
                c.create_oval(4,3,22,21,outline=outline,
                              width=2,fill=fill)
                if chosen:c.create_oval(10,9,16,15,fill='#171920' if enabled else '#6d7180',outline='')
                _set_label_enabled(t, enabled)
                c.configure(cursor='hand2' if enabled else 'arrow')
                t.configure(cursor='hand2' if enabled else 'arrow')
            def select(event=None):
                if not _enabled_value(enabled_var):
                    return
                variable.set(choice)
            c.bind('<Button-1>',select)
            t.bind('<Button-1>',select)
            page_trace(variable, paint)
            if hasattr(enabled_var, 'trace_add'):
                page_trace(enabled_var, paint)
            paint()
            row._refresh_enabled = paint
            return row
        def describe_clicker(path):
            if not path:
                return tr('Кликер не выбран', 'No clicker selected')
            compact = path.split('#')[1] if '#' in path else path
            compact = compact.replace('{', '').replace('}', '')
            vid = re.search(r'VID_([0-9A-F]{4})', compact, re.I)
            pid = re.search(r'PID_([0-9A-F]{4})', compact, re.I)
            mi = re.search(r'MI_([0-9A-F]{2})', compact, re.I)
            top = tr('USB HID-кликер', 'USB HID clicker')
            if vid and pid:
                top += f" • VID {vid.group(1).upper()} / PID {pid.group(1).upper()}"
            elif compact:
                top = tr('Устройство ввода', 'Input device')
            id_line = compact
            if mi:
                id_line = f"VID_{vid.group(1).upper()}&PID_{pid.group(1).upper()}&MI_{mi.group(1).upper()}" if vid and pid else compact
            return f"{top}\n(ID: {id_line})"

        def show(key):
            # Disconnect observers belonging to the former page before its
            # controls are destroyed. Otherwise switching tabs and toggling a
            # staged variable produces TclError: invalid command name.
            clear_page_traces()
            state['active']=key
            self._settings_last_section=key
            for child in area.winfo_children():child.destroy()
            for k,b in state['buttons'].items():
                b.configure(bg='#353047' if k==key else '#171920',
                            fg='#dfbfff' if k==key else FG,
                            image=dialog.section_icons[k]['active' if k==key else 'normal'])
            heading.configure(text=dict(pages)[key].upper())
            if key=='presentation':
                box=group(area,tr('Плавные переходы','Smooth transitions'))
                row=form_row(box,tr('Длительность (сек)','Duration (sec)'))
                spin = DarkNumberField(row, v['duration'],
                                       minimum=0.1, maximum=3.0,
                                       increment=0.1, decimals=1,
                                       suffix=tr('с', 's'))
                spin.pack(side='left', padx=(0, 6))
                spin.configure(width=185, height=42)
                label(box,tr('Включение и отключение — на главном экране, рядом с таймером.',
                             'Toggle smooth transitions in the main toolbar, next to Timer.'),True).pack(anchor='w',pady=(6,0))
                bg_box = group(area, tr('Фоновое управление слайдами',
                                        'Background slide control'))
                checkbox(bg_box, tr('Разрешить управление без активного окна',
                                    'Allow navigation while the app is in background'),
                         v['background_enabled'])
                bg_clicker_radio = radio(bg_box, tr('Выбранный кликер (Raw Input)',
                                 'Selected clicker (Raw Input)'),
                      v['background_mode'], 'clicker', enabled_var=v['background_enabled'])
                bg_hotkeys_radio = radio(bg_box, tr('Глобальные клавиши Ctrl+Alt+PageUp/PageDown',
                                 'Global Ctrl+Alt+PageUp/PageDown shortcuts'),
                      v['background_mode'], 'hotkeys', enabled_var=v['background_enabled'])
                device_title = label(bg_box, tr('Кликер не выбран', 'No clicker selected'),
                                     muted=True, wrap=520)
                device_title.pack(anchor='w', pady=(7, 4))
                def update_device_title(*_):
                    enabled = bool(v['background_enabled'].get())
                    path = v['background_device'].get()
                    text_value = describe_clicker(path)
                    device_title.configure(text=text_value,
                                           fg=MUTED if enabled else '#777c8b')
                page_trace(v['background_device'], update_device_title)
                controls = tk.Frame(bg_box, bg=PANEL)
                controls.pack(anchor='w', pady=(4, 0))
                def detect_clicker():
                    if not v['background_enabled'].get():
                        return
                    if os.name != 'nt':
                        messagebox.showinfo('PDF Presenter NDI',
                                            'Raw Input works on Windows only.', parent=dialog)
                        return
                    self._background_controls.learn = True
                    device_title.configure(text=tr('Нажмите PageUp или PageDown на кликере…',
                                                   'Press PageUp or PageDown on the clicker…'))
                    def found(path):
                        if dialog.winfo_exists():
                            v['background_device'].set(path)
                            v['background_mode'].set('clicker')
                    self._background_learn_callback = found
                detect_btn = RoundedButton(controls, text=tr('Определить кликер', 'Detect clicker'),
                              command=detect_clicker, button_width=158,
                              button_height=34)
                detect_btn.pack(side='left', padx=(0, 8))
                def clear_clicker():
                    if not v['background_enabled'].get():
                        return
                    v['background_device'].set('')
                    self._background_controls.learn = False
                    self._background_learn_callback = None
                clear_btn = RoundedButton(controls, text=tr('Сброс', 'Clear'),
                              command=clear_clicker, button_width=85,
                              button_height=34)
                clear_btn.pack(side='left')
                bg_note = label(bg_box, tr('Фоновое управление с кликера не перехватывает клавиши '
                                 'у других программ. Кликер должен определяться как клавиатура.',
                                 'Raw Input does not block keys in other applications. '
                                 'The clicker must be recognized as a keyboard.'),
                      muted=True, wrap=560)
                bg_note.pack(anchor='w', pady=(7, 0))
                def refresh_bg_section(*_):
                    enabled = bool(v['background_enabled'].get())
                    detect_btn.configure(enabled=enabled)
                    clear_btn.configure(enabled=enabled)
                    _set_label_enabled(bg_note, enabled, muted=True)
                    update_device_title()
                    if hasattr(bg_clicker_radio, '_refresh_enabled'):
                        bg_clicker_radio._refresh_enabled()
                    if hasattr(bg_hotkeys_radio, '_refresh_enabled'):
                        bg_hotkeys_radio._refresh_enabled()
                page_trace(v['background_enabled'], refresh_bg_section)
                update_device_title()
                refresh_bg_section()
            elif key=='monitor':
                box=group(area,tr('Вывод презентации','Presentation output'))
                row=form_row(box,tr('Выбранный монитор','Selected monitor'))
                dropdown(row,v['monitor'],[m[0] for m in self.monitor_list])
                box=group(area,tr('Положение окна','Window position'))
                row=form_row(box,tr('Смещение X / Y','Offset X / Y'))
                tk.Label(row,text='X',bg=PANEL,fg=FG,font=FONT).pack(side='left',padx=(0,6))
                number_entry(row,v['offset_x'])
                tk.Label(row,text='Y',bg=PANEL,fg=FG,font=FONT).pack(side='left',padx=(0,6))
                number_entry(row,v['offset_y'])
                label(box,tr('Оба смещения обычно должны быть равны нулю.',
                             'Both offsets should normally be zero.'),True).pack(anchor='w',pady=(6,0))
            elif key=='ndi':
                box=group(area,tr('Основные параметры','Basic settings'))
                row=form_row(box,tr('Имя источника','Source name'))
                name_entry = RoundedEntry(row, v['ndi_name'], font_size=11)
                name_entry.pack(side='left', fill='x', expand=True)
                row=form_row(box,tr('Разрешение','Resolution'))
                dropdown(row,v['ndi_res'],['1280×720','1920×1080','2560×1440','3840×2160'])
                box=group(area,tr('Параметры потока','Stream options'))
                checkbox(box,tr('Режим докладчика (второй поток NDI)',
                                'Presenter view (second NDI stream)'),v['presenter'])
                checkbox(box,tr('Прозрачные поля PDF (альфа-канал NDI)',
                                'Transparent PDF margins (NDI alpha)'),v['alpha'])
                box=group(area,tr('Заглушка NDI','NDI placeholder'))
                row=tk.Frame(box,bg=PANEL)
                row.pack(fill='x',pady=3)
                entry(row,v['placeholder'],22)
                def browse():
                    path=filedialog.askopenfilename(parent=dialog,
                          filetypes=[('Images','*.png *.jpg *.jpeg'),('All files','*.*')])
                    if path:v['placeholder'].set(path)
                RoundedButton(row,text=tr('Обзор…','Browse…'),command=browse,
                              button_width=92,button_height=35).pack(side='left',padx=(8,4))
                RoundedButton(row,text=tr('Сброс','Clear'),command=lambda:v['placeholder'].set(''),
                              button_width=70,button_height=35).pack(side='left')
                label(box,tr('Без PDF передаётся заглушка или чёрный кадр.',
                             'Without PDF, send the placeholder or a black frame.'),True).pack(anchor='w',pady=(4,0))
                label(area,tr('Имя и разрешение применяются после перезапуска NDI.',
                              'Name and resolution apply after restarting NDI.'),True).pack(anchor='w',pady=(5,0))
            elif key=='performance':
                box=group(area,tr('Режим отправки кадров NDI','NDI frame sending mode'))
                radio(box,tr('Адаптивный (рекомендуется)','Adaptive (recommended)'),v['mode'],'adaptive')
                fps_row = radio(box,tr('Постоянная частота кадров',
                                       'Constant frame rate'),v['mode'],'constant')
                # Same row as its associated radio option; no duplicate FPS field.
                fps_dropdown = StyledDropdown(fps_row, values=[10,15,25,30,50,60],
                                              textvariable=v['fps'], font_size=11, width=104)
                fps_dropdown.pack(side='left', padx=(16,8))
                tk.Label(fps_row, text='FPS', bg=PANEL, fg=FG,
                         font=FONT).pack(side='left')
                def update_fps(*_):
                    if fps_dropdown.winfo_exists():
                        fps_dropdown.set_enabled(v['mode'].get()=='constant')
                page_trace(v['mode'], update_fps)
                update_fps()
                box=group(area,tr('Оптимизация','Optimization'))
                checkbox(box,tr('Кэшировать подготовленные кадры PDF','Cache prepared PDF frames'),v['cache'])
                label(box,tr('Адаптивный: 5 кадров/с в покое, быстрый отклик на навигацию.',
                             'Adaptive: 5 FPS while idle, responsive slide navigation.'),True).pack(anchor='w',pady=(6,3))
                label(box,tr('Изменение заявленного FPS требует перезапуска NDI.',
                             'Changing advertised FPS requires restarting NDI.'),True).pack(anchor='w')
            elif key=='color':
                # Two columns keep all settings visible without window resizing.
                body=tk.Frame(area,bg=PANEL)
                body.pack(fill='both',expand=True)
                body.grid_columnconfigure(0,weight=1,uniform='color')
                body.grid_columnconfigure(1,weight=1,uniform='color')
                left=tk.Frame(body,bg=PANEL)
                rightcol=tk.Frame(body,bg=PANEL)
                left.grid(row=0,column=0,sticky='nwe',padx=(0,9))
                rightcol.grid(row=0,column=1,sticky='nwe',padx=(9,0))
                box=group(left,tr('Цветокоррекция','Color correction'),pady=(0,7))
                checkbox(box,tr('Включить цветокоррекцию','Enable color correction'),v['color_enabled'])
                color_note = label(box,tr('Изменения видны в эфире сразу. Отмена вернёт прежние значения.',
                             'Live output preview; Cancel restores previous values.'),
                      True,wrap=310)
                color_note.pack(anchor='w',pady=(4,0))
                box=group(left,tr('Область применения','Apply to outputs'),pady=(0,7))
                color_monitor_row = checkbox(box,tr('Физический монитор','Physical monitor'),v['color_monitor'], enabled_var=v['color_enabled'])
                color_ndi_row = checkbox(box,tr('Основной поток NDI','Primary NDI stream'),v['color_ndi'], enabled_var=v['color_enabled'])
                color_presenter_row = checkbox(box,tr('Режим докладчика (NDI)','Presenter stream (NDI)'),v['color_presenter'], enabled_var=v['color_enabled'])
                box=group(left,tr('Уровни','Levels'),pady=(0,5))
                gamma_slider = slider(box,tr('Гамма','Gamma'),v['gamma'],.5,2.,.05,lambda n:f'{n:.2f}', enabled_var=v['color_enabled'])
                black_slider = slider(box,tr('Уровень чёрного','Black level'),v['black'],0,64,1,lambda n:str(int(n)), enabled_var=v['color_enabled'])
                white_slider = slider(box,tr('Уровень белого','White level'),v['white'],192,255,1,lambda n:str(int(n)), enabled_var=v['color_enabled'])
                box=group(rightcol,tr('Отклик яркости','Brightness response'),pady=(0,9))
                graph_title = label(box,tr('Пунктир — исходная\nФиолетовая — скорректированная',
                             'Dashed — original\nViolet — corrected'),True,wrap=285)
                graph_title.pack(anchor='w',pady=(0,8))
                graph=tk.Canvas(box,bg='#15171e',height=166,width=245,highlightthickness=1,
                                highlightbackground='#454856')
                graph.pack(fill='x')
                def curve(*_):
                    if not graph.winfo_exists():return
                    enabled = bool(v['color_enabled'].get())
                    graph.delete('all')
                    graph.configure(bg='#15171e' if enabled else '#191c23',
                                    highlightbackground='#454856' if enabled else '#363948')
                    gw=max(180,graph.winfo_width())
                    gh=max(110,graph.winfo_height())
                    x0,x1,y0,y1=14,gw-14,gh-14,14
                    grid_color = '#303440' if enabled else '#272b35'
                    base_color = '#7e818e' if enabled else '#5d6270'
                    curve_color = ACCENT if enabled else '#717688'
                    for j in range(5):
                        y=y0-(y0-y1)*j/4
                        graph.create_line(x0,y,x1,y,fill=grid_color)
                    graph.create_line(x0,y0,x1,y1,fill=base_color,dash=(5,4))
                    gamma=max(.5,float(v['gamma'].get()))
                    black=int(v['black'].get())
                    white=max(black+1,int(v['white'].get()))
                    pts=[]
                    for i in range(513):
                        xx=i/512
                        mapped=max(0.,min(1.,(255*xx-black)/(white-black)))
                        yy=mapped**(1/gamma)
                        pts.extend([x0+(x1-x0)*xx,y0-(y0-y1)*yy])
                    graph.create_line(*pts,fill=curve_color,width=3,smooth=True,splinesteps=48,joinstyle='round')
                    _set_label_enabled(graph_title, enabled, muted=True)
                graph.bind('<Configure>',curve)
                for key2 in ('gamma','black','white'):
                    page_trace(v[key2], curve)
                page_trace(v['color_enabled'], curve)
                curve()
                color_apply_note = label(box,tr('Альфа-канал сохраняется. Исходный PDF не изменяется.',
                             'Alpha is preserved; source PDF is unchanged.'),True,wrap=280)
                color_apply_note.pack(anchor='w',pady=(9,2))
                def refresh_color_section(*_):
                    enabled = bool(v['color_enabled'].get())
                    _set_label_enabled(color_note, enabled, muted=True)
                    _set_label_enabled(color_apply_note, enabled, muted=True)
                    for item in (color_monitor_row, color_ndi_row, color_presenter_row,
                                 gamma_slider, black_slider, white_slider):
                        if hasattr(item, '_refresh_enabled'):
                            item._refresh_enabled()
                    curve()
                page_trace(v['color_enabled'], refresh_color_section)
                refresh_color_section()
                def reset_colors():
                    if not v['color_enabled'].get():
                        return
                    v['gamma'].set(1.0);v['black'].set(0);v['white'].set(255)
                reset_btn = RoundedButton(box,text=tr('Сбросить уровни','Reset levels'),
                              command=reset_colors,button_width=146,button_height=35)
                reset_btn.pack(anchor='w',pady=(12,0))
                reset_btn.configure(enabled=bool(v['color_enabled'].get()))
                def _refresh_reset_btn(*_):
                    reset_btn.configure(enabled=bool(v['color_enabled'].get()))
                page_trace(v['color_enabled'], _refresh_reset_btn)
        # Adwaita's actual SVG icons are embedded as pre-rasterized high-quality
        # PNGs: Tkinter does not natively render SVG. Keep PhotoImage refs alive.
        dialog.section_icons = {}
        for key, name in pages:
            dialog.section_icons[key] = {}
            for variant in ('normal', 'active'):
                file_name = f'nav_{key}_{variant}.png'
                icon_img = Image.open(os.path.join(BASE_PATH, 'icons', file_name))
                icon_img = icon_img.resize((21, 21), Image.Resampling.LANCZOS)
                dialog.section_icons[key][variant] = ImageTk.PhotoImage(icon_img)
            btn = tk.Label(sidebar, text=name, bg='#171920', fg=FG,
                           image=dialog.section_icons[key]['normal'], compound='left',
                           font=('Segoe UI', 11), anchor='w', cursor='hand2',
                           padx=12, pady=12)
            btn.pack(fill='x', padx=9, pady=2)
            btn.bind('<Button-1>', lambda event, k=key: show(k))
            state['buttons'][key] = btn

        def apply():
            try:
                ox,oy=int(v['offset_x'].get()),int(v['offset_y'].get())
                duration=float(v['duration'].get())
                gamma=float(v['gamma'].get())
                black,white=int(v['black'].get()),int(v['white'].get())
                fps=int(v['fps'].get())
                if not (-8192<=ox<=8192 and -8192<=oy<=8192):raise ValueError('X/Y: -8192 … 8192')
                if not (.1<=duration<=3):raise ValueError('Duration: 0.1 … 3')
                if not (.5<=gamma<=2 and 0<=black<=64 and 192<=white<=255 and black<white):
                    raise ValueError('Gamma / black / white: invalid range')
                if fps not in (10,15,25,30,50,60):raise ValueError('Unsupported FPS')
                path=v['placeholder'].get().strip()
                if path:
                    with Image.open(path) as img:img.verify()
            except (ValueError,OSError,tk.TclError) as exc:
                messagebox.showerror('PDF Presenter NDI',str(exc),parent=dialog)
                return
            if live_preview['job'] is not None:
                dialog.after_cancel(live_preview['job'])
                live_preview['job'] = None
            old_fps=self.ndi_fps.get()
            self.transition_duration.set(duration)
            self.background_enabled.set(v['background_enabled'].get())
            self.background_mode.set(v['background_mode'].get())
            self.background_device.set(v['background_device'].get())
            self._sync_background_controls()
            self.output_offset_x.set(ox)
            self.output_offset_y.set(oy)
            self.ndi_name_setting.set(v['ndi_name'].get().strip() or 'PDF Presenter NDI')
            self.ndi_res_setting.set(v['ndi_res'].get())
            self.ndi_placeholder_path.set(path)
            self.ndi_alpha_enabled.set(v['alpha'].get())
            self.ndi_fps.set(fps)
            self.ndi_send_mode.set(v['mode'].get())
            self.ndi_cache_enabled.set(v['cache'].get())
            self._configure_ndi_workers()
            self.presenter_enabled.set(v['presenter'].get())
            self.color_gamma.set(round(gamma,2))
            self.color_black.set(black)
            self.color_white.set(white)
            self.color_monitor.set(v['color_enabled'].get() and v['color_monitor'].get())
            self.color_ndi.set(v['color_enabled'].get() and v['color_ndi'].get())
            self.color_presenter.set(v['color_enabled'].get() and v['color_presenter'].get())
            chosen=v['monitor'].get()
            names=[m[0] for m in self.monitor_list]
            if chosen in names:
                self.monitor_choice.set(chosen)
                self.monitor.current(names.index(chosen))
            self._save_user_settings()
            self.refresh_color_outputs()
            self._update_ndi_placeholder_if_idle()
            self.sync_presenter_stream()
            self.update_ndi_summary()
            self.schedule_previews()
            if old_fps!=fps and (self.worker.thread and self.worker.thread.is_alive()):
                messagebox.showinfo('PDF Presenter NDI',
                    tr('Новый FPS вступит в силу после перезапуска NDI.',
                       'New FPS takes effect after restarting NDI.'),parent=dialog)
            live_preview['committed'] = True
            clear_page_traces()
            clear_color_traces()
            self._settings_dialog = None
            self._background_controls.learn = False
            self._background_learn_callback = None
            dialog.destroy()
        RoundedButton(bottom,text=tr('Отмена','Cancel'),command=cancel_settings,
                      button_width=120,button_height=40).pack(side='left')
        RoundedButton(bottom,text=tr('Применить','Apply'),command=apply,
                      button_width=145,button_height=40).pack(side='right')
        show(initial if initial in dict(pages) else 'ndi')

    def _safe_after(self, callback):
        try:
            if self.root.winfo_exists():
                self.root.after(0, callback)
        except (tk.TclError, RuntimeError):
            pass

    def on_presenter_status(self, status):
        self.presenter_status.set(status)
        # Main stream status remains exclusive to the primary NDI source.
        self.update_ndi_summary()

    def build_presenter_frame(self):
        if self.doc is None:
            # A valid, continuously updated 1080p frame keeps the sender and
            # NDI discovery source alive even when no PDF is loaded.
            return presenter_canvas(None, None, 0, 0, None,
                                    english=self.language.get() == 'ENG',
                                    show_timer=self.timer_enabled.get(),
                                    paused_elapsed=0, idle=True)
        # Preview feed is 1080p and deliberately separate from the full-quality program.
        def cached_slide(index, width, height, black=False):
            key = (index, width, height, black, self.color_presenter.get(),
                   self.color_gamma.get(), self.color_black.get(), self.color_white.get())
            if key not in self._presenter_slide_cache:
                self._presenter_slide_cache[key] = self.render(index, width, height, black,
                                                                color_target='presenter')
            return self._presenter_slide_cache[key]
        current = cached_slide(self.live_index, 1150, 646, self.black)
        following = (cached_slide(self.live_index + 1, 600, 334)
                     if self.live_index + 1 < self.doc.page_count else None)
        if len(self._presenter_slide_cache) > 12:
            color_key = (self.color_presenter.get(), self.color_gamma.get(),
                         self.color_black.get(), self.color_white.get())
            keys = [(self.live_index, 1150, 646, self.black, *color_key),
                    (self.live_index + 1, 600, 334, False, *color_key)]
            self._presenter_slide_cache = {key: self._presenter_slide_cache[key]
                                           for key in keys if key in self._presenter_slide_cache}
        return presenter_canvas(current, following, self.live_index + 1,
                                self.doc.page_count, self.presentation_started_at,
                                english=self.language.get() == 'ENG',
                                show_timer=self.timer_enabled.get(),
                                paused_elapsed=self._timer_paused_elapsed)

    def update_presenter_frame_clock(self):
        # Clock is not navigation; keep the 5 fps idle sender rate.
        self.update_presenter_frame(urgent=False)

    def update_presenter_frame(self, urgent=True):
        if not self.presenter_worker.thread or not self.presenter_worker.thread.is_alive():
            return
        frame = self.build_presenter_frame()
        if frame is not None:
            self.presenter_worker.update(frame, urgent=urgent)

    def sync_presenter_stream(self):
        running = bool(self.worker.thread and self.worker.thread.is_alive())
        should_run = running and self.presenter_enabled.get()
        if not should_run:
            if self.presenter_worker.thread and self.presenter_worker.thread.is_alive():
                self.presenter_worker.stop()
            self.update_ndi_summary()
            return
        if not self.presenter_worker.thread or not self.presenter_worker.thread.is_alive():
            # Separate discovery name ensures both NDI receivers can be selected independently.
            name = self.ndi_name_setting.get().strip() or 'PDF Presenter NDI'
            self.presenter_worker.update(self.build_presenter_frame())
            self.presenter_worker.start(name + ' - Presenter', 1920, 1080,
                                        min(25, self.ndi_fps.get()))
        else:
            self.update_presenter_frame()
        self.update_ndi_summary()

    def _warn_ndi_runtime_missing(self, detail=''):
        en = self.language.get() == 'ENG'
        title = 'NDI Runtime is missing' if en else 'Не найден NDI Runtime'
        message = (
            'The NDI Runtime is required for NDI transmission.\n'
            'Install NDI Runtime or NDI Tools, then restart PDF Presenter NDI.\n\n'
            'PDF playback on a monitor remains available.\n\n'
            'Open the official NDI downloads page?'
            if en else
            'Для передачи изображения по NDI необходим NDI Runtime.\n'
            'Установите NDI Runtime или NDI Tools и перезапустите программу.\n\n'
            'Работа с PDF и вывод на монитор остаются доступны.\n\n'
            'Открыть официальный сайт загрузки NDI?'
        )
        if messagebox.askyesno(title, message, parent=self.root):
            webbrowser.open(NDI_DOWNLOAD_URL)

    def _check_ndi_runtime_on_launch(self):
        available, diagnostic = ndi_runtime_probe()
        self._ndi_runtime_available = available
        self._ndi_runtime_diagnostic = diagnostic
        if not available:
            self._warn_ndi_runtime_missing(diagnostic)

    def toggle_ndi(self):
        if self.worker.thread and self.worker.thread.is_alive():
            self.presenter_worker.stop()
            self.worker.stop()
            self.ndi_button.configure(text=self.tr('ndi_start'), active=False)
            self.update_preview_borders()
            self.schedule_thumbs()
            return
        if os.name == 'nt':
            runtime_ok, detail = ndi_runtime_probe()
            if not runtime_ok:
                self._warn_ndi_runtime_missing(detail)
                return
        w, h = (int(s) for s in self.res.get().split('×'))
        frame = (self.render(self.live_index, w, h, self.black,
                              ndi_alpha=self.ndi_alpha_enabled.get(), color_target='ndi') if self.doc else
                 self._make_ndi_placeholder(w, h))
        if self.doc is None and self.color_ndi.get():
            frame = self._colorize(frame)
        self.worker.update(frame)
        self.worker.start(self.source_name.get().strip() or 'PDF Presenter NDI', w, h, self.ndi_fps.get())
        self.sync_presenter_stream()
        self.ndi_button.configure(text=self.tr('ndi_connect'), active=False)

    def on_ndi_status(self, text):
        self.ndi_status.set(text)
        if text.startswith('NDI работает'):
            self.ndi_dot.configure(text=self.tr('ndi_active'), fg='#62e0ae')
        elif text.startswith('Ошибка NDI'):
            self.presenter_worker.stop()
            self.ndi_dot.configure(text=self.tr('ndi_error'), fg='#ff6e77')
        else:
            self.ndi_dot.configure(text=self.tr('ndi_inactive'), fg=MUTED)
        if text.startswith('NDI выключен') or text.startswith('Ошибка NDI'):
            self.ndi_button.configure(text=self.tr('ndi_start'), active=False)
        elif text.startswith('NDI работает') or text.startswith('Подключение NDI'):
            self.ndi_button.configure(text=self.tr('ndi_stop'), active=True)
        self.update_preview_borders()
        self.schedule_thumbs()

    def update_performance_metrics(self):
        """Every 2 seconds sample total-system CPU and PC network TX, smooth via EMA.

        The network counter includes *all* applications, not only NDI streams.
        A nonblocking psutil.cpu_percent() is sampled since the previous call.
        """
        label = getattr(self, 'performance_label', None)
        if label is None:
            return
        language = self.language.get()
        prefix = 'PC network TX' if language == 'ENG' else 'Сеть ↑ (ПК)'
        ndi_count = sum(bool(worker.thread and worker.thread.is_alive())
                        for worker in (self.worker, self.presenter_worker))
        stream_word = ('stream' if ndi_count == 1 else 'streams') if language == 'ENG' else (
            'поток' if ndi_count == 1 else ('потока' if 2 <= ndi_count <= 4 else 'потоков'))
        streams = f'NDI: {ndi_count} {stream_word}'
        unit = 'Mb/s' if language == 'ENG' else 'Мбит/с'
        if psutil is None:
            label.configure(text=f'{streams}   •   {prefix}: — {unit}  •  CPU: — %')
            return
        try:
            raw_cpu = max(0.0, min(100.0, psutil.cpu_percent(interval=None)))
            now = time.monotonic()
            sent = psutil.net_io_counters().bytes_sent
            raw_mbps = None
            if self._metrics_prev_sent is not None and self._metrics_prev_time is not None:
                seconds = now - self._metrics_prev_time
                if seconds > 0:
                    # Reset safely if OS/network counters wrap or restart.
                    raw_mbps = max(0.0, sent - self._metrics_prev_sent) * 8 / (seconds * 1_000_000)
            self._metrics_prev_sent = sent
            self._metrics_prev_time = now

            # Exponential moving average: smooth changes without freezing metrics.
            # alpha=0.35 gives the new two-second sample a 35% contribution.
            alpha = 0.35
            self._metrics_smooth_cpu = (raw_cpu if self._metrics_smooth_cpu is None else
                                        self._metrics_smooth_cpu + alpha * (raw_cpu - self._metrics_smooth_cpu))
            if raw_mbps is not None:
                self._metrics_smooth_mbps = (raw_mbps if self._metrics_smooth_mbps is None else
                                            self._metrics_smooth_mbps + alpha * (raw_mbps - self._metrics_smooth_mbps))
            bandwidth = (f'{self._metrics_smooth_mbps:.1f}'
                         if self._metrics_smooth_mbps is not None else '—')
            label.configure(text=f'{streams}   •   {prefix}: {bandwidth} {unit}   •   CPU: {self._metrics_smooth_cpu:.0f}%')
        except Exception:
            label.configure(text=f'{streams}   •   {prefix}: — {unit}  •  CPU: — %')

    def start_clock_timer(self):
        if psutil is not None:
            try:
                psutil.cpu_percent(interval=None)  # Warm up the 2-sec CPU measurement.
            except Exception:
                pass
        # Timers are independent: clock/presenter labels still update every second.
        self.update_performance_metrics()
        self.root.after(2000, self._metrics_tick)
        self.update_clock_labels()

    def _metrics_tick(self):
        self.update_performance_metrics()
        self.root.after(2000, self._metrics_tick)

    def update_clock_labels(self):
        now = dt.datetime.now().strftime('%H:%M:%S')
        self.clock_label.configure(text=f'{self.tr("clock")}: {now[:5]}')
        if self.timer_enabled.get() and self.presentation_started_at is not None:
            elapsed = max(0, int(time.time() - self.presentation_started_at))
            h = elapsed // 3600
            m = (elapsed % 3600) // 60
            sec = elapsed % 60
            self.elapsed_label.configure(text=f'{self.tr("timer")}: {h:02d}:{m:02d}:{sec:02d}')
        else:
            self.elapsed_label.configure(text=f'{self.tr("timer")}: 00:00:00')
        if self.presenter_enabled.get():
            self.update_presenter_frame_clock()
        self.root.after(1000, self.update_clock_labels)

    def quit(self):
        self._background_controls.stop()
        self.presenter_worker.stop()
        self.worker.stop()
        self.stop_screen()
        if self.doc:
            self.doc.close()
        self.root.destroy()


if __name__ == '__main__':
    get_monitors()  # Initialize DPI awareness before creating a Tk window.
    root = TkinterDnD.Tk() if DND_AVAILABLE else tk.Tk()
    try:
        icon_path = os.path.join(BASE_PATH, 'icons', 'app_icon.ico')
        if os.name == 'nt':
            root.iconbitmap(icon_path)
        app_icon = tk.PhotoImage(file=os.path.join(BASE_PATH, 'icons', 'app_icon.png'))
        root.iconphoto(True, app_icon)
    except (tk.TclError, OSError) as exc:
        print('App icon unavailable:', exc)
    App(root)
    root.mainloop()
