#!/usr/bin/env python3
"""
Raspberry Pi 4 Photobooth Script
Hardware:
  - Raspberry Pi 4
  - FNK0056B Sony IMX219 Camera Module
  - Pushbutton connected to GPIO 27 (Pin 13) and GND (Pin 14)
  - Display: LCD HAT (/dev/fb0, 480x320) or HDMI (/dev/fb1, 1280x720)
  - Direct Framebuffer Rendering (RGB565 / BGRX) + fbi fallback
  - Optional: USB Thermal Printer (ESC/POS)

Workflow on Button Press:
  1. Capture photo from IMX219 camera and save to /mnt/usb/<timestamp>.jpeg
     (Also copies to /home/pi/photobooth for easy access)
  2. Display the captured photo on LCD/HDMI for 15 seconds
  3. Clear LCD screen
  4. Generate and display QR code (linking to download URL) for 15 seconds
     (Prints ticket if thermal printer is connected)
  5. Display 3 random numbers between 1 and 90 and WAIT for next button press
"""

import os
import sys
import glob
import time
import atexit
import signal
import shutil
import random
import logging
import threading
import subprocess
from datetime import datetime
from pathlib import Path
from ftp_uploader import upload_single_file, sync_all_pending

# ---------------------------------------------------------
# Terminal Echo Recovery (prevents hidden characters on macOS/Linux)
# ---------------------------------------------------------
def restore_terminal():
    """Restores terminal echo and canonical mode so typed characters remain visible."""
    try:
        if sys.stdin.isatty():
            subprocess.run(
                ["stty", "echo", "icanon"],
                stderr=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL
            )
    except Exception:
        pass

restore_terminal()
atexit.register(restore_terminal)


# ---------------------------------------------------------
# Dependency Imports
# ---------------------------------------------------------
try:
    from PIL import Image, ImageDraw, ImageFont
    import qrcode
except ImportError:
    restore_terminal()
    print("[ERROR] Missing required Python libraries: Pillow or qrcode.")
    print("Please install them with: pip install Pillow qrcode[pil]")
    sys.exit(1)

# NumPy (for ultra-fast framebuffer pixel packing)
try:
    import numpy as np
    NUMPY_AVAILABLE = True
except ImportError:
    NUMPY_AVAILABLE = False

# GPIO Zero (Raspberry Pi GPIO)
try:
    from gpiozero import Button
    GPIO_AVAILABLE = True
except (ImportError, Exception) as e:
    GPIO_AVAILABLE = False
    print(f"[WARN] gpiozero not available or not running on Raspberry Pi ({e}).")
    print("[INFO] Fallback to simulated button mode if needed.")


# ---------------------------------------------------------
# Global Configuration & Defaults
# ---------------------------------------------------------
# Physical pin mapping for Raspberry Pi 40-pin header
GPIO_PIN_MAP = {
    17: 11,  # Note: Reserved by LCD HAT Touch IRQ (TP_IRQ)!
    27: 13,  # RECOMMENDED: Free and adjacent to Pin 14 GND!
    22: 15,  # Free
    23: 16,  # Free
    24: 18,
    25: 22,  # LCD D/C
    26: 37,  # Free
    5:  29,  # Free
    6:  31,  # Free
    13: 33,  # Free
    19: 35,  # Free
    16: 36,  # Free
    20: 38,  # Free
    21: 40   # Free
}

# Preferred button pin (default: 27, recommended for LCD HAT compatibility)
BUTTON_PIN = int(os.environ.get("BUTTON_PIN", 27))
COINS_REQUIRED = int(os.environ.get("COINS_REQUIRED", 1))
USB_MOUNT_DIR = os.environ.get("USB_MOUNT_DIR", "/mnt/usb")

# Fallback directory if /mnt/usb is not mounted or not writable
if os.path.exists("/home/pi"):
    FALLBACK_DIR = "/home/pi/photoboot"
else:
    FALLBACK_DIR = os.path.expanduser("~/photoboot")

BASE_DOWNLOAD_URL = "https://www.federicogiangrandi.com/miraculis"

# Durations in seconds
PHOTO_DISPLAY_SECONDS = 15
QR_DISPLAY_SECONDS = 15

# Cache directory for generated screen images
CACHE_DIR = "/tmp/photobooth_cache"

# Thermal Printer Configuration (Version 2)
ENABLE_THERMAL_PRINTER = True
THERMAL_PRINTER_DEV = "/dev/usb/lp0"

# Logging Setup
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger("Photobooth")


# ---------------------------------------------------------
# Display Selection & Framebuffer Auto-Detection
# ---------------------------------------------------------
def detect_screen_resolution(fb_dev):
    """Detects resolution from sysfs or uses appropriate defaults based on selected display."""
    env_w = os.environ.get("SCREEN_WIDTH")
    env_h = os.environ.get("SCREEN_HEIGHT")
    if env_w and env_h:
        return int(env_w), int(env_h)

    try:
        fb_num = fb_dev.replace("/dev/fb", "").strip()
        sys_path = f"/sys/class/graphics/fb{fb_num}/virtual_size"
        if os.path.exists(sys_path):
            with open(sys_path, "r") as f:
                w, h = f.read().strip().split(",")
                return int(w), int(h)
    except Exception:
        pass

    if fb_dev == "/dev/fb0":
        return 480, 320    # Standard 3.5" LCD HAT default
    return 1280, 720       # Standard HDMI default


def get_display_devices():
    """
    Intelligently identifies which framebuffer device corresponds to the LCD HAT
    and which corresponds to the HDMI monitor by checking their actual hardware resolutions.
    - LCD HAT: Typically 480x320 or width <= 800.
    - HDMI Monitor: Typically 1280x720, 1920x1080 or width > 800.
    """
    res0 = detect_screen_resolution("/dev/fb0") if os.path.exists("/dev/fb0") else (0, 0)
    res1 = detect_screen_resolution("/dev/fb1") if os.path.exists("/dev/fb1") else (0, 0)

    # Check if fb0 is the smaller LCD HAT display
    if res0[0] > 0 and res0[0] <= 800:
        hat_dev = "/dev/fb0"
        hdmi_dev = "/dev/fb1" if os.path.exists("/dev/fb1") else "/dev/fb0"
    elif res1[0] > 0 and res1[0] <= 800:
        hat_dev = "/dev/fb1"
        hdmi_dev = "/dev/fb0"
    elif os.path.exists("/dev/fb1"):
        hat_dev = "/dev/fb0"
        hdmi_dev = "/dev/fb1"
    else:
        hat_dev = "/dev/fb0"
        hdmi_dev = "/dev/fb0"

    return hat_dev, hdmi_dev


