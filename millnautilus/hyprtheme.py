"""Menù contestuali in tema con hypr-gnome.

- Bordo (e barre di occupazione dei dispositivi): il colore d'accento
  dello sfondo del monitor su cui sta la finestra, preso da Hypr Paper (chiave "monitor-colors", JSON
  {"<w>x<h>@<x>,<y>": [r, g, b], "idx:<i>": [r, g, b]}, monitor numerati da
  sinistra a destra). Cambia quando cambia lo sfondo o quando la finestra
  passa a un altro monitor.
- Apertura: l'effetto, la durata e la curva dell'apertura finestre di Hypr
  Motion (popin, slide, slidefade, fade), come animazione CSS del popover.

Gli schemi delle due estensioni stanno nelle loro cartelle, quindi si
caricano da lì; senza le estensioni il menù resta quello di sempre.

Il CSS è uno per display (condiviso dalle finestre): ogni finestra porta la
classe "mn-mon-<n>" del suo monitor (n = posizione nell'elenco dei monitor
di GDK) e il CSS ha una regola di colore per monitor.

Su Wayland però GTK sa del monitor solo dagli enter/leave della superficie,
che comprende anche l'ombra della finestra: vicino al bordo di un monitor
(o con tre monitor affiancati) la superficie "entra" anche in quello accanto
e l'ultimo entrato può essere quello sbagliato. Per questo, mentre la
finestra è attiva vale il colore che Hypr Paper calcola dalla Shell per la
finestra a fuoco ("focus-color"): la Shell sa davvero su che monitor sta.
La finestra porta allora la classe "mn-rgb-<r>-<g>-<b>" al posto di
"mn-mon-<n>", e lo tiene anche quando perde il fuoco, finché GTK non segnala
un nuovo cambio di monitor.
"""
import json
import os

from gi.repository import Gdk, Gio, GLib, Gtk

PAPER = ("hypr-paper@oprtorino.net", "org.gnome.shell.extensions.hypr-paper")
MOTION = ("hypr-motion@paolo.local", "org.gnome.shell.extensions.hypr-motion")
MOTION_KEYS = ("open-style", "open-duration", "open-bezier", "popin-percent",
               "slidefade-percent")

CLASS_PREFIX = "mn-mon-"
RGB_PREFIX = "mn-rgb-"
# attesa prima di leggere focus-color: la Shell lo aggiorna appena cambia il
# fuoco, GTK sa di essere (o non essere più) attiva un attimo dopo o prima
FOCUS_SETTLE_MS = 250
BORDER_WIDTH = 2       # px
BORDER_ALPHA = 0.9
SLIDE_PX = 24          # distanza dello "slide", in px
# MILLNAUTILUS_DEBUG=1: stampa monitor e colore scelti
DEBUG = bool(os.environ.get("MILLNAUTILUS_DEBUG"))


def _schema_dirs(uuid):
    dirs = [os.path.join(GLib.get_user_data_dir(), "gnome-shell",
                         "extensions", uuid, "schemas")]
    dirs += [os.path.join(d, "gnome-shell", "extensions", uuid, "schemas")
             for d in GLib.get_system_data_dirs()]
    return dirs


def _open_settings(uuid, schema_id):
    default = Gio.SettingsSchemaSource.get_default()
    for d in _schema_dirs(uuid):
        if not os.path.exists(os.path.join(d, "gschemas.compiled")):
            continue
        try:
            source = Gio.SettingsSchemaSource.new_from_directory(d, default,
                                                                 False)
            schema = source.lookup(schema_id, False)
            if schema:
                return Gio.Settings.new_full(schema, None, None)
        except GLib.Error:
            continue
    return None


def _monitors(display):
    model = display.get_monitors()
    return [model.get_item(i) for i in range(model.get_n_items())]


def _color_for(colors, monitor, monitors):
    g = monitor.get_geometry()
    rgb = colors.get(f"{g.width}x{g.height}@{g.x},{g.y}")
    if not rgb:
        ordered = sorted(monitors, key=lambda m: (m.get_geometry().x,
                                                  m.get_geometry().y))
        rgb = colors.get(f"idx:{ordered.index(monitor)}")
    if isinstance(rgb, list) and len(rgb) >= 3:
        return tuple(int(max(0, min(255, v))) for v in rgb[:3])
    return None


def _rgb(value):
    if isinstance(value, list) and len(value) >= 3:
        try:
            return tuple(int(max(0, min(255, v))) for v in value[:3])
        except (TypeError, ValueError):
            return None
    return None


