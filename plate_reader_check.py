"""
Shows what the plate reader sees on ONE picture, so you can judge if a camera is good enough for plate search.

Run from the project root (the folder that contains `backend`), with your .venv active.

Easiest way, no file needed:
    1. Press Windows + Shift + S and select the car (or just the plate area). It is copied to the clipboard.
    2. python plate_reader_check.py --clipboard
       python plate_reader_check.py --clipboard AP39AB1234     (also compares the reading with this plate)

Or with a saved picture:
    python plate_reader_check.py car.jpg
    python plate_reader_check.py car.jpg AP39AB1234

The picture = a screenshot of the vehicle from the video (the whole vehicle, or just the area around the plate).
The pictures of the plate areas it found are saved in the folder  plate_debug  so you can look at them.
Nothing is changed and no search is started.
"""
import os
import sys

import cv2
import numpy as np

from backend.license_plate import LicensePlateVerifier, ocr_engines_available


def load_picture(arg):
    """Returns (picture as a BGR array or None, description). arg is a file path or --clipboard."""
    if arg == "--clipboard":
        try:
            from PIL import Image, ImageGrab
            grabbed = ImageGrab.grabclipboard()
        except Exception as err:
            print(f"Could not read the clipboard: {err}")
            return None, "clipboard"
        if isinstance(grabbed, list) and grabbed:      # a file was copied in Explorer
            try:
                grabbed = Image.open(grabbed[0])
            except Exception:
                grabbed = None
        if grabbed is None or isinstance(grabbed, list):
            print("The clipboard has no picture. Press Windows + Shift + S, select the car, then run this again "
                  "right away.")
            return None, "clipboard"
        rgb = np.array(grabbed.convert("RGB"))
        return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), "the clipboard"

    path = arg.strip().strip('"')
    img = cv2.imread(path)
    if img is None:
        print(f"Could not open the picture: {path}")
        here = [f for f in os.listdir(".") if f.lower().endswith((".jpg", ".jpeg", ".png", ".bmp", ".webp"))]
        if here:
            print("Pictures found in this folder: " + ", ".join(here[:15]))
            print("Use one of these names exactly (check the ending: .jpg, .jpeg or .png).")
        else:
            print(f"There are no pictures in this folder ({os.getcwd()}).")
            print("Tip: skip saving. Press Windows + Shift + S, select the car, then run:  "
                  "python plate_reader_check.py --clipboard")
        return None, path
    return img, path


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    typed = sys.argv[2] if len(sys.argv) > 2 else ""

    img, path = load_picture(sys.argv[1])
    if img is None:
        return
    h, w = img.shape[:2]
    print(f"Picture: {path}  ({w} x {h} pixels)")
    print(f"Plate-reading engines found on this computer: {ocr_engines_available() or 'NONE (install Tesseract)'}")
    if w < 110 or h < 70:
        print("Note: this picture is smaller than the 110 x 70 pixels the search needs. Plates on such small vehicles are usually unreadable.")

    verifier = LicensePlateVerifier(0.85)
    os.makedirs("plate_debug", exist_ok=True)

    candidates = verifier.locate_and_rectify_plate(img)
    print(f"\nPlate-shaped areas found: {len(candidates)}")
    for i, c in enumerate(candidates, 1):
        out = os.path.join("plate_debug", f"candidate_{i}.png")
        cv2.imwrite(out, c)
        reading = verifier.extract_plate_text(c, try_mirror=False)
        print(f"  area {i}: {c.shape[1]} x {c.shape[0]} px  -> read '{reading}'   (picture saved: {out})")

    reading = verifier.extract_plate_text(img, try_mirror=False)
    print(f"\nWhole picture, as the search reads it: '{reading}'")
    if typed:
        match, ratio = verifier.compare_plates(typed, reading) if reading else (False, 0.0)
        print(f"Typed plate: {typed}   similarity to the reading: {ratio * 100:.0f}%   -> {'WOULD MATCH' if match else 'would NOT match'}")

    print("\nHow to read this:")
    print("  - Open the pictures in the plate_debug folder. If YOU cannot read the plate in them, the program cannot either.")
    print("  - If you can read it but the program prints something else, the picture is too small or blurry for the reader;")
    print("    a bigger / sharper screenshot of the plate area may work.")
    print("  - If the reading is close to the real plate (one or two characters off), the search can still match it.")


if __name__ == "__main__":
    main()