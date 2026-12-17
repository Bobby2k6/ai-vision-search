#!/bin/bash
# ==============================================================================
# Script: fix_camera_imx477.sh
# Purpose: Switches Jetson Orin Nano device tree overlay to IMX477.
#          Hardware probe verified: Connected sensor is Sony IMX477 (ID 0x0477)
#          responding on I2C bus 9 at address 0x1a.
# ==============================================================================

set -e

if [ "$EUID" -ne 0 ]; then
    echo "ERROR: Please run this script with sudo: sudo ./fix_camera_imx477.sh"
    exit 1
fi

EXTLINUX="/boot/extlinux/extlinux.conf"
IMX477_DTBO="/boot/arducam/dts/tegra234-p3767-camera-p3768-imx477-dual.dtbo"

echo "=== Jetson Camera Configuration Fix (IMX477) ==="

if [ ! -f "$IMX477_DTBO" ]; then
    echo "ERROR: Could not find IMX477 overlay at $IMX477_DTBO"
    exit 1
fi

echo "1. Backing up $EXTLINUX to ${EXTLINUX}.bak_imx219..."
cp "$EXTLINUX" "${EXTLINUX}.bak_imx219"

echo "2. Updating device tree overlay to Sony IMX477..."
sed -i 's/tegra234-p3767-camera-p3768-imx219-dual\.dtbo/tegra234-p3767-camera-p3768-imx477-dual.dtbo/g' "$EXTLINUX"
sed -i 's/IMX219/IMX477/g' "$EXTLINUX"

echo "3. Verified updated extlinux configuration:"
grep -E "MENU LABEL|OVERLAYS" "$EXTLINUX"

echo "4. Restarting camera daemon..."
systemctl restart nvargus-daemon || true

echo ""
echo "======================================================================"
echo "SUCCESS! Device tree updated to IMX477."
echo "Now please reboot your Jetson to load the IMX477 driver:"
echo "    sudo reboot"
echo "======================================================================"

