#!/usr/bin/env python3
"""
Raspberry Pi 4 Photobooth Script
Hardware:
  - Raspberry Pi 4
  - FNK0056B Sony IMX219 Camera Module
  - Pushbutton connected to GPIO (default: Pin 13 / GPIO 27, or Pin 11 / GPIO 17 if touch disabled) and GND
  - Display: LCD HAT (/dev/fb1 or /dev/fb0) or HDMI (/dev/fb0)
  - Touchscreen trigger (tap screen on LCD HAT to take a photo)
  - Optional: USB Thermal Printer (ESC/POS)

Workflow on Button Press / Screen Tap:
  1. Capture photo from IMX219 camera and save to /mnt/usb/<timestamp>.jpeg
     (Also copies to /home/pi/photobooth for easy access)
  2. Display the captured photo on LCD via fbi for 15 seconds
  3. Clear LCD screen
  4. Generate and display QR code (linking to download URL) on LCD for 15 seconds
     (Prints ticket if thermal printer is connected)
  5. Display 3 random numbers between 1 and 90 on LCD until the next button press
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
# BCM Pin to Physical Pin mapping on 40-pin header
GPIO_PIN_MAP = {
    17: 11,  # Note: often claimed by LCD HAT Touch IRQ (TP_IRQ)
    27: 13,  # Recommended: adjacent to Pin 14 GND!
    22: 15,
    23: 16,
    24: 18,
    25: 22,  # Note: often used for LCD Data/Command
    26: 37,
    5:  29,
    6:  31,
    13: 33,
    19: 35,
    16: 36,
    20: 38,
    21: 40
}

BUTTON_PIN = int(os.environ.get("BUTTON_PIN", 17))
USB_MOUNT_DIR = os.environ.get("USB_MOUNT_DIR", "/mnt/usb")

# Local storage directories
if os.path.exists("/home/pi"):
    LOCAL_STORAGE_DIR = "/home/pi/photobooth"
else:
    LOCAL_STORAGE_DIR = os.path.expanduser("~/photobooth")

BASE_DOWNLOAD_URL = "https://www.federicogiangrandi.com/arcade"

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
# Display Selection & Resolution Detection
# ---------------------------------------------------------
def select_display_device():
    """
    Prompts the user to choose between LCD HAT (/dev/fb1 or /dev/fb0) and HDMI (/dev/fb0).
    In non-interactive environments (or if Enter is pressed), defaults to auto-detected LCD HAT.
    """
    env_device = os.environ.get("FB_DEVICE")
    if env_device:
        logger.info(f"Using display device from environment variable: {env_device}")
        return env_device

    if "--hdmi" in sys.argv:
        return "/dev/fb0"
    if "--hat" in sys.argv or "--lcd" in sys.argv:
        return "/dev/fb1" if os.path.exists("/dev/fb1") else "/dev/fb0"

    # Default logic: if fb1 exists, HAT is fb1; if only fb0 exists with 480x320/320x240, HAT is fb0
    default_dev = "/dev/fb1" if os.path.exists("/dev/fb1") else "/dev/fb0"

    if not sys.stdin.isatty():
        logger.info(f"Non-interactive session detected. Defaulting to: {default_dev}")
        return default_dev

    restore_terminal()
    print("\n" + "=" * 54)
    print("           RASPBERRY PI 4 PHOTOBOOTH              ")
    print("=" * 54)
    print("Seleziona il tipo di schermo collegato:")
    print(f"  [1] LCD HAT (GPIO) -> {default_dev}  [DEFAULT]")
    print("  [2] Monitor HDMI   -> /dev/fb0")
    print("=" * 54)

    try:
        choice = input("Scelta [1/2, Invio per default 1]: ").strip()
        if choice == "2":
            print("[+] Selezionato: Monitor HDMI (/dev/fb0)\n")
            return "/dev/fb0"
        else:
            print(f"[+] Selezionato: LCD HAT ({default_dev})\n")
            return default_dev
    except (EOFError, KeyboardInterrupt):
        print(f"\n[+] Default: LCD HAT ({default_dev})\n")
        return default_dev
    finally:
        restore_terminal()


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
                logger.info(f"Detected native resolution for {fb_dev}: {w}x{h}")
                return int(w), int(h)
    except Exception:
        pass

    if fb_dev == "/dev/fb0":
        return 1920, 1080
    return 480, 320


def get_tty_console(fb_dev):
    """Returns TTY console number for HDMI, or None for GPIO HATs to prevent VT ioctl errors."""
    if fb_dev == "/dev/fb0":
        # Check if fb0 is actually an LCD HAT (resolution 480x320)
        w, h = detect_screen_resolution(fb_dev)
        if w <= 800:
            return None  # LCD HAT on fb0 doesn't need VT console
        return os.environ.get("TTY_CONSOLE", "1")
    return None


# ---------------------------------------------------------
# Lucky Numbers Generator (1 - 90)
# ---------------------------------------------------------
def generate_lucky_numbers():
    """Draws 3 unique random numbers between 1 and 90."""
    return sorted(random.sample(range(1, 91), 3))


# ---------------------------------------------------------
# Display Controller (Linux Framebuffer fbi)
# ---------------------------------------------------------
class LCDDisplay:
    def __init__(self, fb_dev="/dev/fb1", tty=None):
        self.fb_dev = fb_dev
        self.tty = tty
        self.current_process = None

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
        black_img_path = os.path.join(CACHE_DIR, "black.png")
        if not os.path.exists(black_img_path):
            img = Image.new("RGB", (480, 320), color=(0, 0, 0))
            img.save(black_img_path)
        self.show(black_img_path, blocking_seconds=0.2)
        self.kill_fbi()

    def show(self, image_path, blocking_seconds=None):
        """
        Displays an image using fbi.
        If blocking_seconds is provided, waits for that duration, then clears.
        """
        self.kill_fbi()

        if not os.path.exists(image_path):
            logger.error(f"Image not found: {image_path}")
            return

        cmd = [
            "fbi",
            "-d", self.fb_dev,
            "--noverbose",
            "-a",
            str(image_path)
        ]
        if self.tty is not None:
            cmd.insert(3, "-T")
            cmd.insert(4, str(self.tty))

        logger.info(f"Showing image: {image_path} on {self.fb_dev} (blocking={blocking_seconds}s)")

        try:
            self.current_process = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
        except FileNotFoundError:
            logger.warning("[SIMULATION] 'fbi' binary not found on this system. Simulating display.")
            if blocking_seconds and blocking_seconds > 0:
                logger.info(f"[SIMULATION] Image displayed for {blocking_seconds}s...")
                try:
                    time.sleep(blocking_seconds)
                except KeyboardInterrupt:
                    pass
            return

        if blocking_seconds and blocking_seconds > 0:
            try:
                time.sleep(blocking_seconds)
            except KeyboardInterrupt:
                pass
            self.kill_fbi()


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
    def __init__(self, width=480, height=320):
        self.width = width
        self.height = height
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

        # 1. Generate QR Code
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

        # 2. Header Title
        header_text = "SCANSIONA IL QR CODE"
        bbox_h = draw.textbbox((0, 0), header_text, font=self.font_title)
        w_h = bbox_h[2] - bbox_h[0]
        h_h = bbox_h[3] - bbox_h[1]
        header_y = max(4, qr_y - padding - h_h - int(self.height * 0.03))
        draw.text(((self.width - w_h) // 2, header_y),
                  header_text, font=self.font_title, fill=(255, 215, 0))

        # 3. Footer URL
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

        # Header Title
        title_text = "I TUOI NUMERI FORTUNATI"
        bbox_t = draw.textbbox((0, 0), title_text, font=self.font_title)
        w_t = bbox_t[2] - bbox_t[0]
        title_y = max(6, int(self.height * 0.08))
        draw.text(((self.width - w_t) // 2, title_y),
                  title_text, font=self.font_title, fill=(255, 204, 0))

        # 3 Number Balls / Badges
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

        # Footer Instruction
        footer_text = "PREMI IL PULSANTE O TOCCA LO SCHERMO"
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
# Storage Manager (USB /mnt/usb + Local /home/pi/photobooth)
# ---------------------------------------------------------
def save_captured_photo(camera, filename):
    """
    Saves photo locally to /home/pi/photobooth and copies to /mnt/usb if mounted.
    Creates convenience alias /home/pi/photoboot so files are always found.
    Returns the path of the saved photo for display.
    """
    os.makedirs(LOCAL_STORAGE_DIR, exist_ok=True)
    try:
        os.chmod(LOCAL_STORAGE_DIR, 0o777)
    except Exception:
        pass

    # Ensure /home/pi/photoboot alias exists
    if os.path.exists("/home/pi"):
        alias_dir = "/home/pi/photoboot"
        if not os.path.exists(alias_dir):
            try:
                os.symlink(LOCAL_STORAGE_DIR, alias_dir)
            except Exception:
                try:
                    os.makedirs(alias_dir, exist_ok=True)
                    os.chmod(alias_dir, 0o777)
                except Exception:
                    pass

    local_path = os.path.join(LOCAL_STORAGE_DIR, filename)
    camera.capture(local_path)
    try:
        os.chmod(local_path, 0o666)
    except Exception:
        pass

    # Copy to USB if /mnt/usb is mounted and writable
    if os.path.exists(USB_MOUNT_DIR) and os.access(USB_MOUNT_DIR, os.W_OK):
        usb_path = os.path.join(USB_MOUNT_DIR, filename)
        try:
            shutil.copy2(local_path, usb_path)
            try:
                os.chmod(usb_path, 0o666)
            except Exception:
                pass
            logger.info(f"[+] Photo copied to external USB: {usb_path}")
        except Exception as e:
            logger.warning(f"Could not copy to USB {USB_MOUNT_DIR}: {e}")
    else:
        logger.warning(f"USB drive '{USB_MOUNT_DIR}' not mounted/writable. Saved locally: {local_path}")

    return local_path


# ---------------------------------------------------------
# Safe Pushbutton Initializer (Collision Recovery)
# ---------------------------------------------------------
def setup_button_safe(callback, preferred_pin=BUTTON_PIN):
    """
    Initializes Button on preferred_pin. If preferred_pin is busy (e.g. GPIO 17
    locked by the LCD HAT touch driver TP_IRQ), gracefully tries candidate pins
    (GPIO 27, 22, 23, 26) without crashing the application.
    """
    if not GPIO_AVAILABLE:
        return None, None

    candidate_pins = [preferred_pin, 27, 22, 23, 26, 5, 6]
    seen = set()
    candidate_pins = [x for x in candidate_pins if not (x in seen or seen.add(x))]

    for pin in candidate_pins:
        phys_pin = GPIO_PIN_MAP.get(pin, "N/A")
        try:
            btn = Button(pin, pull_up=True, bounce_time=0.2)
            btn.when_pressed = callback
            logger.info(f"[+] Pushbutton successfully bound to GPIO {pin} (Physical Pin {phys_pin})")

            if pin != preferred_pin:
                print("\n" + "!" * 64)
                print(f"[AVVISO HARDWARE] Il pin GPIO {preferred_pin} (Pin 11) è OCCUPATO dal Touch dell'LCD HAT!")
                print(f"[+] Il pulsante è stato configurato automaticamente su: GPIO {pin} (PIN FISICO {phys_pin})")
                print(f"[+] Collega il pulsante tra il PIN FISICO {phys_pin} e il PIN FISICO 14 (GND)!")
                print("!" * 64 + "\n")
            return btn, pin
        except Exception as e:
            err_msg = str(e)
            if "busy" in err_msg.lower() and pin == 17:
                print("\n" + "=" * 64)
                print("[INFO] GPIO 17 (Pin fisico 11) è OCCUPATO dal driver Touch dell'LCD HAT (TP_IRQ).")
                print("Tentativo automatico su pin libero: GPIO 27 (Pin fisico 13)...")
                print("=" * 64)
            else:
                logger.warning(f"Could not claim GPIO {pin}: {err_msg}")
            continue

    logger.error("Could not claim any physical GPIO pin. Pushbutton disabled, touch/simulation active.")
    return None, None


# ---------------------------------------------------------
# Touchscreen Tap Listener
# ---------------------------------------------------------
class TouchscreenListener(threading.Thread):
    """
    Listens for touchscreen tap events on /dev/input/event*
    Allows tapping the LCD HAT screen to trigger the photobooth.
    """
    def __init__(self, callback):
        super().__init__(daemon=True)
        self.callback = callback
        self.running = True
        self.touch_device = self._detect_touch_device()

    def _detect_touch_device(self):
        # Look for touchscreen in /dev/input/event*
        for dev_path in sorted(glob.glob("/dev/input/event*")):
            try:
                base_name = os.path.basename(dev_path)
                name_file = f"/sys/class/input/{base_name}/device/name"
                if os.path.exists(name_file):
                    with open(name_file, "r") as f:
                        dev_name = f.read().strip().lower()
                        if any(kw in dev_name for kw in ["touch", "ts", "ads7846", "xpt2046"]):
                            logger.info(f"Detected touchscreen input device: {dev_path} ({dev_name})")
                            return dev_path
            except Exception:
                pass
        return None

    def run(self):
        if not self.touch_device:
            return
        logger.info(f"Touchscreen tap trigger active on {self.touch_device}. Tap the screen to take a photo!")
        try:
            with open(self.touch_device, "rb") as fd:
                while self.running:
                    data = fd.read(24) # Standard Linux input_event
                    if not data or len(data) < 24:
                        time.sleep(0.05)
                        continue
                    # Debounce and trigger
                    self.callback()
                    time.sleep(1.5)
        except Exception as e:
            logger.debug(f"Touchscreen listener stopped: {e}")


# ---------------------------------------------------------
# Main Photobooth Application
# ---------------------------------------------------------
class PhotoboothApp:
    def __init__(self, fb_dev=None):
        os.makedirs(CACHE_DIR, exist_ok=True)

        self.fb_dev = fb_dev if fb_dev else select_display_device()
        self.width, self.height = detect_screen_resolution(self.fb_dev)
        self.tty = get_tty_console(self.fb_dev)

        logger.info(f"Initialized Display: {self.fb_dev} (Resolution: {self.width}x{self.height}, TTY: {self.tty})")

        self.display = LCDDisplay(fb_dev=self.fb_dev, tty=self.tty)
        self.camera = CameraController()
        self.screen_gen = ScreenGenerator(width=self.width, height=self.height)
        self.printer = ThermalPrinter()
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
        self.display.kill_fbi()
        restore_terminal()
        sys.exit(0)

    def generate_lucky_numbers(self):
        return generate_lucky_numbers()

    def on_button_press(self):
        """Callback triggered when the pushbutton is pressed or screen is tapped."""
        if not self.lock.acquire(blocking=False):
            logger.info("Trigger received, but photobooth is currently busy. Ignoring press.")
            return

        try:
            self.is_busy = True
            logger.info(">>> STARTING PHOTOBOOTH CYCLE <<<")

            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"{timestamp}.jpeg"
            download_url = f"{BASE_DOWNLOAD_URL}/{filename}"

            # Step 1: Capture Photo to Local and USB
            logger.info("Step 1: Capturing photo...")
            photo_path = save_captured_photo(self.camera, filename)

            # Step 2: Show photo on LCD through fbi for 15 seconds
            logger.info(f"Step 2: Displaying photo for {PHOTO_DISPLAY_SECONDS} seconds...")
            self.display.show(photo_path, blocking_seconds=PHOTO_DISPLAY_SECONDS)

            # Step 3: Photo disappears from LCD
            logger.info("Step 3: Removing photo from LCD screen...")
            self.display.clear()

            # Step 4: Create QR-code and show on LCD for 15 seconds
            logger.info(f"Step 4: Generating and showing QR code for {QR_DISPLAY_SECONDS} seconds...")
            qr_screen_path = os.path.join(CACHE_DIR, f"qr_{timestamp}.png")
            self.screen_gen.generate_qr_screen(download_url, qr_screen_path)

            lucky_numbers = self.generate_lucky_numbers()

            # Version 2 Thermal Printer trigger (concurrent with QR display)
            threading.Thread(
                target=self.printer.print_ticket,
                args=(datetime.now().strftime("%d/%m/%Y %H:%M:%S"), download_url, lucky_numbers),
                daemon=True
            ).start()

            self.display.show(qr_screen_path, blocking_seconds=QR_DISPLAY_SECONDS)

            # Step 5: Show 3 random numbers (1-90) and keep until next button press
            logger.info(f"Step 5: Showing lucky numbers {lucky_numbers} until next button press...")
            numbers_screen_path = os.path.join(CACHE_DIR, f"numbers_{timestamp}.png")
            self.screen_gen.generate_numbers_screen(lucky_numbers, numbers_screen_path)
            self.display.show(numbers_screen_path, blocking_seconds=None)

            logger.info(">>> PHOTOBOOTH CYCLE FINISHED. WAITING FOR NEXT PRESS <<<")

        except Exception as e:
            logger.exception(f"Error during photobooth cycle: {e}")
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

        # 1. Setup Touchscreen Trigger (if present)
        touch_listener = TouchscreenListener(self.on_button_press)
        touch_listener.start()

        # 2. Setup Physical Pushbutton safely
        self.button, self.active_pin = setup_button_safe(self.on_button_press, preferred_pin=BUTTON_PIN)

        if self.button:
            phys_pin = GPIO_PIN_MAP.get(self.active_pin, "N/A")
            logger.info(f"Photobooth is RUNNING. Press the button on GPIO {self.active_pin} (Physical Pin {phys_pin}) or TAP the screen to start!")
            while self.running:
                time.sleep(0.5)
        else:
            logger.warning("No physical GPIO button bound. Running with Touchscreen / Interactive Simulation.")
            logger.warning("Type 'p' + Enter to simulate button press, 'q' to quit.")
            while self.running:
                try:
                    restore_terminal()
                    cmd = input("Command [p=press button, q=quit]: ").strip().lower()
                    if cmd == 'p':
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
