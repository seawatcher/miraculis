#!/usr/bin/env bash
set -e

echo "=========================================================="
echo "  Raspberry Pi 4 Photobooth Installation & Setup Script   "
echo "=========================================================="

if [ "$EUID" -ne 0 ]; then
  echo "[-] Please run this script with sudo: sudo ./setup.sh"
  exit 1
fi

CURRENT_USER=${SUDO_USER:-$USER}
echo "[+] Installing system packages for user: $CURRENT_USER"

# Update package lists
apt-get update

# Install required system packages
# fbi: framebuffer image viewer
# mpg123: audio player for arcade sounds (coin, countdown, photo)
# libcamera-apps / rpicam-apps: for FNK0056B IMX219 camera
# fonts-dejavu: TrueType fonts for Pillow graphics
apt-get install -y \
    fbi \
    mpg123 \
    alsa-utils \
    python3 \
    python3-pip \
    python3-pil \
    python3-numpy \
    python3-gpiozero \
    fonts-dejavu-core \
    libjpeg-dev \
    zlib1g-dev

# Install camera tools (Bookworm uses rpicam-apps, Bullseye uses libcamera-apps)
if apt-cache show rpicam-apps >/dev/null 2>&1; then
    apt-get install -y rpicam-apps
elif apt-cache show libcamera-apps >/dev/null 2>&1; then
    apt-get install -y libcamera-apps
fi

# Try installing python3-picamera2 if available
apt-get install -y python3-picamera2 || true

# Install Python packages
echo "[+] Installing Python dependencies..."
pip3 install -r requirements.txt --break-system-packages 2>/dev/null || pip3 install -r requirements.txt



# Grant user permissions for framebuffer, tty, camera and thermal printer
echo "[+] Adding $CURRENT_USER to video, tty, audio, and dialout/lp groups..."
usermod -a -G video,tty,audio,dialout,lp "$CURRENT_USER" || true

# Ensure framebuffer devices (/dev/fb0, /dev/fb1 for GPIO LCD HAT) and /dev/tty1 are accessible
chmod 666 /dev/fb0 /dev/fb1 2>/dev/null || true

# Force audio output to 3.5mm jack and set volume to 100%
echo "[+] Configuring audio output to 3.5mm jack..."
amixer cset numid=3 1 2>/dev/null || true
amixer -c Headphones set Headphone 100% unmute 2>/dev/null || true

echo "=========================================================="
echo "[+] Installation complete!"
echo "    - Pushbutton wired to GPIO 17 (Pin 11) and GND (Pin 9 or 14)"
echo "    - Camera FNK0056B connected via CSI ribbon cable"
echo "    - To test now: python3 photobooth.py"
echo "    - To enable auto-start on boot: sudo cp photobooth.service /etc/systemd/system/ && sudo systemctl enable --now photobooth.service"
echo "=========================================================="
