import unittest

import cv2

from backend.video_frames import sampled_frames


class FakeCapture:
    """Stands in for cv2.VideoCapture: frames 0..count-1, where reading a damaged frame fails and,
    as with a real damaged H.265 file, every read after it fails too until the reader jumps elsewhere."""

    def __init__(self, count, damaged=()):
        self.count, self.damaged, self.pos, self.stuck, self.seeks = count, set(damaged), 0, False, []

    def grab(self):
        if self.stuck or self.pos >= self.count or self.pos in self.damaged:
            self.stuck = True
            return False
        self.current = self.pos
        self.pos += 1
        return True

    def retrieve(self):
        return True, f"frame {self.current}"

    def get(self, prop):
        return self.count if prop == cv2.CAP_PROP_FRAME_COUNT else 0

    def set(self, prop, value):
        assert prop == cv2.CAP_PROP_POS_FRAMES
        self.seeks.append(value)
        self.pos, self.stuck = int(value), False
        return True


class SampledFramesTest(unittest.TestCase):
    def test_reads_every_step_frame_of_an_undamaged_video(self):
        got = [n for n, _ in sampled_frames(FakeCapture(100), step=25)]
        self.assertEqual(got, [0, 25, 50, 75])

    def test_keeps_reading_after_a_damaged_spot(self):
        cap = FakeCapture(1000, damaged={430})
        got = [n for n, _ in sampled_frames(cap, step=25)]
        self.assertEqual(got, [n for n in range(0, 1000, 25)])

    def test_skips_a_long_damaged_stretch(self):
        cap = FakeCapture(1000, damaged=set(range(430, 610)))
        got = [n for n, _ in sampled_frames(cap, step=25)]
        self.assertEqual(got[:18], [n for n in range(0, 430, 25)])
        self.assertEqual(got[18], 625)
        self.assertEqual(got[-1], 975)

    def test_frame_number_matches_the_picture_after_a_jump(self):
        cap = FakeCapture(300, damaged={110})
        for n, frame in sampled_frames(cap, step=5):
            self.assertEqual(frame, f"frame {n}")

    def test_ends_without_jumping_at_the_real_end(self):
        cap = FakeCapture(100)
        list(sampled_frames(cap, step=25))
        self.assertEqual(cap.seeks, [])

    def test_ends_when_the_rest_of_the_file_is_damaged(self):
        cap = FakeCapture(1000, damaged=set(range(500, 1000)))
        got = [n for n, _ in sampled_frames(cap, step=25)]
        self.assertEqual(got[-1], 475)
        self.assertLess(len(cap.seeks), 10)

    def test_without_a_frame_count_it_stops_at_the_first_failed_read(self):
        cap = FakeCapture(1000, damaged={430})
        cap.get = lambda prop: 0
        got = [n for n, _ in sampled_frames(cap, step=25)]
        self.assertEqual(got[-1], 425)


if __name__ == "__main__":
    unittest.main()
