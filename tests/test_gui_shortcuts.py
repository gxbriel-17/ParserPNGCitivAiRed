import tkinter as tk
import unittest
from types import SimpleNamespace
from tkinter import ttk

from core.gui_shortcuts import install_shortcuts, shortcut_key


class ShortcutTests(unittest.TestCase):
    def test_key_normalization(self):
        self.assertEqual(shortcut_key(SimpleNamespace(keysym="V", keycode=86)), "v")
        self.assertEqual(shortcut_key(SimpleNamespace(keysym="Return", keycode=13)), "return")

    def test_remaining_time_format(self):
        from civitai_gui import format_remaining_seconds
        self.assertEqual(format_remaining_seconds(65), "1:05")
        self.assertEqual(format_remaining_seconds(3661), "1:01:01")
        self.assertEqual(format_remaining_seconds(-5), "0:00")

    def test_editing_and_window_actions(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display unavailable")
        try:
            entry = ttk.Entry(root)
            entry.pack()
            calls = []
            install_shortcuts(root, {"s": lambda: calls.append("save")})
            root.update()
            entry.focus_force()
            root.update()
            root.clipboard_clear()
            root.clipboard_append("example")
            def ctrl(key):
                # Windows Tk may report keysym "??" for synthetic key events.
                entry.event_generate("<Control-KeyPress>", keycode=ord(key.upper()))
            ctrl("v")
            root.update()
            self.assertEqual(entry.get(), "example")
            ctrl("a")
            self.assertTrue(entry.selection_present())
            ctrl("x")
            root.update()
            self.assertEqual(entry.get(), "")
            ctrl("z")
            root.update()
            self.assertEqual(entry.get(), "example")
            ctrl("s")
            root.update()
            self.assertEqual(calls, ["save"])
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
