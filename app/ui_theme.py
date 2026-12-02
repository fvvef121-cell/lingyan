"""Shared Windows UI palette and ttk styles for LingYan."""
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk

FONT = "Microsoft YaHei UI"
PAGE = "#F4F1F2"
SURFACE = "#FFFFFF"
SUBTLE = "#FAF8F9"
INK = "#28212B"
MUTED = "#645C68"
BORDER = "#DED8DE"
FIELD_BORDER = "#B5ADB8"
BRAND = "#312638"
HEADER_PANEL = "#43354D"
HEADER_TEXT = "#E7DCEE"
ACCENT = "#674778"
ACCENT_HOVER = "#583B69"
ACCENT_PRESSED = "#493155"
ACCENT_TINT = "#EFE8F2"
DANGER = "#B42318"
DANGER_TINT = "#FFF1F0"
DISABLED = "#ECE8EC"


def configure_theme(root, px):
    root.configure(background=PAGE)
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        root.tk.call("font", "configure", name, "-family", FONT, "-size", 10)

    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=SURFACE, foreground=INK, font=(FONT, 10),
                    bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER,
                    focuscolor=ACCENT)
    style.configure("Page.TFrame", background=PAGE)
    style.configure("Header.TFrame", background=BRAND)
    style.configure("Heading.TLabel", background=SURFACE, foreground=INK, font=(FONT, 13, "bold"))
    style.configure("DialogTitle.TLabel", background=SURFACE, foreground=INK, font=(FONT, 16, "bold"))
    style.configure("Field.TLabel", background=SURFACE, foreground=MUTED)
    style.configure("PageHint.TLabel", background=PAGE, foreground=MUTED)
    style.configure("PageError.TLabel", background=PAGE, foreground=DANGER)
    style.configure("CardHint.TLabel", background=SURFACE, foreground=MUTED)
    style.configure("TCheckbutton", background=SURFACE, foreground=INK,
                    indicatorcolor=SURFACE, indicatormargin=(0, 0, px(6), 0), focuscolor=ACCENT)
    style.map("TCheckbutton", indicatorcolor=[("selected", ACCENT), ("!selected", SURFACE)])

    if "vista" in style.theme_names():
        style.element_create("LingYan.indicator", "from", "vista", "Checkbutton.indicator")
        style.layout("TCheckbutton", [("Checkbutton.padding", {"sticky": "nswe", "children": [
            ("LingYan.indicator", {"side": "left", "sticky": ""}),
            ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
                ("Checkbutton.label", {"sticky": "nswe"})]})
        ]})])

    for name in ("TEntry", "TCombobox", "TSpinbox"):
        style.configure(name, padding=(px(8), px(5)), fieldbackground=SURFACE, background=SUBTLE,
                        arrowcolor=INK, bordercolor=FIELD_BORDER, lightcolor=SURFACE, darkcolor=SURFACE)
        style.map(name, fieldbackground=[("disabled", DISABLED), ("readonly", SURFACE)],
                  foreground=[("disabled", MUTED), ("!disabled", INK)],
                  bordercolor=[("focus", ACCENT), ("!focus", FIELD_BORDER)],
                  selectbackground=[("focus", ACCENT_PRESSED)], selectforeground=[("focus", SURFACE)])
    root.option_add("*TCombobox*Listbox.font", (FONT, 10))
    root.option_add("*TCombobox*Listbox.background", SURFACE)
    root.option_add("*TCombobox*Listbox.foreground", INK)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT_PRESSED)
    root.option_add("*TCombobox*Listbox.selectForeground", SURFACE)

    # Nine-slice surfaces keep rounded corners crisp at every window size and DPI.
    images = []
    root._theme_images = images

    def surface(name, fill, edge, radius, outside, states=()):
        def tile(color, outline):
            corner = px(radius)
            # ttk tiles the inner pixels. A tiny center means thousands of GDI draws per card.
            side = 2 * corner + px(64)
            art = Image.new("RGB", (side * 3, side * 3), outside)
            ImageDraw.Draw(art).rounded_rectangle((0, 0, side * 3 - 1, side * 3 - 1),
                radius=corner * 3, fill=color, outline=outline, width=max(3, px(1) * 3))
            photo = ImageTk.PhotoImage(art.resize((side, side), Image.Resampling.LANCZOS), master=root)
            images.append(photo)
            return photo
        variants = [(*spec, tile(color, outline)) for spec, color, outline in states]
        style.element_create(name, "image", tile(fill, edge), *variants, border=px(radius)+1, padding=0,
                             width=2*px(radius)+4, height=2*px(radius)+4, sticky="nsew")

    for name, fill, edge in (("Card", SURFACE, BORDER), ("Studio", BRAND, BRAND)):
        surface(name+".surface", fill, edge, 16, PAGE)
        style.layout(name+".TFrame", [(name+".surface", {"sticky": "nsew", "children": [
            ("Frame.padding", {"sticky": "nsew"})]})])
        style.configure(name+".TFrame", background=PAGE, borderwidth=0)

    for name, fill, ink, hover, pressed, edge, pad in (
        ("TButton", SURFACE, INK, ACCENT_TINT, DISABLED, BORDER, (12, 8)),
        ("Primary.TButton", ACCENT, SURFACE, ACCENT_HOVER, ACCENT_PRESSED, ACCENT, (16, 8)),
        ("Save.TButton", ACCENT, SURFACE, ACCENT_HOVER, ACCENT_PRESSED, ACCENT, (16, 8)),
        ("Reset.TButton", SURFACE, INK, ACCENT_TINT, DISABLED, BORDER, (12, 8)),
        ("Record.TButton", "#E6C9EF", BRAND, "#F3DFFA", "#DAB7E5", "#E6C9EF", (16, 8)),
        ("Replay.TButton", BRAND, HEADER_TEXT, HEADER_PANEL, "#54425D", "#766480", (12, 8)),
        ("Stop.TButton", DANGER_TINT, DANGER, "#FFE4E1", "#FDD9D5", "#D5928C", (12, 8)),
        ("Danger.TButton", DANGER_TINT, DANGER, "#FFE4E1", "#FDD9D5", "#D5928C", (12, 8)),
        ("Quiet.TButton", SUBTLE, INK, ACCENT_TINT, DISABLED, BORDER, (10, 5)),
        ("Nav.TRadiobutton", PAGE, MUTED, ACCENT_TINT, ACCENT_TINT, PAGE, (16, 6)),
    ):
        is_nav = name.startswith("Nav")
        on_dark = name in ("Record.TButton", "Replay.TButton", "Stop.TButton")
        disabled = HEADER_PANEL if on_dark else DISABLED
        states = [(("disabled",), disabled, disabled),
                  (("focus",), hover, "#B689C9" if on_dark else ACCENT_PRESSED),
                  (("pressed",), pressed, edge)]
        if is_nav:
            states.append((("selected",), "#E8DFEB", "#E8DFEB"))
        states.append((("active",), hover, edge))
        element = name+".surface"
        outside = BRAND if on_dark else PAGE if is_nav or name.startswith(("Save", "Reset")) else SURFACE
        surface(element, fill, edge, 8, outside, states)
        label = "Radiobutton.label" if is_nav else "Button.label"
        style.layout(name, [(element, {"sticky":"nsew", "children":[
            ("Button.padding", {"sticky":"nsew", "children":[(label, {"sticky":""})]})]})])
        style.configure(name, foreground=ink, background=BRAND if on_dark else PAGE,
                        font=(FONT, 10, "bold" if is_nav or name.startswith(("Primary", "Save", "Record")) else "normal"),
                        width=0, padding=tuple(px(v) for v in pad), anchor="center")
        style.map(name, foreground=[("disabled", "#C7B6CF" if on_dark else MUTED),
                                    ("selected", ACCENT_PRESSED), ("!disabled", ink)])
    style.configure("TopTitle.TLabel", background=PAGE, foreground=INK, font=(FONT, 17, "bold"))
    style.configure("PanelTitle.TLabel", background=BRAND, foreground=SURFACE, font=(FONT, 18, "bold"))
    style.configure("Session.TLabel", background=BRAND, foreground=HEADER_TEXT, font=(FONT, 10), padding=0)
    style.configure("Small.TLabel", background=PAGE, foreground=MUTED, font=(FONT, 9))
    style.configure("TSeparator", background=BORDER, bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER)
    style.configure("Vertical.TScrollbar", arrowsize=px(10), background=BORDER, troughcolor=SURFACE,
                    bordercolor=SURFACE, lightcolor=BORDER, darkcolor=BORDER, gripcount=0)
    style.configure("Horizontal.TProgressbar", troughcolor=DISABLED, background=ACCENT,
                    lightcolor=ACCENT, darkcolor=ACCENT, bordercolor=DISABLED, thickness=px(8))
