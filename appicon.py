"""GameHub app icon -> .ico and .png.

If icon.png sits next to this file it is used (resized with Windows' System.Drawing and given
transparent rounded corners); otherwise a fallback icon is drawn in pure Python.
"""

import math
import os
import struct
import subprocess
import sys
import tempfile
import zlib

HERE = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
# id -> (label, source image, corner radius of the artwork's tile as a fraction of its size)
ICONS = {
    "gamehub": ("GameHub", "icon_gamehub.png", 0.2),
    "neon": ("Neon", "icon.png", 0.245),
    "classic": ("Classic", "icon_classic.png", 0.185),
}
DEFAULT = "gamehub"


def _choice(style):
    return ICONS.get(style) or ICONS[DEFAULT]

_PS_RESIZE = r"""
Add-Type -AssemblyName System.Drawing
$src = [Drawing.Image]::FromFile($env:GL_SRC)
foreach ($s in $env:GL_SIZES.Split(',')) {
  $n = [int]$s
  $bmp = New-Object Drawing.Bitmap $n, $n, ([Drawing.Imaging.PixelFormat]::Format32bppArgb)
  $g = [Drawing.Graphics]::FromImage($bmp)
  $g.SmoothingMode = 'AntiAlias'; $g.InterpolationMode = 'HighQualityBicubic'
  $g.PixelOffsetMode = 'HighQuality'; $g.CompositingQuality = 'HighQuality'
  # pre-scale the art, then paint it through an anti-aliased rounded-square path
  $art = New-Object Drawing.Bitmap $n, $n
  $ga = [Drawing.Graphics]::FromImage($art)
  $ga.InterpolationMode = 'HighQualityBicubic'; $ga.PixelOffsetMode = 'HighQuality'
  $ga.DrawImage($src, 0, 0, $n, $n); $ga.Dispose()
  $r = [single]($n * [double]$env:GL_CORNER); $d = 2 * $r; $e = [single]($n - 0.5)
  $p = New-Object Drawing.Drawing2D.GraphicsPath
  $p.AddArc(0.5, 0.5, $d, $d, 180, 90); $p.AddArc($e - $d, 0.5, $d, $d, 270, 90)
  $p.AddArc($e - $d, $e - $d, $d, $d, 0, 90); $p.AddArc(0.5, $e - $d, $d, $d, 90, 90); $p.CloseFigure()
  $brush = New-Object Drawing.TextureBrush $art
  $g.FillPath($brush, $p)
  $bmp.Save((Join-Path $env:GL_OUT "$n.png"), [Drawing.Imaging.ImageFormat]::Png)
  $g.Dispose(); $bmp.Dispose(); $art.Dispose(); $brush.Dispose()
}
$src.Dispose()
"""


def _from_source(sizes, style=DEFAULT):
    """{size: png bytes} rendered from the chosen icon image, or None if unavailable."""
    _, name, corner = _choice(style)
    source = os.path.join(HERE, name)
    if not os.path.isfile(source):
        return None
    with tempfile.TemporaryDirectory() as out:
        env = dict(os.environ, GL_SRC=source, GL_OUT=out, GL_CORNER=str(corner),
                   GL_SIZES=",".join(str(s) for s in sizes))
        try:
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_RESIZE],
                           env=env, capture_output=True, timeout=120, creationflags=0x08000000)
            res = {}
            for s in sizes:
                with open(os.path.join(out, f"{s}.png"), "rb") as f:
                    res[s] = f.read()
            return res
        except (OSError, subprocess.SubprocessError):
            return None


def _png(w, h, rgba):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes(rgba[y * w * 4:(y + 1) * w * 4]) for y in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def _sd_tri(px, py, a, b, c):
    def sub(p, q):
        return (p[0] - q[0], p[1] - q[1])

    def dot(p, q):
        return p[0] * q[0] + p[1] * q[1]
    p = (px, py)
    e0, e1, e2 = sub(b, a), sub(c, b), sub(a, c)
    v0, v1, v2 = sub(p, a), sub(p, b), sub(p, c)

    def seg(v, e):
        t = max(0.0, min(1.0, dot(v, e) / dot(e, e)))
        q = (v[0] - e[0] * t, v[1] - e[1] * t)
        return dot(q, q)
    s = 1.0 if e0[0] * e2[1] - e0[1] * e2[0] > 0 else -1.0
    d0 = min(seg(v0, e0), seg(v1, e1), seg(v2, e2))
    d1 = min(s * (v0[0] * e0[1] - v0[1] * e0[0]), s * (v1[0] * e1[1] - v1[1] * e1[0]),
             s * (v2[0] * e2[1] - v2[1] * e2[0]))
    return -math.sqrt(d0) * (1 if d1 > 0 else -1)


