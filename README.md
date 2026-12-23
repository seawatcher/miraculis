# Raspberry Pi 4 Photobooth

Photobooth interattivo per **Raspberry Pi 4** con modulo fotocamera **FNK0056B (Sony IMX219)**, **monitor LCD HAT collegato sui pin GPIO** (visualizzato tramite Linux Framebuffer `/dev/fb1` con `fbi`), pulsante fisico e supporto per stampante termica USB (Versione 2).

---

## 📸 Funzionamento del Sistema

All'avvio e ad ogni ciclo (pressione del pulsante su GPIO 27 o inserimento gettone nello slot):

1. **Inserimento Gettone / Pressione Bottone**: Si avvia subito l'audio `sound/01_coin.mp3`.
2. **Scatto Foto (Countdown)**: La fotocamera prepara e scatta la foto ad alta risoluzione (1920x1080) e la salva sulla chiavetta USB (o in `/home/pi/photoboot` se offline). Mentre scatta, `01_coin` si interrompe e viene riprodotto `sound/02_countdown.mp3`. Contestualmente parte l'upload FTPS in background.
3. **Anteprima Foto (15 sec)**: La foto scattata compare a tutto schermo sul monitor per **15 secondi**. `02_countdown` si interrompe e viene riprodotto `sound/03_on_photo.mp3`.
4. **Immagine Casuale da `images/*` (15 sec)**: Trascorsi i 15s, la foto scompare e `03_on_photo` si interrompe. Viene mostrata a schermo per **15 secondi un'immagine casuale tratta dalla cartella `images/`** (fumetti/illustrazioni) e viene riprodotto in **loop continuo** l'audio `sound/04_diabolik.mp3`. *(Il QR code per scaricare la foto e i numeri fortunati vengono stampati contemporaneamente sullo scontrino termico)*.
5. **Numeri Fortunati & Standby**: Trascorsi i 15s dell'immagine casuale, `04_diabolik` si interrompe. Lo schermo mostra i **3 numeri fortunati (1 - 90)** e parte in **loop continuo** l'audio `sound/05_lucky.mp3`, che resta attivo in standby fino al prossimo inserimento gettone/scatto!

---

## 🔌 Schema Collegamento Hardware (Wiring)

### 1. Monitor LCD HAT (GPIO) e HDMI
* Lo script riconosce automaticamente la risoluzione reale dei due schermi:
  - **LCD HAT (GPIO)**: Risoluzione 480×320 (mappato su `/dev/fb0`).
  - **Monitor HDMI**: Risoluzione 1280×720 (mappato su `/dev/fb1`).
* Il menu all'avvio ti mostrerà le dimensioni e i dispositivi corretti per evitare schermi neri.

### 2. Pulsante Fisico o Gettoniera Slot (WANGCL)
Lo script supporta sia il **pulsante fisico** che la **gettoniera arcade (WANGCL Slot a gettoni)**, selezionabili all'avvio o tramite riga di comando.

#### Collegamento Pulsante Fisico (Pushbutton):
* **Terminale 1**: **GPIO 27** (Pin fisico **13**)
* **Terminale 2**: **GND** (Pin fisico **14**)

#### Collegamento Gettoniera Arcade (WANGCL Slot):
Il connettore a 4 fili della gettoniera va collegato così:
1. 🔴 **Filo Rosso (+12V DC)**: Va collegato al positivo **+12V** di un alimentatore esterno a 12V (1A o 2A). *(Non collegarlo al Raspberry Pi!)*
2. ⚫ **Filo Nero (GND / Massa)**: Va collegato al negativo dell'alimentatore a 12V **E ANCHE** al **Pin fisico 14 (GND)** del Raspberry Pi (massa in comune).
3. ⚪ **Filo Bianco (COIN Signal)**: È il segnale a impulsi.
   * Collegalo a **GPIO 27** (Pin fisico **13**).
   * ⚠️ **Protezione Tensione 12V/3.3V (Consigliata)**: Inserisci un comune **diodo 1N4148** tra il pin 13 del Raspberry Pi e il filo bianco (Anodo verso il Pin 13 del Raspberry Pi, Catodo con la tacca nera verso il filo bianco della gettoniera). Il diodo permette alla gettoniera di tirare il segnale a massa (0V) quando inserisci un gettone, ma impedisce a qualunque tensione a 12V di raggiungere il Raspberry Pi!
4. 🔘 **Filo Grigio (Counter)**: Non collegato (lasciare isolato).

#### Impostazioni Selettori sulla Gettoniera WANGCL:
* **Selettore NO / NC**: Impostare su **`NO`** (Normally Open).
* **Selettore Velocità Impulso (FAST/MED/SLOW)**: Impostare su **`SLOW (100ms)`** o **`MED (50ms)`**.
* **Gettone Campione**: Inserisci un gettone o moneta nel carrellino laterale a molla della gettoniera per tarare il riconoscimento.

### 3. Modulo Camera FNK0056B (Sony IMX219)
* Collegare il cavo piatto (ribbon cable) alla porta **CAMERA (CSI)** del Raspberry Pi 4.
* I contatti argentati devono essere rivolti verso le porte micro-HDMI (retro blu verso il jack audio/ethernet).