def select_display_device():
    """
    Prompts user to select display output, showing the detected hardware resolutions.
    """
    env_device = os.environ.get("FB_DEVICE")
    if env_device:
        logger.info(f"Using display device from environment variable: {env_device}")
        return env_device

    hat_dev, hdmi_dev = get_display_devices()
    hat_res = detect_screen_resolution(hat_dev)
    hdmi_res = detect_screen_resolution(hdmi_dev)

    if "--hdmi" in sys.argv:
        logger.info(f"CLI flag --hdmi active: using {hdmi_dev} ({hdmi_res[0]}x{hdmi_res[1]})")
        return hdmi_dev
    if "--hat" in sys.argv or "--lcd" in sys.argv:
        logger.info(f"CLI flag --hat active: using {hat_dev} ({hat_res[0]}x{hat_res[1]})")
        return hat_dev

    if not sys.stdin.isatty():
        logger.info(f"Non-interactive session detected. Defaulting to LCD HAT: {hat_dev} ({hat_res[0]}x{hat_res[1]})")
        return hat_dev

    restore_terminal()
    print("\n" + "=" * 58)
    print("              RASPBERRY PI 4 PHOTOBOOTH               ")
    print("=" * 58)
    print("Seleziona lo schermo per la visualizzazione:")
    print(f"  [1] LCD HAT (GPIO) -> {hat_dev} ({hat_res[0]}x{hat_res[1]})  [DEFAULT]")
    print(f"  [2] Monitor HDMI   -> {hdmi_dev} ({hdmi_res[0]}x{hdmi_res[1]})")
    print("=" * 58)

    try:
        choice = input("Scelta [1/2, Invio per default 1]: ").strip()
        if choice == "2":
            print(f"[+] Selezionato: Monitor HDMI ({hdmi_dev} - {hdmi_res[0]}x{hdmi_res[1]})\n")
            return hdmi_dev
        else:
            print(f"[+] Selezionato: LCD HAT ({hat_dev} - {hat_res[0]}x{hat_res[1]})\n")
            return hat_dev
    except (EOFError, KeyboardInterrupt):
        print(f"\n[+] Default: LCD HAT ({hat_dev})\n")
        return hat_dev
    finally:
        restore_terminal()


def select_trigger_mode():
    """
    Prompts user to select trigger mechanism (Pushbutton or Slot Coin Acceptor).
    Can be bypassed via CLI flags (--slot, --coin, --button) or TRIGGER_MODE env var.
    """
    env_mode = os.environ.get("TRIGGER_MODE")
    if env_mode:
        logger.info(f"Using trigger mode from environment: {env_mode}")
        return env_mode.lower()

    if "--slot" in sys.argv or "--coin" in sys.argv:
        logger.info("CLI flag active: Slot Coin Acceptor mode.")
        return "slot"
    if "--button" in sys.argv:
        logger.info("CLI flag active: Pushbutton mode.")
        return "button"

    if not sys.stdin.isatty():
        logger.info("Non-interactive session: defaulting to Pushbutton mode.")
        return "button"

    restore_terminal()
    print("\n" + "=" * 58)
    print("           MODALITÀ DI ATTIVAZIONE SCATTO             ")
    print("=" * 58)
    print("Seleziona il meccanismo di attivazione:")
    print("  [1] Pulsante Fisico (Pushbutton)         [DEFAULT]")
    print("  [2] Gettoniera Arcade (Slot Coin Acceptor)")
    print("=" * 58)

    try:
        choice = input("Scelta [1/2, Invio per default 1]: ").strip()
        if choice == "2":
            print("[+] Selezionato: Gettoniera Arcade (Slot Coin Acceptor)\n")
            return "slot"
        else:
            print("[+] Selezionato: Pulsante Fisico (Pushbutton)\n")
            return "button"
    except (EOFError, KeyboardInterrupt):
        print("\n[+] Default: Pulsante Fisico\n")
        return "button"
    finally:
        restore_terminal()


# ---------------------------------------------------------
# Lucky Numbers Generator (1 - 90)
# ---------------------------------------------------------
def generate_lucky_numbers():
    """Draws 3 unique random numbers between 1 and 90."""
    return sorted(random.sample(range(1, 91), 3))


def get_random_image():
    """
    Selects a random image from the images/ directory.
    Falls back gracefully if directory is empty or missing.
    """
    candidates = [
        Path(__file__).resolve().parent / "images",
        Path("/home/pi/miraculis/images"),
        Path.home() / "miraculis" / "images",
        Path("images")
    ]
    img_dir = None
    for c in candidates:
        if c.exists() and c.is_dir():
            img_dir = c
            break

    if not img_dir:
        return None

    extensions = ("*.jpg", "*.jpeg", "*.png", "*.webp", "*.bmp")
    files = []
    for ext in extensions:
        files.extend(list(img_dir.glob(ext)))
        files.extend(list(img_dir.glob(ext.upper())))

    if not files:
        return None

    chosen = random.choice(files)
    logger.info(f"Selected random image: {chosen.name} (from {len(files)} available)")
    return str(chosen)


