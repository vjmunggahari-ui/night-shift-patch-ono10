#!/usr/bin/env python3
"""Night Shift Operator - retro-futuristic mission patch.

Pure standard library. Draws a 1024x1024 flat-colour sleeve patch
(mid-century screen-print palette) with a small supersampling
rasteriser, then encodes entry.png with a hand-written PNG writer.
Deterministic: no random, time, or network use.
"""
import math
import os
import struct
import zlib

SIZE = 1024
SS = 2  # supersampling factor, box-downsampled for anti-aliasing

# Mid-century screen-print palette (flat colour only).
INK = (8, 17, 32)        # card ground, deep ink navy
FIELD = (18, 38, 63)     # patch inner field
CREAM = (243, 231, 199)  # warm cream
ORANGE = (217, 108, 42)  # burnt orange
AMBER = (245, 176, 65)   # visor amber
RED = (205, 62, 40)      # single red-orange accent
BLACK = (10, 14, 20)     # operator silhouette


class Canvas:
    """RGB raster at supersampled resolution with an optional clip disc."""

    def __init__(self, size, ss, bg):
        self.w = size * ss
        self.ss = ss
        self.px = bytearray(bytes(bg) * self.w * self.w)
        self.clip = None  # (cx, cy, r) in output coordinates

    def _inside(self, x, y):
        if self.clip is None:
            return True
        cx, cy, r = self.clip
        dx, dy = x / self.ss - cx, y / self.ss - cy
        return dx * dx + dy * dy <= r * r

    def _put(self, x, y, colour):
        if 0 <= x < self.w and 0 <= y < self.w and self._inside(x, y):
            i = (y * self.w + x) * 3
            self.px[i:i + 3] = bytes(colour)

    def _span(self, y, x0, x1, colour):
        """Fill one supersampled scanline span, honouring the clip disc."""
        if y < 0 or y >= self.w:
            return
        x0, x1 = max(0, x0), min(self.w - 1, x1)
        if self.clip is not None:
            cx, cy, r = self.clip
            dy = y / self.ss - cy
            if abs(dy) > r:
                return
            half = math.sqrt(r * r - dy * dy) * self.ss
            x0 = max(x0, int(cx * self.ss - half))
            x1 = min(x1, int(cx * self.ss + half))
        if x1 < x0:
            return
        i = (y * self.w + x0) * 3
        self.px[i:i + (x1 - x0 + 1) * 3] = bytes(colour) * (x1 - x0 + 1)

    def rect(self, x0, y0, x1, y1, colour):
        ss = self.ss
        for y in range(int(y0 * ss), int(y1 * ss)):
            self._span(y, int(x0 * ss), int(x1 * ss) - 1, colour)

    def disc(self, cx, cy, r, colour):
        ss = self.ss
        for y in range(int((cy - r) * ss), int((cy + r) * ss) + 1):
            dy = y / ss - cy
            span = math.sqrt(max(0.0, r * r - dy * dy))
            self._span(y, int((cx - span) * ss), int((cx + span) * ss), colour)

    def ring(self, cx, cy, r_out, r_in, colour):
        ss = self.ss
        for y in range(int((cy - r_out) * ss), int((cy + r_out) * ss) + 1):
            dy = y / ss - cy
            if abs(dy) > r_out:
                continue
            span = math.sqrt(r_out * r_out - dy * dy)
            inner = math.sqrt(max(0.0, r_in * r_in - dy * dy)) if abs(dy) < r_in else 0.0
            for x in range(int((cx - span) * ss), int((cx + span) * ss) + 1):
                if abs(x / ss - cx) >= inner:
                    self._put(x, y, colour)

    def polygon(self, points, colour):
        """Scanline polygon fill; points in output coordinates."""
        ss = self.ss
        ys = [p[1] for p in points]
        for y in range(int(min(ys) * ss), int(max(ys) * ss) + 1):
            py = y / ss
            nodes = []
            for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
                if (y1 <= py < y2) or (y2 <= py < y1):
                    nodes.append(x1 + (py - y1) * (x2 - x1) / (y2 - y1))
            nodes.sort()
            for a, b in zip(nodes[::2], nodes[1::2]):
                self._span(y, int(a * ss), int(b * ss), colour)

    def ellipse_ring(self, cx, cy, rx, ry, thick, angle_deg, colour,
                     arc=None):
        """Rotated elliptical ring; arc=(start,end) in ellipse degrees."""
        ss = self.ss
        ang = math.radians(angle_deg)
        ca, sa = math.cos(ang), math.sin(ang)
        reach = rx + thick
        for y in range(int((cy - reach) * ss), int((cy + reach) * ss) + 1):
            for x in range(int((cx - reach) * ss), int((cx + reach) * ss) + 1):
                dx, dy = x / ss - cx, y / ss - cy
                u = dx * ca + dy * sa
                v = -dx * sa + dy * ca
                d = math.sqrt((u / rx) ** 2 + (v / ry) ** 2)
                if abs(d - 1.0) * min(rx, ry) > thick / 2:
                    continue
                if arc is not None:
                    deg = math.degrees(math.atan2(v / ry, u / rx)) % 360
                    if not (arc[0] <= deg <= arc[1]):
                        continue
                self._put(x, y, colour)

    def star4(self, cx, cy, r, colour):
        """Bold four-point sparkle star."""
        w = r * 0.22
        self.polygon([(cx, cy - r), (cx + w, cy - w), (cx + r, cy),
                      (cx + w, cy + w), (cx, cy + r), (cx - w, cy + w),
                      (cx - r, cy), (cx - w, cy - w)], colour)

    def downsample(self):
        """Box-downsample SSxSS blocks to SIZE x SIZE RGB rows."""
        ss, w = self.ss, self.w
        rows = []
        for y in range(SIZE):
            row = bytearray()
            for x in range(SIZE):
                acc = [0, 0, 0]
                for dy in range(ss):
                    base = ((y * ss + dy) * w + x * ss) * 3
                    for dx in range(ss):
                        i = base + dx * 3
                        acc[0] += self.px[i]
                        acc[1] += self.px[i + 1]
                        acc[2] += self.px[i + 2]
                n = ss * ss
                row += bytes((acc[0] // n, acc[1] // n, acc[2] // n))
            rows.append(bytes(row))
        return rows


# Chunky geometric letterforms: rect segments in a unit box (y down).
# Only the glyphs the patch needs: N I G H T S F 0 3 : and space.
T = 0.24  # stroke thickness
GLYPHS = {
    "N": [(0, 0, T, 1), (1 - T, 0, T, 1)],
    "I": [(0, 0, 1, T), (0.5 - T / 2, 0, T, 1), (0, 1 - T, 1, T)],
    "G": [(0, 0, 1, T), (0, 0, T, 1), (0, 1 - T, 1, T),
          (1 - T, 0.45, T, 0.55), (0.45, 0.45, 0.55, T)],
    "H": [(0, 0, T, 1), (1 - T, 0, T, 1), (0, 0.5 - T / 2, 1, T)],
    "T": [(0, 0, 1, T), (0.5 - T / 2, 0, T, 1)],
    "S": [(0, 0, 1, T), (0, 0, T, 0.55), (0, 0.5 - T / 2, 1, T),
          (1 - T, 0.45, T, 0.55), (0, 1 - T, 1, T)],
    "F": [(0, 0, T, 1), (0, 0, 1, T), (0, 0.45, 0.8, T)],
    "0": [(0, 0, T, 1), (1 - T, 0, T, 1), (0, 0, 1, T), (0, 1 - T, 1, T)],
    "3": [(0, 0, 1, T), (0, 0.5 - T / 2, 1, T), (0, 1 - T, 1, T),
          (1 - T, 0, T, 1)],
    ":": [(0.5 - T / 2, 0.18, T, T), (0.5 - T / 2, 0.62, T, T)],
    " ": [],
}


def draw_glyph(cv, ch, cx, cy, width, height, angle_deg, colour):
    """Draw one glyph centred at (cx, cy), rotated by angle_deg."""
    ang = math.radians(angle_deg)
    ca, sa = math.cos(ang), math.sin(ang)

    def place(u, v):
        # u,v in unit box -> local px (origin centre, y down) -> rotated
        lx, ly = (u - 0.5) * width, (v - 0.5) * height
        return (cx + lx * ca - ly * sa, cy + lx * sa + ly * ca)

    for (x, y, w, h) in GLYPHS[ch]:
        cv.polygon([place(x, y), place(x + w, y), place(x + w, y + h),
                    place(x, y + h)], colour)
    if ch == "N":  # diagonal stroke
        cv.polygon([place(0, 0), place(T, 0), place(1, 1), place(1 - T, 1)],
                   colour)


def curved_text(cv, text, cx, cy, radius, glyph_w, glyph_h, colour,
                centre_deg, flip):
    """Letters along a circular arc. flip=True for the lower ring,
    where letters stand upright relative to the patch centre."""
    step = math.degrees((glyph_w * 1.28) / radius)
    direction = -1 if flip else 1
    start = centre_deg - direction * step * (len(text) - 1) / 2
    for i, ch in enumerate(text):
        deg = start + i * step * direction
        ang = math.radians(deg)
        x, y = cx + radius * math.cos(ang), cy + radius * math.sin(ang)
        rot = deg + (90 if not flip else -90)
        draw_glyph(cv, ch, x, y, glyph_w, glyph_h, rot, colour)


def draw_operator(cv):
    """Centred autonomous operator bust, cream-rimmed silhouette."""
    cx = 512
    # Shoulders / flight suit: cream rim copy, then black body. The
    # torso overlaps the helmet so the bust reads as one figure.
    for grow, colour in ((13, CREAM), (0, BLACK)):
        cv.polygon([(cx - 250 - grow, 915), (cx - 240 - grow, 738),
                    (cx - 158 - grow, 636 - grow), (cx + 158 + grow, 636 - grow),
                    (cx + 240 + grow, 738), (cx + 250 + grow, 915)], colour)
    # Collar and chest details.
    cv.polygon([(cx - 102, 618), (cx + 102, 618), (cx + 58, 700),
                (cx - 58, 700)], ORANGE)
    cv.polygon([(cx - 58, 700), (cx + 58, 700), (cx + 40, 742),
                (cx - 40, 742)], BLACK)
    for i, colour in enumerate((AMBER, CREAM, RED)):
        cv.disc(cx - 56 + i * 56, 792, 17, colour)
    # Chest plate with three navy ticks (not a blank bar).
    cv.rect(cx - 82, 838, cx + 82, 866, CREAM)
    for i in range(3):
        cv.rect(cx - 52 + i * 40, 847, cx - 28 + i * 40, 857, INK)
    # Helmet: cream rim, black shell, orange ear caps, antenna.
    cv.rect(cx + 118, 268, cx + 132, 360, CREAM)
    cv.disc(cx + 125, 258, 20, RED)
    cv.disc(cx, 445, 182, CREAM)
    cv.disc(cx, 445, 168, BLACK)
    # Retro racing stripes over the dome, clipped to the shell.
    saved, cv.clip = cv.clip, (cx, 445, 168)
    cv.polygon([(cx - 102, 250), (cx - 70, 250), (cx - 104, 420),
                (cx - 136, 420)], ORANGE)
    cv.polygon([(cx - 58, 250), (cx - 42, 250), (cx - 76, 420),
                (cx - 92, 420)], CREAM)
    cv.clip = saved
    cv.star4(cx + 96, 352, 26, CREAM)
    cv.disc(cx - 168, 500, 34, ORANGE)
    cv.disc(cx + 168, 500, 34, ORANGE)
    cv.disc(cx - 168, 500, 16, CREAM)
    cv.disc(cx + 168, 500, 16, CREAM)
    # Amber visor band with dark slit and two glowing eye lights.
    cv.rect(cx - 122, 408, cx + 122, 492, AMBER)
    cv.disc(cx - 122, 450, 42, AMBER)
    cv.disc(cx + 122, 450, 42, AMBER)
    cv.rect(cx - 105, 428, cx + 105, 472, BLACK)
    cv.disc(cx - 105, 450, 22, BLACK)
    cv.disc(cx + 105, 450, 22, BLACK)
    cv.disc(cx - 52, 450, 15, AMBER)
    cv.disc(cx + 52, 450, 15, AMBER)
    # Small mouth grille: three cream ticks below the visor.
    for i in range(3):
        cv.rect(cx - 34 + i * 28, 545, cx - 18 + i * 28, 572, CREAM)


def draw_patch():
    cv = Canvas(SIZE, SS, INK)
    cx = cy = 512
    # Patch body: cream ring band over a navy inner field.
    cv.disc(cx, cy, 474, CREAM)
    cv.disc(cx, cy, 402, FIELD)
    # Inner scene, clipped to the field.
    cv.clip = (cx, cy, 402)
    # Crescent moon, upper left, clear of the helmet.
    cv.disc(282, 292, 84, CREAM)
    cv.disc(326, 264, 73, FIELD)
    # Bold four-point stars and one red-orange accent.
    cv.star4(730, 268, 44, CREAM)
    cv.star4(812, 420, 30, CREAM)
    cv.star4(238, 520, 28, CREAM)
    cv.star4(668, 168, 26, RED)
    cv.disc(430, 196, 9, CREAM)
    cv.disc(862, 600, 9, CREAM)
    cv.disc(196, 660, 9, CREAM)
    # Burnt-orange orbit sweeping diagonally, satellite on it.
    cv.ellipse_ring(cx, 512, 356, 148, 15, -24, ORANGE)
    draw_operator(cv)
    # Front arc of the orbit crosses the shoulders for depth.
    cv.ellipse_ring(cx, 512, 356, 148, 15, -24, ORANGE, arc=(15, 102))
    # Satellite: cream body, orange panels, on the upper-right orbit.
    sx, sy = 800, 350
    cv.rect(sx - 74, sy - 24, sx - 26, sy + 2, ORANGE)
    cv.rect(sx + 26, sy - 24, sx + 74, sy + 2, ORANGE)
    cv.rect(sx - 52, sy - 24, sx - 46, sy + 2, FIELD)
    cv.rect(sx + 46, sy - 24, sx + 52, sy + 2, FIELD)
    cv.disc(sx, sy - 8, 26, CREAM)
    cv.disc(sx, sy - 8, 12, RED)
    cv.clip = None
    # Stitched dashes just inside the patch edge, clear of lettering.
    for i in range(60):
        deg = i * 6
        # Keep dashes clear of the lettering and separator stars.
        if 48 <= deg <= 132 or 248 <= deg <= 292 or deg in (0, 180, 354, 174):
            continue
        ang = math.radians(deg)
        x, y = cx + 461 * math.cos(ang), cy + 461 * math.sin(ang)
        ca, sa = math.cos(ang), math.sin(ang)
        pts = [(x + dx * -sa + dy * ca, y + dx * ca + dy * sa)
               for dx, dy in ((-11, -3), (11, -3), (11, 3), (-11, 3))]
        cv.polygon(pts, INK)
    # Lettering on the ring: name below, shift hour above.
    curved_text(cv, "NIGHT SHIFT", cx, cy, 438, 40, 54, INK, 90, flip=True)
    curved_text(cv, "03:00", cx, cy, 438, 34, 46, INK, -90, flip=False)
    # Two orange separator stars at the ring's sides.
    cv.star4(cx - 438, cy, 24, ORANGE)
    cv.star4(cx + 438, cy, 24, ORANGE)
    return cv.downsample()


def write_png(rows, path):
    """Minimal deterministic PNG encoder (RGB, filter 0 per row)."""
    raw = b"".join(b"\x00" + row for row in rows)

    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(
            ">I", zlib.crc32(body) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(png)


def main():
    out = (os.environ.get("MAKEFUN_OUTPUT_DIR")
           or os.environ.get("OUTPUT_DIR") or "/output")
    os.makedirs(out, exist_ok=True)
    write_png(draw_patch(), os.path.join(out, "entry.png"))


if __name__ == "__main__":
    main()
