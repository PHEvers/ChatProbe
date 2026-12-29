"""Temas dos controles Tk e ttk da janela desktop."""

import sys
from tkinter import Toplevel, font, ttk

from src.chatprobe.desktop_graphics import icon_image, rounded_image


DARK_THEME = "chatprobe-dark"
LIGHT_THEME = "chatprobe-light"
LISTBOX_OPTIONS = {
    "background": "background", "foreground": "foreground",
    "selectbackground": "selectBackground", "selectforeground": "selectForeground",
}
PALETTES = {
    LIGHT_THEME: {
        "canvas": "#f2f5fa", "surface": "#ffffff", "field": "#f7f9fc",
        "text": "#182337", "muted": "#53637a", "border": "#cdd7e5",
        "hover": "#edf2fb", "selected": "#e1ebfb", "accent": "#2857bb",
        "accent_hover": "#1d4ed8", "cyan": "#0891b2", "violet": "#7c3aed",
        "warning": "#92400e", "success": "#047857", "error": "#be123c",
        "selection_text": "#1d4ed8", "active": "#1d4ed8",
        "user_speaker": "#1e40af", "user_message": "#dbeafe",
        "bot_speaker": "#065f46", "bot_message": "#dff8f0",
    },
    DARK_THEME: {
        "canvas": "#101621", "surface": "#1a2332", "field": "#131b28",
        "text": "#edf2fa", "muted": "#aebbd0", "border": "#344358",
        "hover": "#29374e", "selected": "#2a4062", "accent": "#3d64c5",
        "accent_hover": "#1d4ed8", "cyan": "#22d3ee", "violet": "#a78bfa",
        "warning": "#fbbf24", "success": "#34d399", "error": "#fb7185",
        "selection_text": "#2563eb", "active": "#93c5fd",
        "user_speaker": "#bfdbfe", "user_message": "#204576",
        "bot_speaker": "#a7f3d0", "bot_message": "#183b3b",
    },
}


def enable_windows_dpi():
    """Render at the Windows system DPI before Tk opens its first window."""
    if sys.platform != "win32":
        return
    import ctypes

    try:
        # System awareness matches Tk's process-wide font scaling.
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        ctypes.windll.user32.SetProcessDPIAware()


