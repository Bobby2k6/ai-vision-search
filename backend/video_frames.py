"""Reading the pictures of a video file one by one, without stopping at a damaged spot.

Exports from a video recorder (NVR) can have a damaged spot in the middle. Reading straight on, OpenCV
then fails at that spot and keeps failing, even though the frames after it are fine. Treating that first
failed read as the end of the video loses the rest of the file, so this jumps past the damaged spot instead.
"""
import cv2


def sampled_frames(cap, step, label="video"):
    """Yields (frame number, picture) for every step-th frame of the open cv2.VideoCapture cap.

    When a read fails before the end of the file (by its frame count), reading continues at the next frame
    that would be sampled, then twice as far, and so on, until a frame can be read or the file ends.
    """
    step = max(1, int(step))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    n = -1
    while True:
        if cap.grab():
            n += 1
        else:
            n = _jump_past_damage(cap, n, step, total, label)
            if n is None:
                return
        if n % step:
            continue
        ok, frame = cap.retrieve()
        if ok and frame is not None:
            yield n, frame


def _jump_past_damage(cap, n, step, total, label):
    """The number of the frame just read after jumping past a damaged spot, or None at the end of the file."""
    k = 1
    while True:
        target = (n // step + k) * step
        if target >= total:
            if n + 1 < total - step:
                print(f"[video] {label}: frames {n + 1} to {total - 1} could not be read")
            return None
        cap.set(cv2.CAP_PROP_POS_FRAMES, target)
        if cap.grab():
            lost = f"frames {n + 1} to {target - 1}" if target - 1 > n + 1 else f"frame {n + 1}"
            print(f"[video] {label}: {lost} could not be read; continuing at frame {target}")
            return target
        k *= 2
