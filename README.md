# Millnautilus

File explorer GTK4/libadwaita con vista a colonne (Miller view), ispirato a Nautilus.

![Millnautilus](screenshot.png)

## Funzionalità

- **Miller columns**: navigazione a colonne affiancate; selezionando una cartella si apre la colonna successiva
  - oltre la quarta colonna, le colonne più a sinistra scivolano sotto la sidebar per lasciare spazio alle nuove; scorrendo a mano verso sinistra tornano visibili
  - miniature: i file mostrano la propria anteprima (immagini, e PDF/video/documenti tramite i thumbnailer di GNOME se è installato `gir1.2-gnomedesktop-4.0`); le cartelle locali mostrano una pila con le miniature dei primi file contenuti
- **Sidebar**: Home e cartelle XDG, cestino, file system, dischi/volumi (GVolumeMonitor), mount di rete, connessione a server SFTP/SMB via GVfs, preferiti e posizioni fissate (in un unico `places.json` sincronizzabile, rispecchiati nei bookmark GTK); larghezza regolabile trascinandone il bordo
- **Pannello destro** con toggle in header bar:
  - *Anteprima*: immagini, file di testo, thumbnail di sistema per PDF/documenti
  - *Informazioni*: tipo, dimensione, data, permessi, proprietario, percorso, numero elementi
- **Operazioni file**: copia/taglia/incolla, rinomina, cestino, nuova cartella, apri con, drag & drop tra colonne (drop = sposta, di default)
- **Più finestre**: nuova finestra dal menu ⋯, da `Ctrl+N` (apre la cartella selezionata) oppure con `--new-window`; il click destro sul lanciatore offre «Apri un'altra finestra»
- File nascosti con `Ctrl+H`
- **Etichette colore** (rosso, giallo, verde, blu, nella palette gruvbox: tinte *neutral* sul tema chiaro, *bright* sullo scuro) su file e cartelle: fila di pallini nel menu contestuale o `Ctrl+1`…`Ctrl+4`; riapplicare lo stesso colore lo toglie. Nella sidebar, la sezione *Etichette* mostra quanti elementi ha ogni colore e apre una colonna con tutti gli elementi di quel colore, da qualunque cartella provengano. Ogni colonna si può anche ordinare per etichetta (menu ordinamento → *Etichetta*): prima i colori nell'ordine rosso, giallo, verde, blu, poi gli elementi senza etichetta

## Scorciatoie

| Tasti | Azione |
|---|---|
| `Ctrl+C` / `Ctrl+X` / `Ctrl+V` | Copia / Taglia / Incolla |
| `Ctrl+Shift+V` | Incolla come collegamento |
| `Ctrl+A` | Seleziona tutto |
| `F2` | Rinomina |
| `Canc` | Sposta nel cestino |
| `Ctrl+Shift+N` | Nuova cartella |
| `Ctrl+H` | Mostra file nascosti |
| `Ctrl+1` … `Ctrl+4` | Etichetta rossa / gialla / verde / blu |
| `Ctrl+0` | Togli etichetta |
| `Alt+←` / `Alt+→` | Indietro / Avanti |
| `Ctrl+L` | Modifica percorso |
| `Ctrl+F` | Cerca nella colonna corrente |
| `Alt+Invio` | Proprietà |
| `F5` / `Ctrl+R` | Ricarica |
| `Ctrl+N` | Apri in nuova finestra |
| `Ctrl+Q` | Esci |

## Dipendenze

