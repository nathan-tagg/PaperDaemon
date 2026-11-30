"""PRINTING A NOTEBOOK'S PAGES (11-23, the maintainer: Ctrl+P in the page editor; the printers Windows has; this page,
a range or the whole notebook; a size -- fill, fit, actual size; how many sheets it comes to, said before printing).
Each page is drawn by the page editor, exactly as it shows it (11-29: the engine's own picture of a page set its typed text
in its frame, not the tablet's screen -- "NOT the faces in the document, and it is NOT in the same margins"): the editor,
off screen, hands the engine the page a screen at a time (part()), put together here (page_image()), and it is printed
through Windows' own printing (the spooler and GDI, called directly: no other program is driven to do it).

A PAGE LONGER THAN ITS SHEET IS BROKEN IN A GAP (11-29, the user: "break pages only where there is a vertical space
between strokes, charts, pictures, etc, only dividing when it must"): each sheet takes as much of the page as fits, and
ends at the lowest blank band of rows inside that -- cut through the band's middle -- or, with no band in its lower three
quarters, where it must.

THE SIZES, every piece centered on its sheet (the maintainer: "If its small, fill should also center the print"):
  fill    the page fills the sheet -- a page of one tablet screen covers the printable area, its edges trimmed where the
          paper's shape differs; a longer page runs on at the sheet's full width, a sheet's height of it at a time
  fit     each page shrunk onto one sheet, however long
  actual  as big as on the tablet (229 pixels an inch), never wider than the sheet; a longer page runs on"""
import ctypes
import math
import os
from ctypes import wintypes

SIZES = ("fill", "fit", "actual")
TABLET_DPI = 229.0                                # a Paper Pro page: 1620 x 2160 pixels, 7.07 x 9.43 inches
PRINTER_ENUM_LOCAL, PRINTER_ENUM_CONNECTIONS = 0x2, 0x4
HORZRES, VERTRES, LOGPIXELSX = 8, 10, 88
HALFTONE, SRCCOPY, DIB_RGB_COLORS = 4, 0x00CC0020, 0
SLIVER = 0.02                                     # a piece this much past a sheet stays on it, shrunk a little
BLANK = 250                                       # a row whose every pixel is at least this light in each channel is blank
GAP_FROM = 0.25                                   # a sheet ends in a gap no higher than this share of what it could hold
PRINT_K = 2                                       # the editor draws a page for printing at 2 pixels a page unit


class _DOCINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_int), ("lpszDocName", wintypes.LPCWSTR), ("lpszOutput", wintypes.LPCWSTR),
                ("lpszDatatype", wintypes.LPCWSTR), ("fwType", wintypes.DWORD)]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class _PRINTER_INFO_4(ctypes.Structure):
    _fields_ = [("pPrinterName", wintypes.LPWSTR), ("pServerName", wintypes.LPWSTR), ("Attributes", wintypes.DWORD)]


class PrintError(Exception):
    pass


def printers():
    """The printers Windows has, and its default -> {"printers": [names], "default": name or None}."""
    winspool = ctypes.WinDLL("winspool.drv")
    flags = PRINTER_ENUM_LOCAL | PRINTER_ENUM_CONNECTIONS
    need, count = wintypes.DWORD(0), wintypes.DWORD(0)
    winspool.EnumPrintersW(flags, None, 4, None, 0, ctypes.byref(need), ctypes.byref(count))
    names = []
    if need.value:
        buf = ctypes.create_string_buffer(need.value)
        if winspool.EnumPrintersW(flags, None, 4, buf, need, ctypes.byref(need), ctypes.byref(count)):
            infos = ctypes.cast(buf, ctypes.POINTER(_PRINTER_INFO_4))
            names = [infos[i].pPrinterName for i in range(count.value) if infos[i].pPrinterName]
    size = wintypes.DWORD(0)
    winspool.GetDefaultPrinterW(None, ctypes.byref(size))
    default = None
    if size.value:
        b = ctypes.create_unicode_buffer(size.value)
        if winspool.GetDefaultPrinterW(b, ctypes.byref(size)):
            default = b.value
    return {"printers": names, "default": default if default in names else (names[0] if names else None)}


def _gdi():
    gdi = ctypes.WinDLL("gdi32")
    gdi.CreateDCW.restype = gdi.CreateICW.restype = wintypes.HDC
    gdi.CreateDCW.argtypes = gdi.CreateICW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p]
    gdi.StartDocW.argtypes = [wintypes.HDC, ctypes.POINTER(_DOCINFO)]
    for fn in ("StartPage", "EndPage", "EndDoc", "AbortDoc", "DeleteDC"):
        getattr(gdi, fn).argtypes = [wintypes.HDC]
    gdi.GetDeviceCaps.argtypes = [wintypes.HDC, ctypes.c_int]
    gdi.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
    gdi.StretchDIBits.argtypes = [wintypes.HDC] + [ctypes.c_int] * 8 + [ctypes.c_void_p, ctypes.c_void_p,
                                                                       wintypes.UINT, wintypes.DWORD]
    return gdi


