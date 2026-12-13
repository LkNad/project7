"""Exercise Tk bindings without changing the system clipboard."""
from types import SimpleNamespace

import pytest

tk = pytest.importorskip("tkinter")
from parser_window import create_url_field, windows_shortcut


@pytest.fixture
def field():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tk display unavailable")
    root.withdraw()
    try:
        yield create_url_field(root)
    finally:
        root.destroy()


def test_paste_replaces_old_link(field, monkeypatch):
    url = "https://www.cian.ru/cat.php?deal_type=sale&region=1&street=Тверская%2015"
    monkeypatch.setattr(field, "clipboard_get", lambda: "  " + url + "\r\n")
    field.insert(0, "old")
    button = next(w for w in field.master.winfo_children() if w.winfo_class() == "TButton")
    button.invoke()
    assert field.get() == url
    field.event_generate("<<Paste>>")
    assert field.get() == url
    field.delete(0, "end")
    event = SimpleNamespace(widget=field, keycode=86, keysym="Cyrillic_em")
    assert windows_shortcut(event) == "break"
    assert field.get() == url


def test_empty_clipboard_keeps_previous_link(field, monkeypatch):
    monkeypatch.setattr(field, "clipboard_get", lambda: "  ")
    messages = []
    monkeypatch.setattr("parser_window.messagebox.showinfo", lambda *a, **k: messages.append(a))
    field.insert(0, "https://www.cian.ru/kupit-kvartiru/")
    field.event_generate("<<Paste>>")
    assert messages and field.get() == "https://www.cian.ru/kupit-kvartiru/"
