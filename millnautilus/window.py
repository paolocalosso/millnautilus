"""Finestra principale."""
import json
import os
import sys
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import (Adw, Gdk, Gio, GLib, GObject,  # noqa: E402
                           Gtk, Pango)

from . import (clipboard, fileops, hyprtheme, jobs,  # noqa: E402
               placestore, rclone, tags)
from .computer import ComputerView  # noqa: E402
from .dualpane import DualPaneView  # noqa: E402
from .miller import MillerView  # noqa: E402
from .models import FileItem  # noqa: E402
from .pathbar import PathBar  # noqa: E402
from .preview import PreviewPanel  # noqa: E402
from .properties import PropertiesDialog  # noqa: E402
from .sidebar import Sidebar  # noqa: E402

CSS = """
/* card centrale: la classe "view" (aggiunta dal codice) fornisce lo sfondo
   dell'area contenuti del tema, come la lista file di Nautilus */
.content-pane {
  border-radius: 25px;
  /* schiarisce lo sfondo del tema: visibile nei temi scuri,
     invisibile su sfondi già chiari */
  background-image: linear-gradient(alpha(white, 0.07), alpha(white, 0.07));
}
/* le listview non devono coprire lo sfondo della card */
.content-pane listview {
  background: transparent;
}
.miller-column { border-right: 1px solid alpha(currentColor, 0.12); }

/* emblema dei collegamenti simbolici sulle icone */
.link-emblem {
  background-color: alpha(currentColor, 0.25);
  border-radius: 9999px;
}

/* pulsantino menu (⋯) sulle righe cartella */
.row-menu-button {
  padding: 0;
  min-width: 24px;
  min-height: 24px;
  opacity: 0.55;
}
.row-menu-button:hover { opacity: 1; }

/* feedback drag & drop riordino preferiti */
row.drop-above { border-top: 3px solid alpha(currentColor, 0.8); }
row.drop-below { border-bottom: 3px solid alpha(currentColor, 0.8); }
row.dragging { opacity: 0.35; }
/* evidenziazione automatica GTK del bersaglio di drop */
row:drop(active) { background: alpha(currentColor, 0.08); }

/* riquadri della modalità Total Commander: bordo sempre presente ma
   trasparente, così evidenziare quello attivo non sposta il layout
   (box-shadow non è affidabile su tutti i temi) */
.file-pane {
  border: 2px solid transparent;
  /* stesso raggio della card che li contiene (.content-pane): con un valore
     minore gli angoli esterni del bordo finirebbero ritagliati */
  border-radius: 25px;
}
.file-pane.pane-active { border-color: alpha(currentColor, 0.35); }

/* chip dei preferiti nella vista Computer */
.fav-chip {
  padding: 6px 14px;
  border-radius: 9999px;
}

/* pulsante ordinamento colonna */
menubutton.column-sort-button > button {
  min-height: 22px;
  min-width: 22px;
  padding: 0px 6px;
  opacity: 0.55;
}
menubutton.column-sort-button > button:hover { opacity: 1; }

/* maniglia di ridimensionamento colonna */
.column-handle { background: transparent; }
.column-handle:hover { background: alpha(currentColor, 0.15); }

/* separatori dei paned invisibili (restano trascinabili) */
paned > separator,
paned > separator.wide {
  background-color: transparent;
  background-image: none;
  border: none;
  box-shadow: none;
  opacity: 0;
}

/* Sidebar sovrapposta al contenuto: deve essere opaca perché le colonne le
   scorrono sotto. La classe "background" è quella standard di GTK (sempre
   implementata dai temi); la regola seguente è una rete di sicurezza se il
   tema la disegnasse trasparente. Il bordo — non un box-shadow, che diversi
   temi non disegnano — segnala che qualcosa è nascosto dietro. */
.sidebar-pane {
  background-color: @window_bg_color;
  border-right: 1px solid transparent;
}
.sidebar-pane.covering {
  border-right-color: alpha(currentColor, 0.25);
}

/* barra di occupazione dei dispositivi nella sidebar: sottile, non deve
   far crescere troppo l'altezza della riga */
.usage-bar,
.usage-bar trough,
.usage-bar progress {
  min-height: 4px;
  border-radius: 2px;
}

/* anteprima delle immagini: stessi angoli dei riquadri informativi sotto
   (list.boxed-list del tema, 14px) */
.preview-picture { border-radius: 14px; }

/* path bar */
.path-bar-segment { padding: 2px 8px; min-height: 26px; }
.path-bar-current label { font-weight: bold; }

/* menù contestuali semitrasparenti, così si vede il blur che Blur my Shell
   mette dietro ai popup delle app (opzione "blur-menus"); il raggio
   coincide con il menu-corner-radius di BMS */
popover.menu > contents {
  background-color: alpha(@popover_bg_color, 0.45);
  border-radius: 25px;
}
"""


STATE_FILE = os.path.join(GLib.get_user_config_dir(),
                          "millnautilus", "state.json")

# larghezza della sidebar: predefinita e minima
SIDEBAR_WIDTH = 230
SIDEBAR_MIN_WIDTH = 170
# margine tra la sidebar e la card delle colonne
CONTENT_MARGIN = 12
# oltre questo numero di colonne le più a sinistra scivolano sotto la sidebar
COLUMNS_BEFORE_SLIDE = 3

# voce di cronologia per la vista "Computer"
COMPUTER = object()

BACKGROUND_SCHEMA = "org.gnome.desktop.background"

# Terminale aperto da "Apri in Tabby". Il segnaposto {path} viene sostituito
# con la cartella: Tabby inoltra l'avvio all'istanza già in esecuzione, quindi
# la directory di lavoro del nuovo processo verrebbe ignorata e serve il suo
# sottocomando "open". Se l'eseguibile non è al percorso indicato si cerca
# nel PATH; senza segnaposto si ripiega sulla sola directory di lavoro.
TERMINAL_COMMAND = ["/opt/Tabby/tabby", "--hide-scrollbars", "--no-sandbox",
                    "open", "{path}"]

# formato appunti di GNOME: "copy"/"cut" seguito dagli URI, uno per riga
GNOME_COPIED_FILES = "x-special/gnome-copied-files"

# Anteprima rapida (GNOME Sushi). Nome bus, percorso, interfaccia e persino la
# firma di ShowFile cambiano tra versioni — le build di sviluppo aggiungono il
# suffisso "Devel", e "NautilusPreviewer2" ha una firma diversa — quindi il
# servizio viene interrogato invece di tirare a indovinare.
PREVIEWER_SERVICES = (
    ("org.gnome.NautilusPreviewer", "/org/gnome/NautilusPreviewer"),
    ("org.gnome.NautilusPreviewerDevel", "/org/gnome/NautilusPreviewerDevel"),
)
PREVIEWER_IFACE_PREFIX = "org.gnome.NautilusPreviewer"

# id della notifica mostrata quando la finestra si nasconde per lavorare
BUSY_NOTIFICATION = "millnautilus-busy"


def _find_show_file(xml: str) -> tuple[str, str] | None:
    """(interfaccia, firma) del metodo ShowFile trovato nell'introspezione."""
    try:
        node = Gio.DBusNodeInfo.new_for_xml(xml)
    except GLib.Error:
        return None
    for iface in node.interfaces:
        if not iface.name.startswith(PREVIEWER_IFACE_PREFIX):
            continue
        for method in iface.methods:
            if method.name == "ShowFile":
                signature = "".join(arg.signature for arg in method.in_args)
                return iface.name, signature
    return None


def _previewer_args(uri: str, signature: str) -> GLib.Variant | None:
    """Costruisce gli argomenti di ShowFile a partire dalla sua firma.

    Le versioni dell'API differiscono: la prima stringa è sempre l'URI, un
    intero è il vecchio xid di X11 (0), una seconda stringa è l'handle di
    finestra Wayland (vuoto), il booleano è close_if_already_shown.
    """
    values = []
    uri_used = False
    for char in signature:
        if char == "s":
            values.append(uri if not uri_used else "")
            uri_used = True
        elif char in "iux":
            values.append(0)
        elif char == "b":
            values.append(True)
        else:
            return None  # firma inattesa: meglio non tirare a indovinare
    return GLib.Variant(f"({signature})", tuple(values))


def _focus_entry_on_show(entry: Gtk.Entry, select_end: int = -1):
    """Mette il focus su `entry` quando il dialogo compare.

    Adw.AlertDialog alla comparsa dà il focus al pulsante predefinito: si
    aspetta che il campo sia mappato e poi, in idle (cioè dopo quella
    assegnazione), si sposta il focus e si seleziona il testo voluto.
    """
    def focus():
        entry.grab_focus()
        entry.select_region(0, select_end)
        return False

    def on_map(_widget):
        GLib.idle_add(focus)

    entry.connect("map", on_map)


