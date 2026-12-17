#!/bin/bash
# ==============================================================================
# Script: fix_camera_imx219.sh
# Purpose: Switches Jetson Orin Nano device tree overlay from IMX477 to IMX219
#          for Raspberry Pi Camera Module V2 hardware.
# ==============================================================================

set -e

if [ "$EUID" -ne 0 ]; then
    echo "ERROR: Please run this script with sudo: sudo ./fix_camera_imx219.sh"
    exit 1
fi

EXTLINUX="/boot/extlinux/extlinux.conf"
IMX219_DTBO="/boot/arducam/dts/tegra234-p3767-camera-p3768-imx219-dual.dtbo"

echo "=== Jetson Camera Configuration Fix ==="

if [ ! -f "$IMX219_DTBO" ]; then
    echo "ERROR: Could not find IMX219 overlay at $IMX219_DTBO"
    exit 1
fi

echo "1. Backing up $EXTLINUX to ${EXTLINUX}.bak_imx477..."
cp "$EXTLINUX" "${EXTLINUX}.bak_imx477"

echo "2. Updating device tree overlay to Raspberry Pi Camera V2 (IMX219)..."
sed -i 's/tegra234-p3767-camera-p3768-imx477-dual\.dtbo/tegra234-p3767-camera-p3768-imx219-dual.dtbo/g' "$EXTLINUX"
sed -i 's/IMX477/IMX219/g' "$EXTLINUX"

echo "3. Verified updated configuration:"
grep -E "MENU LABEL|OVERLAYS" "$EXTLINUX"

echo "4. Restarting camera daemon..."
systemctl restart nvargus-daemon || true

echo ""
echo "======================================================================"
echo "SUCCESS! Device tree updated to IMX219 (Raspberry Pi Camera V2)."
echo "Now please reboot your Jetson to apply the hardware driver:"
echo "    sudo reboot"
echo "======================================================================"

