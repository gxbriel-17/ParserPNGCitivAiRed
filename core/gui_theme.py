"""Small, DPI-independent image elements for the Tk theme."""
import tkinter as tk


def install_rounded_elements(root, style, tokens):
    images = []

    def shape(fill, edge, radius=8, size=24):
        image = tk.PhotoImage(master=root, width=size, height=size)
        for y in range(size):
            dy = max(radius - y, y - (size - radius - 1), 0)
            inset = max(0, radius - int(max(0, radius * radius - dy * dy) ** 0.5))
            left, right = inset, size - inset
            image.put(edge, to=(left, y, right, y + 1))
            if 0 < y < size - 1 and right - left > 2:
                image.put(fill, to=(left + 1, y, right - 1, y + 1))
        images.append(image)
        return image

    card = shape(tokens["surface"], tokens["border"])
    style.element_create("RoundCard", "image", card, border=9, padding=0, sticky="nsew")
    style.layout("Card.TFrame", [("RoundCard", {"sticky": "nsew", "children": [
        ("Frame.padding", {"sticky": "nsew"})
    ]})])
    field = shape(tokens["surface_alt"], "#9aabba", 6)
    focus = shape(tokens["surface_alt"], tokens["accent"], 6)
    style.element_create("RoundField", "image", field, ("focus", focus),
                         border=7, padding=0, sticky="nsew")
    style.layout("TEntry", [("RoundField", {"sticky": "nsew", "children": [
        ("Entry.padding", {"sticky": "nsew", "children": [("Entry.textarea", {"sticky": "nsew"})]})
    ]})])
    style.layout("TCombobox", [
        ("Combobox.downarrow", {"side": "right", "sticky": "ns"}),
        ("RoundField", {"sticky": "nsew", "children": [
            ("Combobox.padding", {"sticky": "nsew", "children": [
                ("Combobox.textarea", {"sticky": "nsew"})
            ]})
        ]})
    ])

    def button(name, fill, edge, hover, foreground):
        normal = shape(fill, edge, 7)
        active = shape(hover, edge, 7)
        disabled = shape("#e0e6ec", "#cbd6e2", 7)
        element = name + "Round"
        style.element_create(element, "image", normal, ("disabled", disabled),
                             ("active", active), border=8, padding=0, sticky="nsew")
        style.layout(name, [(element, {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [
                ("Button.label", {"sticky": "nsew"})
            ]})
        ]})])
        style.configure(name, foreground=foreground)
        style.map(name, foreground=[("disabled", "#657589"), ("!disabled", foreground)])

    button("TButton", "#e3eaf1", "#bacbd9", "#d1e0e9", tokens["ink"])
    button("Primary.TButton", tokens["accent"], tokens["accent_active"], "#096b70", "white")
    button("Nav.TButton", tokens["nav_bg"], tokens["nav_active"], tokens["nav_active"], "white")
    button("SelectedNav.TButton", tokens["accent"], tokens["accent_active"], tokens["accent_active"], "white")
    return images


def make_icons(root):
    """Create small line icons without requiring external assets."""
    paths = {
        "gallery": [[(2,3),(14,3),(14,13),(2,13),(2,3)], [(3,11),(7,7),(9,9),(11,6),(14,10)]],
        "filter": [[(2,3),(14,3),(9,9),(9,14),(6,12),(6,9),(2,3)]],
        "queue": [[(2,6),(8,3),(14,6),(8,9),(2,6)], [(2,10),(8,13),(14,10)]],
        "folder": [[(2,5),(2,3),(7,3),(9,5),(14,5),(14,13),(2,13),(2,5)]],
        "log": [[(4,2),(11,2),(14,5),(14,14),(4,14),(4,2)], [(7,8),(11,8)], [(7,11),(11,11)]],
        "download": [[(8,2),(8,10)], [(4,7),(8,11),(12,7)], [(2,11),(2,14),(14,14),(14,11)]],
    }
    icons = {}
    for name, strokes in paths.items():
        image = tk.PhotoImage(master=root, width=16, height=16)
        for stroke in strokes:
            for (x0, y0), (x1, y1) in zip(stroke, stroke[1:]):
                steps = max(abs(x1-x0), abs(y1-y0), 1)
                for i in range(steps + 1):
                    x = round(x0 + (x1-x0) * i / steps)
                    y = round(y0 + (y1-y0) * i / steps)
                    image.put("white", to=(x, y, x+1, y+1))
        icons[name] = image
    return icons
