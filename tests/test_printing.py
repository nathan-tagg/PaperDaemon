"""Printing a notebook's pages (11-23): the three sizes -- fill, fit, actual -- and how a page is cut onto sheets; the
pages asked for checked against the notebook; a printer Windows does not have refused. (Paper is never used here: a
real print goes through Microsoft Print to PDF to a file, by hand.)"""
import pytest

from paperdaemon import printing as P

LETTER = (5100, 6600, 600)                       # Microsoft Print to PDF, Letter at 600 dpi: the whole sheet printable


def test_fill_covers_the_sheet_with_a_page_of_one_screen_and_runs_a_long_page_on():
    one = P.cuts(1620, 2160, "fill", *LETTER)
    assert len(one) == 1 and one[0][3]                             # covers the sheet (its edges trimmed)
    long = P.cuts(1620, 20030, "fill", *LETTER)
    assert len(long) == 10 and long[0][:2] == (0, 2096) and long[-1][1] == 20030
    assert all(a[1] == b[0] for a, b in zip(long, long[1:]))       # nothing left out, nothing twice
    assert not any(c[3] for c in long)                             # pieces fitted, the short last one centered


def test_fit_puts_every_page_on_one_sheet():
    assert len(P.cuts(1620, 20030, "fit", *LETTER)) == 1
    assert len(P.cuts(1620, 2160, "fit", *LETTER)) == 1


def test_actual_size_is_the_tablets_and_runs_a_long_page_on():
    one = P.cuts(1620, 2160, "actual", *LETTER)
    assert len(one) == 1 and abs(one[0][2] - 600 / 229.0) < 1e-9   # 229 pixels an inch, as on the tablet
    assert len(P.cuts(1620, 20030, "actual", *LETTER)) == 8


def test_the_pages_and_the_printer_are_checked(monkeypatch):
    from paperdaemon.pipeline.page import render as R
    monkeypatch.setattr(P, "printers", lambda: {"printers": ["Office"], "default": "Office"})
    monkeypatch.setattr(R, "live_pages", lambda doc: [{"id": "a"}, {"id": "b"}])
    with pytest.raises(P.PrintError, match="no printer named"):
        P.print_pages("d", [1], "Elsewhere")
    with pytest.raises(P.PrintError, match="pages are 1 to 2"):
        P.check_plan("d", [3], "Office", "fill")
    with pytest.raises(P.PrintError, match="no printer chosen"):
        P.print_pages("d", [1], "")



def test_a_long_page_breaks_in_a_gap_and_only_where_it_must():
    """11-29, the user: "break pages only where there is a vertical space between strokes, charts, pictures, etc, only
    dividing when it must". A sheet ends in the middle of the lowest blank band that fits on it; with none in its lower
    three quarters, where it must; a page that fits is not broken."""
    import numpy as np
    s = 5100 / 1620.0
    rows = 6600 / s                                                 # about 2096 rows a sheet
    blank = np.ones(5000, bool)
    blank[0:1500] = False                                           # writing, a gap 1500-1800, writing again to 2600
    blank[1800:2600] = False
    blank[2700:5000] = False                                        # then no gap at all
    got = P.cuts(1620, 5000, "fill", *LETTER, blank=blank)
    assert got[0][:2] == (0, 1650)                                  # the gap's middle, not row 2096 through the writing
    assert got[1][:2] == (1650, 2650)                               # the next gap, a sheet's worth down
    assert got[2][0] == 2650 and got[2][1] == 2650 + int(round(rows)) and got[-1][1] == 5000   # no gap: where it must
    assert all(a[1] == b[0] for a, b in zip(got, got[1:]))
    assert len(P.cuts(1620, 2160, "fill", *LETTER, blank=np.zeros(2160, bool))) == 1


def test_a_page_is_put_together_from_the_screens_the_editor_drew(tmp_path, monkeypatch):
    """The editor hands a page in a screen at a time; the engine puts them one under the other, cut to the page's height,
    and says plainly when a page was never drawn."""
    import io
    from PIL import Image
    from paperdaemon import paths
    monkeypatch.setattr(paths, "sub", lambda *a: str(tmp_path.joinpath(*a)))
    def png(color):
        b = io.BytesIO(); Image.new("RGB", (30, 40), color).save(b, "PNG"); return b.getvalue()
    P.part("doc", 2, "j1", 0, 2, 70, png((255, 0, 0)))
    P.part("doc", 2, "j1", 1, 2, 70, png((0, 0, 255)))
    im = P.page_image("doc", 2, "j1")
    assert im.size == (30, 70) and im.getpixel((5, 5)) == (255, 0, 0) and im.getpixel((5, 60)) == (0, 0, 255)
    with pytest.raises(P.PrintError, match="page 3 was not drawn"):
        P.page_image("doc", 3, "j1")
    with pytest.raises(P.PrintError, match="a PNG"):
        P.part("doc", 2, "j1", 0, 2, 70, b"not a picture")
