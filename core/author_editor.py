"""Desktop editor for the portable author policy."""
import json
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .gallery_integrity import author_path, load_authors, parse_authors, save_authors


def open_author_editor(parent):
    path = author_path()
    try:
        config = load_authors(path)
    except (OSError, ValueError) as error:
        messagebox.showerror("Чёрный список авторов", str(error), parent=parent)
        return
    win = tk.Toplevel(parent)
    win.title("Чёрный список авторов")
    win.geometry("650x480")
    win.transient(parent)
    win.grab_set()
    frame = ttk.Frame(win, padding=12)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Исключает аккаунты целиком. Фильтр промптов работает отдельно.", wraplength=600).pack(anchor="w")
    enabled = tk.BooleanVar(value=config["enabled"])
    unknown = tk.BooleanVar(value=config["allow_unknown"])
    ttk.Checkbutton(frame, text="Включить список авторов", variable=enabled).pack(anchor="w")
    ttk.Checkbutton(frame, text="Разрешать изображения с неизвестным автором", variable=unknown).pack(anchor="w")
    search = tk.StringVar()
    ttk.Entry(frame, textvariable=search).pack(fill="x", pady=6)
    count = ttk.Label(frame)
    count.pack(anchor="w")
    listing = tk.Listbox(frame, selectmode="extended", exportselection=False)
    listing.pack(fill="both", expand=True)
    entries = config["entries"]
    visible = []

    def refresh(*_):
        listing.delete(0, "end")
        visible.clear()
        for entry in entries:
            line = f'{entry["value"]} · {entry["kind"]} · {entry["source"]}'
            if search.get().casefold() in line.casefold():
                visible.append(entry)
                listing.insert("end", line)
        count.configure(text=f"В списке: {len(entries)}")

    def add_text(text):
        incoming = parse_authors(text)
        merged = {(e["kind"], e["value"]): e for e in entries}
        merged.update({(e["kind"], e["value"]): e for e in incoming})
        entries[:] = merged.values()
        refresh()

    bulk = tk.Text(frame, height=3)
    bulk.pack(fill="x", pady=6)
    ttk.Label(frame, text="Вставьте username, ссылки профилей или ID через запятую или с новой строки.").pack(anchor="w")

    def add():
        try:
            add_text(bulk.get("1.0", "end"))
            bulk.delete("1.0", "end")
        except ValueError as error:
            messagebox.showerror("Ошибка списка", str(error), parent=win)

    def remove():
        selected = [visible[i] for i in listing.curselection()]
        entries[:] = [e for e in entries if e not in selected]
        refresh()

    def import_file():
        filename = filedialog.askopenfilename(parent=win, filetypes=[("JSON / TXT", "*.json *.txt"), ("Все файлы", "*.*")])
        if filename:
            try:
                text = Path(filename).read_text(encoding="utf-8-sig")
                raw = json.loads(text) if text.lstrip().startswith("{") else None
                if isinstance(raw, dict) and "entries" in raw:
                    from .gallery_integrity import author_config
                    imported = author_config(raw)
                    entries[:] = imported["entries"]
                    enabled.set(imported["enabled"])
                    unknown.set(imported["allow_unknown"])
                    refresh()
                else:
                    add_text(text)
            except (OSError, ValueError) as error:
                messagebox.showerror("Импорт", str(error), parent=win)

    def export_file():
        filename = filedialog.asksaveasfilename(parent=win, defaultextension=".json", filetypes=[("JSON", "*.json"), ("TXT", "*.txt")])
        if filename:
            data = {"version": 1, "enabled": enabled.get(), "allow_unknown": unknown.get(), "entries": entries}
            try:
                Path(filename).write_text("\n".join(e["value"] for e in entries) if filename.lower().endswith(".txt")
                                          else json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            except OSError as error:
                messagebox.showerror("Экспорт", str(error), parent=win)

    def save():
        try:
            save_authors(path, {"enabled": enabled.get(), "allow_unknown": unknown.get(), "entries": entries})
            win.destroy()
        except (OSError, ValueError) as error:
            messagebox.showerror("Сохранение", str(error), parent=win)

    buttons = ttk.Frame(frame)
    buttons.pack(fill="x", pady=6)
    for label, callback in (("Добавить", add), ("Удалить", remove), ("Импорт", import_file),
                            ("Экспорт", export_file), ("Сохранить", save)):
        ttk.Button(buttons, text=label, command=callback).pack(side="left", padx=3)
    search.trace_add("write", refresh)
    refresh()