def _load_css_string(provider: Gtk.CssProvider, css: str):
    try:
        provider.load_from_string(css)  # GTK >= 4.12
    except AttributeError:
        provider.load_from_data(css.encode())


def _format_duration(seconds: float) -> str:
    """Durata leggibile, con precisione che cala al crescere del tempo."""
    seconds = int(seconds)
    if seconds < 60:
        return f"{max(seconds, 1)} s"
    if seconds < 3600:
        minutes, rest = divmod(seconds, 60)
        return f"{minutes} min {rest:02d} s" if minutes < 10 \
            else f"{minutes} min"
    hours, rest = divmod(seconds, 3600)
    return f"{hours} h {rest // 60:02d} min"


def _format_stats(stats: dict | None) -> str:
    """Byte fatti/totali, velocità e tempo residuo per la barra."""
    if not stats:
        return ""
    parts = []
    total = stats.get("total") or 0
    if total:
        parts.append(f"{GLib.format_size(stats.get('done', 0))} "
                     f"di {GLib.format_size(total)}")
    speed = stats.get("speed")
    if speed:
        parts.append(f"{GLib.format_size(int(speed))}/s")
    eta = stats.get("eta")
    if eta is not None:
        parts.append(f"{_format_duration(eta)} rimanenti")
    return "  ·  ".join(parts)


