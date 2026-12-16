"""Integrazione con rclone: elenco dei remote e mount su richiesta.

I remote vengono montati con `rclone mount` sotto una cartella di cache e da
quel momento sono cartelle normali: la navigazione a colonne, le anteprime e
le operazioni su file funzionano senza codice dedicato.

Tutto ciò che tocca il processo rclone gira in un thread: elencare i remote
richiede di avviare un processo, e montare può richiedere qualche secondo.
"""
import os
import re
import shutil
import subprocess
import sys
import threading

from gi.repository import GLib

# cartella sotto cui vengono creati i punti di mount
MOUNT_ROOT = os.path.join(GLib.get_user_runtime_dir() or "/tmp",
                          "millnautilus", "rclone")

# opzioni di mount: la cache dei file letti rende usabili anteprime e
# riproduzione, --daemon lascia il processo in background
MOUNT_OPTIONS = [
    "--vfs-cache-mode", "writes",
    "--dir-cache-time", "30s",
    "--daemon",
]

# tempo massimo di attesa per i comandi rclone, in secondi
LIST_TIMEOUT = 10
MOUNT_TIMEOUT = 30


def _clean_error(raw: bytes) -> str:
    """Estrae un messaggio leggibile dall'output di errore di rclone.

    rclone scrive righe tipo
    "2026/12/16 16:53:37 CRITICAL: Failed to create file system for ...":
    si toglie data e livello, e si tiene solo la parte utile — l'errore
    completo resta su stderr per chi avvia da terminale.
    """
    text = raw.decode(errors="replace").strip()
    if not text:
        return ""
    print(text, file=sys.stderr)
    line = text.splitlines()[-1]
    # data e ora iniziali
    line = re.sub(r"^\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2}\s*", "", line)
    # livello di log
    line = re.sub(r"^(CRITICAL|ERROR|NOTICE|Failed to \w+):\s*", "", line)
    # dettagli HTTP in coda, illeggibili in un avviso
    line = re.sub(r";\s*headers:.*$", "", line)
    if "401" in line or "Unauthorized" in line:
        return "credenziali rifiutate (401): riconfigura il remote in rclone"
    return line[:160]


def executable() -> str | None:
    """Percorso di rclone, o None se non è installato."""
    return shutil.which("rclone")


def is_available() -> bool:
    return executable() is not None


def mount_point(remote: str) -> str:
    """Cartella in cui viene montato `remote` (senza i due punti finali)."""
    return os.path.join(MOUNT_ROOT, remote.rstrip(":"))


def is_mounted(remote: str) -> bool:
    """True se il punto di mount esiste ed è davvero un mount.

    Un mount rclone caduto lascia la cartella vuota: `os.path.ismount` è
    l'unico controllo che distingue i due casi.
    """
    path = mount_point(remote)
    try:
        return os.path.ismount(path)
    except OSError:
        return False


def list_remotes(on_done):
    """Elenca i remote configurati; on_done(list[str], errore) nel main loop."""
    def worker():
        rclone = executable()
        if rclone is None:
            GLib.idle_add(on_done, [], "rclone non è installato")
            return
        try:
            result = subprocess.run([rclone, "listremotes"],
                                    capture_output=True, timeout=LIST_TIMEOUT)
        except subprocess.TimeoutExpired:
            GLib.idle_add(on_done, [], "rclone non risponde")
            return
        except OSError as err:
            GLib.idle_add(on_done, [], str(err))
            return
        if result.returncode != 0:
            GLib.idle_add(on_done, [],
                          _clean_error(result.stderr) or "listremotes fallito")
            return
        remotes = [line.strip().rstrip(":")
                   for line in result.stdout.decode(errors="replace")
                   .splitlines() if line.strip()]
        GLib.idle_add(on_done, remotes, None)

    threading.Thread(target=worker, daemon=True).start()


def mount(remote: str, on_done):
    """Monta `remote`; on_done(percorso | None, errore) nel main loop."""
    def worker():
        rclone = executable()
        if rclone is None:
            GLib.idle_add(on_done, None, "rclone non è installato")
            return
        path = mount_point(remote)
        if os.path.ismount(path):
            GLib.idle_add(on_done, path, None)  # già montato
            return
        try:
            os.makedirs(path, exist_ok=True)
        except OSError as err:
            GLib.idle_add(on_done, None, str(err))
            return
        try:
            result = subprocess.run(
                [rclone, "mount", f"{remote}:", path, *MOUNT_OPTIONS],
                capture_output=True, timeout=MOUNT_TIMEOUT)
        except subprocess.TimeoutExpired:
            GLib.idle_add(on_done, None, "montaggio troppo lento")
            return
        except OSError as err:
            GLib.idle_add(on_done, None, str(err))
            return
        if result.returncode != 0:
            GLib.idle_add(on_done, None,
                          _clean_error(result.stderr) or "montaggio fallito")
            return
        # con --daemon il comando esce prima che il mount sia pronto
        GLib.idle_add(_wait_for_mount, remote, path, on_done, 0)

    threading.Thread(target=worker, daemon=True).start()


def _wait_for_mount(remote: str, path: str, on_done, attempt: int):
    """Attende che il mount compaia, controllando a intervalli brevi."""
    if os.path.ismount(path):
        on_done(path, None)
        return False
    if attempt >= 40:  # ~4 secondi
        on_done(None, "il mount non è diventato disponibile")
        return False
    GLib.timeout_add(100, _wait_for_mount, remote, path, on_done, attempt + 1)
    return False


def unmount(remote: str, on_done=None):
    """Smonta `remote`; on_done(errore) nel main loop se fornita."""
    def finish(error):
        if on_done is not None:
            GLib.idle_add(on_done, error)

    def worker():
        path = mount_point(remote)
        if not os.path.ismount(path):
            finish(None)
            return
        # fusermount è quello giusto per i mount FUSE; umount di solito
        # richiede privilegi
        for argv in (["fusermount3", "-u", path],
                     ["fusermount", "-u", path],
                     ["umount", path]):
            if shutil.which(argv[0]) is None:
                continue
            try:
                result = subprocess.run(argv, capture_output=True,
                                        timeout=LIST_TIMEOUT)
            except (subprocess.TimeoutExpired, OSError):
                continue
            if result.returncode == 0:
                try:
                    os.rmdir(path)
                except OSError:
                    pass
                finish(None)
                return
        finish("smontaggio non riuscito")

    threading.Thread(target=worker, daemon=True).start()


def mounted_remotes() -> list[str]:
    """Remote attualmente montati da noi (per smontarli all'uscita)."""
    try:
        names = os.listdir(MOUNT_ROOT)
    except OSError:
        return []
    return [name for name in names if is_mounted(name)]


def unmount_all():
    """Smonta tutto, in modo sincrono: serve alla chiusura dell'app."""
    for remote in mounted_remotes():
        path = mount_point(remote)
        for argv in (["fusermount3", "-u", path], ["fusermount", "-u", path]):
            if shutil.which(argv[0]) is None:
                continue
            try:
                subprocess.run(argv, capture_output=True, timeout=5)
            except (subprocess.TimeoutExpired, OSError):
                pass
            break
