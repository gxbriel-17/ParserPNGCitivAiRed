"""Keyboard shortcuts for Tk windows, including non-Latin Windows layouts."""
from __future__ import annotations

import sys
import tkinter as tk
from tkinter import ttk
from collections.abc import Callable


def shortcut_key(event: tk.Event) -> str:
    key = str(event.keysym).lower()
    if key in {"return", "kp_enter", "escape", "f1"}:
        return "return" if key == "kp_enter" else key
    if len(key) == 1 and key.isascii() and key.isalpha():
        return key
    # Windows virtual-key codes retain the Latin shortcut key on Russian layouts.
    if sys.platform == "win32" and 65 <= event.keycode <= 90:
        return chr(event.keycode).lower()
    return key


def install_shortcuts(
    window: tk.Misc,
    actions: dict[str, Callable[[], object]],
    *,
    close: Callable[[], object] | None = None,
    help_action: Callable[[], object] | None = None,
    fallback_actions: dict[str, Callable[[], object]] | None = None,
) -> None:
    """Install Ctrl+key actions and standard editing shortcuts in this window."""
    histories: dict[tk.Misc, tuple[list[str], list[int]]] = {}

    def capture(widget: tk.Misc) -> None:
        if widget not in histories:
            return
        try:
            values, index = histories[widget]
            value = widget.get()
            if value != values[index[0]]:
                del values[index[0] + 1:]
                values.append(value)
                if len(values) > 100:
                    del values[0]
                index[0] = len(values) - 1
        except tk.TclError:
            pass

    def handle(event: tk.Event) -> str | None:
        # Leave Ctrl+Alt combinations available for AltGr and input methods.
        if event.state & 0x20000:
            return None
        key = shortcut_key(event)
        widget = event.widget
        if key in actions:
            actions[key]()
            return "break"
        if isinstance(widget, (tk.Text, tk.Entry, ttk.Entry, tk.Listbox)):
            try:
                if key == "a":
                    if isinstance(widget, tk.Text):
                        widget.tag_add("sel", "1.0", "end-1c")
                        widget.mark_set("insert", "end-1c")
                    elif isinstance(widget, tk.Listbox):
                        if str(widget.cget("selectmode")) in ("extended", "multiple"):
                            widget.selection_set(0, "end")
                    else:
                        widget.selection_range(0, "end")
                        widget.icursor("end")
                    return "break"
                if key in {"c", "v", "x"}:
                    # Tk already maps Latin Ctrl+C/V/X to virtual events.
                    # Generating them again can paste twice on Windows.
                    if str(event.keysym).lower() == key and not isinstance(widget, tk.Listbox):
                        return None
                    if isinstance(widget, tk.Listbox):
                        if key == "c" and widget.curselection():
                            widget.clipboard_clear()
                            widget.clipboard_append("\n".join(widget.get(i) for i in widget.curselection()))
                    else:
                        widget.event_generate({"c": "<<Copy>>", "v": "<<Paste>>", "x": "<<Cut>>"}[key])
                    return "break"
                if isinstance(widget, tk.Text) and key in {"z", "y"}:
                    try:
                        if key == "y" or event.state & 1:
                            widget.edit_redo()
                        else:
                            widget.edit_undo()
                    except tk.TclError:
                        pass
                    return "break"
                if widget in histories and key in {"z", "y"}:
                    capture(widget)
                    values, index = histories[widget]
                    step = 1 if key == "y" or event.state & 1 else -1
                    target = index[0] + step
                    if 0 <= target < len(values):
                        index[0] = target
                        widget.delete(0, "end")
                        widget.insert(0, values[target])
                        widget.icursor("end")
                    return "break"
            except tk.TclError:
                return "break"
        if fallback_actions and key in fallback_actions:
            fallback_actions[key]()
            return "break"
        return None

    def visit(widget: tk.Misc) -> None:
        if isinstance(widget, (tk.Text, tk.Entry, ttk.Entry, tk.Listbox)):
            if isinstance(widget, tk.Text) and str(widget.cget("state")) != "disabled":
                widget.configure(undo=True)
            if isinstance(widget, (tk.Entry, ttk.Entry)) and str(widget.cget("state")) == "normal":
                histories[widget] = ([widget.get()], [0])
                for sequence in ("<KeyRelease>", "<<Paste>>", "<<Cut>>"):
                    widget.bind(sequence, lambda _event, w=widget: w.after_idle(capture, w), add="+")
            widget.bind("<Control-KeyPress>", handle, add="+")
        for child in widget.winfo_children():
            if not isinstance(child, tk.Toplevel):
                visit(child)

    visit(window)
    window.bind("<Control-KeyPress>", handle, add="+")
    if close:
        window.bind("<Escape>", lambda _event: (close(), "break")[1], add="+")
    if help_action:
        window.bind("<F1>", lambda _event: (help_action(), "break")[1], add="+")
