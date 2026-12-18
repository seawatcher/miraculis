#!/usr/bin/env python3
"""
Photobooth Network Sync Uploader
Continuously monitors network connectivity on the Raspberry Pi.
As soon as internet connection is available, automatically uploads
all pending photos from /mnt/usb or /home/pi/photoboot to the FTP server.

Usage:
  python3 sync_uploader.py          # Runs a single sync pass and exits
  python3 sync_uploader.py --daemon # Runs continuously, syncing whenever online
"""

import sys
import time
import signal
import logging
from ftp_uploader import (
    is_network_available,
    sync_all_pending,
    get_pending_photos,
    CONFIG
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [SYNC] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger("SyncUploader")

running = True

def handle_exit(signum, frame):
    global running
    logger.info("Shutdown signal received. Exiting sync uploader...")
    running = False
    sys.exit(0)

signal.signal(signal.SIGINT, handle_exit)
signal.signal(signal.SIGTERM, handle_exit)


def run_daemon(interval=15):
    """
    Periodically checks if the network is available and uploads any pending photos.
    """
    logger.info("Photobooth Sync Daemon started.")
    logger.info(f"Target Server: {CONFIG['FTP_HOST']} (User: {CONFIG['FTP_USER']})")
    logger.info(f"Checking for pending photos every {interval} seconds...")

    was_offline = False

    while running:
        try:
            if is_network_available():
                if was_offline:
                    logger.info("[+] Network is back online! Starting synchronization...")
                    was_offline = False

                pending = get_pending_photos()
                if pending:
                    logger.info(f"Detected {len(pending)} unsynced photo(s). Uploading now...")
                    uploaded, total = sync_all_pending()
                    logger.info(f"Sync complete: {uploaded}/{total} photos uploaded to server.")
            else:
                if not was_offline:
                    logger.warning("[-] Network is currently offline. Waiting for connection...")
                    was_offline = True

        except Exception as e:
            logger.error(f"Error during sync cycle: {e}")

        # Sleep interval
        for _ in range(interval):
            if not running:
                break
            time.sleep(1)


def main():
    if "--daemon" in sys.argv:
        run_daemon(interval=15)
    else:
        logger.info("Running single-pass photo sync...")
        if not is_network_available():
            logger.warning("Network is offline. Cannot sync right now.")
            pending = get_pending_photos()
            logger.info(f"There are {len(pending)} pending photo(s) waiting for network.")
            sys.exit(1)

        uploaded, total = sync_all_pending()
        if total == 0:
            logger.info("All photos are already synchronized. Nothing to upload.")
        else:
            logger.info(f"Finished: {uploaded}/{total} photo(s) uploaded successfully.")


if __name__ == "__main__":
    main()