# ---------------------------------------------------------
# Direct Framebuffer Renderer (Pure Python / NumPy)
# ---------------------------------------------------------
def convert_image_to_fb_bytes(img, width, height, bpp=16):
    """
    Converts PIL Image to exact binary pixel data for the Linux Framebuffer.
    Supports 16-bit (RGB565 Little Endian) and 32-bit (BGRX/BGRA).
    """
    if img.size != (width, height):
        img = img.resize((width, height), Image.Resampling.LANCZOS)
    img = img.convert("RGB")

    if bpp == 16:
        # 16-bit RGB565 Little Endian
        if NUMPY_AVAILABLE:
            arr = np.array(img, dtype=np.uint16)
            r = (arr[:, :, 0] >> 3) << 11
            g = (arr[:, :, 1] >> 2) << 5
            b = arr[:, :, 2] >> 3
            return (r | g | b).astype("<u2").tobytes()
        else:
            pixels = img.tobytes()
            raw = bytearray(width * height * 2)
            idx = 0
            for i in range(0, len(pixels), 3):
                val = ((pixels[i] >> 3) << 11) | ((pixels[i + 1] >> 2) << 5) | (pixels[i + 2] >> 3)
                raw[idx] = val & 0xFF
                raw[idx + 1] = (val >> 8) & 0xFF
                idx += 2
            return bytes(raw)

    elif bpp == 32:
        # 32-bit BGRX (Standard Linux Framebuffer 32-bit format)
        if NUMPY_AVAILABLE:
            arr = np.array(img, dtype=np.uint8)
            bgrx = np.zeros((height, width, 4), dtype=np.uint8)
            bgrx[:, :, 0] = arr[:, :, 2]  # Blue
            bgrx[:, :, 1] = arr[:, :, 1]  # Green
            bgrx[:, :, 2] = arr[:, :, 0]  # Red
            return bgrx.tobytes()
        else:
            r, g, b = img.split()
            b_data = b.tobytes()
            g_data = g.tobytes()
            r_data = r.tobytes()
            raw = bytearray(width * height * 4)
            for i in range(width * height):
                idx = i * 4
                raw[idx] = b_data[i]
                raw[idx + 1] = g_data[i]
                raw[idx + 2] = r_data[i]
            return bytes(raw)

    # 24-bit fallback
    return img.tobytes()


def write_framebuffer_direct(image_path, fb_dev, width, height):
    """
    Directly writes pixel data to /dev/fbX without needing fbi or VT console.
    Works seamlessly over SSH, background services, and local terminals.
    """
    if not os.path.exists(fb_dev):
        return False

    fb_num = fb_dev.replace("/dev/fb", "").strip()
    bpp = 16
    try:
        bpp_file = f"/sys/class/graphics/fb{fb_num}/bits_per_pixel"
        if os.path.exists(bpp_file):
            with open(bpp_file, "r") as f:
                bpp = int(f.read().strip())
    except Exception:
        pass

    try:
        img = Image.open(image_path)
        raw_bytes = convert_image_to_fb_bytes(img, width, height, bpp)
        with open(fb_dev, "wb") as fb:
            fb.write(raw_bytes)
            fb.flush()
        logger.info(f"[DirectFB] Successfully rendered {image_path} to {fb_dev} ({width}x{height}, {bpp}bpp)")
        return True
    except PermissionError:
        logger.error(f"[DirectFB] Permission Denied on {fb_dev}! Run: sudo chmod 666 {fb_dev} or run with sudo.")
        return False
    except Exception as e:
        logger.warning(f"[DirectFB] Error writing to {fb_dev}: {e}")
        return False


def clear_framebuffer_direct(fb_dev, width, height):
    """Clears framebuffer to pure black instantly."""
    if not os.path.exists(fb_dev):
        return False
    fb_num = fb_dev.replace("/dev/fb", "").strip()
    bpp = 16
    try:
        bpp_file = f"/sys/class/graphics/fb{fb_num}/bits_per_pixel"
        if os.path.exists(bpp_file):
            with open(bpp_file, "r") as f:
                bpp = int(f.read().strip())
    except Exception:
        pass

    try:
        bytes_per_pixel = bpp // 8
        black_bytes = b"\x00" * (width * height * bytes_per_pixel)
        with open(fb_dev, "wb") as fb:
            fb.write(black_bytes)
            fb.flush()
        return True
    except Exception:
        return False


