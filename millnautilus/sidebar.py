"""Sidebar: posizioni, dispositivi, rete/SFTP, preferiti."""
import json
import os
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

from . import clipboard, placestore, places, rclone, tags  # noqa: E402


def _xdg(directory) -> str | None:
    return GLib.get_user_special_dir(directory)


# sezioni che si possono chiudere, e dove si ricorda il loro stato
COLLAPSIBLE_SECTIONS = ("Dispositivi", "Rete", "Rclone", "Preferiti",
                        "Etichette")
SECTIONS_FILE = os.path.join(GLib.get_user_config_dir(),
                             "millnautilus", "sidebar.json")


def _load_collapsed() -> set[str]:
    try:
        with open(SECTIONS_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return set()
    return set(data) if isinstance(data, list) else set()


def _save_collapsed(sections: set[str]):
    try:
        os.makedirs(os.path.dirname(SECTIONS_FILE), exist_ok=True)
        with open(SECTIONS_FILE, "w", encoding="utf-8") as fh:
            json.dump(sorted(sections), fh)
    except OSError:
        pass


class SectionHeaderRow(Gtk.ListBoxRow):
    """Intestazione di sezione che si può aprire e chiudere.

    È una riga vera e non un header della ListBox: quello è agganciato alla
    prima riga della sezione e sparirebbe insieme alle righe nascoste.
    """

    def __init__(self, title: str, collapsed: bool):
        super().__init__(selectable=False, activatable=True)
        self.title = title
        self.section = None  # non partecipa al raggruppamento
        box = Gtk.Box(spacing=6, margin_start=12, margin_end=10,
                      margin_top=10, margin_bottom=4)
        label = Gtk.Label(label=title, xalign=0, hexpand=True,
                          css_classes=["dim-label", "caption-heading"])
        box.append(label)
        box.append(Gtk.Image.new_from_icon_name(
            "pan-end-symbolic" if collapsed else "pan-down-symbolic"))
        box.get_last_child().add_css_class("dim-label")
        self.set_child(box)


class SidebarRow(Gtk.ListBoxRow):
    def __init__(self, icon_name: str, title: str, gfile: Gio.File | None,
                 volume: Gio.Volume | None = None, action: str | None = None,
                 mount: Gio.Mount | None = None, tag: str | None = None):
        super().__init__()
        self.gfile = gfile
        self.volume = volume
        self.mount = mount
        self.title = title
        self.section = None
        self.action = action  # es. "connect-sftp"

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                        margin_top=6, margin_bottom=6,
                        margin_start=10, margin_end=10)
        box = Gtk.Box(spacing=10)
        if tag is not None:
            # etichetta colore: pallino al posto dell'icona
            box.append(Gtk.Box(valign=Gtk.Align.CENTER,
                               css_classes=["tag-dot", f"tag-{tag}",
                                            "sidebar-tag-dot"]))
        else:
            box.append(Gtk.Image.new_from_icon_name(icon_name))
        label = Gtk.Label(label=title, xalign=0, hexpand=True,
                          ellipsize=Pango.EllipsizeMode.END)
        box.append(label)
        # numero di elementi (solo per le etichette)
        self.count_label = Gtk.Label(visible=False,
                                     css_classes=["dim-label", "caption",
                                                  "numeric"])
        box.append(self.count_label)
        outer.append(box)

        # occupazione del dispositivo: nascoste finché non arrivano i dati
        self.usage_bar = Gtk.ProgressBar(visible=False,
                                         css_classes=["usage-bar"])
        self.usage_label = Gtk.Label(
            xalign=0, visible=False, ellipsize=Pango.EllipsizeMode.END,
            css_classes=["caption", "dim-label"])
        outer.append(self.usage_bar)
        outer.append(self.usage_label)
        self.set_child(outer)

    def show_usage(self, cancellable: Gio.Cancellable | None = None):
        """Interroga lo spazio del filesystem e mostra barra ed etichetta."""
        if self.gfile is None:
            return

        def on_info(gfile, result):
            try:
                info = gfile.query_filesystem_info_finish(result)
            except GLib.Error:
                return
            size = info.get_attribute_uint64("filesystem::size")
            free = info.get_attribute_uint64("filesystem::free")
            if not size:
                return
            self.usage_bar.set_fraction((size - free) / size)
            self.usage_bar.set_visible(True)
            self.usage_label.set_text(
                f"{GLib.format_size(free)} liberi di {GLib.format_size(size)}")
            self.usage_label.set_visible(True)

        self.gfile.query_filesystem_info_async(
            "filesystem::size,filesystem::free", GLib.PRIORITY_LOW,
            cancellable, on_info)