def _mix(c1, c2, t):
    return tuple(c1[i] + (c2[i] - c1[i]) * t for i in range(3))


C_TL = (167, 108, 255)   # violet
C_MID = (99, 102, 241)   # indigo
C_BR = (34, 211, 238)    # cyan
INK = (24, 20, 46)       # outlines
SKIN = (241, 194, 156)
SKIN_SH = (204, 148, 112)
SKIN_HI = (252, 216, 186)
PAD = (104, 120, 142)    # grey-blue gamepad, like the reference
PAD_SH = (70, 82, 100)
PAD_HI = (150, 166, 186)
DARK = (44, 50, 60)
CABLE = (30, 30, 36)
OUT = 0.026              # outline width


# ---------------------------------------------------------------- SDF helpers
def _seg(x, y, ax, ay, bx, by, r):
    """Distance to a capsule from (ax, ay) to (bx, by) with radius r."""
    px, py, ex, ey = x - ax, y - ay, bx - ax, by - ay
    t = max(0.0, min(1.0, (px * ex + py * ey) / (ex * ex + ey * ey)))
    return math.hypot(px - ex * t, py - ey * t) - r


def _rbox(x, y, cx, cy, hw, hh, r):
    qx, qy = abs(x - cx) - hw + r, abs(y - cy) - hh + r
    return math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - r


def _smin(a, b, k):
    h = max(0.0, min(1.0, 0.5 + 0.5 * (b - a) / k))
    return b + (a - b) * h - k * h * (1 - h)


def _clamp(v):
    return max(0.0, min(1.0, v))


# ---------------------------------------------------------------- shapes
# Figure space: y grows downward; a fist rises from the bottom edge and grips the gamepad.
def _arm(x, y):
    return _seg(x, y, 0.03, 1.3, 0.0, 0.3, 0.215)


def _knuckles(x, y):
    """Curled fingers coming over the top edge of the gamepad (behind it)."""
    return [math.hypot(x - kx, y - ky) - 0.09 for kx, ky in ((-0.19, -0.52), (-0.05, -0.555), (0.1, -0.55), (0.24, -0.51))]


def _pad(x, y):
    body = _rbox(x, y, 0.0, -0.3, 0.6, 0.19, 0.19)
    grip = _seg(abs(x), y, 0.44, -0.22, 0.56, 0.08, 0.17)
    return _smin(body, grip, 0.12)


def _palm(x, y):
    """Back of the hand / palm in front of the lower half of the gamepad."""
    return _smin(_rbox(x, y, 0.04, 0.12, 0.29, 0.21, 0.17), _arm(x, y), 0.06)


def _thumb(x, y):
    return _seg(x, y, -0.16, 0.08, -0.3, -0.2, 0.075)


CABLE_Y = (0.48, 0.6, 0.72, 0.84)


def _cable(x, y):
    """Coils around the wrist + the lead from the gamepad."""
    d = _seg(x, y, 0.5, 0.12, 0.34, 0.4, 0.022)
    for i, cy in enumerate(CABLE_Y):
        w = 0.25 + 0.03 * (i % 2)
        if abs(x) <= w:
            yy = cy + 0.06 * math.sqrt(max(0.0, 1 - (x / w) ** 2)) + 0.03 * x
            d = min(d, abs(y - yy) - 0.02)
    return d


