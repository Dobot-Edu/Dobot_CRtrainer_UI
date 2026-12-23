"""Exercise training command generation without a GPU or native decoder packages."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ModelTrain import train_act


class TrainingVideoTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "meta").mkdir()
        self.config = train_act.build_inline_config("act")
        self.config["dataset"]["root"] = str(self.root)
        self.features = {
            "observation.state": {"shape": [7]},
            "action": {"shape": [7]},
            "observation.images.top": {"dtype": "video"},
            "observation.images.wrist": {"dtype": "video"},
        }

    def command(self):
        (self.root / "meta/info.json").write_text(json.dumps({"features": self.features}))
        return train_act.build_command(self.config)[0]

    def test_broken_shared_library_uses_pyav_without_changing_training_intervals(self):
        self.config["train"].update(steps=100, log_freq=200)
        modules = [RuntimeError("Could not load libtorchcodec"), SimpleNamespace(open=open)]
        with patch.object(train_act, "import_module", side_effect=modules):
            command = self.command()
        self.assertIn("--dataset.video_backend=pyav", command)
        self.assertIn("--log_freq=200", command)
        self.assertIn("--save_freq=5000", command)
        self.assertIn("--steps=100", command)
        self.assertIn("--policy.device=cuda", command)

    def test_native_decoder_kept_when_usable(self):
        with patch.object(train_act, "import_module", return_value=SimpleNamespace(VideoDecoder=object)):
            command = self.command()
        self.assertIn("--dataset.video_backend=torchcodec", command)
        self.assertIn("--log_freq=200", command)

    def test_explicit_choice_is_preserved(self):
        self.config["dataset"]["video_backend"] = "pyav"
        with patch.object(train_act, "import_module") as loader:
            self.assertIn("--dataset.video_backend=pyav", self.command())
            loader.assert_not_called()

    def test_image_only_dataset_needs_no_decoder(self):
        for key in ("observation.images.top", "observation.images.wrist"):
            self.features[key]["dtype"] = "image"
        with patch.object(train_act, "import_module") as loader:
            self.assertFalse(any("video_backend" in arg for arg in self.command()))
            loader.assert_not_called()

    def test_missing_both_decoders_fails_before_training(self):
        with patch.object(train_act, "import_module", side_effect=[OSError("FFmpeg"), ImportError("av")]):
            with self.assertRaisesRegex(RuntimeError, "PyAV is unavailable"):
                self.command()
