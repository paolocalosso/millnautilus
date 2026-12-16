"""Applicazione Adwaita."""
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from . import rclone, tags  # noqa: E402
from .fm1 import FileManager1  # noqa: E402
from .window import MainWindow  # noqa: E402

APP_ID = "org.paolo.Millnautilus"


class MillnautilusApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.HANDLES_OPEN
                         | Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.add_main_option(
            "new-window", ord("n"), GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            "Apri una nuova finestra invece di riusare quella esistente",
            None)
        self._fm1 = FileManager1(self)
        self._add_actions()

    def do_startup(self):
        Adw.Application.do_startup(self)
        tags.watch()
        self._fm1.own()

    def do_shutdown(self):
        self._fm1.unown()
        # i mount rclone sono nostri e stanno in una cartella temporanea:
        # lasciarli attivi dopo l'uscita lascerebbe punti di mount orfani
        rclone.unmount_all()
        Adw.Application.do_shutdown(self)

    def _add_actions(self):
        new_window = Gio.SimpleAction.new("new-window", None)
        new_window.connect("activate", lambda *_: self.new_window())
        self.add_action(new_window)

        about = Gio.SimpleAction.new("about", None)
        about.connect("activate", self._on_about)
        self.add_action(about)

        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", lambda *_: self.quit())
        self.add_action(quit_action)
        self.set_accels_for_action("app.quit", ["<Ctrl>q"])

    # ------------------------------------------------------------ finestre
    def new_window(self, gfile: Gio.File | None = None) -> MainWindow:
        """Crea e mostra una nuova finestra (opzionalmente su `gfile`)."""
        win = MainWindow(application=self)
        win.present()
        if gfile is not None:
            win.navigate_to(gfile)
        return win

    def do_activate(self):
        win = self.props.active_window
        if not win:
            win = MainWindow(application=self)
        win.present()

    def do_open(self, files, n_files, hint):
        self.do_activate()
        win = self.props.active_window
        if not files or win is None:
            return
        gfile = files[0]
        # un file passato come argomento si mostra selezionato nella sua
        # cartella, non si tenta di "entrarci"
        try:
            is_dir = gfile.query_file_type(
                Gio.FileQueryInfoFlags.NONE, None) == Gio.FileType.DIRECTORY
        except GLib.Error:
            is_dir = True
        if is_dir:
            win.navigate_to(gfile)
        else:
            win.reveal(gfile)

    def do_command_line(self, command_line):
        options = command_line.get_options_dict()
        new_window = options.contains("new-window")
        # get_arguments() restituisce argv senza le opzioni riconosciute
        args = command_line.get_arguments()[1:]
        files = [command_line.create_file_for_arg(arg) for arg in args]

        if files:
            if new_window or self.props.active_window is None:
                for gfile in files:
                    self.new_window(gfile)
            else:
                self.do_open(files, len(files), "")
        elif new_window:
            self.new_window()
        else:
            self.activate()
        return 0

    def _on_about(self, *_):
        dialog = Adw.AboutDialog(
            application_name="Millnautilus",
            application_icon="system-file-manager",
            developer_name="Paolo",
            version="0.1.0",
            comments="File explorer con vista a colonne (Miller view)",
            license_type=Gtk.License.GPL_3_0,
        )
        dialog.present(self.props.active_window)