# ---------------------------------------------------------
# Display Controller (Hybrid DirectFB + fbi fallback)
# ---------------------------------------------------------
class LCDDisplay:
    def __init__(self, fb_dev="/dev/fb0", width=480, height=320):
        self.fb_dev = fb_dev
        self.width = width
        self.height = height
        self.current_process = None

        if os.path.exists(self.fb_dev) and not os.access(self.fb_dev, os.W_OK):
            os.system(f"chmod 666 {self.fb_dev} 2>/dev/null")

    def kill_fbi(self):
        """Terminates any running fbi instance."""
        if self.current_process and self.current_process.poll() is None:
            try:
                self.current_process.terminate()
                self.current_process.wait(timeout=0.5)
            except Exception:
                try:
                    self.current_process.kill()
                except Exception:
                    pass
            self.current_process = None

        subprocess.run(["pkill", "-9", "fbi"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        restore_terminal()

    def clear(self):
        """Clears the LCD screen completely."""
        self.kill_fbi()
        if clear_framebuffer_direct(self.fb_dev, self.width, self.height):
            logger.info(f"Screen cleared to black on {self.fb_dev}")
        else:
            black_img_path = os.path.join(CACHE_DIR, "black.png")
            if not os.path.exists(black_img_path):
                img = Image.new("RGB", (self.width, self.height), color=(0, 0, 0))
                img.save(black_img_path)
            self.show(black_img_path, blocking_seconds=0.2)
        self.kill_fbi()

    def show(self, image_path, blocking_seconds=None):
        """
        Displays an image on screen.
        1. Uses DirectFB (direct write into framebuffer memory) for instant display.
        2. Also triggers fbi with -T 1 as fallback.
        """
        self.kill_fbi()

        if not os.path.exists(image_path):
            logger.error(f"Image not found: {image_path}")
            return

        # 1. Primary method: Direct Framebuffer memory write
        direct_ok = write_framebuffer_direct(image_path, self.fb_dev, self.width, self.height)

        # 2. Secondary method: fbi fallback with -T 1
        if shutil.which("fbi"):
            cmd = ["fbi", "-d", self.fb_dev, "-T", "1", "--noverbose", "-a", str(image_path)]
            try:
                self.current_process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE
                )
                time.sleep(0.1)
                if self.current_process.poll() is not None and self.current_process.returncode != 0:
                    _, err = self.current_process.communicate()
                    logger.debug(f"fbi fallback exited: {err.decode().strip()}")
            except Exception as e:
                logger.debug(f"fbi launch error: {e}")
        elif not direct_ok:
            logger.warning("[SIMULATION] Neither DirectFB nor fbi available. Simulating display.")

        logger.info(f"Displaying: {image_path} on {self.fb_dev} (duration={blocking_seconds}s)")

        if blocking_seconds and blocking_seconds > 0:
            try:
                time.sleep(blocking_seconds)
            except KeyboardInterrupt:
                pass
            self.kill_fbi()


# ---------------------------------------------------------
# Audio Controller (State-driven arcade sound effects)
# ---------------------------------------------------------
class AudioController:
    """
    Controls non-blocking audio playback for the photobooth states:
    1) 'coin': sound/01_coin.mp3 (when button is pressed or coin inserted)
    2) 'countdown': sound/02_countdown.mp3 (while camera is capturing the photo)
    3) 'on_photo': sound/03_on_photo.mp3 (when the photo appears on screen)
    4) 'diabolik': sound/04_diabolik.mp3 (in loop while random image from images/ is displayed)
    5) 'lucky': sound/05_lucky.mp3 (in loop when lucky numbers appear, until next button/coin)

    State transitions immediately interrupt the previous audio without waiting
    for it to end naturally.
    """
    SOUND_FILES = {
        "coin": "01_coin.mp3",
        "countdown": "02_countdown.mp3",
        "on_photo": "03_on_photo.mp3",
        "diabolik": "04_diabolik.mp3",
        "lucky": "05_lucky.mp3"
    }

    def __init__(self, sound_dir=None):
        self.current_process = None
        self.loop_thread = None
        self.is_looping = False
        self.lock = threading.Lock()
        self.player_cmd = self._detect_player()
        self.sound_dir = self._find_sound_dir(sound_dir)
        self.alsa_device = self._detect_alsa_jack_device()
        self._init_audio_hardware()
        logger.info(f"AudioController initialized (player: {self.player_cmd}, jack device: {self.alsa_device}, dir: {self.sound_dir})")

    def _detect_alsa_jack_device(self):
        """
        Identifies the ALSA device string for the 3.5mm analog audio jack.
        On Raspberry Pi 4, the 3.5mm headphone jack is typically 'hw:Headphones'.
        Can be overridden via AUDIO_DEVICE environment variable.
        """
        env_dev = os.environ.get("AUDIO_DEVICE")
        if env_dev:
            return env_dev

        if not sys.platform.startswith("linux") or not os.path.exists("/proc/asound/cards"):
            return None

        try:
            with open("/proc/asound/cards", "r") as f:
                content = f.read()
                if "Headphones" in content:
                    return "hw:Headphones"
                for line in content.splitlines():
                    if any(kw in line.lower() for kw in ["headphone", "bcm2835", "analog"]):
                        parts = line.strip().split()
                        if parts and parts[0].isdigit():
                            return f"hw:{parts[0]},0"
        except Exception:
            pass

        return "hw:Headphones"

    def _init_audio_hardware(self):
        """Forces audio routing to 3.5mm jack and un-mutes/maximizes volume on Raspberry Pi."""
        if not sys.platform.startswith("linux"):
            return

        try:
            # Route audio to 3.5mm analog jack (numid=3: 0=auto, 1=jack, 2=hdmi)
            subprocess.run(["amixer", "cset", "numid=3", "1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            # Unmute and set volume to 100% on Headphones sound card
            subprocess.run(["amixer", "-c", "Headphones", "set", "Headphone", "100%", "unmute"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["amixer", "set", "Master", "100%", "unmute"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["amixer", "set", "PCM", "100%", "unmute"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:
            logger.debug(f"Audio hardware initialization note: {e}")

    def _detect_player(self):
        for cmd in ["mpg123", "mpg321", "afplay", "ffplay", "cvlc"]:
            if shutil.which(cmd):
                return cmd
        return "mock"

    def _find_sound_dir(self, custom_dir=None):
        candidates = []
        if custom_dir:
            candidates.append(Path(custom_dir))
        candidates.append(Path(__file__).resolve().parent / "sound")
        candidates.append(Path("/home/pi/miraculis/sound"))
        candidates.append(Path.home() / "miraculis" / "sound")
        candidates.append(Path("sound"))

        for c in candidates:
            if c.exists() and (c / "01_coin.mp3").exists():
                return c
        return candidates[0]

    def stop(self):
        """Immediately interrupts and terminates any currently playing audio (single or loop)."""
        self.is_looping = False
        with self.lock:
            if self.current_process and self.current_process.poll() is None:
                try:
                    self.current_process.terminate()
                    self.current_process.wait(timeout=0.2)
                except Exception:
                    try:
                        self.current_process.kill()
                    except Exception:
                        pass
                self.current_process = None

        if self.loop_thread and self.loop_thread.is_alive() and threading.current_thread() != self.loop_thread:
            self.loop_thread.join(timeout=0.3)
        self.loop_thread = None

    def play(self, sound_key, loop=False):
        """
        Immediately interrupts previous audio and starts the new sound for the active state,
        routing output through the 3.5mm audio jack.
        If loop=True, loops continuously until stop() or next play() is called.
        """
        self.stop()

        filename = self.SOUND_FILES.get(sound_key)
        if not filename:
            logger.warning(f"Unknown sound key: {sound_key}")
            return

        sound_path = self.sound_dir / filename
        if not sound_path.exists():
            alt_path = Path("/home/pi/miraculis/sound") / filename
            if alt_path.exists():
                sound_path = alt_path
            else:
                logger.warning(f"Audio file not found: {sound_path}")
                return

        loop_tag = " [LOOP]" if loop else ""
        logger.info(f"[AUDIO] State transition -> playing '{sound_key}' ({sound_path.name}){loop_tag} via 3.5mm jack")

        if self.player_cmd == "mock":
            logger.info(f"[SIMULATION] Audio player not found. Simulating {filename}")
            return

        cmd = [self.player_cmd]
        if self.player_cmd in ("mpg123", "mpg321"):
            cmd.append("-q")
            if loop:
                cmd.extend(["--loop", "-1"])
            if self.alsa_device:
                cmd.extend(["-o", "alsa", "-a", self.alsa_device])
            cmd.append(str(sound_path))

            with self.lock:
                try:
                    self.current_process = subprocess.Popen(
                        cmd,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL
                    )
                except Exception as e:
                    logger.warning(f"Failed to play audio {filename}: {e}")
            return

        # Fallback players without native infinite loop
        if self.player_cmd == "afplay":
            cmd.append(str(sound_path))
        elif self.player_cmd == "ffplay":
            cmd.extend(["-nodisp", "-loglevel", "quiet"])
            if loop:
                cmd.extend(["-loop", "0"])
            else:
                cmd.append("-autoexit")
            cmd.append(str(sound_path))
        elif self.player_cmd == "cvlc":
            if loop:
                cmd.append("--loop")
            else:
                cmd.append("--play-and-exit")
            cmd.extend(["-q", str(sound_path)])
        else:
            cmd.append(str(sound_path))

        if loop:
            self.is_looping = True
            def _loop_runner():
                while self.is_looping:
                    with self.lock:
                        if not self.is_looping:
                            break
                        try:
                            self.current_process = subprocess.Popen(
                                cmd,
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL
                            )
                        except Exception as e:
                            logger.warning(f"Loop launch error: {e}")
                            break
                    if self.current_process:
                        self.current_process.wait()
                    time.sleep(0.05)

            self.loop_thread = threading.Thread(target=_loop_runner, daemon=True)
            self.loop_thread.start()
        else:
            with self.lock:
                try:
                    self.current_process = subprocess.Popen(
                        cmd,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL
                    )
                except Exception as e:
                    logger.warning(f"Failed to play audio {filename}: {e}")


# ---------------------------------------------------------
# Camera Controller (Sony IMX219 / FNK0056B)
# ---------------------------------------------------------
class CameraController:
    def __init__(self):
        self.capture_cmd = self._detect_camera_tool()
        logger.info(f"Using camera capture method: {self.capture_cmd}")

    def _detect_camera_tool(self):
        if shutil.which("rpicam-still"):
            return "rpicam-still"
        if shutil.which("libcamera-still"):
            return "libcamera-still"
        try:
            import picamera2
            return "picamera2"
        except ImportError:
            pass
        return "mock"

    def capture(self, output_path):
        """Captures a photo to the specified file path."""
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        logger.info(f"Taking photo -> {output_path}")

        if self.capture_cmd in ("rpicam-still", "libcamera-still"):
            cmd = [
                self.capture_cmd,
                "-t", "1500",
                "-o", str(output_path),
                "--width", "1920",
                "--height", "1080",
                "-n",
                "--quality", "95"
            ]
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            if res.returncode != 0:
                logger.error(f"Camera capture failed: {res.stderr.strip()}")
                raise RuntimeError(f"Camera command failed: {res.stderr.strip()}")

        elif self.capture_cmd == "picamera2":
            from picamera2 import Picamera2
            picam2 = Picamera2()
            config = picam2.create_still_configuration(main={"size": (1920, 1080)})
            picam2.configure(config)
            picam2.start()
            time.sleep(1.0)
            picam2.capture_file(str(output_path))
            picam2.stop()
            picam2.close()

        else:
            logger.warning("[SIMULATION] Generating simulated camera photo.")
            img = Image.new("RGB", (1920, 1080), color=(45, 55, 72))
            draw = ImageDraw.Draw(img)
            draw.text((800, 520), "SIMULATED PHOTO", fill=(255, 255, 255))
            draw.text((750, 560), datetime.now().strftime("%Y-%m-%d %H:%M:%S"), fill=(200, 200, 200))
            img.save(output_path, "JPEG", quality=90)

        logger.info(f"Photo successfully saved: {output_path}")
        return output_path


# ---------------------------------------------------------
# UI Screen Graphics Generator (Pillow)
# ---------------------------------------------------------
class ScreenGenerator:
    def __init__(self, width=480, height=320, trigger_mode="button"):
        self.width = width
        self.height = height
        self.trigger_mode = trigger_mode
        self._load_fonts()

    def _load_fonts(self):
        """Loads scalable TrueType fonts adapted for the selected screen resolution."""
        font_candidates = [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/Library/Fonts/Arial Bold.ttf"
        ]
        font_path = None
        for path in font_candidates:
            if os.path.exists(path):
                font_path = path
                break

        if font_path:
            try:
                base_dim = min(self.width, self.height)
                self.font_title = ImageFont.truetype(font_path, max(14, int(base_dim * 0.075)))
                self.font_numbers = ImageFont.truetype(font_path, max(20, int(base_dim * 0.15)))
                self.font_sub = ImageFont.truetype(font_path, max(10, int(base_dim * 0.045)))
                self.font_small = ImageFont.truetype(font_path, max(9, int(base_dim * 0.035)))
                return
            except Exception:
                pass

        logger.info("Using Pillow default bitmap font.")
        self.font_title = ImageFont.load_default()
        self.font_numbers = ImageFont.load_default()
        self.font_sub = ImageFont.load_default()
        self.font_small = ImageFont.load_default()

    def generate_qr_screen(self, download_url, output_path):
        """Creates an attractive screen containing the QR code for download."""
        img = Image.new("RGB", (self.width, self.height), color=(14, 18, 30))
        draw = ImageDraw.Draw(img)

        qr = qrcode.QRCode(
            version=1,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=10,
            border=2,
        )
        qr.add_data(download_url)
        qr.make(fit=True)
        qr_img = qr.make_image(fill_color="#111111", back_color="#ffffff").convert("RGB")

        qr_size = min(int(self.height * 0.50), int(self.width * 0.50))
        qr_img = qr_img.resize((qr_size, qr_size), Image.Resampling.NEAREST)

        qr_x = (self.width - qr_size) // 2
        qr_y = (self.height - qr_size) // 2
        padding = max(6, int(qr_size * 0.05))

        draw.rounded_rectangle(
            [qr_x - padding, qr_y - padding, qr_x + qr_size + padding, qr_y + qr_size + padding],
            radius=max(6, int(padding * 0.7)),
            fill=(255, 255, 255)
        )
        img.paste(qr_img, (qr_x, qr_y))

        header_text = "SCANSIONA IL QR CODE"
        bbox_h = draw.textbbox((0, 0), header_text, font=self.font_title)
        w_h = bbox_h[2] - bbox_h[0]
        h_h = bbox_h[3] - bbox_h[1]
        header_y = max(4, qr_y - padding - h_h - int(self.height * 0.03))
        draw.text(((self.width - w_h) // 2, header_y),
                  header_text, font=self.font_title, fill=(255, 215, 0))

        bbox_u = draw.textbbox((0, 0), download_url, font=self.font_small)
        w_u = bbox_u[2] - bbox_u[0]
        footer_y = min(self.height - int(self.height * 0.08), qr_y + qr_size + padding + 6)
        draw.text(((self.width - w_u) // 2, footer_y),
                  download_url, font=self.font_small, fill=(120, 190, 255))

        img.save(output_path, "PNG")
        logger.info(f"Generated QR code screen at {output_path} ({self.width}x{self.height})")
        return output_path

    def generate_numbers_screen(self, numbers, output_path):
        """Creates an arcade-style screen with 3 random numbers (1-90)."""
        img = Image.new("RGB", (self.width, self.height), color=(10, 14, 26))
        draw = ImageDraw.Draw(img)

        title_text = "I TUOI NUMERI FORTUNATI"
        bbox_t = draw.textbbox((0, 0), title_text, font=self.font_title)
        w_t = bbox_t[2] - bbox_t[0]
        title_y = max(6, int(self.height * 0.08))
        draw.text(((self.width - w_t) // 2, title_y),
                  title_text, font=self.font_title, fill=(255, 204, 0))

        ball_radius = int(min(self.height * 0.16, self.width * 0.13))
        gap = max(8, int(self.width * 0.04))
        total_balls_width = (ball_radius * 2 * 3) + (gap * 2)

        if total_balls_width > int(self.width * 0.90):
            avail_w = int(self.width * 0.88)
            ball_radius = max(14, (avail_w - (gap * 2)) // 6)
            total_balls_width = (ball_radius * 2 * 3) + (gap * 2)

        start_x = (self.width - total_balls_width) // 2 + ball_radius
        center_y = int(self.height * 0.50)

        color_themes = [
            ((220, 50, 50), (255, 120, 120)),   # Red
            ((30, 144, 255), (120, 200, 255)),  # Blue
            ((46, 185, 90), (120, 240, 160))    # Green
        ]

        ring_width = max(2, int(ball_radius * 0.08))
        for i, num in enumerate(numbers):
            cx = start_x + i * (ball_radius * 2 + gap)
            cy = center_y
            fill_col, glow_col = color_themes[i % len(color_themes)]

            draw.ellipse(
                [cx - ball_radius - ring_width, cy - ball_radius - ring_width,
                 cx + ball_radius + ring_width, cy + ball_radius + ring_width],
                outline=glow_col, width=ring_width
            )
            draw.ellipse(
                [cx - ball_radius, cy - ball_radius, cx + ball_radius, cy + ball_radius],
                fill=fill_col
            )
            draw.ellipse(
                [cx - ball_radius + 4, cy - ball_radius + 4,
                 cx + ball_radius - 4, cy + ball_radius - 4],
                outline=(255, 255, 255), width=1
            )

            num_str = f"{num:02d}" if num < 10 else str(num)
            bbox_n = draw.textbbox((0, 0), num_str, font=self.font_numbers)
            w_n = bbox_n[2] - bbox_n[0]
            h_n = bbox_n[3] - bbox_n[1]
            draw.text((cx - w_n // 2, cy - h_n // 2 - int(ball_radius * 0.1)),
                      num_str, font=self.font_numbers, fill=(255, 255, 255))

        # Footer Instruction: Adapts to button vs slot coin acceptor
        if self.trigger_mode == "slot":
            footer_text = "INSERISCI UN GETTONE PER SCATTARE UNA NUOVA FOTO"
        else:
            footer_text = "PREMI IL PULSANTE PER UNA NUOVA FOTO"
        bbox_f = draw.textbbox((0, 0), footer_text, font=self.font_sub)
        w_f = bbox_f[2] - bbox_f[0]
        footer_y = min(self.height - int(self.height * 0.12), center_y + ball_radius + ring_width + 12)
        draw.text(((self.width - w_f) // 2, footer_y),
                  footer_text, font=self.font_sub, fill=(180, 210, 255))

        img.save(output_path, "PNG")
        logger.info(f"Generated numbers screen at {output_path} ({self.width}x{self.height}) with: {numbers}")
        return output_path


# ---------------------------------------------------------
# Thermal Printer Controller (Version 2 Ready)
# ---------------------------------------------------------
class ThermalPrinter:
    def __init__(self, dev_path=THERMAL_PRINTER_DEV):
        self.dev_path = dev_path
        self.is_ready = self._check_printer()

    def _check_printer(self):
        if not ENABLE_THERMAL_PRINTER:
            return False
        return os.path.exists(self.dev_path)

    def print_ticket(self, timestamp_str, download_url, numbers):
        if not self.is_ready:
            if os.path.exists(self.dev_path):
                self.is_ready = True
            else:
                logger.info("Thermal printer not connected. Skipping print.")
                return False

        try:
            logger.info("Printing arcade photobooth ticket...")
            try:
                from escpos.printer import File
                p = File(self.dev_path)
                p.set(align='center', font='a', bold=True)
                p.text("================================\n")
                p.text("     ARCADE PHOTOBOOTH          \n")
                p.text("================================\n\n")
                p.set(bold=False)
                p.text(f"Data: {timestamp_str}\n\n")
                p.set(bold=True)
                p.text("I TUOI NUMERI FORTUNATI:\n")
                p.set(custom_size=True, width=2, height=2)
                p.text(f"{numbers[0]:02d}   {numbers[1]:02d}   {numbers[2]:02d}\n\n")
                p.set(custom_size=False, width=1, height=1, bold=False)
                p.text("Scansiona per scaricare la foto:\n")
                p.qr(download_url, size=6)
                p.text(f"\n{download_url}\n")
                p.text("\nGrazie per aver giocato!\n")
                p.text("================================\n\n\n")
                p.cut()
                p.close()
                logger.info("Ticket successfully printed via escpos.")
                return True
            except ImportError:
                with open(self.dev_path, "wb") as f:
                    ticket_raw = (
                        b"\x1b\x40"
                        b"\x1b\x61\x01"
                        b"ARCADE PHOTOBOOTH\n"
                        b"--------------------------------\n"
                        + f"Data: {timestamp_str}\n\n".encode()
                        + b"NUMERI FORTUNATI:\n"
                        + f"  {numbers[0]}   {numbers[1]}   {numbers[2]}  \n\n".encode()
                        + f"Foto URL:\n{download_url}\n\n".encode()
                        + b"--------------------------------\n\n\n\n\x1d\x56\x00"
                    )
                    f.write(ticket_raw)
                logger.info("Ticket raw printed to /dev/usb/lp0.")
                return True
        except Exception as e:
            logger.warning(f"Failed to print ticket on thermal printer: {e}")
            return False


# ---------------------------------------------------------
# Storage Manager (/mnt/usb with fallback to /home/pi/photoboot)
# ---------------------------------------------------------
def is_usb_available():
    """Checks if external USB mount directory exists, is mounted, and is writable."""
    if not os.path.exists(USB_MOUNT_DIR):
        return False
    if not os.access(USB_MOUNT_DIR, os.W_OK):
        return False
    # If using standard /mnt/usb, verify it is an actual mounted filesystem
    if USB_MOUNT_DIR == "/mnt/usb":
        return os.path.ismount(USB_MOUNT_DIR)
    return True


def save_captured_photo(camera, filename):
    """
    Saves photo to /mnt/usb if mounted and writable.
    Saves to /home/pi/photoboot ONLY as fallback if /mnt/usb is not mounted or not writable.
    Returns the path of the saved photo for display.
    """
    if is_usb_available():
        photo_path = os.path.join(USB_MOUNT_DIR, filename)
        logger.info(f"Saving photo to external USB drive: {photo_path}")
        camera.capture(photo_path)
        try:
            os.chmod(photo_path, 0o666)
        except Exception:
            pass
        return photo_path

    # Fallback to /home/pi/photoboot
    os.makedirs(FALLBACK_DIR, exist_ok=True)
    try:
        os.chmod(FALLBACK_DIR, 0o777)
    except Exception:
        pass

    fallback_path = os.path.join(FALLBACK_DIR, filename)
    logger.warning(f"[FALLBACK] /mnt/usb is not mounted or not writable. Photo saved in fallback: {fallback_path}")
    camera.capture(fallback_path)
    try:
        os.chmod(fallback_path, 0o666)
    except Exception:
        pass
    return fallback_path


# ---------------------------------------------------------
# Safe Pushbutton / Slot Initializer (Collision Recovery)
# ---------------------------------------------------------
def setup_button_safe(callback, preferred_pin=BUTTON_PIN, is_slot_mode=False):
    """
    Initializes input on preferred_pin. If preferred_pin is busy (e.g. GPIO 17
    locked by the LCD HAT touch driver TP_IRQ), gracefully tries candidate pins
    (GPIO 27, 22, 23, 26) without crashing the application.

    For slot mode: uses bounce_time=0.02 (20ms) to capture coin pulses reliably.
    For button mode: uses bounce_time=0.3 (300ms) for human push debouncing.
    """
    if not GPIO_AVAILABLE:
        return None, None

    candidate_pins = [preferred_pin, 27, 22, 23, 26, 5, 6]
    seen = set()
    candidate_pins = [x for x in candidate_pins if not (x in seen or seen.add(x))]

    pulse_bounce = 0.02 if is_slot_mode else 0.3
    device_name = "Gettoniera Arcade (Slot)" if is_slot_mode else "Pulsante Fisico"

    for pin in candidate_pins:
        phys_pin = GPIO_PIN_MAP.get(pin, "N/A")
        try:
            btn = Button(pin, pull_up=True, bounce_time=pulse_bounce)
            btn.when_pressed = callback
            logger.info(f"[+] {device_name} successfully bound to GPIO {pin} (Physical Pin {phys_pin})")

            if pin != preferred_pin:
                print("\n" + "!" * 64)
                print(f"[AVVISO HARDWARE] Il pin GPIO {preferred_pin} (Pin 11) è occupato dall'LCD HAT Touch!")
                print(f"[+] {device_name} configurato su: GPIO {pin} (PIN FISICO {phys_pin})")
                print(f"[+] Collega il segnale al PIN FISICO {phys_pin} e la massa al PIN FISICO 14 (GND)!")
                print("!" * 64 + "\n")
            return btn, pin
        except Exception as e:
            err_msg = str(e)
            if "busy" in err_msg.lower() and pin == 17:
                print("\n" + "=" * 64)
                print("[INFO] GPIO 17 (Pin fisico 11) è OCCUPATO dal driver Touch dell'LCD HAT (TP_IRQ).")
                print("Passaggio automatico al pin libero: GPIO 27 (Pin fisico 13)...")
                print("=" * 64)
            else:
                logger.warning(f"Could not claim GPIO {pin}: {err_msg}")
            continue

    logger.error(f"Could not claim any physical GPIO pin for {device_name}. Running in simulation mode.")
    return None, None


# ---------------------------------------------------------
# Main Photobooth Application
# ---------------------------------------------------------
class PhotoboothApp:
    def __init__(self, fb_dev=None, trigger_mode=None):
        os.makedirs(CACHE_DIR, exist_ok=True)

        self.fb_dev = fb_dev if fb_dev else select_display_device()
        self.trigger_mode = trigger_mode if trigger_mode else select_trigger_mode()
        self.width, self.height = detect_screen_resolution(self.fb_dev)
        self.current_coins = 0

        logger.info(f"Initialized Display: {self.fb_dev} ({self.width}x{self.height}), Mode: {self.trigger_mode.upper()}")

        self.display = LCDDisplay(fb_dev=self.fb_dev, width=self.width, height=self.height)
        self.camera = CameraController()
        self.screen_gen = ScreenGenerator(width=self.width, height=self.height, trigger_mode=self.trigger_mode)
        self.printer = ThermalPrinter()
        self.audio = AudioController()
        self.is_busy = False
        self.lock = threading.Lock()
        self.running = True
        self.button = None
        self.active_pin = None

        signal.signal(signal.SIGINT, self._handle_exit)
        signal.signal(signal.SIGTERM, self._handle_exit)

    def _handle_exit(self, signum=None, frame=None):
        logger.info("Shutdown signal received. Cleaning up...")
        self.running = False
        self.audio.stop()
        self.display.kill_fbi()
        restore_terminal()
        sys.exit(0)

    def generate_lucky_numbers(self):
        return generate_lucky_numbers()

    def on_button_press(self):
        """Callback triggered strictly when the pushbutton is pressed or coin is inserted."""
        if self.is_busy:
            logger.info("Trigger received, but photobooth cycle is currently running. Ignoring.")
            return

        # Coin counting for slot mode if multiple coins required
        if self.trigger_mode == "slot" and COINS_REQUIRED > 1:
            self.current_coins += 1
            logger.info(f"[SLOT] Coin accepted ({self.current_coins}/{COINS_REQUIRED})")
            if self.current_coins < COINS_REQUIRED:
                return
            self.current_coins = 0

        if not self.lock.acquire(blocking=False):
            logger.info("Photobooth is currently busy. Ignoring trigger.")
            return

        try:
            self.is_busy = True
            logger.info(f">>> STARTING PHOTOBOOTH CYCLE ({self.trigger_mode.upper()} TRIGGERED) <<<")

            # 1. State: Coin inserted or Button pressed -> play 01_coin.mp3
            self.audio.play("coin")
            time.sleep(1.0) # Brief delay so the coin/insert chime is heard before countdown

            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"{timestamp}.jpeg"
            download_url = f"{BASE_DOWNLOAD_URL}/{filename}"

            # Step 1: Camera countdown & capture -> immediately interrupt coin and play 02_countdown.mp3
            logger.info("Step 1: Capturing photo...")
            self.audio.play("countdown")
            photo_path = save_captured_photo(self.camera, filename)

            # Trigger automatic FTP/FTPS upload in background immediately
            threading.Thread(
                target=upload_single_file,
                args=(photo_path,),
                daemon=True
            ).start()

            # Step 2: Photo displayed on LCD -> immediately interrupt countdown and play 03_on_photo.mp3
            logger.info(f"Step 2: Displaying photo for {PHOTO_DISPLAY_SECONDS} seconds...")
            self.audio.play("on_photo")
            self.display.show(photo_path, blocking_seconds=PHOTO_DISPLAY_SECONDS)

            # Step 3: Photo disappears from LCD -> immediately interrupt on_photo audio
            logger.info("Step 3: Removing photo from LCD screen...")
            self.audio.stop()
            self.display.clear()

            # Pre-generate 3 lucky numbers for both thermal printer and display
            lucky_numbers = self.generate_lucky_numbers()

            # Version 2 Thermal Printer trigger (concurrent with random image display)
            # The QR-code and lucky numbers are printed on the thermal receipt here!
            threading.Thread(
                target=self.printer.print_ticket,
                args=(datetime.now().strftime("%d/%m/%Y %H:%M:%S"), download_url, lucky_numbers),
                daemon=True
            ).start()

            # Step 4: Display random image from images/ for 15 seconds with 04_diabolik.mp3 in loop
            # (QR-code is NOT shown on screen, but printed on the thermal receipt)
            logger.info("Step 4: Displaying random image from images/ for 15 seconds with 04_diabolik in loop...")
            random_img = get_random_image()
            if not random_img:
                logger.warning("No images found in images/. Using fallback screen.")
                random_img = os.path.join(CACHE_DIR, "fallback_random.png")
                self.screen_gen.generate_numbers_screen(lucky_numbers, random_img)

            # Play sound/04_diabolik.mp3 in loop while random image is shown
            self.audio.play("diabolik", loop=True)
            self.display.show(random_img, blocking_seconds=15)

            # Step 5: After 15 seconds, show 3 lucky numbers and play sound/05_lucky.mp3 in loop
            logger.info(f"Step 5: Showing lucky numbers {lucky_numbers} with 05_lucky in loop...")
            numbers_screen_path = os.path.join(CACHE_DIR, f"numbers_{timestamp}.png")
            self.screen_gen.generate_numbers_screen(lucky_numbers, numbers_screen_path)

            # Immediately interrupt 04_diabolik and start 05_lucky in loop
            self.audio.play("lucky", loop=True)
            self.display.show(numbers_screen_path, blocking_seconds=None)

            # Ensure button is physically released so holding it doesn't re-trigger
            if self.button and hasattr(self.button, "is_pressed"):
                try:
                    time.sleep(0.5)
                    while self.button.is_pressed:
                        time.sleep(0.1)
                except Exception:
                    pass

            logger.info(">>> CYCLE COMPLETE. WAITING ON LUCKY NUMBERS WITH 05_LUCKY IN LOOP <<<")

        except Exception as e:
            logger.exception(f"Error during photobooth cycle: {e}")
            self.audio.stop()
        finally:
            self.is_busy = False
            self.lock.release()
            restore_terminal()

    def run(self):
        """Starts the main application loop."""
        logger.info("Initializing display with initial lucky numbers...")
        initial_numbers = self.generate_lucky_numbers()
        initial_screen = os.path.join(CACHE_DIR, "standby_numbers.png")
        self.screen_gen.generate_numbers_screen(initial_numbers, initial_screen)
        self.display.show(initial_screen, blocking_seconds=None)
        # Start sound/05_lucky.mp3 in loop during standby
        self.audio.play("lucky", loop=True)

        # Launch background sync worker to sync any pending offline photos when network appears
        def _sync_worker():
            while self.running:
                try:
                    sync_all_pending()
                except Exception as e:
                    logger.debug(f"Background sync error: {e}")
                for _ in range(30):
                    if not self.running:
                        break
                    time.sleep(1)

        threading.Thread(target=_sync_worker, daemon=True).start()

        # Setup Input safely (Default Pin 13 / GPIO 27)
        self.button, self.active_pin = setup_button_safe(
            self.on_button_press,
            preferred_pin=BUTTON_PIN,
            is_slot_mode=(self.trigger_mode == "slot")
        )

        dev_desc = "Gettoniera Arcade (inserisci un gettone)" if self.trigger_mode == "slot" else "Pulsante (premi il pulsante)"
        if self.button:
            phys_pin = GPIO_PIN_MAP.get(self.active_pin, "N/A")
            logger.info(f"Photobooth is RUNNING ({self.trigger_mode.upper()} mode). {dev_desc} on GPIO {self.active_pin} (Physical Pin {phys_pin}) to start!")
            while self.running:
                time.sleep(0.5)
        else:
            logger.warning(f"No physical GPIO bound. Running in interactive simulation for {self.trigger_mode.upper()} mode.")
            prompt_key = "g=inserisci gettone" if self.trigger_mode == "slot" else "p=premi pulsante"
            logger.warning(f"Type 'p' (or 'g') + Enter to simulate trigger, 'q' to quit.")
            while self.running:
                try:
                    restore_terminal()
                    cmd = input(f"Command [{prompt_key}, q=quit]: ").strip().lower()
                    if cmd in ('p', 'g'):
                        self.on_button_press()
                    elif cmd == 'q':
                        break
                except (EOFError, KeyboardInterrupt):
                    break
                finally:
                    restore_terminal()

        restore_terminal()


if __name__ == "__main__":
    try:
        app = PhotoboothApp()
        app.run()
    finally:
        restore_terminal()
