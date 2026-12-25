"""The Quest Documents window `0x4ba` (docs/engine/ui-layout.md 11.14): trigger, paging, pictures, release-only controls.  Synthetic; the last test needs the install."""

import dataclasses
import os

import pytest

from allods2.formats import saves as S
from engine.ui import GameUi, Layout, MainText, documents as doc, modal
from gear_helpers import item, world_with_hero
from helpers import GFS, needs_graphics

DOCUMENTS = S.Item(0xE4D, 1, 0, ())


def lines(n):
    return ["line%d " % i for i in range(n - 1)] + ["end\r"]


def window(*counts, size=(640, 480)):
    return doc.DocumentsWindow(size, [lines(n) for n in counts])


def at(d, name):
    r = d.control_rect(name)
    return r.x + 2, r.y + 2


def ui_with(pack, documents=1, size=(640, 480)):
    w, u = world_with_hero()
    u.stats = dataclasses.replace(u.stats, name="Fighter_Hero")
    w.players[1].selection = (u.id,)
    u.pack = tuple(pack)
    ui = GameUi(Layout.for_size(*size), w, 1, MainText(), MainText(), MainText())
    ui.documents = [lines(42)] * documents
    ui.pack.open_pack()
    ui.sync_pack()
    return ui, w


def cell(ui, k):
    r = ui.pack.cell_rect(k)
    return r.x + 20, r.y + 20


def test_putting_the_quest_documents_to_the_hero_opens_the_window_and_returns_the_item():
    ui, w = ui_with([DOCUMENTS, item("Quest Key")])
    ui.pack.pick(cell(ui, 1), w, 1)
    r = ui.layout.info_panel.rect
    ui.item_release((r.x + 40, r.y + 100))
    assert not ui.frozen                                              # another quest item: only refused
    ui.pack.pick(cell(ui, 0), w, 1)
    assert ui.item_release((r.x + 40, r.y + 100)) == (True, ())       # `0x4b0365` posts 0x463, then the item goes back
    assert ui.modals.kinds() == ("documents",) and ui.frozen and ui.pack.carried is None
    assert not ui.open_documents()                                    # `0x48784e`: only without a modal


def test_a_double_click_on_the_cell_opens_it_too():
    ui, w = ui_with([DOCUMENTS])
    ui.mouse_down(cell(ui, 0), clicks=2)
    assert ui.modals.kinds() == ("documents",)


def test_nothing_for_a_hero_of_another_player():
    ui, w = ui_with([DOCUMENTS])
    ui.pack.pick(cell(ui, 0), w, 1)
    ui.pack.equip_carried(w, 2)
    assert not ui.frozen


@pytest.mark.parametrize("size,origin", [((640, 480), (0, 0)), ((800, 600), (80, 60)), ((1024, 768), (192, 144))])
def test_the_window_is_centred(size, origin):
    d = window(5, size=size)
    assert (d.frame.x, d.frame.y) == origin
    r = d.control_rect(doc.OK)
    assert (r.x - origin[0], r.y - origin[1], r.w, r.h) == (560, 416, 44, 32)


def test_paging_goes_21_lines_and_then_to_the_next_document():
    d = window(43, 5)
    assert [len(d.page_lines()), d.top] == [21, 0]
    d.next_page(); d.next_page()
    assert (d.index, d.top, len(d.page_lines())) == (0, 42, 1)
    d.next_page()
    assert (d.index, d.top) == (1, 0)
    d.next_page()
    assert d.index == 1                                               # clamped to the last
    d.previous_page()
    assert (d.index, d.top) == (0, 42)                                # each document keeps its line
    for _ in range(5):
        d.previous_page()
    assert (d.index, d.top) == (0, 0)


def test_exactly_21_lines_are_one_page():
    d = window(21)
    d.next_page()
    assert d.top == 0


def test_page_lines_mark_paragraphs():
    d = doc.DocumentsWindow((640, 480), [["a ", "b\r", "c\r", "d ", "e "]])
    assert [(f, j) for _, f, j in d.page_lines()] == [(True, True), (False, False), (True, False), (True, True), (False, False)]


def test_hover_and_pressed_pictures_and_the_dimmed_arrows():
    d = window(42)
    d.point(at(d, doc.RIGHT), False)
    assert d.images == {doc.LEFT: 0, doc.RIGHT: doc.HOVER, doc.OK: 0}
    d.point(at(d, doc.RIGHT), True)
    assert d.images[doc.RIGHT] == doc.PRESSED
    d.point((300, 200), False)
    assert set(d.images.values()) == {doc.NORMAL}
    d.point(at(d, doc.LEFT), False)
    assert d.images[doc.LEFT] == doc.NORMAL                           # `0x4ab50a`: first page
    d.next_page()
    d.point(at(d, doc.RIGHT), False)
    d.point(at(d, doc.LEFT), False)
    assert d.images[doc.RIGHT] == doc.NORMAL and d.images[doc.LEFT] == doc.HOVER


def test_the_controls_act_on_the_release_wherever_the_press_was_and_are_silent():
    ui, _ = ui_with([])
    assert ui.open_documents()
    d = ui.modals.top
    ui.mouse_down((300, 200))
    assert ui.mouse_up(at(d, doc.RIGHT)) and d.top == 21
    ui.mouse_down(at(d, doc.OK))
    ui.mouse_up((300, 200))
    assert ui.frozen                                                  # released elsewhere: nothing
    ui.mouse_up(at(d, doc.OK))
    assert not ui.frozen and ui.take_sounds() == []
    ui.open_documents()
    assert ui.modals.top.top == 0                                     # every opening starts over


@pytest.mark.parametrize("name", ["escape", "return"])
def test_escape_and_enter_close(name):
    ui, _ = ui_with([])
    ui.open_documents()
    assert ui.modals.top.key("x") is None and modal.CLOSE == ui.modals.top.key(name)
    ui.key(name)
    assert not ui.frozen


def test_without_a_text_the_window_still_opens_and_closes():
    ui, _ = ui_with([], documents=0)
    ui.open_documents()
    d = ui.modals.top
    d.next_page(); d.previous_page()
    assert d.page_lines() == [] and d.release(at(d, doc.OK)) == modal.CLOSE


@needs_graphics
def test_the_install_document_fills_two_pages_and_draws():
    pygame = pytest.importorskip("pygame")
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    from allods2.common import as_fs
    from engine.backend_pygame.interface import quest_documents
    from engine.backend_pygame.panels import Panels
    pages = quest_documents(as_fs(GFS))
    assert [len(p) for p in pages] == [42]
    d = doc.DocumentsWindow((800, 600), pages)
    s = pygame.Surface((800, 600))
    s.fill((9, 9, 9))
    p = Panels(as_fs(GFS), Layout.for_size(800, 600))
    p.draw_documents(s, d)
    one = pygame.image.tobytes(s, "RGB")
    assert s.get_at((5, 5))[:3] == (0, 0, 0)                          # black around the sheet
    d.next_page()
    p.draw_documents(s, d)
    assert pygame.image.tobytes(s, "RGB") != one