def _sample(x, y):
    """x, y in [-1, 1]. Returns an (r, g, b) colour or None outside the tile."""
    n = 5.0
    se = abs(x / 0.92) ** n + abs(y / 0.92) ** n
    if se > 1.0:
        return None
    t = (x + y + 2) / 4
    col = _mix(C_TL, C_MID, t * 2) if t < 0.5 else _mix(C_MID, C_BR, (t - 0.5) * 2)
    col = _mix(col, (255, 255, 255), max(0.0, -y) * 0.22)
    col = _mix(col, (20, 10, 60), max(0.0, y - 0.3) * 0.25)
    if se > 0.86:
        col = _mix(col, (255, 255, 255), (se - 0.86) / 0.14 * 0.18)

    x, y = x / 0.9 + 0.02, (y + 0.04) / 0.9

    def layer(d, fill):
        nonlocal col
        if d < 0:
            col = fill
        elif d < OUT:
            col = INK

    # soft drop shadow behind the whole figure
    sx, sy = x - 0.04, y - 0.06
    sh = min(_pad(sx, sy), _arm(sx, sy), *_knuckles(sx, sy))
    if sh < 0.14:
        col = _mix(col, (20, 10, 60), 0.4 * (1 - max(sh, 0.0) / 0.14))

    # 1) arm + curled fingers behind the gamepad
    layer(_arm(x, y), _mix(SKIN, SKIN_SH, _clamp((x + 0.05) / 0.25) * 0.8))
    for i, d in enumerate(_knuckles(x, y)):
        layer(d, _mix(SKIN_HI, SKIN_SH, _clamp((y + 0.5) / 0.12)))

    # 2) gamepad
    p = _pad(x, y)
    if p < OUT:
        if p >= 0:
            col = INK
        else:
            col = _mix(PAD_HI, PAD_SH, _clamp((y + 0.45) / 0.6))
            if p > -0.04 and y < -0.3:
                col = _mix(col, (205, 215, 230), 0.55)        # top bevel light
            # d-pad well + cross
            if math.hypot(x + 0.4, y + 0.3) < 0.135:
                col = DARK
                if min(_rbox(x, y, -0.4, -0.3, 0.085, 0.028, 0.01), _rbox(x, y, -0.4, -0.3, 0.028, 0.085, 0.01)) < 0:
                    col = (24, 26, 32)
            # face buttons: orange top, blue left, red right, green bottom
            for bx, by, bc in ((0.42, -0.4, (255, 170, 40)), (0.32, -0.3, (60, 110, 240)),
                               (0.52, -0.3, (240, 60, 50)), (0.42, -0.2, (90, 200, 60))):
                d = math.hypot(x - bx, y - by)
                if d < 0.052:
                    col = _mix(bc, (255, 255, 255), 0.35) if d < 0.025 and x < bx and y < by else bc
                elif d < 0.052 + OUT * 0.7:
                    col = INK
            # analog sticks
            for ax in (-0.15, 0.16):
                d = math.hypot(x - ax, y + 0.13)
                if d < 0.11:
                    col = (58, 66, 80) if d > 0.075 else (40, 44, 52)
                    if d < 0.04 and y < -0.15:
                        col = (80, 88, 102)

    # 3) palm in front, cable coiled round the wrist, thumb on top
    pm = _palm(x, y)
    if pm < OUT and y > -0.06:
        col = INK if pm >= 0 else _mix(SKIN_HI, SKIN_SH, _clamp((x + 0.1) / 0.4) * 0.6 + _clamp((y - 0.25) / 0.6) * 0.3)
    c = _cable(x, y)
    if c < 0:
        col = CABLE
    elif c < 0.014 and _arm(x, y) < 0:
        col = SKIN_SH
    layer(_thumb(x, y), _mix(SKIN_HI, SKIN, _clamp((y + 0.2) / 0.3)))
    if _seg(x, y, -0.27, -0.2, -0.31, -0.17, 0.035) < 0:   # thumbnail
        col = _mix(SKIN_HI, (255, 235, 220), 0.5)
    return col


def draw(size, ss=3):
    px = bytearray(size * size * 4)
    k = ss * ss
    for py in range(size):
        for pxx in range(size):
            r = g = b = 0.0
            cov = 0
            for sy in range(ss):
                for sx in range(ss):
                    x = ((pxx + (sx + 0.5) / ss) / size) * 2 - 1
                    y = ((py + (sy + 0.5) / ss) / size) * 2 - 1
                    c = _sample(x, y)
                    if c:
                        r += c[0]; g += c[1]; b += c[2]; cov += 1
            if cov:
                i = (py * size + pxx) * 4
                px[i:i + 4] = bytes((int(r / cov), int(g / cov), int(b / cov), int(255 * cov / k)))
    return px


def write_png(path, size=256, style=DEFAULT):
    src = _from_source([size], style)
    with open(path, "wb") as f:
        f.write(src[size] if src else _png(size, size, draw(size)))


def write_ico(path, style=DEFAULT):
    sizes = [16, 24, 32, 48, 64, 128, 256]
    src = _from_source(sizes, style)
    pngs = [src[s] if src else _png(s, s, draw(s, 4 if s <= 48 else 3)) for s in sizes]
    off = 6 + 16 * len(sizes)
    entries, data = b"", b""
    for s, p in zip(sizes, pngs):
        entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(p), off + len(data))
        data += p
    with open(path, "wb") as f:
        f.write(struct.pack("<HHH", 0, 1, len(sizes)) + entries + data)


if __name__ == "__main__":
    import sys
    write_png(sys.argv[1] if len(sys.argv) > 1 else "icon_preview.png", 256)
