"""Temas dos controles Tk e ttk da janela desktop."""

import sys
from tkinter import PhotoImage, Toplevel, font, ttk


DARK_THEME = "chatprobe-dark"
LIGHT_THEME = "chatprobe-light"
LISTBOX_OPTIONS = {
    "background": "background", "foreground": "foreground",
    "selectbackground": "selectBackground", "selectforeground": "selectForeground",
}
PALETTES = {
    LIGHT_THEME: {
        "canvas": "#f1f5f9", "surface": "#ffffff", "field": "#f8fafc",
        "text": "#0f172a", "muted": "#475569", "border": "#d5dfec",
        "hover": "#e5edff", "selected": "#dbeafe", "accent": "#2563eb",
        "accent_hover": "#1d4ed8", "cyan": "#0891b2", "violet": "#7c3aed",
        "warning": "#92400e", "success": "#047857", "error": "#be123c",
        "selection_text": "#1d4ed8", "active": "#1d4ed8",
        "user_speaker": "#1e40af", "user_message": "#dbeafe",
        "bot_speaker": "#065f46", "bot_message": "#dff8f0",
    },
    DARK_THEME: {
        "canvas": "#0b1120", "surface": "#172338", "field": "#101b2d",
        "text": "#f8fafc", "muted": "#a2b3cc", "border": "#2b3e58",
        "hover": "#263c59", "selected": "#243e62", "accent": "#2563eb",
        "accent_hover": "#1d4ed8", "cyan": "#22d3ee", "violet": "#a78bfa",
        "warning": "#fbbf24", "success": "#34d399", "error": "#fb7185",
        "selection_text": "#2563eb", "active": "#93c5fd",
        "user_speaker": "#bfdbfe", "user_message": "#204576",
        "bot_speaker": "#a7f3d0", "bot_message": "#183b3b",
    },
}


