import unicodedata

from termdeck.terminal.ime import BACKSPACE, InlineIme, plan


def test_plan():
    assert plan("", "v") == (0, "v")
    assert plan("vie", "viê") == (1, "ê")
    assert plan("viê", "việ") == (1, "ệ")
    assert plan("việt", "việt") == (0, "")
    assert plan("tieng", "tiếng") == (3, "ếng")
    assert plan("a", "") == (1, "")


def test_plan_counts_precomposed_characters():
    decomposed = unicodedata.normalize("NFD", "việ")
    assert plan(decomposed, "việt") == (0, "t")


class Term:
    def __init__(self):
        self.screen = ""

    def feed_child(self, data: bytes):
        for ch in data.decode():
            self.screen = self.screen[:-1] if ch == BACKSPACE.decode() else self.screen + ch


class Im:
    def __init__(self):
        self.text = ""

    def get_preedit_string(self):
        return self.text, None, 0


def make():
    ime = InlineIme.__new__(InlineIme)   # skip GTK setup: only the mirroring logic is under test
    ime.term, ime.sent, ime._clear_id = Term(), "", 0
    ime._GLib = type("G", (), {"timeout_add": staticmethod(lambda ms, cb: 7),
                               "source_remove": staticmethod(lambda i: None)})
    return ime, Im()


def typing(ime, im, steps):
    for s in steps:
        im.text = s
        ime._on_preedit(im)


def test_word_is_typed_as_it_changes_and_commit_adds_nothing():
    ime, im = make()
    typing(ime, im, ["v", "vi", "vie", "viê", "viêt", "việt"])
    assert ime.term.screen == "việt"
    im.text = ""
    ime._on_preedit(im)                  # engine hides the preedit...
    ime._on_commit(im, "việt")           # ...then commits the same word
    assert ime.term.screen == "việt" and ime.sent == ""
    typing(ime, im, ["n", "na", "nam"])
    assert ime.term.screen == "việtnam"


def test_commit_before_preedit_is_hidden():
    ime, im = make()
    typing(ime, im, ["d", "đ", "đa", "đã"])
    ime._on_commit(im, "đã")
    im.text = ""
    ime._on_preedit(im)
    assert ime.term.screen == "đã"


def test_cancelled_preedit_is_erased():
    ime, im = make()
    ime.term.screen = "ls "
    typing(ime, im, ["a", "â"])
    im.text = ""
    ime._on_preedit(im)
    ime._clear()                         # no commit arrived
    assert ime.term.screen == "ls "
