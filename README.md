# Raspberry Pi 4 Photobooth

Photobooth interattivo per **Raspberry Pi 4** con modulo fotocamera **FNK0056B (Sony IMX219)**, monitor LCD (visualizzato tramite Linux Framebuffer `fbi`), pulsante fisico e supporto per stampante termica USB (Versione 2).

---

## 📸 Funzionamento del Sistema

Quando il pulsante (collegato al pin GPIO 17 e GND) viene premuto:

1. **Scatto Foto**: La fotocamera IMX219 scatta una foto ad alta risoluzione (1920x1080) e la salva sulla chiavetta USB in `/mnt/usb/<TIMESTAMP>.jpeg`.
2. **Anteprima Foto (15 sec)**: La foto scattata viene mostrata a tutto schermo sul monitor LCD tramite `fbi` per **15 secondi**.
3. **Scomparsa Foto**: La foto scompare dallo schermo LCD.
4. **Schermata QR Code (15 sec)**: Viene generato e visualizzato per **15 secondi** un QR code elegante per consentire agli utenti di scaricare la foto direttamente dallo smartphone all'indirizzo:  
   `https://www.federicogiangrandi.com/arcade/<TIMESTAMP>.jpeg`  
   *(Se una stampante termica USB è collegata, viene contestualmente stampato lo scontrino ricordo con QR code e numeri).*
5. **Numeri Fortunati (1 - 90)**: L'LCD mostra **3 numeri casuali compresi tra 1 e 90** (in stile lotteria/arcade) e li mantiene a schermo fino alla successiva pressione del pulsante.

---

## 🔌 Schema Collegamento Hardware (Wiring)

### 1. Pulsante (Pushbutton)
* **Terminale 1**: GPIO 17 (Pin fisico **11**)
* **Terminale 2**: GND (Pin fisico **9**, **14**, o **20**)
* *Nota: La resistenza di pull-up interna del Raspberry Pi è abilitata via software. Quando il pulsante viene premuto, il circuito chiude verso massa (Active LOW).*

### 2. Modulo Camera FNK0056B (Sony IMX219)
* Collegare il cavo piatto (ribbon cable) alla porta **CAMERA (CSI)** del Raspberry Pi 4 (quella tra la porta HDMI e il jack audio).
* I contatti metallici devono essere rivolti verso le porte micro-HDMI, con il lato blu verso il retro.

### 3. Monitor LCD
* Collegare il monitor alla porta **HDMI 0** (quella più vicina alla porta USB-C di alimentazione).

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

Per testare l'applicazione direttamente dal terminale:
```bash
python3 photobooth.py
```
* Premi il pulsante su GPIO 17 per avviare il ciclo.
* Per uscire: premi `Ctrl + C`.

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