def update_windows_caption(window, dark):
    if sys.platform != "win32" or not window.winfo_ismapped():
        return
    import ctypes
    from ctypes import wintypes

    try:
        top = ctypes.windll.user32.GetAncestor
        top.argtypes = (wintypes.HWND, wintypes.UINT)
        top.restype = wintypes.HWND
        attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
        attribute.argtypes = (wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
        value = wintypes.BOOL(dark)
        attribute(top(window.winfo_id(), 2), 20, ctypes.byref(value), ctypes.sizeof(value))
    except (AttributeError, OSError):
        pass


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
        update_windows_caption(self, theme == DARK_THEME)


class DesktopTheme:
    def __init__(self, root):
        self.root = root
        self.style = ttk.Style(root)
        families = {family.casefold() for family in font.families(root)}
        family = next((name for name in ("Segoe UI", "DejaVu Sans", "Helvetica") if name.casefold() in families),
                      font.nametofont("TkDefaultFont", root=root).actual("family"))
        font.nametofont("TkDefaultFont", root=root).configure(family=family, size=10)
        self.navigation_images = []
        self.scale = max(1, min(3, float(root.tk.call('tk', 'scaling')) * .75))
        root.bind('<Map>', self.update_caption, add='+')
        for theme, colors in PALETTES.items():
            if theme not in self.style.theme_names():
                self.style.theme_create(theme, parent="clam", settings=self.settings(colors, family))
                self.style.theme_settings(theme, self.navigation_settings(colors))

    def navigation_settings(self, colors):
        radius = round(8 * self.scale)

        def pill(fill, outline=None, *, size=42):
            extent = round(size * self.scale)
            image = rounded_image(self.root, extent, extent, radius, fill, outline)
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
        surface_options = {"border": radius + 1, "padding": 0, "sticky": "nsew", "width": 18, "height": 18}
        quiet = pill(colors["surface"], colors["border"], size=28)
        arrow = icon_image(self.root, "chevron", colors["muted"], round(16 * self.scale))
        self.navigation_images.append(arrow)
        field_states = ("image", compact, ("disabled", compact_disabled), ("focus", compact_focus), surface_options)
        return {
            "CleanEntry.field": {"element create": field_states},
            "TEntry": {"layout": [("CleanEntry.field", {"sticky": "nsew", "children": [
                ("Entry.padding", {"sticky": "nsew", "children": [("Entry.textarea", {"sticky": "nsew"})]}),
            ]})]},
            "CleanCombo.field": {"element create": field_states},
            "CleanCombo.downarrow": {"element create": ("image", arrow, {"width": arrow.width() + 8})},
            "TCombobox": {"layout": [("CleanCombo.field", {"sticky": "nsew", "children": [
                ("CleanCombo.downarrow", {"side": "right", "sticky": ""}),
                ("Combobox.padding", {"sticky": "nsew", "children": [
                    ("Combobox.textarea", {"sticky": "nsew"}),
                ]}),
            ]})]},
            "Quiet.surface": {"element create": (
                "image", quiet, ("focus", focus), ("pressed", selected), ("active", hover), surface_options,
            )},
            "Quiet.TButton": {"layout": [("Quiet.surface", {"sticky": "nsew", "children": [
                ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]}),
            ]})]},
            "Quiet.TMenubutton": {"layout": [("Quiet.surface", {"sticky": "nsew", "children": [
                ("Menubutton.indicator", {"side": "right", "sticky": ""}),
                ("Menubutton.padding", {"sticky": "we", "children": [("Menubutton.label", {"side": "left"})]}),
            ]})]},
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
            "TScrollbar": {"configure": {"background": border, "arrowcolor": muted, "width": 11,
                                          "gripcount": 0, "relief": "flat", "borderwidth": 0,
                                          "troughcolor": colors["field"], "lightcolor": border, "darkcolor": border},
                           "map": {"background": [("active", muted)]}},
            **{f"{axis}.TScrollbar": {"layout": [(f"{axis}.Scrollbar.trough", {
                "sticky": edge, "children": [(f"{axis}.Scrollbar.thumb", {"sticky": "nsew"})],
            })]} for axis, edge in (("Vertical", "ns"), ("Horizontal", "ew"))},
            "Quiet.TButton": {"configure": {"padding": (10, 5)}},
            "TMenubutton": {"configure": {"background": surface, "foreground": text,
                                          "arrowcolor": muted, "relief": "flat", "padding": (9, 5)},
                            "map": {"background": [("active", hover)], "foreground": [("disabled", muted)]}},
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
            "Sash": {"configure": {"sashthickness": 8, "background": canvas, "gripcount": 0}},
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
        self.update_caption()
        for option, color in {"background": field, "foreground": foreground, "activeBackground": palette["selected"],
                              "activeForeground": foreground}.items():
            self.root.option_add(f"*Menu.{option}", color)
        colors = {
            "background": field, "foreground": foreground,
            "selectbackground": palette["selected"], "selectforeground": foreground,
        }
        for option, color in colors.items():
            self.root.option_add(f"*TCombobox*Listbox.{LISTBOX_OPTIONS[option]}", color)
        self._color_lists(str(self.root), colors)
        return palette

    def update_caption(self, event=None):
        if event is None or event.widget is self.root:
            update_windows_caption(self.root, self.style.theme_use() == DARK_THEME)

    def _color_lists(self, window, colors):
        tk = self.root.tk
        for child in tk.splitlist(tk.call("winfo", "children", window)):
            if tk.call("winfo", "class", child) == "Listbox":
                for option, color in colors.items():
                    tk.call(child, "configure", f"-{option}", color)
            elif tk.call("winfo", "class", child) == "Menu":
                tk.call(child, "configure", "-background", colors["background"], "-foreground", colors["foreground"],
                        "-activebackground", colors["selectbackground"], "-activeforeground", colors["foreground"])
            self._color_lists(child, colors)
