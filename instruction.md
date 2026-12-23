write a python script for RAspberry PI4
with an LCD monitor, a FNK0056B IMX219 Camera Module
and a pushbutton (pin 17, GND)

What the script has to do:
when the pushbutton is pushed:
1) the camera module take a photo and save it to external usb on /mnt/usb with a timestamped filename.
2) the photo is showed on LCD trough fbi for 15 seconds.
3) the photo disappear from LCD 
4) create a qr-code (url: https://www.federicogiangrandi.com/arcade/timerstamp.jpegdownload the last picture taken and show it on the LCD for 15 seconds.
in a second version of the script it will be also printed on a thermal usb print (if connected)
5) the LCD show 3 random numbers between 1 and 90 and keep it till the next time the pushbutton is pushed








UUID="F4EC-140B" /mnt/usb vfat defaults,auto,umask=000,users,ro,nofail 0 0



Completed Raspberry Pi 4 Photobooth Implementation: Completed implementation and testing of the Raspberry Pi 4 photobooth script, display generator, and system setup files.


✦ I have created and verified the complete Python photobooth application for your Raspberry Pi 4 setup in /Users/seawatcher/Sites/miraculis.

  Files Created

   - photobooth.py: The complete application handling:
     - GPIO 17 & GND: Uses gpiozero.Button with software pull-up and debouncing.
     - Camera (FNK0056B IMX219): Captures 1080p images using rpicam-still / libcamera-still or picamera2 directly into /mnt/usb/<TIMESTAMP>.jpeg.
     - LCD via Framebuffer (fbi): Displays the photo full-screen for 15s, clears the screen, displays the QR code for 15s, and then renders 3 random numbers (1–90) until the next button
       press.
     - QR Code Screen: Formatted screen with centered QR pointing to https://www.federicogiangrandi.com/arcade/<TIMESTAMP>.jpeg.
     - Thermal Printer Support (v2): Built-in ThermalPrinter class that detects USB ESC/POS printers (/dev/usb/lp0) and prints a keepsake ticket concurrently with the QR screen.
     - 3 Lucky Numbers Display: High-contrast, arcade-style graphic displaying 3 unique numbers between 1 and 90.
   - setup.sh: Automated setup script installing fbi, camera tools (rpicam-apps/libcamera-apps), fonts, and permissions.
   - requirements.txt: Python dependencies (Pillow, qrcode[pil], gpiozero, python-escpos).
   - photobooth.service: Systemd unit file for autostarting on Pi boot.
   - test_photobooth.py: Unit tests verifying QR generation, number constraints (3 unique values from 1 to 90), and hardware fallbacks.
   - README.md: Wiring instructions, USB auto-mounting (/etc/fstab), and troubleshooting.

  Quick Start on Raspberry Pi

   1 # 1. Install dependencies
   2 sudo ./setup.sh
   3
   4 # 2. Run manually
   5 python3 photobooth.py
   6
   7 # 3. Enable auto-start on boot
   8 sudo cp photobooth.service /etc/systemd/system/
   9 sudo systemctl enable --now photobooth.service



[+] Installation complete!
    - Pushbutton wired to GPIO 17 (Pin 11) and GND (Pin 9 or 14)
    - Camera FNK0056B connected via CSI ribbon cable
    - To test now: python3 photobooth.py
    - To enable auto-start on boot: sudo cp photobooth.service /etc/systemd/system/ && sudo systemctl enable --now photobooth.service



    ======================================================
   2            RASPBERRY PI 4 PHOTOBOOTH
   3 ======================================================
   4 Seleziona il tipo di schermo collegato:
   5   [1] LCD HAT (GPIO) -> /dev/fb1  [DEFAULT]
   6   [2] Monitor HDMI   -> /dev/fb0
   7 ======================================================
   8 Scelta [1/2, Invio per default 1]:
   - Premendo Invio (o 1) seleziona LCD HAT (/dev/fb1, risoluzione standard adattiva 480×320).
   - Inserendo 2 seleziona Monitor HDMI (/dev/fb0, 1920×1080).
   - È anche possibile avviare direttamente lo script con i flag da riga di comando o in automatico via systemd:

   1   python3 photobooth.py --hat    # LCD HAT
   2   python3 photobooth.py --hdmi   # Monitor HDMI