Debian/Ubuntu:

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 gvfs-backends
```

Fedora:

```bash
sudo dnf install python3-gobject gtk4 libadwaita gvfs-fuse gvfs-sftp
```

Arch:

```bash
sudo pacman -S python-gobject gtk4 libadwaita gvfs gvfs-sftp gvfs-smb
```

Richiede GTK ≥ 4.10 e libadwaita ≥ 1.5 (per `Adw.AlertDialog`/`AboutDialog` con `present(window)`).

## Avvio

```bash
python3 millnautilus.py                 # riusa la finestra esistente, se c'è
python3 millnautilus.py --new-window    # forza una nuova finestra
python3 millnautilus.py -n ~/Documenti  # nuova finestra su un percorso
```

L'app è a singola istanza (un solo processo), ma può avere più finestre: il
secondo avvio chiede al processo già in esecuzione di aprirne una nuova.
Chiudendo l'ultima finestra l'applicazione esce.

## Installazione nel menu applicazioni

```bash
cp millnautilus.desktop ~/.local/share/applications/
update-desktop-database ~/.local/share/applications/ 2>/dev/null || true
```

Il file dichiara anche l'azione «Apri un'altra finestra», che compare col click
destro sull'icona nel dock/menu applicazioni (anche ad app già aperta). Se il
menu contestuale non la mostra, il .desktop installato è una copia obsoleta:
ricopialo e rilancia `update-desktop-database`.

Il file usa l'icona `system-file-manager` del tema in uso (la stessa famiglia di Nautilus). Se sposti il progetto, aggiorna i percorsi `Exec=` e `Path=` nel file .desktop.

## Impostare come file manager predefinito

```bash
xdg-mime default millnautilus.desktop inode/directory
xdg-mime query default inode/directory    # deve stampare millnautilus.desktop
```

Se aggiorni il file .desktop dopo averlo installato, ricopialo e rilancia
`update-desktop-database` prima di reimpostare l'associazione — una copia
obsoleta in `~/.local/share/applications/` è la causa più comune di cartelle
che continuano ad aprirsi con Nautilus.

Nota: le estensioni per le icone del desktop (Desktop Icons NG / gtk4-ding)
possono invocare Nautilus direttamente, ignorando l'handler predefinito. Per
verificare se l'associazione è corretta, usa `xdg-open ~` da terminale.

## Integrazione D-Bus (FileManager1)

L'app espone `org.freedesktop.FileManager1` (usata da GNOME Shell e dai browser
per "Mostra nella cartella"): `ShowFolders`, `ShowItems` (seleziona il file) e
`ShowItemProperties` (apre il pannello informazioni).

Per l'attivazione automatica quando l'app non è in esecuzione:

```bash
mkdir -p ~/.local/share/dbus-1/services
cp org.freedesktop.FileManager1.service ~/.local/share/dbus-1/services/
```

Nota: se Nautilus è in esecuzione, il nome D-Bus resta suo finché non viene
chiuso (`nautilus -q`); Millnautilus lo acquisisce al primo avvio successivo.

## Rclone

I remote configurati in rclone compaiono nella sidebar sotto **Rclone**. Al
click vengono montati con `rclone mount` in una cartella temporanea e da quel
momento si navigano come cartelle normali: anteprima, miniature, copia/incolla,
compressione e proprietà funzionano come sul disco locale. Dal menu contestuale
si può montare, smontare o rileggere l'elenco dei remote; all'uscita dall'app i
mount vengono chiusi.

Quando un capo di una copia o di uno spostamento è un remote, il trasferimento
viene affidato a `rclone copy`/`rclone move` invece che al mount: i byte non
passano dal FUSE e fra due remote non transitano nemmeno dal computer.
L'avanzamento (byte, velocità, tempo residuo) arriva dal log JSON di rclone e
l'operazione è annullabile come le altre. In questo caso non viene chiesto cosa
fare sui nomi già esistenti: valgono le regole di rclone, che salta i file
identici e sovrascrive quelli diversi.

Richiede `rclone` nel PATH e FUSE (`fusermount3` o `fusermount`). Se rclone non
è installato la sezione non compare.

## Note

- L'anteprima PDF/documenti usa le thumbnail generate dal sistema (`thumbnail::path`); se non esiste ancora una thumbnail viene mostrata l'icona del tipo file
- Preferiti e Posizioni fissate stanno insieme in `places.json`, in `~/.config/millnautilus/`. Per condividerli tra più macchine basta impostare `MILLNAUTILUS_PLACES` su un file dentro una cartella sincronizzata (Koofr, pCloud…). I percorsi sono salvati in forma portabile (`xdg:DOCUMENTS`, `home:…`), quindi funzionano anche con GNOME in lingue diverse (`Documenti` / `Documents`). I preferiti vengono comunque rispecchiati in `~/.config/gtk-3.0/bookmarks`, così Nautilus continua a vederli
- Le etichette colore stanno in `tags.json`, nella stessa cartella di `places.json` (se `places.json` è un link, accanto al file a cui punta): puntando `MILLNAUTILUS_PLACES` a una cartella sincronizzata, o tenendo `places.json` come link verso una cartella sincronizzata, si sincronizzano anche loro (oppure si può indicare un file a parte con `MILLNAUTILUS_TAGS`). Usano gli stessi percorsi portabili, e il file viene riletto appena cambia. Millnautilus aggiorna le etichette quando rinomina, sposta, cestina o elimina un elemento; le operazioni fatte con altri programmi non le vede, e l'etichetta resta sul vecchio percorso. Le copie nascono senza etichetta
- Le connessioni SFTP usano GVfs: le credenziali sono chieste da `Gtk.MountOperation` e gestite dal portachiavi di sistema

## Struttura

```
millnautilus.py           entry point
millnautilus/
  app.py                 Adw.Application
  window.py              finestra, header bar, azioni e scorciatoie
  miller.py              MillerView (contenitore colonne)
  column.py              MillerColumn (singola colonna, DnD, menu contestuale)
  sidebar.py             sidebar (posizioni, volumi, SFTP, preferiti)
  placestore.py          preferiti e posizioni fissate, in forma portabile
  rclone.py              remote rclone: elenco e mount on demand
  preview.py             pannello anteprima/informazioni
  fileops.py             operazioni file async via Gio
  models.py              FileItem (Gio.File + Gio.FileInfo)
```
