import builtins
import unittest
from unittest import mock

import onnxruntime
import torch

from backend.plate_reader import onnx_providers

CPU = ["CPUExecutionProvider"]
GPU = ["CUDAExecutionProvider", "CPUExecutionProvider"]


class OnnxProvidersTest(unittest.TestCase):
    def choose(self, installed, card):
        with mock.patch.object(onnxruntime, "get_available_providers", return_value=installed), \
             mock.patch.object(torch.cuda, "is_available", return_value=card):
            return onnx_providers()

    def test_gpu_build_and_a_working_card_use_the_card(self):
        self.assertEqual(self.choose(GPU, True), GPU)

    def test_gpu_build_without_a_working_card_uses_the_processor(self):
        self.assertEqual(self.choose(GPU, False), CPU)

    def test_cpu_build_uses_the_processor_even_with_a_card(self):
        self.assertEqual(self.choose(CPU, True), CPU)

    def test_without_torch_uses_the_processor(self):
        real_import = builtins.__import__

        def no_torch(name, *args, **kwargs):
            if name == "torch":
                raise ImportError("no torch")
            return real_import(name, *args, **kwargs)

        with mock.patch.object(onnxruntime, "get_available_providers", return_value=GPU), \
             mock.patch.object(builtins, "__import__", side_effect=no_torch):
            self.assertEqual(onnx_providers(), CPU)


if __name__ == "__main__":
    unittest.main()