sudo umount /mnt/usb
sudo mount -o uid=1000,gid=1000,rw /dev/sda1 /mnt/usb
to make /mnt/usb writable


L'upload automatico via FTPS/FTP e il sistema di sincronizzazione offline sono stati implementati e testati:

  ---

  1. File Creati e Funzionalità

   * ftp_config.env: Contiene in sicurezza le credenziali FTP con permessi protetti (chmod 600):
     * Host: federicogiangrandi.com
     * User: arcade@federicogiangrandi.com
     * Crittografia: FTPS (FTP_TLS con canale dati protetto `prot_p`)

   * ftp_uploader.py:
     * Gestisce l'upload verso il server tramite connessione sicura FTPS.
     * Mantiene un ledger persistente (.photobooth_uploaded_ledger.txt) per tracciare le foto già caricate ed evitare duplicati.

   * Upload Istantaneo in photobooth.py:
     * Non appena viene scattata una foto, viene avviato un thread in background che esegue subito l'upload sul server mentre il monitor mostra l'anteprima di 15 secondi (senza alcun
       rallentamento visivo).
     * Se il Raspberry Pi è online, la foto è già sul server prima ancora che l'utente inquadri il QR code.

   * Sincronizzazione Offline (sync_uploader.py):
     * Se durante l'evento non c'è connessione internet, la foto viene archiviata in /mnt/usb (o /home/pi/photoboot).
     * Non appena il Raspberry Pi rileva una connessione internet attiva, le foto in sospeso vengono caricate automaticamente in ordine cronologico.
     * Può essere eseguito manualmente o come demone continuo (--daemon).

   * photobooth-sync.service: Unità di servizio systemd per avviare il sincronizzatore in background all'accensione del Raspberry Pi.

  ---

  2. ⚠️ Nota Fondamentale per il Server Web (cPanel)

  Sul server federicogiangrandi.com (nel pannello di controllo dell'hosting cPanel/Plesk):
   * Assicurati che la cartella assegnata all'account FTP arcade@federicogiangrandi.com sia impostata su:
   1   public_html/arcade
    (Se l'account FTP punta a una cartella fuori da public_html/, come /home/federicogi/arcade, i file vengono caricati correttamente ma il server web restituisce errore 404 quando l'utente
  inquadra il QR code https://www.federicogiangrandi.com/arcade/...).

  ---

  3. Comandi di Utilizzo sul Raspberry Pi

   1. Test Connessione FTP:

   1    python3 ftp_uploader.py
     (Verificherà la raggiungibilità e il login con esito positivo)

   2. Sincronizzazione Manuale delle Foto Offline:

   1    python3 sync_uploader.py

   3. Abilitare la Sincronizzazione Automatica all'Avvio (systemd):

   1    sudo cp photobooth-sync.service /etc/systemd/system/
   2    sudo systemctl daemon-reload
   3    sudo systemctl enable --now photobooth-sync.service




SLOT coin accepter


Il supporto per la Gettoniera Arcade (WANGCL Slot a gettoni) è stato implementato.

  ---

  1. 🔌 Schema di Collegamento Pin per la Gettoniera WANGCL

  La gettoniera WANGCL ha un cavo con connettore a 4 fili:

  ┌─────────────────┬─────────────────────────┬────────────────────────────────────────────────────────────────────────────────────────────────┐
  │ Filo Gettoniera │ Funzione                │ Dove collegarlo                                                                                │
  ├─────────────────┼─────────────────────────┼────────────────────────────────────────────────────────────────────────────────────────────────┤
  │ 🔴 Rosso        │ +12V DC (Alimentazione) │ Al positivo +12V di un alimentatore esterno 12V (1A o 2A). (⚠️ Non collegare ai pin del Pi!)   │
  │ ⚫ Nero         │ GND (Massa)             │ Al negativo dell'alimentatore 12V E al Pin fisico 14 (GND) del Raspberry Pi (massa in comune). │
  │ ⚪ Bianco       │ COIN (Segnale impulso)  │ Al Pin fisico 13 (GPIO 27) del Raspberry Pi (vedi protezione sotto).                           │
  │ 🔘 Grigio       │ Counter / Inhibit       │ Non collegato (lasciare isolato).                                                              │
  └─────────────────┴─────────────────────────┴────────────────────────────────────────────────────────────────────────────────────────────────┘

  ⚠️ Protezione Elettrica Tensione (12V ➔ 3.3V)
  La gettoniera è alimentata a 12V. Per proteggere il Raspberry Pi (i cui pin GPIO tollerano al massimo 3.3V):
   * Inserisci un comune diodo 1N4148 (o simile, costo pochi centesimi) sul filo bianco del segnale:
     * Anodo (+) ➔ Collegato al Pin fisico 13 (GPIO 27) del Raspberry Pi.
     * Catodo (- tacca nera) ➔ Collegato al filo Bianco della gettoniera.
   * Come funziona: Il software attiva il pull-up interno del Pi a 3.3V. Quando la gettoniera accetta un gettone, scarica l'impulso a massa (0V) attraverso il diodo. In standby, il diodo
     blocca qualunque ritorno di tensione a 12V verso il Raspberry Pi.

  Impostazioni Selettori sulla Gettoniera:
   * Switch NO / NC: Imposta su NO (Normally Open).
   * Switch Velocità Impulso: Imposta su SLOW (100ms) o MED (50ms).
   * Gettone Campione: Inserisci un gettone o moneta nel carrellino laterale a molla della gettoniera.

  ---

  2. Prompt di Scelta all'Avvio
  All'avvio manuale (python3 photobooth.py), compariranno due menu sequenziali:

    1 ==========================================================
    2               RASPBERRY PI 4 PHOTOBOOTH
    3 ==========================================================
    4 Seleziona lo schermo per la visualizzazione:
    5   [1] LCD HAT (GPIO) -> /dev/fb0 (480x320)  [DEFAULT]
    6   [2] Monitor HDMI   -> /dev/fb1 (1280x720)
    7 ==========================================================
    8 Scelta [1/2, Invio per default 1]:
    9
   10 ==========================================================
   11            MODALITÀ DI ATTIVAZIONE SCATTO
   12 ==========================================================
   13 Seleziona il meccanismo di attivazione:
   14   [1] Pulsante Fisico (Pushbutton)         [DEFAULT]
   15   [2] Gettoniera Arcade (Slot Coin Acceptor)
   16 ==========================================================
   17 Scelta [1/2, Invio per default 1]:
   * In modalità Slot, la grafica sui numeri fortunati mostra automaticamente:
    "INSERISCI UN GETTONE PER SCATTARE".

  ---

  3. ⏰ Comando da Riga di Comando e per Crontab

  Puoi combinare i flag di avvio diretto senza alcun prompt:

  ┌───────────────────────────┬───────────────────────────────────────┐
  │ Opzione                   │ Comando                               │
  ├───────────────────────────┼───────────────────────────────────────┤
  │ HDMI + Gettoniera Slot    │ python3 photobooth.py --hdmi --slot   │
  │ HDMI + Pulsante           │ python3 photobooth.py --hdmi --button │
  │ LCD HAT + Gettoniera Slot │ python3 photobooth.py --hat --slot    │
  └───────────────────────────┴───────────────────────────────────────┘

  Configurazione Crontab all'Avvio Automatico:
   1. Apri crontab:
   1    crontab -e
   2. Aggiungi questa riga in fondo:

   1    @reboot sleep 10 && /usr/bin/python3 /home/pi/miraculis/photobooth.py --hdmi --slot >> /home/pi/photobooth.log 2>&1
   3. Salva e chiudi. All'accensione, dopo 10 secondi, il photobooth si avvierà automaticamente sul monitor HDMI a colori e scatterà a ogni gettone inserito!




//NEW SEQUENCE 
#miraculis


Sequenza:
-> Insert Coin (1 euro) -> **audio 1** -> effetto
-> Sul monitor appare la scritta "Ora premi il pedale" (il pedale della batteria alla base della machina). *Quando premi fa già casino da solo*.
-> Il pedale colpisce un bottone che manda allo script il segnale di partire.
-> Luci vorticose 
-> La camera scatta una foto -> **audio 2**-> sound/01_*
-> stop luci, rimane un piglio lampeggiante
La foto compare a monitor per 15 secondi.
-> Sulla foto **audio 3** -> casuale tra 10 scelte audio da caricare
-> la foto scompare
->**audio 4**: 
Ascoltiamo una sentenza oracolare audio (da library preregistrata) mentre sul monitor compare una copertina random di un numero di Diabolik (casuale da images/*)
	

-> A seguire i tre numeri fortunati (random) 
-> su cui l'audio è **audio 5** -> random tra
	a) musica religiosa da processione 
	b) campane buddhiste 
	c) canto africano
l'ultimo step della sequenza rimane a video circa 20 secondi.
POi,  sino alla successiva richiesta (insert coin), l'intervallo di Le Couperin.
 
 Dopo 5 min di intervallo parte sigla  "Machina pro processionis et miraculis" (da realizzare-)
	

Rivedere e adattare il loop attuale passando qr-code alla stampa:
stampa: numeri fortunati, qr.code foto

Manca la stampante

│  To resume this session: gemini --resume 02dfe0c6-be28-4c2d-a0cd-c7797e908f79



Prime modifiche per capire audio:

Quando si preme il bottone o si inserisce la moneta si deve sentire l'audio
home/pi/miraculis/sound/01_coin.mp3
Mentre la camera scatta la foto si deve sentire l'audio
home/pi/miraculis/sound/02_countdown.mp3
Quando la foto compare a schermo si deve sentire l'audio
home/pi/miraculis/sound/03_on_photo.mp3
l'audio si interrompe e cambia quando cambia lo stato (l'audio non deve terminare)



Completed 3.5mm Jack Audio Output Routing:
  Completed 3.5mm headphone jack audio routing and ALSA volume
  configuration.


✦ L'uscita audio è stata configurata per essere indirizzata direttamente al Jack
  audio da 3.5mm del Raspberry Pi 4:

  ---

  🎧 Configurazione Uscita Jack 3.5mm

   1. Routing Diretto ALSA (hw:Headphones):
      - AudioController rileva automaticamente la scheda audio analogica del
        Raspberry Pi (/proc/asound/cards) e indirizza lo stream di mpg123
        direttamente alla scheda Headphones (-o alsa -a hw:Headphones),
        bypassando l'audio HDMI.
      - Può essere personalizzato via variabile d'ambiente (es.
        AUDIO_DEVICE=hw:Headphones).

   2. Smutamento e Volume 100% all'Avvio:
      - All'avvio dell'applicazione vengono eseguiti automaticamente i comandi
        di mixer ALSA (amixer) per:
        - Forzare la destinazione audio sull'uscita jack analogica (amixer cset
          numid=3 1).
        - Togliere il muto e impostare il volume delle cuffie al 100% (amixer -c
          Headphones set Headphone 100% unmute).

   3. Script di Setup (setup.sh):
      - Aggiunto il pacchetto di sistema alsa-utils e la configurazione iniziale
        dei volumi analogici.

  ---

  💡 Nota Hardware sul Raspberry Pi
  Assicurati che nel file /boot/firmware/config.txt (o /boot/config.txt) sia
  presente la voce:
   1 dtparam=audio=on
  (È già attiva di default su Raspberry Pi OS; permette al kernel di
  inizializzare l'uscita analogica del jack 3.5mm).


🎬 Nuovo Flusso del Photobooth

   1. Inserimento Gettone / Pressione Bottone:
      - Viene riprodotto sound/01_coin.mp3 (interrompendo il loop di standby).

   2. Scatto Fotocamera (Countdown):
      - 01_coin.mp3 si interrompe subito e parte sound/02_countdown.mp3 mentre la camera prepara e scatta la foto.
      - L'upload FTPS verso il server si avvia in background.

   3. Foto a Schermo (15 secondi):
      - 02_countdown.mp3 si interrompe subito e parte sound/03_on_photo.mp3 per tutti i 15 secondi di anteprima della foto.

   4. Immagine Casuale da images/* (15 secondi):
      - Nessun QR-Code a schermo: il QR-Code viene stampato unicamente sullo scontrino termico insieme ai numeri fortunati.
      - Al suo posto, lo schermo mostra per 15 secondi un'immagine casuale selezionata dalla cartella images/ (fumetti Diabolik).
      - Mentre l'immagine è visibile, viene riprodotto in loop continuo l'audio:

   1      sound/04_diabolik.mp3

   5. Numeri Fortunati & Standby:
      - Trascorsi i 15 secondi, 04_diabolik.mp3 si interrompe all'istante.
      - Compaiono a schermo i 3 numeri fortunati e parte in loop continuo l'audio:
   1      sound/05_lucky.mp3
      - Il loop di 05_lucky.mp3 rimane attivo a schermo fino al gettone successivo, che lo interromperà per ripartire dal punto 1!
