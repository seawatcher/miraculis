#!/usr/bin/env python3
"""
FTP/FTPS Uploader and Offline Queue Manager for Raspberry Pi Photobooth
Handles automatic upload to https://www.federicogiangrandi.com/arcade
and manages synchronization when operating offline or with intermittent connectivity.
"""

import os
import sys
import glob
import time
import socket
import ftplib
import logging
from pathlib import Path

logger = logging.getLogger("FTP_Uploader")

# ---------------------------------------------------------
# Load Configuration from ftp_config.env or Environment
# ---------------------------------------------------------
SCRIPT_DIR = Path(__file__).resolve().parent
CONFIG_FILE = SCRIPT_DIR / "ftp_config.env"

def load_config():
    config = {
        "FTP_HOST": "federicogiangrandi.com",
        "FTP_USER": "miraculis@federicogiangrandi.com",
        "FTP_PASS": "^RXPZ2,Bh#0z",
        "FTP_SECURE": "true",
        "FTP_REMOTE_DIR": "/home/federicogiangran/public_html/miraculis"
    }
    # Load from ftp_config.env if present
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        config[k.strip()] = v.strip()
        except Exception as e:
            logger.warning(f"Could not read config file {CONFIG_FILE}: {e}")

    # Environment variables override config file
    for k in config:
        if k in os.environ:
            config[k] = os.environ[k]

    return config

CONFIG = load_config()

# ---------------------------------------------------------
# Storage & Ledger Paths
# ---------------------------------------------------------
USB_DIR = os.environ.get("USB_MOUNT_DIR", "/mnt/usb")
LOCAL_DIR = "/home/pi/photoboot" if os.path.exists("/home/pi") else os.path.expanduser("~/photoboot")

if os.path.exists("/home/pi"):
    LEDGER_FILE = "/home/pi/.photobooth_uploaded_ledger.txt"
else:
    LEDGER_FILE = os.path.expanduser("~/.photobooth_uploaded_ledger.txt")


def is_network_available(host="8.8.8.8", port=53, timeout=3):
    """Checks if network is reachable via a quick socket check."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect((host, port))
        return True
    except Exception:
        try:
            # Fallback check resolving domain
            socket.gethostbyname(CONFIG["FTP_HOST"])
            return True
        except Exception:
            return False


def get_uploaded_ledger():
    """Returns set of filenames that have already been uploaded."""
    if not os.path.exists(LEDGER_FILE):
        return set()
    try:
        with open(LEDGER_FILE, "r") as f:
            return {line.strip() for line in f if line.strip()}
    except Exception:
        return set()


def mark_as_uploaded(filename):
    """Records filename in the persistent ledger."""
    try:
        with open(LEDGER_FILE, "a") as f:
            f.write(f"{filename}\n")
    except Exception as e:
        logger.warning(f"Could not update upload ledger: {e}")


def connect_ftp():
    """Establishes an FTPS (or FTP) connection to the server."""
    host = CONFIG["FTP_HOST"]
    user = CONFIG["FTP_USER"]
    pwd = CONFIG["FTP_PASS"]
    use_tls = CONFIG.get("FTP_SECURE", "true").lower() in ("true", "1", "yes")

    if use_tls:
        try:
            ftps = ftplib.FTP_TLS(host, timeout=15)
            ftps.login(user, pwd)
            ftps.prot_p() # Protect data channel
            logger.debug(f"Connected via FTPS (TLS) to {host}")
            return ftps
        except Exception as e:
            logger.debug(f"FTPS connection failed ({e}), trying standard FTP fallback...")

    # Standard FTP fallback
    ftp = ftplib.FTP(host, timeout=15)
    ftp.login(user, pwd)
    logger.debug(f"Connected via standard FTP to {host}")
    return ftp


def upload_single_file(file_path):
    """
    Uploads a single photo file to the FTP server.
    Returns True on success, False on failure.
    """
    if not os.path.exists(file_path):
        logger.error(f"Cannot upload missing file: {file_path}")
        return False

    filename = os.path.basename(file_path)

    # Check ledger
    if filename in get_uploaded_ledger():
        logger.debug(f"File {filename} is already marked as uploaded.")
        return True

    ftp = None
    try:
        logger.info(f"[FTP] Starting upload for: {filename}...")
        ftp = connect_ftp()

        remote_dir = CONFIG.get("FTP_REMOTE_DIR", "").strip()
        if remote_dir:
            try:
                ftp.cwd(remote_dir)
            except Exception:
                pass

        with open(file_path, "rb") as f:
            ftp.storbinary(f"STOR {filename}", f)

        logger.info(f"[FTP] Successfully uploaded: {filename} -> https://www.federicogiangrandi.com/arcade/{filename}")
        mark_as_uploaded(filename)
        return True

    except Exception as e:
        logger.warning(f"[FTP] Upload failed for {filename}: {e}")
        return False
    finally:
        if ftp:
            try:
                ftp.quit()
            except Exception:
                try:
                    ftp.close()
                except Exception:
                    pass


def get_pending_photos():
    """
    Scans storage directories (/mnt/usb and /home/pi/photoboot)
    and returns a sorted list of photo paths that have not yet been uploaded.
    """
    uploaded = get_uploaded_ledger()
    pending = []

    # Check USB drive
    if os.path.exists(USB_DIR):
        for p in glob.glob(os.path.join(USB_DIR, "*.jpeg")) + glob.glob(os.path.join(USB_DIR, "*.jpg")):
            if os.path.basename(p) not in uploaded:
                pending.append(p)

    # Check fallback directory
    if os.path.exists(LOCAL_DIR):
        for p in glob.glob(os.path.join(LOCAL_DIR, "*.jpeg")) + glob.glob(os.path.join(LOCAL_DIR, "*.jpg")):
            name = os.path.basename(p)
            if name not in uploaded and not any(os.path.basename(x) == name for x in pending):
                pending.append(p)

    # Sort chronologically by file creation/modification time
    pending.sort(key=lambda x: os.path.getmtime(x))
    return pending


def sync_all_pending():
    """
    Uploads all pending photos that were taken while offline.
    Returns (success_count, total_pending).
    """
    if not is_network_available():
        logger.info("[SYNC] Network currently offline. Uploads will wait for connection.")
        return 0, 0

    pending = get_pending_photos()
    if not pending:
        logger.debug("[SYNC] No pending photos to upload.")
        return 0, 0

    logger.info(f"[SYNC] Found {len(pending)} pending photo(s) to upload.")
    uploaded_count = 0

    for photo_path in pending:
        if upload_single_file(photo_path):
            uploaded_count += 1
            time.sleep(0.2) # Brief pause between uploads
        else:
            # If upload fails, likely network dropped; stop current batch
            logger.warning("[SYNC] Upload interrupted. Will retry on next cycle.")
            break

    logger.info(f"[SYNC] Batch sync finished: {uploaded_count}/{len(pending)} photos uploaded.")
    return uploaded_count, len(pending)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    print("Testing connection to FTP server...")
    if is_network_available():
        print("[+] Network is available.")
        try:
            c = connect_ftp()
            print(f"[+] Successfully connected to {CONFIG['FTP_HOST']} as {CONFIG['FTP_USER']}!")
            c.quit()
        except Exception as e:
            print(f"[-] FTP connection failed: {e}")
    else:
        print("[-] Network is not available.")
