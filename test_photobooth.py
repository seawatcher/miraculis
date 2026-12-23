#!/usr/bin/env python3
"""
Unit tests for Photobooth application logic:
- Image generation (QR screen and 3-Numbers screen across multiple resolutions)
- Lucky numbers generation rules (3 distinct numbers between 1 and 90)
- Display device selection (LCD HAT vs HDMI)
- Storage fallback handling
- Terminal state safety
"""

import os
import sys
import unittest
from datetime import datetime
from PIL import Image

# Import photobooth module
from photobooth import (
    ScreenGenerator,
    generate_lucky_numbers,
    get_random_image,
    CameraController,
    AudioController,
    ThermalPrinter,
    save_captured_photo,
    is_usb_available,
    FALLBACK_DIR,
    select_display_device,
    select_trigger_mode,
    detect_screen_resolution,
    BASE_DOWNLOAD_URL,
    restore_terminal
)

# Ensure terminal echo is restored
restore_terminal()


class TestPhotobooth(unittest.TestCase):
    def setUp(self):
        self.test_dir = "/tmp/photobooth_test_output"
        os.makedirs(self.test_dir, exist_ok=True)
        restore_terminal()

    def tearDown(self):
        restore_terminal()

    def test_lucky_numbers_rules(self):
        """Verify that lucky numbers are 3 distinct integers between 1 and 90."""
        for _ in range(100):
            numbers = generate_lucky_numbers()
            self.assertEqual(len(numbers), 3)
            self.assertEqual(len(set(numbers)), 3, "Numbers must be unique")
            for num in numbers:
                self.assertGreaterEqual(num, 1, "Number must be >= 1")
                self.assertLessEqual(num, 90, "Number must be <= 90")

    def test_display_device_selection_flags_and_env(self):
        """Verify that display selection honors env variables and arguments."""
        # Test environment variable override
        old_env = os.environ.get("FB_DEVICE")
        try:
            os.environ["FB_DEVICE"] = "/dev/fb0"
            self.assertEqual(select_display_device(), "/dev/fb0")

            os.environ["FB_DEVICE"] = "/dev/fb1"
            self.assertEqual(select_display_device(), "/dev/fb1")
        finally:
            if old_env is not None:
                os.environ["FB_DEVICE"] = old_env
            else:
                os.environ.pop("FB_DEVICE", None)

    def test_trigger_mode_selection(self):
        """Verify that trigger mode honors env variables and arguments."""
        old_env = os.environ.get("TRIGGER_MODE")
        try:
            os.environ["TRIGGER_MODE"] = "slot"
            self.assertEqual(select_trigger_mode(), "slot")

            os.environ["TRIGGER_MODE"] = "button"
            self.assertEqual(select_trigger_mode(), "button")
        finally:
            if old_env is not None:
                os.environ["TRIGGER_MODE"] = old_env
            else:
                os.environ.pop("TRIGGER_MODE", None)

    def test_screen_resolution_defaults(self):
        """Verify resolution detection and fallback handling."""
        # Non-existent device should return fallback defaults (1280, 720)
        w_dummy, h_dummy = detect_screen_resolution("/dev/fb99")
        self.assertEqual((w_dummy, h_dummy), (1280, 720))

        # Real or simulated devices should return valid positive dimensions
        w0, h0 = detect_screen_resolution("/dev/fb0")
        self.assertGreater(w0, 0)
        self.assertGreater(h0, 0)

        w1, h1 = detect_screen_resolution("/dev/fb1")
        self.assertGreater(w1, 0)
        self.assertGreater(h1, 0)

    def test_directfb_byte_packing(self):
        """Verify that direct framebuffer byte packing creates valid 16-bit and 32-bit buffers."""
        from photobooth import convert_image_to_fb_bytes
        img = Image.new("RGB", (100, 100), color=(255, 0, 0))
        b16 = convert_image_to_fb_bytes(img, 100, 100, bpp=16)
        self.assertEqual(len(b16), 100 * 100 * 2)

        b32 = convert_image_to_fb_bytes(img, 100, 100, bpp=32)
        self.assertEqual(len(b32), 100 * 100 * 4)

    def test_qr_screen_generation_various_hat_resolutions(self):
        """Verify QR code screen generates properly on various GPIO LCD HAT resolutions."""
        resolutions = [
            (480, 320),  # Standard 3.5" GPIO HAT
            (320, 240),  # 2.8" SPI HAT
            (800, 480),  # 5" HAT / DPI
            (1920, 1080) # Full HD HDMI
        ]
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"{timestamp}.jpeg"
        url = f"{BASE_DOWNLOAD_URL}/{filename}"

        for w, h in resolutions:
            generator = ScreenGenerator(width=w, height=h)
            out_file = os.path.join(self.test_dir, f"test_qr_{w}x{h}.png")
            result = generator.generate_qr_screen(url, out_file)

            self.assertTrue(os.path.exists(result))
            self.assertGreater(os.path.getsize(result), 500)
            with Image.open(result) as img:
                self.assertEqual(img.size, (w, h))

    def test_numbers_screen_generation_various_hat_resolutions(self):
        """Verify 3 numbers screen generates properly on various GPIO LCD HAT resolutions."""
        resolutions = [
            (480, 320),  # Standard 3.5" GPIO HAT
            (320, 240),  # 2.8" SPI HAT
            (800, 480),  # 5" HAT
            (1920, 1080) # Full HD HDMI
        ]
        numbers = [7, 42, 89]

        for w, h in resolutions:
            generator = ScreenGenerator(width=w, height=h)
            out_file = os.path.join(self.test_dir, f"test_numbers_{w}x{h}.png")
            result = generator.generate_numbers_screen(numbers, out_file)

            self.assertTrue(os.path.exists(result))
            self.assertGreater(os.path.getsize(result), 500)
            with Image.open(result) as img:
                self.assertEqual(img.size, (w, h))

    def test_camera_mock_capture(self):
        """Verify camera capture in development/mock mode creates a valid JPEG."""
        cam = CameraController()
        out_file = os.path.join(self.test_dir, "test_capture.jpeg")
        cam.capture(out_file)

        self.assertTrue(os.path.exists(out_file))
        self.assertGreater(os.path.getsize(out_file), 1000)
        with Image.open(out_file) as img:
            self.assertEqual(img.format, "JPEG")

    def test_thermal_printer_graceful_fallback(self):
        """Verify thermal printer gracefully handles missing hardware without throwing."""
        printer = ThermalPrinter(dev_path="/tmp/non_existent_printer_device")
        self.assertFalse(printer.is_ready)
        success = printer.print_ticket("18/12/2026 15:30:00", "https://example.com/photo.jpeg", [1, 2, 3])
        self.assertFalse(success)

    def test_storage_save_captured_photo(self):
        """Verify save_captured_photo saves to USB when available or /home/pi/photoboot on fallback."""
        cam = CameraController()
        filename = f"test_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jpeg"
        saved_path = save_captured_photo(cam, filename)

        self.assertTrue(os.path.exists(saved_path))
        self.assertTrue(saved_path.endswith(filename))
        self.assertGreater(os.path.getsize(saved_path), 500)
        with Image.open(saved_path) as img:
            self.assertEqual(img.format, "JPEG")

        # Verify that if USB is not available, saved_path is in FALLBACK_DIR (/home/pi/photoboot)
        if not is_usb_available():
            self.assertTrue(saved_path.startswith(FALLBACK_DIR))

    def test_ftp_uploader_ledger(self):
        """Verify ledger tracking and network availability logic."""
        from ftp_uploader import get_uploaded_ledger, mark_as_uploaded, is_network_available
        # Check network availability returns boolean
        net = is_network_available()
        self.assertIsInstance(net, bool)

        # Check ledger writing
        test_file = f"test_ledger_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jpeg"
        mark_as_uploaded(test_file)
        ledger = get_uploaded_ledger()
        self.assertIn(test_file, ledger)

    def test_audio_controller(self):
        """Verify that AudioController finds all 5 sounds, plays and stops without error."""
        audio = AudioController()
        self.assertTrue(audio.sound_dir.exists())

        # Verify all 5 sound files exist
        self.assertEqual(len(AudioController.SOUND_FILES), 5)
        for key, fname in AudioController.SOUND_FILES.items():
            fpath = audio.sound_dir / fname
            self.assertTrue(fpath.exists(), f"Missing sound file: {fpath}")

        # Test play and stop state transitions
        audio.play("coin")
        self.assertIsNotNone(audio.current_process)
        audio.stop()
        self.assertIsNone(audio.current_process)

        # Test looping audio (diabolik and lucky)
        audio.play("diabolik", loop=True)
        audio.play("lucky", loop=True)
        audio.stop()
        self.assertIsNone(audio.current_process)

    def test_get_random_image(self):
        """Verify that get_random_image selects an existing image from images/ directory."""
        img_path = get_random_image()
        self.assertIsNotNone(img_path)
        self.assertTrue(os.path.exists(img_path))
        self.assertTrue(any(img_path.lower().endswith(ext) for ext in [".jpg", ".jpeg", ".png", ".webp"]))


if __name__ == "__main__":
    try:
        unittest.main()
    finally:
        restore_terminal()