### 4. Salvataggio Foto (USB Principale e Fallback)
* **Destinazione Principale (`/mnt/usb`)**: Quando una chiavetta USB è collegata e montata su `/mnt/usb`, le foto vengono salvate **esclusivamente** sulla chiavetta USB in `/mnt/usb/<TIMESTAMP>.jpeg`.
* **Fallback Locale (`/home/pi/photoboot`)**: Se `/mnt/usb` non è montata o non è scrivibile, lo script salva la foto in `/home/pi/photoboot/<TIMESTAMP>.jpeg` come backup di sicurezza.

### 5. Upload Automatico FTPS & Sincronizzazione Offline
* **Upload Immediato**: Non appena scattata la foto, un thread in background avvia immediatamente l'upload FTPS sicuro verso `federicogiangrandi.com`. L'upload non rallenta e non blocca l'interfaccia a schermo.
* **Coda Offline**: Se il Raspberry Pi non ha connessione internet al momento dello scatto, la foto viene archiviata nella coda di sincronizzazione.
* **Sincronizzazione Automatica (`sync_uploader.py`)**:
  - Non appena la connessione di rete torna disponibile, le foto in sospeso vengono caricate automaticamente sul server.
  - Può essere eseguito manualmente o come servizio autonomo in background (`--daemon`).
* **Credenziali**: Salvare in sicurezza nel file `ftp_config.env` (protetto con permessi 600).

### 6. Effetti Sonori di Stato (Uscita Jack 3.5mm)
I file audio si trovano nella cartella `/home/pi/miraculis/sound/` e scandiscono con precisione gli stati del photobooth:
* 🪙 **`01_coin.mp3`**: Viene riprodotto non appena si preme il pulsante o si inserisce il gettone.
* ⏱️ **`02_countdown.mp3`**: Viene riprodotto mentre la fotocamera prepara e scatta la foto (interrompendo immediatamente `01_coin.mp3`).
* 🖼️ **`03_on_photo.mp3`**: Viene riprodotto quando la foto compare a schermo (interrompendo immediatamente `02_countdown.mp3`).
* 🃏 **`04_diabolik.mp3` [LOOP]**: Viene riprodotto in **loop continuo** per 15 secondi mentre a schermo compare un'immagine casuale da `images/*` (interrompendo immediatamente `03_on_photo.mp3`).
* 🎰 **`05_lucky.mp3` [LOOP]**: Viene riprodotto in **loop continuo** sui numeri fortunati e resta attivo in standby fino al prossimo inserimento gettone (interrompendo immediatamente `04_diabolik.mp3`).
* ⏹️ **Interruzione Automatica Immediata**: Il passaggio da uno stato all'altro taglia all'istante l'audio precedente senza mai attendere la fine naturale del file MP3.
* 🎧 **Uscita Jack 3.5mm Forzata**:
  - L'audio viene indirizzato specificamente all'uscita analogica **Jack 3.5mm** (`hw:Headphones`) tramite ALSA, ignorando l'audio HDMI.
  - All'avvio, il volume del jack cuffie viene automaticamente impostato al 100% e smutato (`amixer -c Headphones set Headphone 100% unmute`).
  - *Nota*: Assicurati che `/boot/firmware/config.txt` contenga `dtparam=audio=on` (abilitato di default su Raspberry Pi OS).

### 7. Stampante Termica USB (Opzionale - Versione 2)
* Collegata via cavo USB (riconosciuta automaticamente come `/dev/usb/lp0`).

---

## 🌐 Configurazione Cartella FTP sul Server Web

Nel pannello di controllo dell'hosting (es. cPanel):
* Assicurati che l'account FTP `arcade@federicogiangrandi.com` abbia come directory di destinazione:
  ```text
  public_html/arcade
  ```
  In questo modo, qualsiasi file caricato via FTPS sarà immediatamente accessibile al link pubblico del QR code: `https://www.federicogiangrandi.com/arcade/<TIMESTAMP>.jpeg`.

---

## 🔄 Sincronizzatore Offline in Background (`sync_uploader.py`)

Puoi avviare la sincronizzazione manuale delle foto scattate offline con:
```bash
python3 sync_uploader.py
```

Oppure attivare il demone automatico con systemd:
```bash
sudo cp photobooth-sync.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now photobooth-sync.service
```

---

## 🚀 Installazione e Configurazione

### 1. Clonare o copiare i file sul Raspberry Pi
```bash
git clone <tuo-repo> /home/pi/miraculis
cd /home/pi/miraculis
```

### 2. Eseguire lo script di configurazione automatica
Lo script `setup.sh` installerà `fbi`, i driver della fotocamera (`rpicam-apps` / `libcamera-apps`), i font e le librerie Python necessarie:
```bash
chmod +x setup.sh photobooth.py
sudo ./setup.sh
```

### 3. Abilitare la fotocamera su Raspberry Pi OS
Se stai usando Raspberry Pi OS Bullseye o Bookworm:
```bash
sudo raspi-config
```
1. Seleziona **Interface Options** -> **Camera** -> **Enable**.
2. Riavvia il Raspberry Pi se richiesto:
```bash
sudo reboot
```