def _rgb_class(rgb):
    return f"{RGB_PREFIX}{rgb[0]}-{rgb[1]}-{rgb[2]}"


def _bezier(text):
    try:
        p = [float(x) for x in text.split(",")]
    except (ValueError, AttributeError):
        return None
    if len(p) != 4 or not (0 <= p[0] <= 1 and 0 <= p[2] <= 1):
        return None
    return "cubic-bezier({:g}, {:g}, {:g}, {:g})".format(*p)


class HyprTheme:
    """Uno per processo: settings, provider CSS e finestre seguite."""

    def __init__(self):
        self.display = Gdk.Display.get_default()
        self.provider = Gtk.CssProvider()
        # sopra anche al gtk.css dell'utente (~/.config/gtk-4.0, priorità
        # USER), dove il tema mette "popover > contents { border: none }"
        Gtk.StyleContext.add_provider_for_display(
            self.display, self.provider,
            Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        self.windows = set()
        self.colors = {}
        self.paper = _open_settings(*PAPER)
        self.motion = _open_settings(*MOTION)
        if self.paper:
            self.paper.connect("changed::monitor-colors",
                               lambda *_: self._reload())
            self.paper.connect("changed::focus-color",
                               lambda *_: self._focus_changed())
        if self.motion:
            for key in MOTION_KEYS:
                self.motion.connect(f"changed::{key}",
                                    lambda *_: self._reload())
        self.display.get_monitors().connect("items-changed",
                                            lambda *_: self._monitors_changed())
        self._reload()

    # ------------------------------------------------------------ CSS
    def _reload(self):
        if self.paper:
            try:
                self.colors = json.loads(
                    self.paper.get_string("monitor-colors")) or {}
            except (ValueError, GLib.Error):
                self.colors = {}
        css = self._border_css() + self._animation_css()
        try:
            self.provider.load_from_string(css)  # GTK >= 4.12
        except AttributeError:
            self.provider.load_from_data(css.encode())

    def _border_css(self):
        if not self.colors:
            return ""
        monitors = _monitors(self.display)
        out = []

        def rules(cls, rgb):
            out.append(
                f".{cls} popover.menu > contents "
                f"{{ border: {BORDER_WIDTH}px solid "
                f"rgba({rgb[0]}, {rgb[1]}, {rgb[2]}, {BORDER_ALPHA}); }}")
            # barre di occupazione dei dispositivi (sidebar e Computer)
            out.append(
                f".{cls} .usage-bar progress "
                f"{{ background-color: rgb({rgb[0]}, {rgb[1]}, {rgb[2]}); "
                f"background-image: none; }}")

        for i, mon in enumerate(monitors):
            rgb = _color_for(self.colors, mon, monitors)
            if rgb:
                rules(f"{CLASS_PREFIX}{i}", rgb)
        # un colore per ogni sfondo, più quello a fuoco (vedi _apply_focus)
        rgbs = {_rgb(v) for v in self.colors.values()}
        rgbs.add(_rgb(self._focus_rgb()))
        for rgb in sorted(r for r in rgbs if r):
            rules(_rgb_class(rgb), rgb)
        return "\n".join(out) + "\n"

    def _focus_rgb(self):
        if not self.paper:
            return None
        try:
            return json.loads(self.paper.get_string("focus-color") or "null")
        except (ValueError, GLib.Error):
            return None

    def _animation_css(self):
        if not self.motion:
            return ""
        style = self.motion.get_string("open-style")
        duration = self.motion.get_int("open-duration")
        curve = _bezier(self.motion.get_string("open-bezier")) or "ease-out"
        if style == "popin":
            scale = self.motion.get_int("popin-percent") / 100
            start = f"opacity: 0; transform: scale({scale:g});"
        elif style == "slide":
            start = f"transform: translateY(-{SLIDE_PX}px);"
        elif style == "slidefade":
            dist = round(SLIDE_PX * self.motion.get_int("slidefade-percent")
                         / 20)
            start = f"opacity: 0; transform: translateY(-{dist}px);"
        elif style == "fade":
            start = "opacity: 0;"
        else:
            return ""
        # le animazioni CSS di GTK si spengono da sole con
        # gtk-enable-animations (animazioni ridotte)
        return (
            f"@keyframes mn-menu-open {{ from {{ {start} }} }}\n"
            f"popover.menu > contents {{ animation: mn-menu-open "
            f"{duration}ms {curve}; }}\n")

    # ------------------------------------------------------- finestre
    def attach(self, window):
        self.windows.add(window)
        window._mn_focus_timer = 0
        window.connect("destroy", lambda w: self._forget(w))
        window.connect("notify::is-active",
                       lambda w, _p: self._schedule_focus(w))
        window.connect("realize", lambda w: self._watch_surface(w))
        if window.get_realized():
            self._watch_surface(window)

    def _watch_surface(self, window):
        # Su Wayland la finestra sa su quali monitor sta solo da questi due
        # segnali; get_monitor_at_surface() dà il primo dell'elenco, che dopo
        # uno spostamento può essere ancora quello di prima. Si tiene quindi
        # l'elenco dei monitor in cui la finestra è entrata e non è uscita, e
        # vale l'ultimo in cui è entrata.
        surface = window.get_surface()
        if surface is None:
            return
        window._mn_monitors = []

        def entered(_s, mon):
            if mon in window._mn_monitors:
                window._mn_monitors.remove(mon)
            window._mn_monitors.append(mon)
            self._set_monitor(window, mon)

        def left(_s, mon):
            if mon in window._mn_monitors:
                window._mn_monitors.remove(mon)
            if window._mn_monitors:
                self._set_monitor(window, window._mn_monitors[-1])

        surface.connect("enter-monitor", entered)
        surface.connect("leave-monitor", left)
        mon = self.display.get_monitor_at_surface(surface)
        if mon:
            window._mn_monitors.append(mon)
            self._set_monitor(window, mon)

    # ------------------------------------------- monitor dalla Shell
    def _forget(self, window):
        self.windows.discard(window)
        if window._mn_focus_timer:
            GLib.source_remove(window._mn_focus_timer)
            window._mn_focus_timer = 0

    def _focus_changed(self):
        # la regola del nuovo colore prima (di solito c'è già: è il colore di
        # uno sfondo), poi le finestre attive
        rgb = _rgb(self._focus_rgb())
        if rgb and rgb not in {_rgb(v) for v in self.colors.values()}:
            self._reload()
        for window in list(self.windows):
            self._schedule_focus(window)

    def _schedule_focus(self, window):
        if not window.is_active():
            return
        if window._mn_focus_timer:
            GLib.source_remove(window._mn_focus_timer)

        def check():
            window._mn_focus_timer = 0
            self._apply_focus(window)
            return GLib.SOURCE_REMOVE

        window._mn_focus_timer = GLib.timeout_add(FOCUS_SETTLE_MS, check)

    def _apply_focus(self, window):
        """Ancora attiva dopo l'attesa: il colore a fuoco è il suo."""
        if window not in self.windows or not window.is_active():
            return
        rgb = _rgb(self._focus_rgb())
        if not rgb:
            return
        if DEBUG:
            print(f"millnautilus/hyprtheme: a fuoco -> {rgb}")
        self._set_classes(window, _rgb_class(rgb))

    def _set_classes(self, window, wanted):
        for name in window.get_css_classes():
            if (name.startswith(CLASS_PREFIX) or name.startswith(RGB_PREFIX)) \
                    and name != wanted:
                window.remove_css_class(name)
        if not window.has_css_class(wanted):
            window.add_css_class(wanted)

    def _set_monitor(self, window, monitor):
        monitors = _monitors(self.display)
        try:
            index = monitors.index(monitor)
        except ValueError:
            return
        if DEBUG:
            g = monitor.get_geometry()
            print(f"millnautilus/hyprtheme: monitor {index} "
                  f"{g.width}x{g.height}@{g.x},{g.y} -> "
                  f"{_color_for(self.colors, monitor, monitors)}")
        # GTK può sbagliare monitor (vedi in cima): attiva, decide la Shell
        # (niente cambio intanto, che farebbe lampeggiare il colore)
        if window.is_active() and _rgb(self._focus_rgb()):
            self._schedule_focus(window)
        else:
            self._set_classes(window, f"{CLASS_PREFIX}{index}")

    def _monitors_changed(self):
        self._reload()
        current = _monitors(self.display)
        for window in list(self.windows):
            tracked = [m for m in getattr(window, "_mn_monitors", [])
                       if m in current]
            window._mn_monitors = tracked
            surface = window.get_surface()
            mon = tracked[-1] if tracked else (
                surface and self.display.get_monitor_at_surface(surface))
            if mon:
                self._set_monitor(window, mon)


_instance = None


def attach(window):
    """Segue una finestra (da chiamare per ogni MainWindow)."""
    global _instance
    try:
        if _instance is None:
            _instance = HyprTheme()
        _instance.attach(window)
    except Exception as e:  # mai bloccare l'avvio per un dettaglio estetico
        print(f"millnautilus: tema hypr-gnome non applicato: {e}")