def paper(printer):
    """The printer's printable area and resolution -> (width, height, pixels an inch), asked of it without printing (an
    information context)."""
    gdi = _gdi()
    ic = gdi.CreateICW("WINSPOOL", printer, None, None)
    if not ic:
        raise PrintError("the printer %r could not be opened" % printer)
    try:
        return gdi.GetDeviceCaps(ic, HORZRES), gdi.GetDeviceCaps(ic, VERTRES), gdi.GetDeviceCaps(ic, LOGPIXELSX) or 600
    finally:
        gdi.DeleteDC(ic)


def _rows(height, rows, blank=None):
    """[(top, bottom)] cutting `height` into pieces of at most `rows`, a sliver at the end kept on the last. `blank`: a
    flag a row (blank_rows) -- each piece then ends in the middle of the lowest blank band that fits in it, no higher
    than GAP_FROM of `rows` down, and only where none does at `rows`."""
    out, top = [], 0
    while top < height:
        bottom = min(height, int(round(top + rows)))
        if height - bottom <= rows * SLIVER:
            bottom = height
        elif blank is not None and not blank[bottom - 1:bottom + 1].all():
            low = top + int(rows * GAP_FROM)
            k = bottom - 1
            while k > low and not blank[k]:
                k -= 1
            if k > low:                                   # the band's middle: as much of the gap above as below
                b0 = k
                while b0 > top and blank[b0 - 1]:
                    b0 -= 1
                bottom = (b0 + k + 1) // 2 if k + 1 < bottom else (b0 + bottom) // 2
                bottom = max(bottom, top + 1)
        out.append((top, bottom))
        top = bottom
    return out


def blank_rows(im):
    """A PIL picture -> [bool] a row: whether every pixel of it is blank paper (BLANK)."""
    import numpy as np
    a = np.asarray(im.convert("RGB"))
    return (a.min(axis=2) >= BLANK).all(axis=1)


def cuts(width, height, size, pw, ph, dpi, blank=None, k=1.0):
    """A page picture `width` x `height` (`k` pixels a page unit) on a sheet of printable `pw` x `ph` device pixels at
    `dpi` -> [(top, bottom, scale, cover)], one a sheet: the rows of the picture it holds, device pixels a picture pixel,
    and whether it covers the sheet (its edges trimmed) rather than fitting inside it. `blank` (blank_rows): a long page
    broken in its gaps."""
    if size == "fit":
        return [(0, height, min(pw / float(width), ph / float(height)), False)]
    if size == "actual":
        s = min(dpi / (TABLET_DPI * k), pw / float(width))
        rows = ph / s
        if height <= rows * (1 + SLIVER):
            return [(0, height, min(s, ph / float(height)), False)]
        return [(a, b, min(s, ph / float(b - a)), False) for a, b in _rows(height, rows, blank)]
    # fill
    if height <= width * 4.0 / 3.0 * (1 + SLIVER):      # a page of one tablet screen covers the sheet
        return [(0, height, max(pw / float(width), ph / float(height)), True)]
    s = pw / float(width)
    return [(a, b, min(s, ph / float(b - a)), False) for a, b in _rows(height, ph / s, blank)]


# ---------------------------------------------------------------- the pages as the editor drew them
def _job_dir(job):
    from . import paths
    job = str(job or "")
    if not job or len(job) > 24 or not job.isalnum():
        raise PrintError("no print job")
    return os.path.join(paths.sub("cache", "print"), job)


def part(doc, page, job, k, parts, height, data):
    """A screen of page `page` as the editor drew it for print job `job`: the k-th of `parts`, the page `height` pixels
    tall in all (the last screen cut to it)."""
    import json
    if not data or len(data) > 80_000_000 or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise PrintError("a screen of the page is a PNG")
    k, parts, height = int(k), int(parts), int(height)
    if not (0 <= k < parts <= 400) or height < 1:
        raise PrintError("not a screen of the page")
    d = _job_dir(job)
    os.makedirs(d, exist_ok=True)
    _forget_old(os.path.dirname(d), keep=os.path.basename(d))
    base = os.path.join(d, "%s-%d" % (doc, int(page)))
    with open(base + "-%d.png" % k, "wb") as f:
        f.write(data)
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump({"parts": parts, "height": height}, f)


def _forget_old(root, keep, hours=6):
    """Print jobs left from before (a sheet closed without printing) go after `hours`."""
    import shutil
    import time
    try:
        for name in os.listdir(root):
            p = os.path.join(root, name)
            if name != keep and time.time() - os.path.getmtime(p) > hours * 3600:
                shutil.rmtree(p, ignore_errors=True)
    except OSError:
        pass