class MainWindow(Adw.ApplicationWindow):
    # il CSS è condiviso da tutte le finestre (provider per display)
    _css_loaded = False
    # riserva agli appunti di sistema: (list[Gio.File], cut), condivisa
    _clipboard: tuple[list[Gio.File], bool] | None = None
    # (nome bus, percorso, interfaccia, firma) dell'anteprima rapida
    _previewer: tuple[str, str, str, str] | None = None

    def __init__(self, **kwargs):
        state = self._load_state()
        super().__init__(**kwargs, title="Millnautilus",
                         default_width=state.get("width", 1200),
                         default_height=state.get("height", 720))
        self._load_css()
        # bordo dallo sfondo (Hypr Paper) e apertura come Hypr Motion
        hyprtheme.attach(self)

        # gli appunti stanno negli attributi di classe: sono condivisi da
        # tutte le finestre (vedi anche _set_clipboard / _read_clipboard)
        # elemento su cui è stato aperto il menu contestuale
        self._context_item: FileItem | None = None
        self._context_column = None
        # directory del menu contestuale su sfondo colonna
        self._context_dir: Gio.File | None = None
        # cronologia di navigazione (Gio.File oppure COMPUTER)
        self._history: list = []
        self._history_index = -1

        self._build_ui()
        self._add_actions()
        self._apply_state(state)
        self.connect("close-request", self._on_close_request)
        # etichette cambiate da questa o da un'altra finestra, o dal file
        # sincronizzato da un'altra macchina
        self._tags_handler = tags.notifier.connect("changed",
                                                   self._on_tags_changed)
        self.connect("destroy", lambda *_: tags.notifier.disconnect(
            self._tags_handler))

        self.show_computer()

    # ------------------------------------------------------------ stato
    @staticmethod
    def _load_state() -> dict:
        try:
            with open(STATE_FILE, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def _apply_state(self, state: dict):
        if state.get("maximized"):
            self.maximize()
        if "sidebar_position" in state:
            self._set_sidebar_width(state["sidebar_position"])
        if not state.get("panel_visible", True):
            self.panel_toggle.set_active(False)
        if state.get("compact_view"):
            self.compact_toggle.set_active(True)
        if state.get("dual_view"):
            self.dual_toggle.set_active(True)

    def _on_close_request(self, *_):
        width, height = self.get_default_size()
        state = {
            "width": width,
            "height": height,
            "maximized": self.is_maximized(),
            "sidebar_position": self._sidebar_width,
            "panel_visible": self.panel_toggle.get_active(),
            "compact_view": self.compact_toggle.get_active(),
            "dual_view": self.dual_toggle.get_active(),
        }
        try:
            os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
            with open(STATE_FILE, "w", encoding="utf-8") as fh:
                json.dump(state, fh)
        except OSError:
            pass

        if jobs.manager.busy:
            # operazioni in corso: la finestra sparisce ma l'app resta viva
            # finché non ha finito (vedi _on_jobs_drained)
            self.set_visible(False)
            app = self.get_application()
            if app is not None:
                label, _fraction = jobs.manager.summary()
                notification = Gio.Notification.new("Operazioni in corso")
                notification.set_body(
                    f"{label}. Millnautilus si chiuderà al termine.")
                app.send_notification(BUSY_NOTIFICATION, notification)
            return True  # blocca la chiusura
        return False  # prosegui con la chiusura

    # ------------------------------------------------------------ UI
    def _load_css(self):
        # il provider è per display: va installato una volta sola, non a
        # ogni finestra
        if MainWindow._css_loaded:
            return
        MainWindow._css_loaded = True
        display = Gdk.Display.get_default()
        provider = Gtk.CssProvider()
        _load_css_string(provider, CSS)
        Gtk.StyleContext.add_provider_for_display(
            display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        # colori delle etichette: tinte diverse per tema chiaro e scuro,
        # ricaricate quando GNOME cambia tema
        tag_provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            display, tag_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        style = Adw.StyleManager.get_default()

        def apply_tag_colors(*_):
            _load_css_string(tag_provider, tags.css(style.get_dark()))

        style.connect("notify::dark", apply_tag_colors)
        apply_tag_colors()

    def _build_ui(self):
        self.toast_overlay = Adw.ToastOverlay()
        self.set_content(self.toast_overlay)

        # La sidebar è sovrapposta al contenuto, che occupa tutta la
        # larghezza: così, con molte colonne, la card può scorrerle sotto.
        self._sidebar_width = SIDEBAR_WIDTH
        # spostamento a sinistra della card (pixel finiti sotto la sidebar)
        self._content_shift = 0
        self._shift_animation: Adw.TimedAnimation | None = None
        self._shift_target = 0
        self._shift_update_queued = False
        self.layout = Gtk.Overlay()
        self.toast_overlay.set_child(self.layout)

        # --- sidebar
        self.sidebar = Sidebar()
        self.sidebar.connect("location-selected",
                             lambda _s, f: self.navigate_to(f))
        sidebar_toolbar = Adw.ToolbarView()
        sidebar_header = Adw.HeaderBar()
        sidebar_header.set_title_widget(
            Adw.WindowTitle(title="Millnautilus"))
        sidebar_toolbar.add_top_bar(sidebar_header)
        sidebar_toolbar.set_content(self.sidebar)
        # Adw.ToolbarView è trasparente per costruzione e il tema può
        # sovrascriverne lo sfondo: lo sfondo opaco — indispensabile perché le
        # colonne ci scorrono sotto — va messo su un contenitore nostro.
        sidebar_holder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                                 css_classes=["sidebar-pane", "background"])
        sidebar_holder.append(sidebar_toolbar)
        sidebar_toolbar.set_vexpand(True)
        sidebar_holder.set_size_request(SIDEBAR_MIN_WIDTH, -1)
        self.sidebar_pane = sidebar_holder

        # maniglia trascinabile sul bordo destro della sidebar
        self.sidebar_handle = Gtk.Box(cursor=Gdk.Cursor.new_from_name(
            "col-resize"))
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._on_sidebar_drag_begin)
        drag.connect("drag-update", self._on_sidebar_drag_update)
        self.sidebar_handle.add_controller(drag)

        # --- contenuto
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()

        self.pathbar = PathBar()
        self.pathbar.connect("navigate", lambda _pb, f: self.navigate_to(f))
        header.set_title_widget(self.pathbar)

        sidebar_btn = Gtk.ToggleButton(icon_name="sidebar-show-symbolic",
                                       active=True,
                                       tooltip_text="Mostra/nascondi sidebar")
        sidebar_btn.connect("toggled", self._on_sidebar_toggled)
        header.pack_start(sidebar_btn)
        self.content_header = header

        self.back_btn = Gtk.Button(icon_name="go-previous-symbolic",
                                   tooltip_text="Indietro (Alt+←)",
                                   sensitive=False,
                                   css_classes=["circular"])
        self.back_btn.connect("clicked", lambda *_: self._on_back())
        self.forward_btn = Gtk.Button(icon_name="go-next-symbolic",
                                      tooltip_text="Avanti (Alt+→)",
                                      sensitive=False,
                                      css_classes=["circular"])
        self.forward_btn.connect("clicked", lambda *_: self._on_forward())
        nav_box = Gtk.Box(spacing=6, margin_start=6)
        nav_box.append(self.back_btn)
        nav_box.append(self.forward_btn)
        header.pack_start(nav_box)

        up_btn = Gtk.Button(icon_name="go-up-symbolic", margin_start=6,
                            tooltip_text="Cartella superiore")
        up_btn.connect("clicked", self._on_go_up)
        header.pack_start(up_btn)

        # toggle visibilità pannello destro (anteprima + dettagli).
        # pack_end impila da destra: il primo aggiunto resta il più a destra
        self.panel_toggle = Gtk.ToggleButton(
            icon_name=self._panel_icon_name(), active=True,
            tooltip_text="Mostra/nascondi pannello laterale",
            css_classes=["circular"])
        header.pack_end(self.panel_toggle)
        self.panel_toggle.connect("toggled", self._on_panel_toggled)

        self.search_btn = Gtk.ToggleButton(
            icon_name="system-search-symbolic",
            tooltip_text="Cerca (Ctrl+F)", css_classes=["circular"])
        header.pack_end(self.search_btn)

        # toggle modalità a due riquadri (stile Total Commander)
        self.dual_toggle = Gtk.ToggleButton(
            icon_name=self._dual_icon_name(),
            tooltip_text="Due riquadri indipendenti",
            css_classes=["circular"])
        self.dual_toggle.connect("toggled", self._on_dual_toggled)
        header.pack_end(self.dual_toggle)

        # toggle vista compatta (icone piccole, senza riga dettagli)
        self.compact_toggle = Gtk.ToggleButton(
            icon_name=self._compact_icon_name(),
            tooltip_text="Vista compatta",
            css_classes=["circular"])
        self.compact_toggle.connect("toggled", self._on_compact_toggled)
        header.pack_end(self.compact_toggle)

        menu = Gio.Menu()
        menu.append("Nuova finestra", "app.new-window")
        menu.append("Mostra file nascosti", "win.show-hidden")
        menu.append("Nuova cartella…", "win.new-folder")
        menu.append("Informazioni su Millnautilus", "app.about")
        menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic",
                                  menu_model=menu)
        header.pack_end(menu_btn)

        toolbar.add_top_bar(header)
        toolbar.add_top_bar(self._build_search_bar())

        self.miller = MillerView()
        self._wire_miller(self.miller)

        # modalità a due riquadri indipendenti (stile Total Commander)
        self.dual = DualPaneView()
        for dual_pane in self.dual.panes:
            self._wire_miller(dual_pane.miller, header_pathbar=False)
        self.dual.connect("active-changed", self._on_active_pane_changed)

        pane = Gtk.Box(css_classes=["content-pane", "view"],
                       margin_top=0, margin_bottom=12,
                       margin_end=6, hexpand=True)
        pane.set_overflow(Gtk.Overflow.HIDDEN)
        pane.set_size_request(280, -1)

        self.computer = ComputerView()
        self.computer.connect("location-selected",
                              lambda _c, f: self.navigate_to(f))
        self.view_stack = Gtk.Stack(hexpand=True)
        self.view_stack.add_named(self.miller, "miller")
        self.view_stack.add_named(self.dual, "dual")
        self.view_stack.add_named(self.computer, "computer")
        self.view_stack.connect("notify::visible-child-name",
                                self._queue_shift_update)
        pane.append(self.view_stack)
        self.content_pane = pane
        hadj = self.miller.get_hadjustment()
        hadj.connect("changed", self._queue_shift_update)
        hadj.connect("value-changed", self._queue_shift_update)
        # anche a ogni navigazione: tornando indietro le colonne diminuiscono
        # e la card deve uscire da sotto la sidebar, senza dipendere solo dai
        # segnali dell'aggiustamento (che non sempre arrivano in quel caso)
        self.miller.connect("location-changed", self._queue_shift_update)

        self.preview = PreviewPanel()
        self.preview.connect(
            "step",
            lambda _p, delta: self.active_miller.step_selection(delta))
        self.preview.set_margin_top(0)
        self.preview.set_margin_bottom(12)
        self.preview.set_margin_end(12)
        self.preview.set_margin_start(6)

        # paned interno: colonne | preview (bordo trascinabile)
        content_paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        content_paned.set_start_child(pane)
        content_paned.set_resize_start_child(True)
        content_paned.set_shrink_start_child(False)
        content_paned.set_end_child(self.preview)
        content_paned.set_resize_end_child(False)
        content_paned.set_shrink_end_child(False)

        toolbar.add_bottom_bar(self._build_progress_bar())
        toolbar.set_content(content_paned)
        self.layout.set_child(toolbar)
        self.layout.add_overlay(self.sidebar_pane)
        self.layout.set_measure_overlay(self.sidebar_pane, True)
        self.layout.add_overlay(self.sidebar_handle)
        self.layout.connect("get-child-position", self._on_overlay_position)
        self._set_sidebar_width(SIDEBAR_WIDTH)

    # ------------------------------------------------------------ sidebar
    def _sidebar_inset(self) -> int:
        """Spazio occupato a sinistra dalla sidebar (0 se nascosta)."""
        return self._sidebar_width if self.sidebar_pane.get_visible() else 0

    def _set_sidebar_width(self, width: int):
        minimum = self.sidebar_pane.measure(Gtk.Orientation.HORIZONTAL,
                                            -1)[0]
        self._sidebar_width = max(minimum, int(width))
        self.layout.queue_allocate()
        self._apply_sidebar_inset()

    def _on_overlay_position(self, overlay, widget, rect):
        # sidebar alta quanto la finestra e larga quanto deciso dall'utente
        # (non quanto la sua larghezza naturale); la maniglia sul suo bordo
        height = overlay.get_height()
        if widget is self.sidebar_pane:
            rect.x, rect.y = 0, 0
            rect.width, rect.height = self._sidebar_width, height
        else:
            rect.x, rect.y = self._sidebar_width - 3, 0
            rect.width, rect.height = 6, height
        return True

    def _on_sidebar_toggled(self, button):
        self.sidebar_pane.set_visible(button.get_active())
        self.sidebar_handle.set_visible(button.get_active())
        self._apply_sidebar_inset()

    def _apply_sidebar_inset(self):
        """Sposta a destra della sidebar le barre e la card dei contenuti."""
        inset = self._sidebar_inset()
        for widget in (self.content_header, self.search_bar,
                       self.progress_revealer):
            widget.set_margin_start(inset)
        self._set_content_shift(self._content_shift)
        self._queue_shift_update()

    def _on_sidebar_drag_begin(self, _gesture, _x, _y):
        self._drag_start_width = self._sidebar_width

    def _on_sidebar_drag_update(self, _gesture, dx, _dy):
        # lascia sempre spazio alla card dei contenuti
        limit = max(SIDEBAR_MIN_WIDTH, self.get_width() - 400)
        self._set_sidebar_width(min(limit, self._drag_start_width + dx))

    # ------------------------------------------- colonne sotto la sidebar
    def _queue_shift_update(self, *_):
        # differito: il margine della card non si cambia durante il layout
        if not self._shift_update_queued:
            self._shift_update_queued = True
            GLib.idle_add(self._update_content_shift)

    def _update_content_shift(self):
        """Fa scivolare la card sotto la sidebar oltre la quarta colonna.

        Lo spostamento copre solo l'eccedenza delle colonne rispetto alla
        larghezza normale della card, fino al bordo della finestra; il resto
        si scorre come al solito. Se l'utente scorre a mano la vista la card
        torna al suo posto, così anche le prime colonne restano raggiungibili.
        """
        self._shift_update_queued = False
        base = self._sidebar_inset() + CONTENT_MARGIN
        target = 0
        miller = self.miller
        if (self.view_stack.get_visible_child_name() == "miller"
                and len(miller.columns) > COLUMNS_BEFORE_SLIDE
                and miller.following):
            # larghezza che avrebbe la card senza spostamento
            normal_width = (self.content_pane.get_width()
                            + self.content_pane.get_margin_start() - base)
            overflow = miller.columns_width() - normal_width
            target = max(0, min(base, overflow))
        # Si confronta con la posizione reale quando nessuna animazione è in
        # corso: confrontare sempre con l'ultimo obiettivo lascerebbe la card
        # bloccata sotto la sidebar se un'animazione è stata interrotta o
        # saltata e l'obiettivo memorizzato non corrisponde più al vero.
        playing = (self._shift_animation is not None
                   and self._shift_animation.get_state()
                   == Adw.AnimationState.PLAYING)
        goal = self._shift_target if playing else self._content_shift
        if target != goal:
            self._animate_content_shift(target)
        return False

    def _animate_content_shift(self, target: int):
        self._shift_target = target
        if self._shift_animation is not None:
            self._shift_animation.pause()
        self._shift_animation = Adw.TimedAnimation.new(
            self.content_pane, self._content_shift, target, 200,
            Adw.CallbackAnimationTarget.new(
                lambda value: self._set_content_shift(round(value))))
        self._shift_animation.play()

    def _set_content_shift(self, shift: int):
        base = self._sidebar_inset() + CONTENT_MARGIN
        self._content_shift = max(0, min(base, shift))
        self.content_pane.set_margin_start(base - self._content_shift)
        if self._content_shift > 0:
            self.sidebar_pane.add_css_class("covering")
        else:
            self.sidebar_pane.remove_css_class("covering")

    # ------------------------------------------------------- riquadro attivo
    def _wire_miller(self, miller: MillerView, header_pathbar: bool = True):
        """Collega una vista a colonne agli handler della finestra."""
        miller.connect("selection-changed", self._on_selection_changed)
        miller.connect("multi-selection-changed",
                       self._on_multi_selection_changed)
        miller.connect("file-activated", self._on_file_activated)
        miller.connect("files-dropped", self._on_files_dropped)
        if header_pathbar:
            # in doppio riquadro il percorso lo mostra la barra del riquadro
            miller.connect("location-changed", self._on_location_changed)

    @property
    def dual_mode(self) -> bool:
        return self.view_stack.get_visible_child_name() == "dual"

    @property
    def active_miller(self) -> MillerView:
        """La vista su cui agiscono comandi e selezione."""
        return self.dual.active.miller if self.dual_mode else self.miller

    def _all_millers(self) -> list[MillerView]:
        return [self.miller] + [p.miller for p in self.dual.panes]

    def _on_active_pane_changed(self, _dual):
        self.preview.set_file(self.active_miller.get_selected())
        self.preview.set_position(*self.active_miller.selection_info())

    def _on_dual_toggled(self, toggle):
        if toggle.get_active():
            self.dual.ensure_locations(self.miller.root)
            self.view_stack.set_visible_child_name("dual")
            self.pathbar.set_placeholder("Due riquadri")
        else:
            # torna alla vista singola sulla posizione del riquadro attivo
            active_root = self.dual.active.miller.root
            self.view_stack.set_visible_child_name("miller")
            if active_root is not None and self.miller.root is None:
                self.miller.set_root(active_root)
            elif self.miller.root is not None:
                self.pathbar.set_location(self.miller.root)

    def _on_f5(self, *_):
        if self.dual_mode:
            self._transfer_to_other_pane(False)
        else:
            self.active_miller.reload_all()

    def _on_switch_pane(self, *_):
        if self.dual_mode:
            self.dual.switch_active()

    def _transfer_to_other_pane(self, move: bool):
        if not self.dual_mode:
            self.show_toast("Disponibile solo in modalità due riquadri")
            return
        items = self._target_items()
        if not items:
            self.show_toast("Nessun elemento selezionato")
            return
        dest = self.dual.inactive.current_dir
        if dest is None:
            self.show_toast("L'altro riquadro non ha una posizione")
            return
        self._start_transfer([i.gfile for i in items], dest, move)

    # ------------------------------------------------- avanzamento operazioni
    def _build_progress_bar(self) -> Gtk.Revealer:
        box = Gtk.Box(spacing=10, margin_top=6, margin_bottom=6,
                      margin_start=12, margin_end=12)
        self.progress_label = Gtk.Label(xalign=0, hexpand=True,
                                        ellipsize=Pango.EllipsizeMode.MIDDLE)
        self.progress_label.add_css_class("caption")
        self.progress_bar = Gtk.ProgressBar(valign=Gtk.Align.CENTER)
        self.progress_bar.set_size_request(180, -1)
        cancel = Gtk.Button(icon_name="process-stop-symbolic",
                            tooltip_text="Annulla operazioni",
                            css_classes=["flat", "circular"])
        cancel.connect("clicked", lambda *_: jobs.manager.cancel_all())

        # byte, velocità e tempo residuo: etichetta separata, a larghezza
        # propria, così il nome del file può accorciarsi senza nasconderli
        self.progress_stats = Gtk.Label(xalign=1)
        self.progress_stats.add_css_class("caption")
        self.progress_stats.add_css_class("dim-label")
        self.progress_stats.add_css_class("numeric")

        box.append(self.progress_label)
        box.append(self.progress_stats)
        box.append(self.progress_bar)
        box.append(cancel)

        self.progress_revealer = Gtk.Revealer(child=box, reveal_child=False)
        jobs.manager.connect("changed", self._on_jobs_changed)
        jobs.manager.connect("drained", self._on_jobs_drained)
        return self.progress_revealer

    def _on_jobs_changed(self, _manager):
        label, stats, fraction = jobs.manager.summary()
        self.progress_revealer.set_reveal_child(jobs.manager.busy)
        if jobs.manager.busy:
            self.progress_label.set_text(label)
            self.progress_stats.set_text(stats)
            self.progress_stats.set_visible(bool(stats))
            self.progress_bar.set_fraction(fraction)

    def _on_jobs_drained(self, _manager):
        # se la finestra era stata nascosta in attesa, ora può chiudersi
        if not self.get_visible():
            app = self.get_application()
            if app is not None:
                app.withdraw_notification(BUSY_NOTIFICATION)
                notification = Gio.Notification.new("Operazioni completate")
                notification.set_body("Millnautilus ha terminato.")
                app.send_notification(None, notification)
            self.destroy()

    def _run_job(self, description: str, run, success: str):
        """Avvia un'operazione tracciata: `run(cancellable, on_progress, done)`."""
        job = jobs.manager.start(description)

        def on_progress(fraction, name="", stats=None):
            jobs.manager.update(job, fraction, name, _format_stats(stats))
            return False

        def on_done(error):
            jobs.manager.finish(job)
            self._after_op(error, success)
            return False

        run(job.cancellable, on_progress, on_done)

    # ------------------------------------------------------------ azioni
    def _add_actions(self):
        app = self.get_application()
        actions = [
            ("copy", self._on_copy, ["<Ctrl>c"]),
            ("cut", self._on_cut, ["<Ctrl>x"]),
            ("paste", self._on_paste, ["<Ctrl>v"]),
            ("paste-link", self._on_paste_link, ["<Ctrl><Shift>v"]),
            ("rename", self._on_rename, ["F2"]),
            ("trash", self._on_trash, ["Delete"]),
            ("delete-permanently", self._on_delete_permanently,
             ["<Shift>Delete"]),
            ("new-folder", self._on_new_folder, ["<Ctrl><Shift>n"]),
            ("select-all", self._on_select_all, ["<Ctrl>a"]),
            ("open-item", self._on_open_item, None),
            ("open-with", self._on_open_with, None),
            ("open-new-window", self._on_open_new_window, ["<Ctrl>n"]),
            ("open-terminal", self._on_open_terminal, ["<Ctrl><Shift>t"]),
            ("copy-path", self._on_copy_path, None),
            ("properties", self._on_properties, ["<Alt>Return"]),
            ("set-wallpaper", self._on_set_wallpaper, None),
            ("preview", self._on_quick_preview, ["space"]),
            # comandi in stile Total Commander, attivi a due riquadri
            # F5: copia nell'altro riquadro a due riquadri, altrimenti ricarica
            ("copy-to-other", self._on_f5, ["F5"]),
            ("move-to-other", lambda *_: self._transfer_to_other_pane(True),
             ["F6"]),
            ("switch-pane", self._on_switch_pane, ["Tab"]),
            ("compress", self._on_compress, None),
            ("extract-here", self._on_extract_here, None),
            ("extract-folder", self._on_extract_folder, None),
            ("extract-to", self._on_extract_to, None),
            ("bookmark", self._on_bookmark, None),
            ("pin", self._on_pin, None),
            ("reload", lambda *_: self.active_miller.reload_all(),
             ["<Ctrl>r"]),
            ("edit-location", lambda *_: self.pathbar.start_edit(),
             ["<Ctrl>l"]),
            ("search", lambda *_: self.search_btn.set_active(
                not self.search_btn.get_active()), ["<Ctrl>f"]),
            ("back", self._on_back, ["<Alt>Left"]),
            ("forward", self._on_forward, ["<Alt>Right"]),
        ]
        for name, callback, accels in actions:
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)
            if accels:
                app.set_accels_for_action(f"win.{name}", accels)

        # destinazioni del sottomenu "Copia o sposta in": una sola azione
        # parametrica per operazione, con l'URI di destinazione come argomento
        for name, move in (("copy-to", False), ("move-to", True)):
            action = Gio.SimpleAction.new(name, GLib.VariantType("s"))
            action.connect("activate", self._on_transfer_to, move)
            self.add_action(action)
        # etichette colore: l'argomento è l'id del colore, "" per toglierla
        set_tag = Gio.SimpleAction.new("set-tag", GLib.VariantType("s"))
        set_tag.connect("activate", self._on_set_tag)
        self.add_action(set_tag)
        for index, (tag_id, _label, _color) in enumerate(tags.TAGS, 1):
            app.set_accels_for_action(f"win.set-tag::{tag_id}",
                                      [f"<Ctrl>{index}"])
        app.set_accels_for_action("win.set-tag::", ["<Ctrl>0"])

        for name, move in (("copy-to-choose", False),
                           ("move-to-choose", True)):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", self._on_transfer_choose, move)
            self.add_action(action)

        show_hidden = Gio.SimpleAction.new_stateful(
            "show-hidden", None, GLib.Variant.new_boolean(False))
        show_hidden.connect("change-state", self._on_show_hidden)
        self.add_action(show_hidden)
        app.set_accels_for_action("win.show-hidden", ["<Ctrl>h"])

        self._add_column_shortcuts()

    def _add_column_shortcuts(self):
        """Scorciatoie di modifica attive quando il focus è nelle colonne.

        Gli acceleratori applicativi arrivano in fase "bubble", cioè dopo il
        widget che ha il focus: Ctrl+C/X/V vengono intercettati prima da
        listview ed etichette selezionabili. Qui li agganciamo in fase
        "capture" sulla sola vista a colonne, così funzionano sempre lì senza
        rubare il copia/incolla alla path bar o all'anteprima testuale.
        """
        controller = Gtk.ShortcutController()
        controller.set_scope(Gtk.ShortcutScope.LOCAL)
        controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        for accel, action_name in (
            ("<Ctrl>c", "win.copy"),
            ("<Ctrl>x", "win.cut"),
            ("<Ctrl>v", "win.paste"),
            ("<Ctrl><Shift>v", "win.paste-link"),
            ("F2", "win.rename"),
            # la listview userebbe lo spazio per la selezione: va intercettato
            ("space", "win.preview"),
            # Tab sposterebbe il focus: serve a cambiare riquadro
            ("Tab", "win.switch-pane"),
            ("F5", "win.copy-to-other"),
            ("F6", "win.move-to-other"),
            ("Delete", "win.trash"),
            ("<Shift>Delete", "win.delete-permanently"),
        ):
            trigger = Gtk.ShortcutTrigger.parse_string(accel)
            if trigger is None:
                continue
            controller.add_shortcut(
                Gtk.Shortcut.new(trigger, Gtk.NamedAction.new(action_name)))
        self.view_stack.add_controller(controller)

    # ------------------------------------------------------------ helpers
    def show_toast(self, message: str):
        self.toast_overlay.add_toast(Adw.Toast(title=message))

    def set_context_item(self, item: FileItem | None, column):
        self._context_item = item
        self._context_column = column
        self._context_dir = None

    def set_context_dir(self, directory: Gio.File, column):
        self._context_dir = directory
        self._context_item = None
        self._context_column = column

    def _target_item(self) -> FileItem | None:
        items = self._target_items()
        return items[0] if items else None

    def _target_items(self) -> list[FileItem]:
        if self._context_item is not None:
            return [self._context_item]
        return self.active_miller.get_selected_items()

    def _target_dir(self) -> Gio.File | None:
        if self._context_dir is not None:
            return self._context_dir
        item = self._target_item()
        if item and item.is_dir:
            return item.gfile
        return self.active_miller.current_dir

    def navigate_to(self, gfile: Gio.File, record: bool = True):
        if record:
            self._push_history(gfile)
        if self.dual_mode:
            # in doppio riquadro la navigazione resta dentro quello attivo
            self.dual.active.navigate_to(gfile)
            return
        self.view_stack.set_visible_child_name("miller")
        self.miller.set_root(gfile)

    def show_computer(self, record: bool = True):
        """Mostra la panoramica risorse in stile "My Computer"."""
        if record:
            self._push_history(COMPUTER)
        self.computer.refresh()
        self.view_stack.set_visible_child_name("computer")
        self.pathbar.set_placeholder("Computer")
        self.set_title("Computer")
        self.preview.set_file(None)
        self.preview.set_position(0, 0)

    # ------------------------------------------------------------ cronologia
    def _push_history(self, entry):
        current = (self._history[self._history_index]
                   if 0 <= self._history_index < len(self._history) else None)
        if self._same_entry(current, entry):
            return
        del self._history[self._history_index + 1:]
        self._history.append(entry)
        self._history_index = len(self._history) - 1
        self._update_history_buttons()

    @staticmethod
    def _same_entry(a, b) -> bool:
        if a is None or b is None:
            return False
        if a is COMPUTER or b is COMPUTER:
            return a is b
        return a.equal(b)

    def _goto_history(self, index: int):
        self._history_index = index
        entry = self._history[index]
        if entry is COMPUTER:
            self.show_computer(record=False)
        else:
            self.navigate_to(entry, record=False)
        self._update_history_buttons()

    def _on_back(self, *_):
        if self._history_index > 0:
            self._goto_history(self._history_index - 1)

    def _on_forward(self, *_):
        if self._history_index < len(self._history) - 1:
            self._goto_history(self._history_index + 1)

    def _update_history_buttons(self):
        self.back_btn.set_sensitive(self._history_index > 0)
        self.forward_btn.set_sensitive(
            self._history_index < len(self._history) - 1)

    def reveal(self, gfile: Gio.File, info: bool = False):
        """Mostra la cartella genitore con `gfile` selezionato (D-Bus)."""
        parent = gfile.get_parent()
        self._push_history(parent if parent is not None else gfile)
        self.view_stack.set_visible_child_name("miller")
        self.miller.reveal(gfile)
        if info:
            self.panel_toggle.set_active(True)

    def _after_op(self, error, message="Fatto"):
        if error:
            self.show_toast(error)
        else:
            self.show_toast(message)
        for miller in self._all_millers():
            miller.reload_all()
        self.sidebar.refresh()
        return False

    # ------------------------------------------------------------ callbacks
    def _on_selection_changed(self, _miller, item):
        self._context_item = None
        self._context_dir = None
        self.preview.set_file(item)
        self.preview.set_position(*self.active_miller.selection_info())

    def _on_multi_selection_changed(self, _miller, count: int):
        self._context_item = None
        self._context_dir = None
        self.preview.show_multi(count)
        self.preview.set_position(0, 0)

    def _on_select_all(self, *_):
        col = self._context_column
        if col not in self.active_miller.columns:
            col = self.active_miller.active_column()
        if col is not None:
            col.select_all()

    def _on_location_changed(self, _miller, gfile: Gio.File):
        self.pathbar.set_location(gfile)
        self.set_title(tags.location_title(gfile)
                       or gfile.get_basename() or gfile.get_uri())

    def _on_file_activated(self, _miller, item: FileItem):
        """Doppio click: apre con l'app predefinita del tipo, se esiste;
        altrimenti mostra il selettore "Apri con"."""
        app_info = Gio.AppInfo.get_default_for_type(item.content_type, False)
        if app_info is not None:
            self._launch_with(app_info, [item])
        else:
            self._open_with_dialog([item])

    def _launch_with(self, app_info: Gio.AppInfo, items: list[FileItem]):
        try:
            app_info.launch([i.gfile for i in items], None)
        except GLib.Error as err:
            self.show_toast(f"Impossibile aprire: {err.message}")

    def _on_go_up(self, _btn):
        root = self.active_miller.root
        if root and not tags.tag_of_location(root):
            parent = root.get_parent()
            if parent:
                self.navigate_to(parent)

    def _dual_icon_name(self) -> str:
        theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        for name in ("view-dual-symbolic", "view-columns-symbolic",
                     "sidebar-show-right-symbolic", "view-paged-symbolic"):
            if theme.has_icon(name):
                return name
        return "view-paged-symbolic"

    def _compact_icon_name(self) -> str:
        theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        # "view-list-compact-symbolic" esiste ma in diversi temi è disegnata
        # fuori asse: si preferiscono icone di lista più comuni e ben centrate
        for name in ("view-list-symbolic",
                     "format-justify-fill-symbolic",
                     "view-list-bullet-symbolic",
                     "view-list-compact-symbolic"):
            if theme.has_icon(name):
                return name
        return "view-list-symbolic"

    def _on_compact_toggled(self, toggle):
        for miller in self._all_millers():
            miller.set_compact(toggle.get_active())

    # ------------------------------------------------------------ ricerca
    def _build_search_bar(self) -> Gtk.SearchBar:
        self.search_entry = Gtk.SearchEntry(hexpand=True,
                                            placeholder_text="Cerca…")
        self.search_entry.connect("search-changed",
                                  lambda *_: self._apply_search())
        self.search_entry.connect("stop-search",
                                  lambda *_: self.search_btn.set_active(False))

        self.recursive_btn = Gtk.ToggleButton(
            label="Sottocartelle",
            tooltip_text="Estendi la ricerca alle sottocartelle")
        self.recursive_btn.connect("toggled", lambda *_: self._apply_search())

        box = Gtk.Box(spacing=6, hexpand=True)
        box.append(self.search_entry)
        box.append(self.recursive_btn)

        self.search_bar = Gtk.SearchBar()
        self.search_bar.set_child(box)
        self.search_bar.connect_entry(self.search_entry)
        self.search_bar.set_key_capture_widget(self)
        self.search_btn.bind_property(
            "active", self.search_bar, "search-mode-enabled",
            GObject.BindingFlags.BIDIRECTIONAL
            | GObject.BindingFlags.SYNC_CREATE)
        self.search_bar.connect("notify::search-mode-enabled",
                                self._on_search_mode)
        return self.search_bar

    def _on_search_mode(self, bar, _pspec):
        if bar.get_search_mode():
            self.view_stack.set_visible_child_name("miller")
            self.search_entry.set_placeholder_text(
                f"Cerca in {self.active_miller.filter_target_name()}…")
        else:
            self.search_entry.set_text("")
            self.active_miller.set_filter("", False)

    def _apply_search(self):
        if not self.search_bar.get_search_mode():
            return
        self.active_miller.set_filter(self.search_entry.get_text(),
                               self.recursive_btn.get_active())

    def _panel_icon_name(self) -> str:
        """Prima icona disponibile nel tema per 'pannello destro'."""
        theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        for name in ("sidebar-show-right-symbolic",
                     "view-sidebar-end-symbolic",
                     "view-right-pane-symbolic"):
            if theme.has_icon(name):
                return name
        return "view-paged-symbolic"

    def _on_panel_toggled(self, toggle):
        visible = toggle.get_active()
        self.preview.set_visible(visible)
        # a pannello nascosto il margine destro pareggia gli altri (12px)
        self.content_pane.set_margin_end(6 if visible else 12)

    def _on_show_hidden(self, action, value):
        action.set_state(value)
        for miller in self._all_millers():
            miller.set_show_hidden(value.get_boolean())

    # --- clipboard
    @staticmethod
    def _describe(items: list[FileItem]) -> str:
        return (items[0].name if len(items) == 1
                else f"{len(items)} elementi")

    def _set_clipboard(self, items: list[FileItem], cut: bool):
        """Scrive negli appunti di sistema nel formato usato da GNOME.

        Serve a far funzionare copia/incolla tra finestre diverse (e con
        Nautilus): tenere la lista solo in memoria la legherebbe a una sola
        finestra. La copia interna resta come riserva.
        """
        uris = [i.gfile.get_uri() for i in items]
        MainWindow._clipboard = ([i.gfile for i in items], cut)
        payload = ("cut\n" if cut else "copy\n") + "\n".join(uris)
        try:
            special = Gdk.ContentProvider.new_for_bytes(
                GNOME_COPIED_FILES, GLib.Bytes.new(payload.encode()))
            uri_list = Gdk.ContentProvider.new_for_bytes(
                "text/uri-list", GLib.Bytes.new(("\n".join(uris) + "\n")
                                                .encode()))
            # anche come testo semplice: è il formato che vedono i gestori di
            # appunti (GPaste) e che serve per incollare in un editor
            text = clipboard.text_provider(
                "\n".join(i.path_str for i in items))
            provider = Gdk.ContentProvider.new_union(
                [special, uri_list, text])
            self.get_clipboard().set_content(provider)
        except Exception as err:  # noqa: BLE001
            print(f"Appunti di sistema non disponibili: {err}",
                  file=sys.stderr)

    def _on_copy(self, *_):
        items = self._target_items()
        if not items:
            self.show_toast("Nessun elemento selezionato")
            return
        self._set_clipboard(items, cut=False)
        self.show_toast(f"Copiato: {self._describe(items)}")

    def _on_cut(self, *_):
        items = self._target_items()
        if not items:
            self.show_toast("Nessun elemento selezionato")
            return
        self._set_clipboard(items, cut=True)
        self.show_toast(f"Tagliato: {self._describe(items)}")

    # --- lettura appunti
    def _read_clipboard(self, on_ready):
        """Legge (files, cut) dagli appunti di sistema, con riserva interna.

        on_ready(files, cut) viene sempre chiamata; files è vuoto se non c'è
        nulla di incollabile.
        """
        clipboard = self.get_clipboard()
        if not clipboard.get_formats().contain_mime_type(GNOME_COPIED_FILES):
            files, cut = MainWindow._clipboard or ([], False)
            on_ready(list(files), cut)
            return

        def on_stream(cb, result):
            try:
                stream, _mime = cb.read_finish(result)
            except GLib.Error:
                files, cut = MainWindow._clipboard or ([], False)
                on_ready(list(files), cut)
                return
            stream.read_bytes_async(64 * 1024, GLib.PRIORITY_DEFAULT,
                                    None, on_bytes)

        def on_bytes(stream, result):
            try:
                raw = stream.read_bytes_finish(result).get_data()
            except GLib.Error:
                files, cut = MainWindow._clipboard or ([], False)
                on_ready(list(files), cut)
                return
            lines = [line for line in raw.decode(errors="replace").splitlines()
                     if line.strip()]
            if len(lines) < 2:
                on_ready([], False)
                return
            cut = lines[0].strip() == "cut"
            on_ready([Gio.File.new_for_uri(u) for u in lines[1:]], cut)

        clipboard.read_async([GNOME_COPIED_FILES], GLib.PRIORITY_DEFAULT,
                             None, on_stream)

    def _on_paste(self, *_):
        dest = self._target_dir()
        if dest is None:
            return

        def paste(files, cut):
            if not files:
                self.show_toast("Nessun elemento da incollare")
                return
            if cut:
                MainWindow._clipboard = None
            self._start_transfer(files, dest, cut)

        self._read_clipboard(paste)

    def _start_transfer(self, files, dest: Gio.File, move: bool):
        """Copia/sposta tracciando l'operazione nella barra di avanzamento."""
        what = (files[0].get_basename() if len(files) == 1
                else f"{len(files)} elementi")
        verb = "Spostamento" if move else "Copia"

        # Se un capo del trasferimento è un remote rclone, lo si affida a
        # rclone: i byte non passano dal mount FUSE e fra due remote non
        # transitano nemmeno dal computer.
        paths = [f.get_path() for f in files]
        dest_path = dest.get_path()
        if (rclone.is_available() and dest_path and all(paths)
                and rclone.involves_remote(paths + [dest_path])):
            self._run_job(
                f"{verb} di {what} (rclone)",
                lambda cancellable, on_progress, on_done: rclone.transfer(
                    paths, dest_path, move=move, on_done=on_done,
                    cancellable=cancellable, on_progress=on_progress),
                "Spostato" if move else "Copiato")
            return

        self._run_job(
            f"{verb} di {what}",
            lambda cancellable, on_progress, on_done: fileops.transfer(
                files, dest, move=move, on_done=on_done,
                cancellable=cancellable, on_progress=on_progress,
                conflict_handler=self._ask_conflict),
            "Spostato" if move else "Copiato")

    def _ask_conflict(self, src: Gio.File, dest: Gio.File):
        """Chiede cosa fare su un nome già esistente.

        Viene invocata dal thread di lavoro, quindi il dialogo va creato nel
        main loop e il thread attende la risposta.
        """
        answer: dict = {}
        answered = threading.Event()

        def ask():
            is_dir = dest.query_file_type(
                Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS,
                None) == Gio.FileType.DIRECTORY
            name = dest.get_basename() or dest.get_uri()
            kind = "La cartella" if is_dir else "Il file"
            dialog = Adw.AlertDialog(
                heading="Esiste già",
                body=f"{kind} «{name}» esiste già nella destinazione.")
            check = Gtk.CheckButton(
                label="Applica a tutti i conflitti successivi")
            dialog.set_extra_child(check)

            dialog.add_response(fileops.CANCEL, "Annulla")
            dialog.add_response(fileops.SKIP, "Salta")
            dialog.add_response(fileops.RENAME, "Rinomina")
            if is_dir:
                dialog.add_response(fileops.MERGE, "Unisci")
                dialog.set_response_appearance(
                    fileops.MERGE, Adw.ResponseAppearance.SUGGESTED)
            else:
                dialog.add_response(fileops.REPLACE, "Sostituisci")
                dialog.set_response_appearance(
                    fileops.REPLACE, Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.set_default_response(fileops.RENAME)
            dialog.set_close_response(fileops.CANCEL)

            def on_response(_dlg, response):
                answer["decision"] = response
                answer["all"] = check.get_active()
                answered.set()

            dialog.connect("response", on_response)
            dialog.present(self)
            return False

        GLib.idle_add(ask)
        answered.wait()
        return answer.get("decision", fileops.CANCEL), answer.get("all", False)

    def _on_paste_link(self, *_):
        dest = self._target_dir()
        if dest is None:
            return

        def link(files, _cut):
            if not files:
                self.show_toast("Nessun elemento da incollare")
                return
            fileops.make_links(
                files, dest,
                on_done=lambda err: self._after_op(err, "Collegamento creato"))

        self._read_clipboard(link)

    # --- operazioni
    def _on_trash(self, *_):
        items = self._target_items()
        if items:
            fileops.trash([i.gfile for i in items],
                          lambda err: self._after_op(err, "Spostato nel cestino"))

    def _on_delete_permanently(self, *_):
        items = self._target_items()
        if not items:
            self.show_toast("Nessun elemento selezionato")
            return
        what = self._describe(items)
        dialog = Adw.AlertDialog(
            heading="Eliminare definitivamente?",
            body=f"«{what}» verrà eliminato senza passare dal cestino. "
                 "L'operazione non può essere annullata.")
        dialog.add_response("cancel", "Annulla")
        dialog.add_response("delete", "Elimina")
        dialog.set_response_appearance("delete",
                                       Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def on_response(_dlg, response):
            if response == "delete":
                self._run_job(
                    f"Eliminazione di {what}",
                    lambda cancellable, on_progress, on_done: fileops.delete(
                        [i.gfile for i in items], on_done,
                        cancellable=cancellable, on_progress=on_progress),
                    "Eliminato")

        dialog.connect("response", on_response)
        dialog.present(self)

    def _on_rename(self, *_):
        items = self._target_items()
        if len(items) > 1:
            self.show_toast("Seleziona un solo elemento da rinominare")
            return
        item = items[0] if items else None
        if not item:
            return
        dialog = Adw.AlertDialog(heading="Rinomina",
                                 body=f"Nuovo nome per «{item.name}»")
        entry = Gtk.Entry(text=item.name, activates_default=True)
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", "Annulla")
        dialog.add_response("rename", "Rinomina")
        dialog.set_response_appearance("rename",
                                       Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("rename")

        def on_response(_dlg, response):
            new_name = entry.get_text().strip()
            if response == "rename" and new_name and new_name != item.name:
                fileops.rename(item.gfile, new_name,
                               lambda err: self._after_op(err, "Rinominato"))

        dialog.connect("response", on_response)
        # selezione del solo nome, estensione esclusa: scrivendo si sostituisce
        # il nome e "foto.jpg" resta ".jpg" (le cartelle vengono selezionate
        # per intero, i file nascosti tipo ".bashrc" pure)
        stem = (item.name if item.is_dir
                else fileops.archive_basename(item.name))
        _focus_entry_on_show(entry, len(stem))
        dialog.present(self)

    def _on_new_folder(self, *_):
        dest = self._context_dir or self.active_miller.current_dir
        if dest is None:
            return
        dialog = Adw.AlertDialog(heading="Nuova cartella")
        entry = Gtk.Entry(placeholder_text="Nome cartella",
                          activates_default=True)
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", "Annulla")
        dialog.add_response("create", "Crea")
        dialog.set_response_appearance("create",
                                       Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("create")

        def on_response(_dlg, response):
            name = entry.get_text().strip()
            if response == "create" and name:
                fileops.new_folder(dest, name,
                                   lambda err: self._after_op(err, "Creata"))

        dialog.connect("response", on_response)
        _focus_entry_on_show(entry)
        dialog.present(self)

    def _on_open_item(self, *_):
        for item in self._target_items():
            self._on_file_activated(None, item)

    def _on_open_with(self, *_):
        items = self._target_items()
        if items:
            self._open_with_dialog(items)

    def _open_with_dialog(self, items: list[FileItem]):
        """Dialogo di scelta app con opzione "imposta come predefinita"."""
        content_type = items[0].content_type
        desc = (Gio.content_type_get_description(content_type)
                or content_type)
        dialog = Adw.AlertDialog(
            heading="Apri con",
            body=f"Scegli un'applicazione per i file «{desc}»")

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE,
                              css_classes=["boxed-list"])
        scroller = Gtk.ScrolledWindow(min_content_height=260,
                                      max_content_height=360,
                                      propagate_natural_height=True)
        scroller.set_child(listbox)
        box.append(scroller)

        default_check = Gtk.CheckButton(
            label="Imposta come applicazione predefinita per questo tipo")
        box.append(default_check)
        dialog.set_extra_child(box)

        app_rows: list[tuple[Gtk.ListBoxRow, Gio.AppInfo]] = []
        recommended = Gio.AppInfo.get_recommended_for_type(content_type)
        rec_ids = {a.get_id() for a in recommended}
        others = [a for a in Gio.AppInfo.get_all_for_type(content_type)
                  if a.get_id() not in rec_ids]
        for app_info in recommended + others:
            row = Gtk.ListBoxRow()
            row_box = Gtk.Box(spacing=10, margin_top=6, margin_bottom=6,
                              margin_start=10, margin_end=10)
            icon = app_info.get_icon()
            if icon:
                row_box.append(Gtk.Image.new_from_gicon(icon))
            row_box.append(Gtk.Label(label=app_info.get_display_name(),
                                     xalign=0))
            row.set_child(row_box)
            listbox.append(row)
            app_rows.append((row, app_info))
        if app_rows:
            listbox.select_row(app_rows[0][0])

        listbox.connect(
            "row-activated",
            lambda _lb, _r: dialog.response("open"))
        dialog.add_response("cancel", "Annulla")
        dialog.add_response("open", "Apri")
        dialog.set_response_appearance("open",
                                       Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("open")

        def on_response(_dlg, response):
            if response != "open":
                return
            row = listbox.get_selected_row()
            app_info = next((a for r, a in app_rows if r is row), None)
            if app_info is None:
                return
            if default_check.get_active():
                try:
                    app_info.set_as_default_for_type(content_type)
                except GLib.Error as err:
                    self.show_toast(f"Impossibile impostare come "
                                    f"predefinita: {err.message}")
            self._launch_with(app_info, items)

        dialog.connect("response", on_response)
        dialog.present(self)

    def _on_open_terminal(self, *_):
        """Apre Tabby nella cartella scelta (o in quella corrente)."""
        directory = self._target_dir()
        path = directory.get_path() if directory is not None else None
        if not path:
            self.show_toast("Il terminale richiede una cartella locale")
            return
        argv = [arg.replace("{path}", path) for arg in TERMINAL_COMMAND]
        if not os.path.exists(argv[0]):
            fallback = GLib.find_program_in_path(os.path.basename(argv[0]))
            if fallback is None:
                self.show_toast(f"{os.path.basename(argv[0])} non trovato")
                return
            argv[0] = fallback
        try:
            launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.NONE)
            launcher.set_cwd(path)  # utile ai terminali senza argomento
            launcher.spawnv(argv)
        except GLib.Error as err:
            self.show_toast(f"Avvio del terminale non riuscito: {err.message}")

    def _on_open_new_window(self, *_):
        item = self._target_item()
        gfile = (item.gfile if item and item.is_dir
                 else self._target_dir())
        if gfile is None:
            return
        self.get_application().new_window(gfile)

    def _on_copy_path(self, *_):
        items = self._target_items()
        if not items:
            self.show_toast("Nessun elemento selezionato")
            return
        text = "\n".join(i.path_str for i in items)
        if not clipboard.set_text(self, text):
            self.show_toast("Appunti non disponibili")
            return
        self.show_toast("Percorso copiato" if len(items) == 1
                        else f"{len(items)} percorsi copiati")

    # --- anteprima rapida (GNOME Sushi)
    def _on_quick_preview(self, *_):
        item = self._target_item()
        if item is None:
            self.show_toast("Nessun elemento selezionato")
            return
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error as err:
            self.show_toast(f"Bus di sessione non disponibile: {err.message}")
            return
        if MainWindow._previewer:
            self._call_preview(bus, item.uri, MainWindow._previewer)
        else:
            self._discover_previewer(bus, item.uri, 0)

    def _discover_previewer(self, bus, uri: str, index: int):
        """Interroga i servizi noti per scoprire interfaccia e firma reali."""
        if index >= len(PREVIEWER_SERVICES):
            self.show_toast(
                "Anteprima rapida non disponibile: installa GNOME Sushi")
            return
        name, path = PREVIEWER_SERVICES[index]

        def on_introspected(connection, result):
            try:
                reply = connection.call_finish(result)
            except GLib.Error:
                self._discover_previewer(bus, uri, index + 1)
                return
            found = _find_show_file(reply.unpack()[0])
            if found is None:
                self._discover_previewer(bus, uri, index + 1)
                return
            iface, signature = found
            target = (name, path, iface, signature)
            MainWindow._previewer = target
            print(f"Anteprima rapida: {name} {path} {iface}({signature})",
                  file=sys.stderr)
            self._call_preview(bus, uri, target)

        bus.call(name, path, "org.freedesktop.DBus.Introspectable",
                 "Introspect", None, GLib.VariantType("(s)"),
                 Gio.DBusCallFlags.NONE, -1, None, on_introspected)

    def _call_preview(self, bus, uri: str, target):
        name, path, iface, signature = target
        args = _previewer_args(uri, signature)
        if args is None:
            self.show_toast(
                f"Anteprima rapida: firma non riconosciuta ({signature})")
            return

        def on_called(connection, result):
            try:
                connection.call_finish(result)
            except GLib.Error as err:
                MainWindow._previewer = None  # riprova il rilevamento
                self.show_toast(f"Anteprima non riuscita: {err.message}")

        # con close_if_already_shown lo Spazio richiude l'anteprima già aperta
        bus.call(name, path, iface, "ShowFile", args,
                 None, Gio.DBusCallFlags.NONE, -1, None, on_called)

    # --- copia/sposta verso una destinazione scelta dal menu
    def _transfer_to(self, dest: Gio.File, move: bool):
        items = self._target_items()
        if not items:
            self.show_toast("Nessun elemento selezionato")
            return
        self._start_transfer([i.gfile for i in items], dest, move)

    def _on_transfer_to(self, _action, param, move):
        self._transfer_to(Gio.File.new_for_uri(param.get_string()), move)

    def _on_transfer_choose(self, _action, _param, move):
        items = self._target_items()
        if not items:
            self.show_toast("Nessun elemento selezionato")
            return
        dialog = Gtk.FileDialog(title="Sposta in…" if move else "Copia in…")
        start = self.active_miller.current_dir
        if start is not None:
            dialog.set_initial_folder(start)

        def on_chosen(dlg, result):
            try:
                folder = dlg.select_folder_finish(result)
            except GLib.Error:
                return  # annullato
            if folder is not None:
                self._start_transfer([i.gfile for i in items], folder, move)

        dialog.select_folder(self, None, on_chosen)

    # --- compressione
    def _on_compress(self, *_):
        items = self._target_items()
        if not items:
            self.show_toast("Nessun elemento selezionato")
            return
        dest = items[0].gfile.get_parent() or self._target_dir()
        if dest is None:
            return

        default = (fileops.archive_basename(items[0].name)
                   if len(items) == 1 else "Archivio")
        dialog = Adw.AlertDialog(
            heading="Comprimi",
            body=f"{len(items)} elementi" if len(items) > 1
            else f"«{items[0].name}»")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        entry = Gtk.Entry(text=default, activates_default=True)
        labels = Gtk.StringList.new([label for label, _ext
                                     in fileops.ARCHIVE_FORMATS])
        formats = Gtk.DropDown(model=labels, selected=0)
        box.append(entry)
        box.append(formats)
        dialog.set_extra_child(box)
        dialog.add_response("cancel", "Annulla")
        dialog.add_response("create", "Comprimi")
        dialog.set_response_appearance("create",
                                       Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("create")
        dialog.set_close_response("cancel")

        def on_response(_dlg, response):
            if response != "create":
                return
            name = entry.get_text().strip()
            if not name:
                return
            extension = fileops.ARCHIVE_FORMATS[formats.get_selected()][1]
            if not name.lower().endswith(extension):
                name += extension
            self._run_job(
                f"Compressione in {name}",
                lambda cancellable, on_progress, on_done: fileops.compress(
                    [i.gfile for i in items], dest, name, extension, on_done,
                    cancellable=cancellable, on_progress=on_progress),
                "Archivio creato")

        dialog.connect("response", on_response)
        _focus_entry_on_show(entry)
        dialog.present(self)

    # --- estrazione archivi
    def _archive_targets(self) -> list[FileItem]:
        items = [i for i in self._target_items() if i.is_archive]
        if not items:
            self.show_toast("Nessun archivio selezionato")
        return items

    def _extract(self, items: list[FileItem], dest: Gio.File,
                 into_subdir: bool):
        what = (items[0].name if len(items) == 1
                else f"{len(items)} archivi")
        self._run_job(
            f"Estrazione di {what}",
            lambda cancellable, on_progress, on_done: fileops.extract(
                [i.gfile for i in items], dest, into_subdir, on_done,
                on_progress=on_progress),
            "Estrazione completata")

    def _on_extract_here(self, *_):
        items = self._archive_targets()
        if items:
            dest = items[0].gfile.get_parent()
            if dest is not None:
                self._extract(items, dest, into_subdir=False)

    def _on_extract_folder(self, *_):
        items = self._archive_targets()
        if items:
            dest = items[0].gfile.get_parent()
            if dest is not None:
                self._extract(items, dest, into_subdir=True)

    def _on_extract_to(self, *_):
        items = self._archive_targets()
        if not items:
            return
        dialog = Gtk.FileDialog(title="Estrai in…")
        parent = items[0].gfile.get_parent()
        if parent is not None:
            dialog.set_initial_folder(parent)

        def on_chosen(dlg, result):
            try:
                folder = dlg.select_folder_finish(result)
            except GLib.Error:
                return  # annullato
            if folder is not None:
                self._extract(items, folder, into_subdir=False)

        dialog.select_folder(self, None, on_chosen)

    def _on_set_wallpaper(self, *_):
        item = self._target_item()
        if item is None:
            return
        if not item.content_type.startswith("image/"):
            self.show_toast("Seleziona un'immagine")
            return
        if item.gfile.get_path() is None:
            self.show_toast("Solo per file locali")
            return

        source = Gio.SettingsSchemaSource.get_default()
        if source is None or source.lookup(BACKGROUND_SCHEMA, True) is None:
            self.show_toast("Impostazioni sfondo GNOME non disponibili")
            return
        settings = Gio.Settings.new(BACKGROUND_SCHEMA)
        uri = item.gfile.get_uri()
        settings.set_string("picture-uri", uri)
        if "picture-uri-dark" in settings.list_keys():
            settings.set_string("picture-uri-dark", uri)
        Gio.Settings.sync()
        self.show_toast(f"Sfondo impostato: {item.name}")

    def _on_properties(self, *_):
        items = self._target_items()
        if not items:
            self.show_toast("Nessun elemento selezionato")
            return
        PropertiesDialog(items).present(self)

    def _on_bookmark(self, *_):
        item = self._target_item()
        if item and item.is_dir:
            gfile, name = item.gfile, item.name
        else:
            gfile = self._target_dir()
            if gfile is None:
                self.show_toast("Seleziona una cartella")
                return
            name = gfile.get_basename() or gfile.get_uri()
        Sidebar.add_bookmark(gfile, name)
        self.show_toast(f"Aggiunto ai preferiti: {name}")
        self.sidebar.refresh()

    def _on_pin(self, *_):
        item = self._target_item()
        if item and item.is_dir:
            gfile, name = item.gfile, item.name
        else:
            gfile = self._target_dir()
            if gfile is None or gfile.get_path() is None:
                self.show_toast("Seleziona una cartella")
                return
            name = gfile.get_basename() or gfile.get_uri()
        if self.sidebar.is_fixed_place(gfile.get_uri()):
            self.show_toast(f"«{name}» è già tra le Posizioni")
            return
        placestore.add(placestore.PINNED, gfile.get_uri(), name)
        self.show_toast(f"Fissato alle Posizioni: {name}")
        self.sidebar.refresh()

    def _on_set_tag(self, _action, param):
        items = self._target_items()
        if not items:
            self.show_toast("Nessun elemento selezionato")
            return
        tag = param.get_string() or None
        # riapplicare il colore che hanno già tutti equivale a toglierlo
        if tag is not None and all(i.tag == tag for i in items):
            tag = None
        # le finestre si aggiornano tramite tags.notifier
        try:
            tags.set_tag([i.uri for i in items], tag)
        except OSError as err:
            self.show_toast(
                f"Impossibile salvare le etichette: {err.strerror or err}")
            return
        if tag is None:
            self.show_toast(f"Etichetta rimossa: {self._describe(items)}")
        else:
            self.show_toast(f"{tags.label_for(tag)}: {self._describe(items)}")

    def _on_tags_changed(self, _notifier):
        for miller in self._all_millers():
            miller.refresh_tags()
        self.sidebar.update_tag_counts()

    def _on_files_dropped(self, _miller, files, dest_dir, move):
        self._start_transfer(list(files), dest_dir, move)
