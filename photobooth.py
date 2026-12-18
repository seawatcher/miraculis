#!/usr/bin/env python3
"""
Raspberry Pi 4 Photobooth Script
Hardware:
  - Raspberry Pi 4
  - FNK0056B Sony IMX219 Camera Module
  - Pushbutton connected to GPIO 17 and GND
  - LCD display via Linux Framebuffer (fbi)
  - Optional: USB Thermal Printer (ESC/POS)

Workflow on Button Press:
  1. Capture photo from IMX219 camera and save to /mnt/usb/<timestamp>.jpeg
  2. Display the captured photo on LCD via fbi for 15 seconds
  3. Clear LCD screen
  4. Generate and display QR code (linking to download URL) on LCD for 15 seconds
     (Prints ticket if thermal printer is connected)
  5. Display 3 random numbers between 1 and 90 on LCD until the next button press
"""

import os
import sys
import time
import signal
import shutil
import random
import logging
import threading
import subprocess
from datetime import datetime
from pathlib import Path

# PIL & QR Code
try:
    from PIL import Image, ImageDraw, ImageFont
    import qrcode
except ImportError:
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
# Configuration
# ---------------------------------------------------------
BUTTON_PIN = int(os.environ.get("BUTTON_PIN", 17))   # BCM Pin 17 (Physical Pin 11), other lead to GND
USB_MOUNT_DIR = os.environ.get("USB_MOUNT_DIR", "/mnt/usb") # External USB mount point
LOCAL_FALLBACK_DIR = os.path.expanduser("~/photobooth_photos")
BASE_DOWNLOAD_URL = "https://www.federicogiangrandi.com/arcade"

# Durations in seconds
PHOTO_DISPLAY_SECONDS = 15
QR_DISPLAY_SECONDS = 15

# Framebuffer & Display Settings for GPIO LCD HAT
# Configured specifically for the GPIO LCD HAT on /dev/fb1
FB_DEVICE = os.environ.get("FB_DEVICE", "/dev/fb1")

def detect_screen_resolution(fb_dev):
    """Detects resolution from sysfs or defaults to standard 3.5" LCD HAT (480x320)."""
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
    # Common GPIO LCD HAT default resolution is 480x320
    return 480, 320

SCREEN_WIDTH, SCREEN_HEIGHT = detect_screen_resolution(FB_DEVICE)

# For secondary framebuffer (/dev/fb1), omit -T to avoid 'ioctl VT_ACTIVATE' error
TTY_CONSOLE = os.environ.get("TTY_CONSOLE", None if FB_DEVICE == "/dev/fb1" else "1")

# Cache directory for generated screen images
CACHE_DIR = "/tmp/photobooth_cache"

# Thermal Printer Configuration (Version 2)
ENABLE_THERMAL_PRINTER = True       # Automatically tries printer if connected
THERMAL_PRINTER_DEV = "/dev/usb/lp0" # Typical Linux USB printer device

# Logging Setup
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger("Photobooth")


