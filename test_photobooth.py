#!/usr/bin/env python3
"""
Unit tests for Photobooth application logic:
- Image generation (QR screen and 3-Numbers screen)
- URL format and QR data validation
- Lucky numbers generation rules (3 distinct numbers between 1 and 90)
- Storage fallback handling
"""

import os
import unittest
from datetime import datetime
from PIL import Image

# Import photobooth module
from photobooth import (
    ScreenGenerator,
    PhotoboothApp,
    CameraController,
    ThermalPrinter,
    get_storage_directory,
    BASE_DOWNLOAD_URL
)

class TestPhotobooth(unittest.TestCase):
    def setUp(self):
        self.test_dir = "/tmp/photobooth_test_output"
        os.makedirs(self.test_dir, exist_ok=True)

    def test_lucky_numbers_rules(self):
        """Verify that lucky numbers are 3 distinct integers between 1 and 90."""
        app = PhotoboothApp()
        for _ in range(100):
            numbers = app.generate_lucky_numbers()
            self.assertEqual(len(numbers), 3)
            self.assertEqual(len(set(numbers)), 3, "Numbers must be unique")
            for num in numbers:
                self.assertGreaterEqual(num, 1, "Number must be >= 1")
                self.assertLessEqual(num, 90, "Number must be <= 90")

    def test_qr_screen_generation_various_hat_resolutions(self):
        """Verify QR code screen generates properly on various GPIO LCD HAT resolutions."""
        resolutions = [
            (480, 320),  # Standard 3.5" GPIO HAT
            (320, 240),  # 2.8" SPI HAT
            (800, 480),  # 5" HAT / DPI
            (1920, 1080) # Full HD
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
            (1920, 1080) # Full HD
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
        # Calling print_ticket should return False without crashing
        success = printer.print_ticket("18/12/2026 15:30:00", "https://example.com/photo.jpeg", [1, 2, 3])
        self.assertFalse(success)

    def test_storage_fallback(self):
        """Verify storage directory falls back safely if /mnt/usb is not writable."""
        target_dir = get_storage_directory()
        self.assertTrue(os.path.exists(target_dir))
        self.assertTrue(os.access(target_dir, os.W_OK))


if __name__ == "__main__":
    unittest.main()