class ThemedDialog(Toplevel):
    def __init__(self, parent, title):
        super().__init__(parent)
        self.title(title)
        self.transient(parent)
        self.style = ttk.Style(self)
        self.bind("<<ThemeChanged>>", self.update_palette)
        self.bind("<Map>", self.update_palette)
        self.update_palette()

    def update_palette(self, event=None):
        if event is not None and event.widget is not self:
            return
        theme = self.style.theme_use()
        self.configure(background=self.style.lookup("TFrame", "background"))
        if sys.platform == "win32" and self.winfo_ismapped():
            self.update_caption(theme == DARK_THEME)

    def update_caption(self, dark):
        import ctypes
        from ctypes import wintypes

        try:
            top = ctypes.windll.user32.GetAncestor
            top.argtypes = (wintypes.HWND, wintypes.UINT)
            top.restype = wintypes.HWND
            attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
            attribute.argtypes = (wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
            handle = top(self.winfo_id(), 2)
            value = wintypes.BOOL(dark)
            attribute(handle, 20, ctypes.byref(value), ctypes.sizeof(value))
        except (AttributeError, OSError):
            pass


class DesktopTheme:
    def __init__(self, root):
        self.root = root
        self.style = ttk.Style(root)
        families = {family.casefold() for family in font.families(root)}
        family = next((name for name in ("Segoe UI", "DejaVu Sans", "Helvetica") if name.casefold() in families),
                      font.nametofont("TkDefaultFont", root=root).actual("family"))
        font.nametofont("TkDefaultFont", root=root).configure(family=family, size=10)
        self.navigation_images = []
        for theme, colors in PALETTES.items():
            if theme not in self.style.theme_names():
                self.style.theme_create(theme, parent="clam", settings=self.settings(colors, family))
                self.style.theme_settings(theme, self.navigation_settings(colors))

    def navigation_settings(self, colors):
        def pill(fill, outline=None, *, size=42):
            image = PhotoImage(master=self.root, width=size, height=size)
            for y in range(size):
                dy = max(0, 10 - y, y - (size - 11))
                left = 10 - int((100 - dy * dy) ** .5)
                image.put(outline or fill, to=(left, y, size - left, y + 1))
                if outline and 0 < y < size - 1:
                    inset = 10 - int(max(0, 81 - dy * dy) ** .5)
                    image.put(fill, to=(inset, y, size - inset, y + 1))
            self.navigation_images.append(image)
            return image

        card = pill(colors["surface"])
        selected = pill(colors["selected"])
        active_tab = pill(colors["accent"])
        hover = pill(colors["hover"])
        focus = pill(colors["surface"], colors["active"])
        selected_focus = pill(colors["selected"], colors["active"])
        tab_focus = pill(colors["accent"], colors["active"])
        pressed = pill(colors["accent_hover"])
        compact = pill(colors["field"], colors["border"], size=28)
        compact_focus = pill(colors["field"], colors["active"], size=28)
        compact_disabled = pill(colors["surface"], size=28)
        compact_hover = pill(colors["hover"], size=28)
        inset = pill(colors["field"], size=28)
        action_cards = {
            tone: (pill(colors["field"], colors[tone], size=32), pill(colors["field"], colors["border"], size=32))
            for tone in ("warning", "success", "error")
        }
        surface_options = {"border": 10, "sticky": "nsew", "width": 22, "height": 22}
        return {
            "Navigation.surface": {"element create": (
                "image", card, ("selected", "focus", tab_focus), ("focus", focus),
                ("selected", active_tab), ("active", hover), surface_options,
            )},
            "Navigation.TButton": {"layout": [
                ("Navigation.surface", {"sticky": "nsew", "children": [
                    ("Button.padding", {"sticky": "nsew", "children": [
                        ("Button.label", {"sticky": "nsew"}),
                    ]}),
                ]}),
            ]},
            "Card.surface": {"element create": (
                "image", card, ("selected", "focus", selected_focus), ("focus", focus),
                ("selected", selected), ("active", hover), surface_options,
            )},
            "Record.TButton": {"layout": [
                ("Card.surface", {"sticky": "nsew", "children": [
                    ("Button.padding", {"sticky": "nsew", "children": [
                        ("Button.label", {"sticky": "w"}),
                    ]}),
                ]}),
            ]},
            "Compact.surface": {"element create": (
                "image", compact, ("disabled", compact_disabled), ("focus", compact_focus),
                ("active", compact_hover), surface_options,
            )},
            "Compact.TButton": {"layout": [
                ("Compact.surface", {"sticky": "nsew", "children": [
                    ("Button.padding", {"sticky": "nsew", "children": [
                        ("Button.label", {"sticky": "nsew"}),
                    ]}),
                ]}),
            ]},
            **{f"Action{tone.title()}.surface": {"element create": (
                "image", normal, ("disabled", disabled), ("focus", compact_focus),
                ("active", compact_hover), surface_options,
            )} for tone, (normal, disabled) in action_cards.items()},
            **{f"Action{tone.title()}.TButton": {"layout": [
                (f"Action{tone.title()}.surface", {"sticky": "nsew", "children": [
                    ("Button.padding", {"sticky": "nsew", "children": [
                        ("Button.label", {"sticky": "nsew"}),
                    ]}),
                ]}),
            ]} for tone in action_cards},
            "Panel.surface": {"element create": ("image", card, surface_options)},
            "Rounded.TFrame": {"layout": [("Panel.surface", {"sticky": "nsew"})]},
            "TestInset.surface": {"element create": ("image", inset, surface_options)},
            "TestInset.TFrame": {"layout": [("TestInset.surface", {"sticky": "nsew"})]},
            "Card.TLabelframe": {"layout": [("Panel.surface", {"sticky": "nsew"})]},
            "Primary.surface": {"element create": (
                "image", active_tab, ("disabled", card), ("focus", tab_focus),
                ("active", pressed), surface_options,
            )},
            "Primary.TButton": {"layout": [
                ("Primary.surface", {"sticky": "nsew", "children": [
                    ("Button.padding", {"sticky": "nsew", "children": [
                        ("Button.label", {"sticky": "nsew"}),
                    ]}),
                ]}),
            ]},
        }

    @staticmethod
    def settings(colors, family):
        canvas, surface = colors["canvas"], colors["surface"]
        text, muted = colors["text"], colors["muted"]
        border, hover, selected = colors["border"], colors["hover"], colors["selected"]
        accent, accent_hover = colors["accent"], colors["accent_hover"]
        label_styles = {
            f"{tone}.State.TLabel": {"configure": {"foreground": colors[tone]}}
            for tone in ("active", "success", "warning", "error")
        }
        return {
            **label_styles,
            ".": {"configure": {
                "font": (family, 10), "background": canvas, "foreground": text,
                "fieldbackground": colors["field"], "bordercolor": border, "lightcolor": surface,
                "darkcolor": surface, "troughcolor": canvas, "selectbackground": selected,
                "selectforeground": text, "insertcolor": text, "focuscolor": accent,
            }},
            "Panel.TFrame": {"configure": {"background": surface}},
            "Panel.TLabel": {"configure": {"background": surface}},
            "PanelMuted.TLabel": {"configure": {"background": surface, "foreground": muted}},
            "PanelWarning.TLabel": {"configure": {"background": surface, "foreground": colors["warning"]}},
            "Section.TLabel": {"configure": {"font": (family, 14, "bold")}},
            "Meter.TLabel": {"configure": {"font": (family, 9, "bold")}},
            "PanelHeading.TLabel": {"configure": {"background": surface, "font": (family, 11, "bold")}},
            "ConversationTitle.TLabel": {"configure": {"background": surface,
                                                       "font": (family, 14, "bold")}},
            "ConversationIcon.TLabel": {"configure": {"background": selected, "padding": (7, 5)}},
            "TestModel.TFrame": {"configure": {"background": colors["field"]}},
            "ModelIcon.TLabel": {"configure": {"background": selected, "padding": (7, 5)}},
            "ModelCaption.TLabel": {"configure": {"background": colors["field"], "foreground": muted}},
            "ModelValue.TLabel": {"configure": {"background": colors["field"], "font": (family, 10, "bold")}},
            "FieldHint.TLabel": {"configure": {"background": colors["field"], "foreground": muted}},
            "Setup.TEntry": {"configure": {"padding": (8, 5)}},
            "Setup.TCombobox": {"configure": {"padding": (8, 5)},
                               "map": {"fieldbackground": [("readonly", colors["field"])]}},
            "Advanced.Compact.TButton": {"configure": {"anchor": "w", "padding": (8, 4),
                                                        "font": (family, 10, "bold")}},
            "Launch.Primary.TButton": {"configure": {"anchor": "center", "font": (family, 11, "bold")}},
            "TokenEstimate.TLabel": {"configure": {"background": surface, "foreground": colors["cyan"]}},
            **{f"Action{tone.title()}.TButton": {
                "configure": {"padding": (7, 3), "anchor": "center", "foreground": colors[tone],
                              "font": (family, 10, "bold")},
                "map": {"foreground": [("disabled", muted)]},
            } for tone in ("warning", "success", "error")},
            "Compact.TButton": {"configure": {"padding": (7, 3)}},
            "Arrow.Compact.TButton": {"configure": {"padding": (3, 1), "font": (family, 13, "bold")}},
            **{f"{tone}.Result.TLabel": {"configure": {"background": surface, "foreground": colors[tone],
                                                       "font": (family, 10, "bold")}}
               for tone in ("success", "warning", "error", "accent", "muted")},
            "Card.TLabelframe": {"configure": {"background": surface, "bordercolor": surface}},
            "Card.TLabelframe.Label": {"configure": {"background": surface, "font": (family, 11, "bold")}},
            "Brand.TLabel": {"configure": {"background": canvas, "font": (family, 20, "bold")}},
            "Version.TLabel": {"configure": {"background": selected, "foreground": text,
                                              "padding": (7, 2), "font": (family, 9, "bold")}},
            "State.TLabel": {"configure": {"background": surface, "foreground": text,
                                            "font": (family, 11, "bold")}},
            "Navigation.TButton": {
                "configure": {"padding": (10, 7), "background": canvas, "font": (family, 10, "bold"),
                              "borderwidth": 0, "relief": "flat"},
                "map": {"foreground": [("selected", "#ffffff"), ("!selected", muted)]},
            },
            "Record.TButton": {"configure": {"padding": (14, 10), "anchor": "w", "justify": "left"}},
            "Summary.TLabel": {"configure": {"background": surface, "font": (family, 20, "bold")}},
            "Horizontal.TProgressbar": {
                "configure": {"background": accent, "bordercolor": surface, "troughcolor": border,
                              "lightcolor": accent, "darkcolor": accent, "thickness": 8},
            },
            "TScrollbar": {"configure": {"background": surface, "arrowcolor": muted, "width": 13},
                           "map": {"background": [("active", hover)]}},
            "Treeview": {"configure": {"background": colors["field"], "fieldbackground": colors["field"],
                                       "rowheight": 27},
                         "map": {"background": [("selected", selected)], "foreground": [("selected", text)]}},
            "Queue.Treeview": {"configure": {"rowheight": 29}},
            "Pause.TButton": {"map": {"foreground": [("!disabled", colors["warning"])]}},
            "Resume.TButton": {"map": {"foreground": [("!disabled", colors["success"])]}},
            "Stop.TButton": {"map": {"foreground": [("!disabled", colors["error"])]}},
            "Toast.TLabel": {"configure": {"background": selected, "foreground": text,
                                          "font": (family, 10, "bold")}},
            "Subtitle.TLabel": {"configure": {"foreground": muted}},
            "Warning.TLabel": {"configure": {"foreground": colors["warning"]}},
            "TButton": {
                "configure": {"background": surface, "padding": (12, 6), "borderwidth": 0, "relief": "flat"},
                "map": {"foreground": [("disabled", muted)],
                        "background": [("pressed", selected), ("active", hover)]},
            },
            "Primary.TButton": {
                "configure": {"background": canvas, "foreground": "#ffffff",
                              "font": (family, 10, "bold")},
                "map": {"foreground": [("disabled", muted)],
                        "background": [("disabled", surface), ("pressed", accent_hover),
                                       ("active", accent_hover)]},
            },
            "TEntry": {
                "configure": {"padding": (6, 4)},
                "map": {"foreground": [("disabled", muted)],
                        "fieldbackground": [("readonly", surface)]},
            },
            "TCombobox": {
                "configure": {"padding": (6, 4)},
                "map": {"foreground": [("disabled", muted)],
                        "fieldbackground": [("disabled", canvas), ("readonly", surface)],
                        "arrowcolor": [("disabled", muted), ("!disabled", text)]},
            },
            "History.TNotebook.Tab": {"configure": {"padding": (7, 5)}},
            "Settings.TNotebook.Tab": {"configure": {"padding": (13, 9), "font": (family, 10, "bold")}},
            "Sash": {"configure": {"sashthickness": 8, "background": border}},
            "TNotebook": {"configure": {"tabmargins": (0, 2, 0, 0)}},
            "TNotebook.Tab": {
                "configure": {"padding": (16, 8)},
                "map": {"background": [("selected", selected), ("active", hover)]},
            },
            "TLabelframe": {"configure": {"relief": "flat", "borderwidth": 0}},
            "TLabelframe.Label": {"configure": {"font": (family, 10, "bold")}},
            "TCheckbutton": {"configure": {
                "indicatorbackground": surface, "indicatorforeground": text, "padding": (0, 3),
            }},
        }

    def apply(self, dark):
        theme = DARK_THEME if dark else LIGHT_THEME
        self.style.theme_use(theme)
        palette = PALETTES[theme]
        background, field, foreground = palette["canvas"], palette["surface"], palette["text"]
        self.root.configure(background=background)
        colors = {
            "background": field, "foreground": foreground,
            "selectbackground": palette["selected"], "selectforeground": foreground,
        }
        for option, color in colors.items():
            self.root.option_add(f"*TCombobox*Listbox.{LISTBOX_OPTIONS[option]}", color)
        self._color_lists(str(self.root), colors)
        return palette

    def _color_lists(self, window, colors):
        tk = self.root.tk
        for child in tk.splitlist(tk.call("winfo", "children", window)):
            if tk.call("winfo", "class", child) == "Listbox":
                for option, color in colors.items():
                    tk.call(child, "configure", f"-{option}", color)
            self._color_lists(child, colors)