### 4. Configurazione Montaggio Automatico USB (`/mnt/usb`)
Per assicurarti che la chiavetta USB venga sempre montata su `/mnt/usb`:

1. Trova l'UUID della chiavetta:
   ```bash
   sudo blkid
   ```
   *(Cerca la partizione tipo `/dev/sda1`)*
2. Apri `/etc/fstab`:
   ```bash
   sudo nano /etc/fstab
   ```
3. Aggiungi la riga:
   ```text
   UUID=TUO_UUID_QUI  /mnt/usb  vfat  defaults,nofail,umask=000  0  0
   ```
4. Salva e verifica:
   ```bash
   sudo mount -a
   ls -la /mnt/usb
   ```
*(Se la chiavetta USB non dovesse essere montata, lo script salva automaticamente una copia di backup in `~/photobooth_photos`).*

---

## ▶️ Test e Avvio Manuale

Per avviare l'applicazione direttamente dal terminale:
```bash
python3 photobooth.py
```

All'avvio, due comodi menu ti chiederanno quale schermo e quale trigger utilizzare:
```text
==========================================================
              RASPBERRY PI 4 PHOTOBOOTH               
==========================================================
Seleziona lo schermo per la visualizzazione:
  [1] LCD HAT (GPIO) -> /dev/fb0 (480x320)  [DEFAULT]
  [2] Monitor HDMI   -> /dev/fb1 (1280x720)
==========================================================
Scelta [1/2, Invio per default 1]: 

==========================================================
           MODALITÀ DI ATTIVAZIONE SCATTO             
==========================================================
Seleziona il meccanismo di attivazione:
  [1] Pulsante Fisico (Pushbutton)         [DEFAULT]
  [2] Gettoniera Arcade (Slot Coin Acceptor)
==========================================================
Scelta [1/2, Invio per default 1]: 
```

---

## ⚡ Avvio Diretto da Riga di Comando e Crontab

Puoi bypassare i menu impostando le tue scelte direttamente con i flag:

| Flag Display | Flag Trigger | Descrizione |
|---|---|---|
| `--hdmi` | `--slot` | Monitor HDMI + Gettoniera Arcade (consigliato per arcade) |
| `--hdmi` | `--button` | Monitor HDMI + Pulsante Fisico |
| `--hat` | `--slot` | LCD HAT (GPIO) + Gettoniera Arcade |
| `--hat` | `--button` | LCD HAT (GPIO) + Pulsante Fisico |

#### Esempio di Avvio Diretto:
```bash
python3 photobooth.py --hdmi --slot
```

---

## ⏰ Configurazione Crontab all'Avvio

Se desideri avviare automaticamente il Photobooth all'accensione del Raspberry Pi tramite **Crontab**:

1. Apri il crontab dell'utente pi:
   ```bash
   crontab -e
   ```
2. Aggiungi la seguente riga in fondo al file (impostando i flag che preferisci, es. `--hdmi --slot`):
   ```bash
   @reboot sleep 10 && /usr/bin/python3 /home/pi/miraculis/photobooth.py --hdmi --slot >> /home/pi/photobooth.log 2>&1
   ```
3. Salva e chiudi l'editor. All'accensione, dopo 10 secondi, il photobooth partirà da solo in modalità gettoniera su HDMI!

---

## 🔄 Avvio Automatico all'Accensione (systemd)

Per fare in modo che il photobooth si avvii automaticamente all'accensione del Raspberry Pi:

```bash
sudo cp photobooth.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable photobooth.service
sudo systemctl start photobooth.service
```

### Comandi utili:
* Controllare lo stato: `sudo systemctl status photobooth.service`
* Visualizzare i log in tempo reale: `sudo journalctl -u photobooth.service -f`
* Arrestare il servizio: `sudo systemctl stop photobooth.service`

---

## ⚙️ Personalizzazione Parametri

Nel file `photobooth.py` puoi configurare facilmente le impostazioni in cima al file:

```python
BUTTON_PIN = 17                    # Pin GPIO pulsante
USB_MOUNT_DIR = "/mnt/usb"          # Cartella salvataggio USB
BASE_DOWNLOAD_URL = "https://www.federicogiangrandi.com/arcade"

PHOTO_DISPLAY_SECONDS = 15          # Durata visualizzazione foto
QR_DISPLAY_SECONDS = 15             # Durata visualizzazione QR code

SCREEN_WIDTH = 1920                 # Risoluzione orizzontale display
SCREEN_HEIGHT = 1080                # Risoluzione verticale display

ENABLE_THERMAL_PRINTER = True       # Abilita stampa scontrino (se collegata)
```

---

## 🧪 Esecuzione Test Unitari

Puoi verificare l'integrità del codice ed effettuare un test completo delle grafiche con:
```bash
python3 test_photobooth.py
```
Tutti i test verificano la logica dei numeri fortunati, la compatibilità della risoluzione e il graceful fallback dei dispositivi.
