# Raspberry Pi 4 Photobooth

Photobooth interattivo per **Raspberry Pi 4** con modulo fotocamera **FNK0056B (Sony IMX219)**, **monitor LCD HAT collegato sui pin GPIO** (visualizzato tramite Linux Framebuffer `/dev/fb1` con `fbi`), pulsante fisico e supporto per stampante termica USB (Versione 2).

---

## 📸 Funzionamento del Sistema

Quando il pulsante (collegato al pin GPIO 17 e GND) viene premuto:

1. **Scatto Foto**: La fotocamera IMX219 scatta una foto ad alta risoluzione (1920x1080) e la salva sulla chiavetta USB in `/mnt/usb/<TIMESTAMP>.jpeg`.
2. **Anteprima Foto (15 sec)**: La foto scattata viene mostrata a tutto schermo sull'LCD HAT tramite `fbi` per **15 secondi**.
3. **Scomparsa Foto**: La foto scompare dallo schermo LCD.
4. **Schermata QR Code (15 sec)**: Viene generato e visualizzato per **15 secondi** un QR code elegante e ottimizzato per la risoluzione dell'LCD (es. 480x320 o 320x240) per consentire agli utenti di scaricare la foto direttamente dallo smartphone all'indirizzo:  
   `https://www.federicogiangrandi.com/arcade/<TIMESTAMP>.jpeg`  
   *(Se una stampante termica USB è collegata, viene contestualmente stampato lo scontrino ricordo con QR code e numeri).*
5. **Numeri Fortunati (1 - 90)**: L'LCD mostra **3 numeri casuali compresi tra 1 e 90** (in stile lotteria/arcade) e li mantiene a schermo fino alla successiva pressione del pulsante.

---

## 🔌 Schema Collegamento Hardware (Wiring)

### 1. Monitor LCD HAT (GPIO)
* Inserire l'HAT LCD direttamente sul connettore a 40 pin del Raspberry Pi 4.
* Gli schermi LCD su GPIO (come Waveshare 3.5", Adafruit PiTFT, Kuman, ecc.) vengono riconosciuti come framebuffer `/dev/fb1` (oppure `/dev/fb0` se abilitati come display principale).
* **Funzione Touchscreen**: Lo script integra un trigger touchscreen automatico. Puoi toccare lo schermo LCD per scattare una foto, anche senza pulsante fisico!

### 2. Pulsante Fisico (Pushbutton)
* **Pin Consigliato**: **GPIO 27** (Pin fisico **13**)
* **Massa**: **GND** (Pin fisico **14**)
* 💡 **Perché GPIO 27 anziché GPIO 17?**
  - Sugli schermi LCD HAT da 3.5 pollici, il pin **GPIO 17 (Pin 11)** è **già riservato dal driver del touchscreen del kernel Linux (segnale `TP_IRQ`)**.
  - Se si tenta di usare GPIO 17, il sistema restituisce l'errore `lgpio.error: 'GPIO busy'`.
  - Il pin **GPIO 27 (Pin 13)** è completamente **libero** ed è posizionato **esattamente accanto al Pin 14 (GND)**, rendendo il collegamento del pulsante a 2 fili immediato e pulito.
  - *Nota*: Lo script tenta prima GPIO 17 (se hai disabilitato il touch in config.txt) e se lo trova occupato passa **automaticamente a GPIO 27** senza andare in crash!
  - Puoi anche impostare qualsiasi altro pin con: `BUTTON_PIN=22 python3 photobooth.py`

### 3. Modulo Camera FNK0056B (Sony IMX219)
* Collegare il cavo piatto (ribbon cable) alla porta **CAMERA (CSI)** del Raspberry Pi 4.
* I contatti argentati devono essere rivolti verso le porte micro-HDMI (retro blu verso il jack audio/ethernet).

### 4. Salvataggio Foto (USB e Locale)
* **Chiavetta USB**: Quando è inserita e montata su `/mnt/usb`, le foto vengono salvate direttamente in `/mnt/usb/<TIMESTAMP>.jpeg`.
* **Copia Locale**: Le foto vengono sempre salvate/copiate anche in `/home/pi/photobooth` (e rese accessibili anche tramite il percorso `/home/pi/photoboot`), in modo da essere sempre disponibili anche se la chiavetta USB non è inserita.

### 5. Stampante Termica USB (Opzionale - Versione 2)
* Collegata via cavo USB (riconosciuta automaticamente come `/dev/usb/lp0`).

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

All'avvio, un menu interattivo ti chiederà quale schermo utilizzare:
```text
======================================================
           RASPBERRY PI 4 PHOTOBOOTH              
======================================================
Seleziona il tipo di schermo collegato:
  [1] LCD HAT (GPIO) -> /dev/fb1  [DEFAULT]
  [2] Monitor HDMI   -> /dev/fb0
======================================================
Scelta [1/2, Invio per default 1]: 
```

* Premi **Invio** (o `1`) per usare l'**LCD HAT** (`/dev/fb1`).
* Premi `2` per usare un monitor **HDMI** (`/dev/fb0`).

Puoi anche bypassare il prompt avviando lo script con i relativi flag:
```bash
python3 photobooth.py --hat    # Avvia direttamente con LCD HAT
python3 photobooth.py --hdmi   # Avvia direttamente con HDMI
```

* **Simulazione da Mac/PC**: Se eseguito su computer senza Raspberry Pi e senza modulo fotocamera, lo script entra in modalità simulazione interattiva: premi `p` per simulare la pressione del pulsante, `q` per uscire.
* **Ripristino caratteri terminale**: Lo script include la protezione `stty echo icanon` sia all'avvio che all'uscita (evitando che i caratteri digitati nel terminale diventino invisibili su macOS/Linux in caso di interruzione con Ctrl+C). Se il terminale ha già perso l'echo, basta eseguire una volta:
  ```bash
  stty sane
  ```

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