# ---------------------------------------------------------
# Display Controller (using Linux Framebuffer fbi)
# ---------------------------------------------------------
class LCDDisplay:
    def __init__(self, fb_dev=FB_DEVICE, tty=TTY_CONSOLE):
        self.fb_dev = fb_dev
        self.tty = tty
        self.current_process = None

    def kill_fbi(self):
        """Terminates any running fbi instance."""
        if self.current_process and self.current_process.poll() is None:
            try:
                self.current_process.terminate()
                self.current_process.wait(timeout=1.0)
            except Exception:
                try:
                    self.current_process.kill()
                except Exception:
                    pass
            self.current_process = None

        # Ensure no orphan fbi processes remain
        subprocess.run(["pkill", "-9", "fbi"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def clear(self):
        """Clears the LCD screen completely."""
        self.kill_fbi()
        # Create a black frame if needed or write zeroes to framebuffer
        black_img_path = os.path.join(CACHE_DIR, "black.png")
        if not os.path.exists(black_img_path):
            img = Image.new("RGB", (SCREEN_WIDTH, SCREEN_HEIGHT), color=(0, 0, 0))
            img.save(black_img_path)
        self.show(black_img_path, blocking_seconds=0.2)
        self.kill_fbi()

    def show(self, image_path, blocking_seconds=None):
        """
        Displays an image using fbi.
        If blocking_seconds is provided, waits for that duration, then clears.
        If blocking_seconds is None, leaves the image on screen.
        """
        self.kill_fbi()

        if not os.path.exists(image_path):
            logger.error(f"Image not found: {image_path}")
            return

        cmd = [
            "fbi",
            "-d", self.fb_dev,
            "--noverbose",
            "-a",  # Auto-zoom / scale to fit display aspect ratio
            str(image_path)
        ]
        if self.tty is not None:
            cmd.insert(3, "-T")
            cmd.insert(4, str(self.tty))

        logger.info(f"Showing image: {image_path} (blocking={blocking_seconds}s)")

        try:
            self.current_process = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
        except FileNotFoundError:
            logger.warning("[SIMULATION] 'fbi' binary not found on this system. Simulating display.")
            if blocking_seconds:
                time.sleep(blocking_seconds)
            return

        if blocking_seconds and blocking_seconds > 0:
            time.sleep(blocking_seconds)
            self.kill_fbi()


# ---------------------------------------------------------
# Camera Controller (Sony IMX219 / FNK0056B)
# ---------------------------------------------------------
class CameraController:
    def __init__(self):
        self.capture_cmd = self._detect_camera_tool()
        logger.info(f"Using camera capture method: {self.capture_cmd}")

    def _detect_camera_tool(self):
        # rpicam-still is default on Raspberry Pi OS Bookworm
        if shutil.which("rpicam-still"):
            return "rpicam-still"
        # libcamera-still is default on Raspberry Pi OS Bullseye
        if shutil.which("libcamera-still"):
            return "libcamera-still"
        # Try python picamera2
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
            # Command arguments optimized for Sony IMX219
            # -t 1500 allows auto-exposure and auto-white-balance to converge
            cmd = [
                self.capture_cmd,
                "-t", "1500",
                "-o", str(output_path),
                "--width", "1920",
                "--height", "1080",
                "-n",                  # Do not show X11 preview window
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
            time.sleep(1.0) # AE/AWB warmup
            picam2.capture_file(str(output_path))
            picam2.stop()
            picam2.close()

        else:
            # Fallback mock for testing/development environments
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
    def __init__(self, width=SCREEN_WIDTH, height=SCREEN_HEIGHT):
        self.width = width
        self.height = height
        self._load_fonts()

    def _load_fonts(self):
        """Attempts to load high-quality TrueType fonts with adaptive scaling for small HAT displays."""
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
        """Creates an attractive LCD screen containing the QR code, adapted for GPIO LCD HATs."""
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

        # Responsive QR size (bounded by both width and height)
        qr_size = min(int(self.height * 0.50), int(self.width * 0.50))
        qr_img = qr_img.resize((qr_size, qr_size), Image.Resampling.NEAREST)

        qr_x = (self.width - qr_size) // 2
        qr_y = (self.height - qr_size) // 2
        padding = max(6, int(qr_size * 0.05))

        # Card container for QR code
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
        """
        Creates an arcade-style screen with 3 random numbers (1-90).
        This screen remains on display until the next button press.
        """
        img = Image.new("RGB", (self.width, self.height), color=(10, 14, 26))
        draw = ImageDraw.Draw(img)

        # Header Title
        title_text = "I TUOI NUMERI FORTUNATI"
        bbox_t = draw.textbbox((0, 0), title_text, font=self.font_title)
        w_t = bbox_t[2] - bbox_t[0]
        h_t = bbox_t[3] - bbox_t[1]
        title_y = max(6, int(self.height * 0.08))
        draw.text(((self.width - w_t) // 2, title_y),
                  title_text, font=self.font_title, fill=(255, 204, 0))

        # 3 Number Balls / Badges - scale to fit screen proportions
        ball_radius = int(min(self.height * 0.16, self.width * 0.13))
        gap = max(8, int(self.width * 0.04))
        total_balls_width = (ball_radius * 2 * 3) + (gap * 2)

        # Scale down if ball row is too wide for screen
        if total_balls_width > int(self.width * 0.90):
            avail_w = int(self.width * 0.88)
            ball_radius = max(14, (avail_w - (gap * 2)) // 6)
            total_balls_width = (ball_radius * 2 * 3) + (gap * 2)

        start_x = (self.width - total_balls_width) // 2 + ball_radius
        center_y = int(self.height * 0.50)

        # Arcade colors: Red, Blue, Green
        color_themes = [
            ((220, 50, 50), (255, 120, 120)),   # Coral Red
            ((30, 144, 255), (120, 200, 255)),  # Dodger Blue
            ((46, 185, 90), (120, 240, 160))    # Emerald Green
        ]

        ring_width = max(2, int(ball_radius * 0.08))
        for i, num in enumerate(numbers):
            cx = start_x + i * (ball_radius * 2 + gap)
            cy = center_y
            fill_col, glow_col = color_themes[i % len(color_themes)]

            # Outer ring
            draw.ellipse(
                [cx - ball_radius - ring_width, cy - ball_radius - ring_width,
                 cx + ball_radius + ring_width, cy + ball_radius + ring_width],
                outline=glow_col, width=ring_width
            )
            # Main circle
            draw.ellipse(
                [cx - ball_radius, cy - ball_radius, cx + ball_radius, cy + ball_radius],
                fill=fill_col
            )
            # Inner highlight
            draw.ellipse(
                [cx - ball_radius + 4, cy - ball_radius + 4,
                 cx + ball_radius - 4, cy + ball_radius - 4],
                outline=(255, 255, 255), width=1
            )

            # Number text inside circle
            num_str = f"{num:02d}" if num < 10 else str(num)
            bbox_n = draw.textbbox((0, 0), num_str, font=self.font_numbers)
            w_n = bbox_n[2] - bbox_n[0]
            h_n = bbox_n[3] - bbox_n[1]
            draw.text((cx - w_n // 2, cy - h_n // 2 - int(ball_radius * 0.1)),
                      num_str, font=self.font_numbers, fill=(255, 255, 255))

        # Footer Instruction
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
    """
    Handles printing receipt tickets on USB thermal printers (ESC/POS).
    Automatically skips if no thermal printer is detected.
    """
    def __init__(self, dev_path=THERMAL_PRINTER_DEV):
        self.dev_path = dev_path
        self.is_ready = self._check_printer()

    def _check_printer(self):
        if not ENABLE_THERMAL_PRINTER:
            return False
        if os.path.exists(self.dev_path):
            logger.info(f"Thermal printer detected at {self.dev_path}")
            return True
        return False

    def print_ticket(self, timestamp_str, download_url, numbers):
        if not self.is_ready:
            # Check if printer was plugged in recently
            if os.path.exists(self.dev_path):
                self.is_ready = True
            else:
                logger.info("Thermal printer not connected. Skipping print.")
                return False

        try:
            logger.info("Printing arcade photobooth ticket...")
            # Try python-escpos if installed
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
                # Direct raw write to device file as basic fallback
                with open(self.dev_path, "wb") as f:
                    ticket_raw = (
                        b"\x1b\x40" # Initialize
                        b"\x1b\x61\x01" # Center alignment
                        b"ARCADE PHOTOBOOTH\n"
                        b"--------------------------------\n"
                        + f"Data: {timestamp_str}\n\n".encode()
                        + b"NUMERI FORTUNATI:\n"
                        + f"  {numbers[0]}   {numbers[1]}   {numbers[2]}  \n\n".encode()
                        + f"Foto URL:\n{download_url}\n\n".encode()
                        + b"--------------------------------\n\n\n\n\x1d\x56\x00" # Cut paper
                    )
                    f.write(ticket_raw)
                logger.info("Ticket raw printed to /dev/usb/lp0.")
                return True
        except Exception as e:
            logger.warning(f"Failed to print ticket on thermal printer: {e}")
            return False


# ---------------------------------------------------------
# Storage Manager
# ---------------------------------------------------------
def get_storage_directory():
    """
    Determines save directory. Prefers USB mount point /mnt/usb.
    Falls back to local folder if USB is not mounted or not writable.
    """
    if os.path.exists(USB_MOUNT_DIR) and os.access(USB_MOUNT_DIR, os.W_OK):
        # Check if it is a mounted filesystem or writable directory
        return USB_MOUNT_DIR

    logger.warning(f"USB storage '{USB_MOUNT_DIR}' not writable. Using fallback '{LOCAL_FALLBACK_DIR}'")
    os.makedirs(LOCAL_FALLBACK_DIR, exist_ok=True)
    return LOCAL_FALLBACK_DIR


# ---------------------------------------------------------
# Main Photobooth Application
# ---------------------------------------------------------
class PhotoboothApp:
    def __init__(self):
        os.makedirs(CACHE_DIR, exist_ok=True)
        self.display = LCDDisplay()
        self.camera = CameraController()
        self.screen_gen = ScreenGenerator()
        self.printer = ThermalPrinter()
        self.is_busy = False
        self.lock = threading.Lock()
        self.running = True

        # Signal handlers for clean exit
        signal.signal(signal.SIGINT, self._handle_exit)
        signal.signal(signal.SIGTERM, self._handle_exit)

    def _handle_exit(self, signum, frame):
        logger.info("Shutdown signal received. Cleaning up...")
        self.running = False
        self.display.kill_fbi()
        sys.exit(0)

    def generate_lucky_numbers(self):
        """Draws 3 unique random numbers between 1 and 90."""
        return sorted(random.sample(range(1, 91), 3))

    def on_button_press(self):
        """Callback triggered when the pushbutton is pressed."""
        if not self.lock.acquire(blocking=False):
            logger.info("Button pressed, but photobooth is currently busy. Ignoring press.")
            return

        try:
            self.is_busy = True
            logger.info(">>> STARTING PHOTOBOOTH CYCLE <<<")

            # Timestamp for filenames and URLs
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"{timestamp}.jpeg"
            storage_dir = get_storage_directory()
            photo_path = os.path.join(storage_dir, filename)

            # URL for downloading photo
            download_url = f"{BASE_DOWNLOAD_URL}/{filename}"

            # Step 1: Capture Photo
            logger.info("Step 1: Capturing photo...")
            self.camera.capture(photo_path)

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

            # Generate 3 lucky numbers (1 to 90)
            lucky_numbers = self.generate_lucky_numbers()

            # Version 2 Thermal Printer trigger (concurrent with QR display)
            threading.Thread(
                target=self.printer.print_ticket,
                args=(datetime.now().strftime("%d/%m/%Y %H:%M:%S"), download_url, lucky_numbers),
                daemon=True
            ).start()

            # Display QR Code for 15 seconds
            self.display.show(qr_screen_path, blocking_seconds=QR_DISPLAY_SECONDS)

            # Step 5: Show 3 random numbers (1-90) and keep until next button press
            logger.info(f"Step 5: Showing lucky numbers {lucky_numbers} until next button press...")
            numbers_screen_path = os.path.join(CACHE_DIR, f"numbers_{timestamp}.png")
            self.screen_gen.generate_numbers_screen(lucky_numbers, numbers_screen_path)
            # Show without blocking (persistent display)
            self.display.show(numbers_screen_path, blocking_seconds=None)

            logger.info(">>> PHOTOBOOTH CYCLE FINISHED. WAITING FOR NEXT PRESS <<<")

        except Exception as e:
            logger.exception(f"Error during photobooth cycle: {e}")
        finally:
            self.is_busy = False
            self.lock.release()

    def run(self):
        """Starts the main application loop."""
        logger.info(f"Initializing LCD screen with initial lucky numbers...")
        # Show an initial standby lucky numbers screen
        initial_numbers = self.generate_lucky_numbers()
        initial_screen = os.path.join(CACHE_DIR, "standby_numbers.png")
        self.screen_gen.generate_numbers_screen(initial_numbers, initial_screen)
        self.display.show(initial_screen, blocking_seconds=None)

        if GPIO_AVAILABLE:
            logger.info(f"Setting up pushbutton on GPIO pin {BUTTON_PIN} (internal pull-up enabled)...")
            # Button between GPIO 17 and GND -> pull_up=True, active LOW
            btn = Button(BUTTON_PIN, pull_up=True, bounce_time=0.2)
            btn.when_pressed = self.on_button_press
            logger.info("Photobooth is RUNNING. Press the button on GPIO 17 to start!")

            while self.running:
                time.sleep(0.5)
        else:
            logger.warning("Simulated interactive mode. Type 'p' + Enter to simulate button press, 'q' to quit.")
            while self.running:
                try:
                    cmd = input("Command [p=press button, q=quit]: ").strip().lower()
                    if cmd == 'p':
                        self.on_button_press()
                    elif cmd == 'q':
                        break
                except (EOFError, KeyboardInterrupt):
                    break


if __name__ == "__main__":
    app = PhotoboothApp()
    app.run()
