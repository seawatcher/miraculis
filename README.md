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
* Gli schermi LCD su GPIO (SPI/DPI come Waveshare 3.5", Adafruit PiTFT, Kuman, ecc.) vengono riconosciuti dal kernel Linux come framebuffer secondario **`/dev/fb1`**.
* Lo script rileva **automaticamente** la presenza di `/dev/fb1` e adatta dinamicamente le grafiche e i testi alla risoluzione nativa del display (ad es. 480x320 o 320x240 leggendola da `/sys/class/graphics/fb1/virtual_size`).
* *Nota driver LCD*: Assicurati che l'overlay del tuo modello di LCD sia abilitato nel file `/boot/firmware/config.txt` (es. `dtoverlay=waveshare35a:drm` su Bookworm).

### 2. Pulsante (Pushbutton)
* **Terminale 1**: GPIO 17 (Pin fisico **11**)
* **Terminale 2**: GND (Pin fisico **9**, **14**, o **20**)
* *Nota con HAT inserito*: Poiché l'HAT LCD copre il connettore a 40 pin:
  - Se l'HAT dispone di pin pass-through o piazzole a saldare, puoi collegarti direttamente a GPIO 17 e GND.
  - **Attenzione**: Su alcuni modelli Waveshare 3.5", il pin 17 è condiviso con il segnale `TP_IRQ` (interrupt del touchscreen). Se il touch non è configurato/usato non ci sono conflitti. Se invece preferisci usare un altro pin libero (es. **GPIO 26**, pin 37), puoi specificarlo all'avvio:
    ```bash
    BUTTON_PIN=26 python3 photobooth.py
    ```
* La resistenza interna di pull-up è gestita via software (Active LOW: quando premuto, chiude a massa).

### 3. Modulo Camera FNK0056B (Sony IMX219)
* Collegare il cavo piatto (ribbon cable) alla porta **CAMERA (CSI)** del Raspberry Pi 4 (quella posta tra la porta micro-HDMI e il jack audio).
* I contatti argentati devono essere rivolti verso le porte micro-HDMI (retro blu verso la porta audio/ethernet).

### 4. Chiavetta USB
* Inserire una chiavetta formattata in FAT32 o ext4 in una porta USB 3.0 (blu).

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