def page_image(doc, page, job):
    """Page `page` as the editor drew it for `job`: its screens one under the other, cut to its height -> PIL RGB."""
    import json
    from PIL import Image
    base = os.path.join(_job_dir(job), "%s-%d" % (doc, int(page)))
    try:
        meta = json.load(open(base + ".json", encoding="utf-8"))
        ims = [Image.open(base + "-%d.png" % k).convert("RGB") for k in range(int(meta["parts"]))]
    except (OSError, ValueError, KeyError):
        raise PrintError("page %d was not drawn for printing" % int(page))
    w = ims[0].size[0]
    out = Image.new("RGB", (w, int(meta["height"])), (255, 255, 255))
    y = 0
    for im in ims:
        out.paste(im, (0, y))
        y += im.size[1]
    return out


def plan(doc, pages, printer, size, job):
    """How many sheets printing `pages` of `doc` (as the editor drew them for `job`) on `printer` at `size` comes to ->
    {"sheets", "per_page"}."""
    size = size if size in SIZES else "fill"
    pw, ph, dpi = paper(printer)
    per = []
    for n in pages:
        im = page_image(doc, n, job)
        per.append(len(cuts(im.size[0], im.size[1], size, pw, ph, dpi, blank_rows(im), PRINT_K)))
    return {"sheets": sum(per), "per_page": per}


def _print_images(images, printer, title, size="fill", output=None, k=1.0):
    """PIL pictures printed on `printer` at `size`, each on its sheets (cuts), every piece centered, as one print job
    named `title` (`output`: a file the printer writes to instead -- a check through Microsoft Print to PDF)."""
    gdi = _gdi()
    dc = gdi.CreateDCW("WINSPOOL", printer, None, None)
    if not dc:
        raise PrintError("the printer %r could not be opened" % printer)
    sheets = 0
    try:
        di = _DOCINFO(ctypes.sizeof(_DOCINFO), title, output, None, 0)
        if gdi.StartDocW(dc, ctypes.byref(di)) <= 0:
            raise PrintError("the printer %r did not start the job" % printer)
        try:
            pw, ph = gdi.GetDeviceCaps(dc, HORZRES), gdi.GetDeviceCaps(dc, VERTRES)
            dpi = gdi.GetDeviceCaps(dc, LOGPIXELSX) or 600
            for im in images:
                im = im.convert("RGB")
                w, h = im.size
                for top, bottom, scale, cover in cuts(w, h, size, pw, ph, dpi, blank_rows(im), k):
                    part = im.crop((0, top, w, bottom))
                    if cover:                              # the sheet covered: what runs past it, trimmed evenly
                        cw, ch = min(w, int(math.floor(pw / scale))), min(bottom - top, int(math.floor(ph / scale)))
                        x0, y0 = (w - cw) // 2, ((bottom - top) - ch) // 2
                        part = part.crop((x0, y0, x0 + cw, y0 + ch))
                    sw, sh = part.size
                    dw, dh = min(pw, int(round(sw * scale))), min(ph, int(round(sh * scale)))
                    stride = (sw * 3 + 3) & ~3
                    raw = part.tobytes("raw", "BGR", stride, 1)       # rows padded to 4 bytes, top row first
                    bmi = _BITMAPINFOHEADER(ctypes.sizeof(_BITMAPINFOHEADER), sw, -sh, 1, 24, 0, 0, 0, 0, 0, 0)
                    if gdi.StartPage(dc) <= 0:
                        raise PrintError("the printer %r refused a page" % printer)
                    gdi.SetStretchBltMode(dc, HALFTONE)
                    got = gdi.StretchDIBits(dc, (pw - dw) // 2, (ph - dh) // 2, dw, dh, 0, 0, sw, sh, raw,
                                            ctypes.byref(bmi), DIB_RGB_COLORS, SRCCOPY)
                    gdi.EndPage(dc)
                    if got == 0:
                        raise PrintError("a page could not be sent to the printer %r" % printer)
                    sheets += 1
            gdi.EndDoc(dc)
        except Exception:
            gdi.AbortDoc(dc)
            raise
    finally:
        gdi.DeleteDC(dc)
    return sheets


def _check(doc, pages, printer):
    from .pipeline.page import render as R
    if not printer:
        raise PrintError("no printer chosen")
    if printer not in printers()["printers"]:
        raise PrintError("Windows has no printer named %r" % printer)
    total = len(R.live_pages(doc))
    pages = [int(n) for n in pages]
    if not pages or any(n < 1 or n > total for n in pages):
        raise PrintError("pages are 1 to %d" % total)
    return pages


def check_plan(doc, pages, printer, size, job=None):
    """plan(), its pages and printer checked first."""
    return plan(doc, _check(doc, pages, printer), printer, size, job)


def print_pages(doc, pages, printer, size="fill", title=None, output=None, job=None):
    """Pages `pages` (numbers from 1) of `doc` printed on `printer` at `size` -> {"pages": n, "sheets": m}: each page as
    the editor drew it for `job` (page_image)."""
    pages = _check(doc, pages, printer)
    size = size if size in SIZES else "fill"
    images = [page_image(doc, n, job) for n in pages]
    if title is None:
        from .remarkable import library
        title = str((library.items().get(doc) or {}).get("visibleName") or "PaperDaemon")
    return {"pages": len(pages), "sheets": _print_images(images, printer, title, size, output, PRINT_K)}