class Sidebar(Gtk.Box):
    __gsignals__ = {
        # naviga verso Gio.File
        "location-selected": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
    }

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.listbox.add_css_class("navigation-sidebar")
        self.listbox.connect("row-activated", self._on_row_activated)
        self.listbox.set_header_func(self._header_func)

        scroller = Gtk.ScrolledWindow(vexpand=True,
                                      hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroller.set_child(self.listbox)
        self.append(scroller)

        self.monitor = Gio.VolumeMonitor.get()
        for signal in ("volume-added", "volume-removed", "mount-added",
                       "mount-removed", "drive-connected",
                       "drive-disconnected"):
            self.monitor.connect(signal, lambda *_: self.refresh())

        self._bookmark_monitor = None
        self._watch_bookmarks()

        self._context_row: SidebarRow | None = None
        # sezioni attualmente chiuse (ricordate tra gli avvii)
        self._collapsed = _load_collapsed()
        # elenco dei remote rclone: None finché non è stato letto
        self._rclone_remotes: list[str] | None = None
        self._rclone_loading = False
        self._setup_actions()
        self.refresh()

    # ------------------------------------------------------------ azioni menu
    def _setup_actions(self):
        group = Gio.SimpleActionGroup()
        for name, callback in [
            ("open", self._ctx_open),
            ("bookmark-add", self._ctx_bookmark_add),
            ("bookmark-remove", self._ctx_bookmark_remove),
            ("pin", self._ctx_pin),
            ("unpin", self._ctx_unpin),
            ("unmount", self._ctx_unmount),
            ("rclone-mount", self._ctx_rclone_mount),
            ("rclone-unmount", self._ctx_rclone_unmount),
            ("rclone-refresh", self._ctx_rclone_refresh),
            ("eject", self._ctx_eject),
            ("safe-remove", self._ctx_safe_remove),
            ("copy-path", self._ctx_copy_path),
        ]:
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            group.add_action(action)
        self.insert_action_group("sidebar", group)

    # ------------------------------------------------------------ costruzione
    def refresh(self):
        while (row := self.listbox.get_row_at_index(0)) is not None:
            self.listbox.remove(row)

        # Posizioni principali
        computer_row = SidebarRow("computer-symbolic", "Computer", None,
                                  action="show-computer")
        computer_row.section = "Posizioni"
        self.listbox.append(computer_row)

        # Gruppo Posizioni ordinabile: Home + cartelle XDG + fissate.
        # (icona, etichetta, gfile). Costruisco l'elenco, poi applico
        # l'ordine salvato e rendo tutto riordinabile.
        home = Gio.File.new_for_path(GLib.get_home_dir())
        entries: list[tuple[str, str, Gio.File]] = [
            ("user-home-symbolic", "Home", home)]
        self._fixed_uris = {home.get_uri()}
        for icon, label, xdg_dir in [
            ("folder-documents-symbolic", "Documenti",
             GLib.UserDirectory.DIRECTORY_DOCUMENTS),
            ("folder-download-symbolic", "Scaricati",
             GLib.UserDirectory.DIRECTORY_DOWNLOAD),
            ("folder-pictures-symbolic", "Immagini",
             GLib.UserDirectory.DIRECTORY_PICTURES),
            ("folder-music-symbolic", "Musica",
             GLib.UserDirectory.DIRECTORY_MUSIC),
            ("folder-videos-symbolic", "Video",
             GLib.UserDirectory.DIRECTORY_VIDEOS),
        ]:
            path = _xdg(xdg_dir)
            if path and os.path.isdir(path):
                gfile = Gio.File.new_for_path(path)
                self._fixed_uris.add(gfile.get_uri())
                entries.append((icon, label, gfile))
        for uri, label in placestore.load(placestore.PINNED):
            if uri in self._fixed_uris:
                continue
            entries.append(("folder-symbolic", label,
                            Gio.File.new_for_uri(uri)))

        by_uri = {e[2].get_uri(): e for e in entries}
        ordered_uris = places.apply_order(list(by_uri.keys()))
        self._place_order = ordered_uris
        for uri in ordered_uris:
            icon, label, gfile = by_uri[uri]
            row = SidebarRow(icon, label, gfile)
            row.section = "Posizioni"
            self._attach_menu(row)
            self._make_reorderable(row, uri, self._reorder_place, "places")
            self.listbox.append(row)

        self._add("user-trash-symbolic", "Cestino",
                  Gio.File.new_for_uri("trash:///"), section="Posizioni")
        self._add("drive-harddisk-symbolic", "File system",
                  Gio.File.new_for_path("/"),
                  section="Posizioni").show_usage()

        # Dispositivi e Rete: raccogli prima, poi aggiungi raggruppati
        # per sezione (così ogni intestazione compare una sola volta)
        device_rows, network_rows = [], []
        seen_mounts = set()
        for volume in self.monitor.get_volumes():
            mount = volume.get_mount()
            if mount:
                seen_mounts.add(mount.get_root().get_uri())
            row = SidebarRow("drive-removable-media-symbolic",
                             volume.get_name(),
                             mount.get_root() if mount else None,
                             volume=volume, mount=mount)
            device_rows.append(row)
        for mount in self.monitor.get_mounts():
            root = mount.get_root()
            if root.get_uri() in seen_mounts:
                continue
            scheme = root.get_uri_scheme() or ""
            is_remote = scheme in ("sftp", "ssh", "smb", "ftp",
                                   "dav", "davs", "nfs")
            icon = ("folder-remote-symbolic" if is_remote
                    else "drive-removable-media-symbolic")
            row = SidebarRow(icon, mount.get_name(), root, mount=mount)
            (network_rows if is_remote else device_rows).append(row)

        connect_row = SidebarRow("network-server-symbolic",
                                 "Connetti al server…", None,
                                 action="connect-server")
        network_rows.append(connect_row)

        if self._begin_section("Dispositivi", len(device_rows)):
            for row in device_rows:
                row.section = "Dispositivi"
                if row.action is None:
                    self._attach_menu(row)
                self.listbox.append(row)
                # solo i volumi montati hanno uno spazio da misurare
                row.show_usage()
        if self._begin_section("Rete", len(network_rows)):
            for row in network_rows:
                row.section = "Rete"
                if row.action is None:
                    self._attach_menu(row)
                self.listbox.append(row)
                # "Connetti al server…" non ha gfile: show_usage non fa nulla
                row.show_usage()

        self._add_rclone_rows()

        # Preferiti (riordinabili via drag & drop)
        bookmarks = self._read_bookmarks()
        if self._begin_section("Preferiti", len(bookmarks)):
            for uri, label in bookmarks:
                row = SidebarRow("starred-symbolic", label,
                                 Gio.File.new_for_uri(uri))
                row.section = "Preferiti"
                self._attach_menu(row)
                self._make_reorderable(row, uri, self.reorder_bookmark,
                                       "bookmark")
                self.listbox.append(row)

        self._add_tag_rows()

    def _add_tag_rows(self):
        """Etichette colore: ognuna apre la vista con i suoi elementi."""
        self._tag_rows = {}
        if not self._begin_section("Etichette", len(tags.TAGS)):
            return
        for tag_id, label, _color in tags.TAGS:
            row = SidebarRow("", label, tags.location(tag_id), tag=tag_id)
            row.section = "Etichette"
            self._tag_rows[tag_id] = row
            self.listbox.append(row)
        self.update_tag_counts()

    # ------------------------------------------------- sezioni richiudibili
    def _begin_section(self, title: str, count: int) -> bool:
        """Apre una sezione richiudibile. False se non va popolata.

        L'intestazione viene aggiunta come riga: l'header della ListBox è
        agganciato alla prima riga della sezione e sparirebbe insieme a lei.
        Una sezione senza righe non mostra nemmeno l'intestazione.
        """
        if count <= 0:
            return False
        collapsed = title in self._collapsed
        self.listbox.append(SectionHeaderRow(title, collapsed))
        return not collapsed

    def _toggle_section(self, title: str):
        if title in self._collapsed:
            self._collapsed.discard(title)
        else:
            self._collapsed.add(title)
        _save_collapsed(self._collapsed)
        self.refresh()

    def update_tag_counts(self):
        counts = tags.counts()
        for tag_id, row in getattr(self, "_tag_rows", {}).items():
            n = counts.get(tag_id, 0)
            row.count_label.set_text(str(n))
            row.count_label.set_visible(n > 0)

    def _add(self, icon: str, title: str, gfile: Gio.File, section: str,
             mount: Gio.Mount | None = None) -> SidebarRow:
        row = SidebarRow(icon, title, gfile, mount=mount)
        row.section = section
        self._attach_menu(row)
        self.listbox.append(row)
        return row

    # ------------------------------------------------------------ riordino
    @staticmethod
    def _clear_drop_marks(row):
        row.remove_css_class("drop-above")
        row.remove_css_class("drop-below")

    def _make_reorderable(self, row: SidebarRow, uri: str, reorder_fn,
                          group: str):
        row.reorder_uri = uri
        row.reorder_fn = reorder_fn
        row.reorder_group = group
        # payload: "gruppo\nuri" così il drop sa a quale lista appartiene
        payload = f"{group}\n{uri}"
        source = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
        source.connect(
            "prepare",
            lambda s, x, y: Gdk.ContentProvider.new_for_value(payload))
        source.connect("drag-begin", self._on_drag_begin, row)
        source.connect("drag-end",
                       lambda s, d, dm: row.remove_css_class("dragging"))
        row.add_controller(source)

        drop = Gtk.DropTarget.new(str, Gdk.DragAction.MOVE)
        drop.connect("motion", self._on_drop_motion, row)
        drop.connect("leave", lambda t, r=row: self._clear_drop_marks(r))
        drop.connect("drop", self._on_reorder_drop, row)
        row.add_controller(drop)

    def _on_drag_begin(self, source, drag, row):
        row.add_css_class("dragging")
        paintable = Gtk.WidgetPaintable.new(row)
        source.set_icon(paintable, 0, 0)

    def _on_drop_motion(self, target, x, y, row):
        self._clear_drop_marks(row)
        if y > row.get_height() / 2:
            row.add_css_class("drop-below")
        else:
            row.add_css_class("drop-above")
        return Gdk.DragAction.MOVE

    def _reorder_place(self, dragged_uri: str, target_uri: str, after: bool):
        places.reorder(self._place_order, dragged_uri, target_uri, after)

    def _on_reorder_drop(self, target, value, x, y, row):
        self._clear_drop_marks(row)
        if not isinstance(value, str) or "\n" not in value:
            return False
        group, dragged_uri = value.split("\n", 1)
        # accetta solo tra righe della stessa lista riordinabile
        if group != row.reorder_group or dragged_uri == row.reorder_uri:
            return False
        after = y > row.get_height() / 2
        row.reorder_fn(dragged_uri, row.reorder_uri, after)
        self.refresh()
        return True

    @staticmethod
    def reorder_bookmark(uri: str, target_uri: str, after: bool):
        placestore.reorder(placestore.BOOKMARKS, uri, target_uri, after)

    # ------------------------------------------------------------ menu ctx
    def _attach_menu(self, row: SidebarRow):
        gesture = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        gesture.connect("pressed", self._on_row_right_click, row)
        row.add_controller(gesture)

    def _on_row_right_click(self, gesture, n_press, x, y, row: SidebarRow):
        self._context_row = row
        menu = Gio.Menu()

        section1 = Gio.Menu()
        if row.gfile is not None:
            section1.append("Apri", "sidebar.open")
            section1.append("Copia percorso", "sidebar.copy-path")
        menu.append_section(None, section1)

        section2 = Gio.Menu()
        if row.section == "Preferiti":
            section2.append("Rimuovi dai preferiti", "sidebar.bookmark-remove")
        elif (row.gfile is not None
              and (row.gfile.get_uri_scheme() or "file") != "trash"):
            section2.append("Aggiungi ai preferiti", "sidebar.bookmark-add")
        # fissa/sblocca dalle Posizioni (solo cartelle reali non già fisse)
        if row.gfile is not None and row.gfile.get_path() is not None:
            uri = row.gfile.get_uri()
            if placestore.contains(placestore.PINNED, uri):
                section2.append("Rimuovi dalle Posizioni",
                                "sidebar.unpin")
            elif (uri not in getattr(self, "_fixed_uris", set())
                  and (row.gfile.get_uri_scheme() or "file") != "trash"):
                section2.append("Fissa alle Posizioni", "sidebar.pin")
        menu.append_section(None, section2)

        remote = getattr(row, "rclone_remote", None)
        if remote:
            rclone_section = Gio.Menu()
            if rclone.is_mounted(remote):
                rclone_section.append("Smonta", "sidebar.rclone-unmount")
            else:
                rclone_section.append("Monta", "sidebar.rclone-mount")
            rclone_section.append("Aggiorna elenco", "sidebar.rclone-refresh")
            menu.append_section(None, rclone_section)

        # smontaggio, espulsione e rimozione sicura (come in Nautilus):
        # "Smonta" libera il filesystem, "Espelli" riguarda i supporti
        # estraibili, "Rimozione sicura" spegne l'unità prima di staccarla
        mount = row.mount or (row.volume.get_mount() if row.volume else None)
        drive = self._row_drive(row)
        section3 = Gio.Menu()
        if mount is not None and mount.can_unmount():
            section3.append("Smonta", "sidebar.unmount")
        if self._can_eject(row, mount, drive):
            section3.append("Espelli", "sidebar.eject")
        if drive is not None and drive.can_stop():
            section3.append("Rimozione sicura", "sidebar.safe-remove")
        if section3.get_n_items():
            menu.append_section(None, section3)

        popover = Gtk.PopoverMenu.new_from_model(menu)
        popover.set_parent(row)
        popover.set_has_arrow(False)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        popover.set_pointing_to(rect)
        popover.connect("closed", lambda p: GLib.idle_add(p.unparent))
        popover.popup()

    def _ctx_open(self, *_):
        row = self._context_row
        if row and row.gfile is not None:
            self.emit("location-selected", row.gfile)
        elif row and row.volume is not None:
            self._mount_volume(row.volume)

    def _ctx_copy_path(self, *_):
        row = self._context_row
        if row and row.gfile is not None:
            text = row.gfile.get_path() or row.gfile.get_uri()
            if clipboard.set_text(self, text):
                self._toast("Percorso copiato")
            else:
                self._toast("Appunti non disponibili")

    def _ctx_bookmark_add(self, *_):
        row = self._context_row
        if row and row.gfile is not None:
            self.add_bookmark(row.gfile, row.title)
            self._toast(f"Aggiunto ai preferiti: {row.title}")
            self.refresh()

    def _ctx_bookmark_remove(self, *_):
        row = self._context_row
        if row and row.gfile is not None:
            self.remove_bookmark(row.gfile)
            self._toast(f"Rimosso dai preferiti: {row.title}")
            self.refresh()

    def _ctx_pin(self, *_):
        row = self._context_row
        if row and row.gfile is not None:
            placestore.add(placestore.PINNED, row.gfile.get_uri(), row.title)
            self._toast(f"Fissato alle Posizioni: {row.title}")
            self.refresh()

    def _ctx_unpin(self, *_):
        row = self._context_row
        if row and row.gfile is not None:
            placestore.remove(placestore.PINNED, row.gfile.get_uri())
            self._toast(f"Rimosso dalle Posizioni: {row.title}")
            self.refresh()

    def _ctx_unmount(self, *_):
        row = self._context_row
        if row is None:
            return
        mount = row.mount or (row.volume.get_mount() if row.volume else None)
        if mount is None:
            return
        op = Gtk.MountOperation.new(self.get_root())

        def on_unmounted(m, result):
            try:
                m.unmount_with_operation_finish(result)
                self._toast(f"Smontato: {row.title}")
            except GLib.Error as err:
                self._toast(f"Smontaggio fallito: {err.message}")
            self.refresh()

        mount.unmount_with_operation(Gio.MountUnmountFlags.NONE, op,
                                     None, on_unmounted)

    # ------------------------------------------------------------ rclone
    def _add_rclone_rows(self):
        """Sezione con i remote rclone: montati e non.

        L'elenco viene chiesto a rclone una sola volta e poi riusato: ogni
        refresh della sidebar (operazioni su file, volumi collegati…) altrimenti
        avvierebbe un processo.
        """
        if not rclone.is_available():
            return
        if self._rclone_remotes is None:
            if not self._rclone_loading:
                self._rclone_loading = True
                rclone.list_remotes(self._on_rclone_listed)
            return
        if not self._begin_section("Rclone", len(self._rclone_remotes)):
            return
        for remote in self._rclone_remotes:
            mounted = rclone.is_mounted(remote)
            gfile = (Gio.File.new_for_path(rclone.mount_point(remote))
                     if mounted else None)
            row = SidebarRow(
                "folder-remote-symbolic" if mounted
                else "network-server-symbolic",
                remote, gfile, action=None if mounted else f"rclone:{remote}")
            row.section = "Rclone"
            row.rclone_remote = remote
            self._attach_menu(row)
            self.listbox.append(row)
            if mounted:
                row.show_usage()

    def _on_rclone_listed(self, remotes, error):
        self._rclone_loading = False
        self._rclone_remotes = remotes
        if error:
            print(f"rclone: {error}", file=sys.stderr)
        if remotes:
            self.refresh()
        return False

    def _open_rclone(self, remote: str):
        """Monta il remote (se serve) e ci naviga dentro."""
        if rclone.is_mounted(remote):
            self.emit("location-selected",
                      Gio.File.new_for_path(rclone.mount_point(remote)))
            return
        self._toast(f"Montaggio di «{remote}»…")

        def done(path, error):
            if error:
                self._toast(f"Montaggio fallito: {error}")
            else:
                self.emit("location-selected", Gio.File.new_for_path(path))
            self.refresh()
            return False

        rclone.mount(remote, done)

    def _ctx_rclone_mount(self, *_):
        row = self._context_row
        if row is not None and getattr(row, "rclone_remote", None):
            self._open_rclone(row.rclone_remote)

    def _ctx_rclone_unmount(self, *_):
        row = self._context_row
        remote = getattr(row, "rclone_remote", None) if row else None
        if not remote:
            return

        def done(error):
            self._toast(f"Smontaggio fallito: {error}" if error
                        else f"Smontato: {remote}")
            self.refresh()
            return False

        rclone.unmount(remote, done)

    def _ctx_rclone_refresh(self, *_):
        """Rilegge l'elenco dei remote da rclone."""
        self._rclone_remotes = None
        self.refresh()

    # ------------------------------------------- espulsione e rimozione
    @staticmethod
    def _row_drive(row: SidebarRow):
        """L'unità fisica dietro la riga, se individuabile."""
        if row.volume is not None:
            return row.volume.get_drive()
        if row.mount is not None:
            return row.mount.get_drive()
        return None

    @staticmethod
    def _can_eject(row: SidebarRow, mount, drive) -> bool:
        if drive is not None:
            return drive.can_eject()
        if row.volume is not None:
            return row.volume.can_eject()
        return mount.can_eject() if mount is not None else False

    def _ctx_eject(self, *_):
        row = self._context_row
        if row is None:
            return
        mount = row.mount or (row.volume.get_mount() if row.volume else None)
        drive = self._row_drive(row)
        op = Gtk.MountOperation.new(self.get_root())

        def on_ejected(source, result):
            try:
                source.eject_with_operation_finish(result)
                self._toast(f"Espulso: {row.title}")
            except GLib.Error as err:
                self._toast(f"Espulsione fallita: {err.message}")
            self.refresh()

        # l'unità ha la precedenza: espellerla smonta anche i suoi volumi
        if drive is not None and drive.can_eject():
            source = drive
        elif row.volume is not None and row.volume.can_eject():
            source = row.volume
        elif mount is not None:
            source = mount
        else:
            return
        source.eject_with_operation(Gio.MountUnmountFlags.NONE, op,
                                    None, on_ejected)

    def _ctx_safe_remove(self, *_):
        row = self._context_row
        drive = self._row_drive(row) if row else None
        if drive is None or not drive.can_stop():
            return
        op = Gtk.MountOperation.new(self.get_root())

        def on_stopped(d, result):
            try:
                d.stop_finish(result)
                self._toast(
                    f"«{row.title}» può essere scollegato in sicurezza")
            except GLib.Error as err:
                self._toast(f"Rimozione non riuscita: {err.message}")
            self.refresh()

        # stop() smonta i volumi ancora montati e spegne l'unità
        drive.stop(Gio.MountUnmountFlags.NONE, op, None, on_stopped)

    def _header_func(self, row, before):
        section = getattr(row, "section", None)
        before_section = getattr(before, "section", None) if before else None
        if section in COLLAPSIBLE_SECTIONS:
            row.set_header(None)  # l'intestazione è già una riga a sé
            return
        if section and section != before_section:
            label = Gtk.Label(label=section, xalign=0,
                              margin_start=12, margin_top=10, margin_bottom=4)
            label.add_css_class("dim-label")
            label.add_css_class("caption-heading")
            row.set_header(label)
        else:
            row.set_header(None)

    # ------------------------------------------------------------ preferiti
    @staticmethod
    def _read_bookmarks():
        return placestore.load(placestore.BOOKMARKS)

    def _watch_bookmarks(self):
        """Ricarica se il file dei luoghi cambia (es. dopo un git pull)."""
        gfile = Gio.File.new_for_path(placestore.PLACES_FILE)
        try:
            self._bookmark_monitor = gfile.monitor_file(
                Gio.FileMonitorFlags.NONE, None)
            self._bookmark_monitor.connect("changed",
                                           lambda *_: self.refresh())
        except GLib.Error:
            pass

    def is_fixed_place(self, uri: str) -> bool:
        return uri in getattr(self, "_fixed_uris", set())

    @staticmethod
    def add_bookmark(gfile: Gio.File, label: str):
        placestore.add(placestore.BOOKMARKS, gfile.get_uri(), label)

    @staticmethod
    def remove_bookmark(gfile: Gio.File):
        placestore.remove(placestore.BOOKMARKS, gfile.get_uri())

    # ------------------------------------------------------------ interazione
    def _on_row_activated(self, listbox, row):
        if isinstance(row, SectionHeaderRow):
            self._toggle_section(row.title)
        elif row.action is not None and row.action.startswith("rclone:"):
            self._open_rclone(row.action.split(":", 1)[1])
        elif row.action == "connect-server":
            self._connect_server_dialog()
        elif row.action == "show-computer":
            win = self.get_root()
            if hasattr(win, "show_computer"):
                win.show_computer()
        elif row.gfile is not None:
            self.emit("location-selected", row.gfile)
        elif row.volume is not None:
            self._mount_volume(row.volume)

    def _mount_volume(self, volume: Gio.Volume):
        win = self.get_root()
        op = Gtk.MountOperation.new(win)

        def on_mounted(vol, result):
            try:
                vol.mount_finish(result)
            except GLib.Error as err:
                self._toast(f"Mount fallito: {err.message}")
                return
            mount = vol.get_mount()
            if mount:
                self.emit("location-selected", mount.get_root())
            self.refresh()

        volume.mount(Gio.MountMountFlags.NONE, op, None, on_mounted)

    # ------------------------------------------------------------ SFTP
    def _connect_server_dialog(self):
        win = self.get_root()
        dialog = Adw.AlertDialog(
            heading="Connetti al server",
            body="Indirizzo del server (es. sftp://utente@host/percorso)")
        entry = Gtk.Entry(placeholder_text="sftp://utente@host/",
                          activates_default=True)
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", "Annulla")
        dialog.add_response("connect", "Connetti")
        dialog.set_response_appearance("connect",
                                       Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("connect")

        def on_response(dlg, response):
            if response == "connect" and entry.get_text().strip():
                self._mount_uri(entry.get_text().strip())

        dialog.connect("response", on_response)
        entry.connect("map", lambda e: GLib.idle_add(
            lambda: (e.grab_focus(), False)[1]))
        dialog.present(win)

    def _mount_uri(self, uri: str):
        gfile = Gio.File.new_for_uri(uri)
        win = self.get_root()
        op = Gtk.MountOperation.new(win)

        def on_mounted(f, result):
            try:
                f.mount_enclosing_volume_finish(result)
            except GLib.Error as err:
                # già montato → naviga comunque
                if err.code != Gio.IOErrorEnum.ALREADY_MOUNTED:
                    self._toast(f"Connessione fallita: {err.message}")
                    return
            self.emit("location-selected", gfile)
            self.refresh()

        gfile.mount_enclosing_volume(Gio.MountMountFlags.NONE, op,
                                     None, on_mounted)

    def _toast(self, message: str):
        win = self.get_root()
        if hasattr(win, "show_toast"):
            win.show_toast(message)
