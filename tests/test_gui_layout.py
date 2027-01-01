import tkinter as tk
import unittest
from tkinter import ttk

from civitai_gui import CivitaiGui


class GuiLayoutTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.app = CivitaiGui(self.root)

    def test_resizing_keeps_grid_controls_separate(self):
        self.root.deiconify()
        for geometry in ("1440x850", "1280x720", "800x650"):
            with self.subTest(geometry=geometry):
                self.root.geometry(geometry)
                self.root.update_idletasks()

                def check(widget):
                    occupied = set()
                    for child in widget.winfo_children():
                        info = child.grid_info()
                        if info:
                            row, col = int(info["row"]), int(info["column"])
                            cells = {(r, c)
                                     for r in range(row, row + int(info["rowspan"]))
                                     for c in range(col, col + int(info["columnspan"]))}
                            self.assertFalse(occupied & cells, str(widget))
                            occupied.update(cells)
                        check(child)

                check(self.root)

    def test_advanced_filter_can_be_opened_and_closed(self):
        def buttons(widget):
            for child in widget.winfo_children():
                if isinstance(child, ttk.Button):
                    yield child
                yield from buttons(child)

        candidates = list(buttons(self.root))
        toggle = next(button for button in candidates
                      if button.cget("text") in ("Развернуть", "Свернуть"))
        initial = self.app.advanced_open_var.get()
        toggle.invoke()
        self.assertEqual(self.app.advanced_open_var.get(), not initial)
        toggle.invoke()
        self.assertEqual(self.app.advanced_open_var.get(), initial)
