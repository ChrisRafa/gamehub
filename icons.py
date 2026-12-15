"""Extract an .exe's icon to a PNG file (pure ctypes + zlib, no dependencies)."""

import ctypes
import hashlib
import os
import struct
import zlib
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)


class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD), ("yHotspot", wintypes.DWORD),
                ("hbmMask", wintypes.HBITMAP), ("hbmColor", wintypes.HBITMAP)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


user32.PrivateExtractIconsW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                        ctypes.POINTER(wintypes.HICON), ctypes.POINTER(wintypes.UINT),
                                        wintypes.UINT, wintypes.UINT]
user32.PrivateExtractIconsW.restype = wintypes.UINT
user32.GetIconInfo.argtypes = [wintypes.HICON, ctypes.POINTER(ICONINFO)]
user32.GetIconInfo.restype = wintypes.BOOL
user32.DestroyIcon.argtypes = [wintypes.HICON]
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                            ctypes.POINTER(BITMAPINFO), wintypes.UINT]
gdi32.GetDIBits.restype = ctypes.c_int


def _dib(hdc, hbm, size):
    bmi = BITMAPINFO()
    h = bmi.bmiHeader
    h.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    h.biWidth, h.biHeight = size, -size  # top-down
    h.biPlanes, h.biBitCount, h.biCompression = 1, 32, 0
    buf = ctypes.create_string_buffer(size * size * 4)
    if gdi32.GetDIBits(hdc, hbm, 0, size, buf, ctypes.byref(bmi), 0) == 0:
        return None
    return bytearray(buf.raw)


def _png(w, h, rgba):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    stride = w * 4
    raw = b"".join(b"\x00" + bytes(rgba[y * stride:(y + 1) * stride]) for y in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def extract_png(exe, out_path, size=64):
    hicon = wintypes.HICON()
    iid = wintypes.UINT()
    n = user32.PrivateExtractIconsW(exe, 0, size, size, ctypes.byref(hicon), ctypes.byref(iid), 1, 0)
    if n in (0, 0xFFFFFFFF) or not hicon:
        return False
    try:
        info = ICONINFO()
        if not user32.GetIconInfo(hicon, ctypes.byref(info)):
            return False
        try:
            if not info.hbmColor:
                return False  # monochrome icon, skip
            hdc = gdi32.CreateCompatibleDC(None)
            try:
                px = _dib(hdc, info.hbmColor, size)
                mask = _dib(hdc, info.hbmMask, size) if info.hbmMask else None
            finally:
                gdi32.DeleteDC(hdc)
        finally:
            if info.hbmColor:
                gdi32.DeleteObject(info.hbmColor)
            if info.hbmMask:
                gdi32.DeleteObject(info.hbmMask)
    finally:
        user32.DestroyIcon(hicon)
    if px is None:
        return False
    if not any(px[3::4]):  # no alpha channel: build it from the AND mask
        for i in range(size * size):
            px[i * 4 + 3] = 0 if (mask and mask[i * 4]) else 255
    if not any(px[3::4]):
        return False
    px[0::4], px[2::4] = px[2::4], px[0::4]  # BGRA -> RGBA
    tmp = out_path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(_png(size, size, px))
    os.replace(tmp, out_path)
    return True


def icon_for(exe, cache_dir, size=64):
    """Return path to a cached PNG icon for exe, extracting it if needed."""
    if not exe or not os.path.isfile(exe):
        return None
    key = hashlib.sha1(f"{os.path.normcase(exe)}|{size}".encode("utf-8")).hexdigest()[:20]
    out = os.path.join(cache_dir, key + ".png")
    if os.path.isfile(out):
        return out
    try:
        os.makedirs(cache_dir, exist_ok=True)
        return out if extract_png(exe, out, size) else None
    except Exception:
        return None
