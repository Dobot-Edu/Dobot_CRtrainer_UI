"""Run with dobot-lerobot Python. Simulated cameras, robot, gripper and policy only."""
import json
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from Run_Inference import run_inference_pi05 as loop
from dobot_control.cameras.camera import CameraFrame


class FakeCamera:
    def __init__(self, config):
        self.name, self.config = config.name, config

    def start(self):
        pass

    def stop(self):
        pass

    def raise_if_failed(self):
        pass

    def latest(self):
        pixels = np.full((48, 64, 3), 21 if self.name == "top" else 42, np.uint8)
        return CameraFrame(1, time.time(), time.monotonic(), pixels)


def smoke(name, mode):
    pi = name == "π0.5"
    kind = "pi05" if pi else "act"
    features = {"observation.state": {"shape": [7]},
                "observation.images.top": {"shape": [3, 48, 64]},
                "observation.images.wrist": {"shape": [3, 48, 64]}}
    targets = {"action": {"shape": [7]}}
    policy = Mock()
    policy.config = SimpleNamespace(
        input_features={k: SimpleNamespace(**v) for k, v in features.items()},
        output_features={"action": SimpleNamespace(shape=(7,))},
        type=kind, device="cpu", chunk_size=50, rtc_config=loop.RTCConfig(enabled=pi))
    action = torch.tensor([[141., -473., 469., 180., 0., -90., .95]])
    policy.select_action.return_value = action
    policy.predict_action_chunk.return_value = action.repeat(1, 50, 1)
    gripper = Mock()
    gripper.snapshot.return_value = {"actual_position": 950}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "config.json").write_text(json.dumps(dict(
            type=kind, input_features=features, output_features=targets)))
        (root / "model.safetensors").touch()
        with patch.multiple(loop, STEPS=3, PREVIEW_TARGET="session", RTC_PREFILL_TIMEOUT_S=10,
                            DobotTcpAdapter=Mock(side_effect=AssertionError("Unexpected real robot")),
                            TriggerGripperController=Mock(return_value=gripper), create_camera=FakeCamera,
                            load_policy=Mock(return_value=(policy, lambda x: x, lambda x: x, root))):
            rc = loop.run_workbench(name, root, "cpu", None, False, False, mode, "test task")
            assert rc == 0 and not loop.EXECUTE and loop.RTC_ENABLED == pi
            fn = policy.predict_action_chunk if pi else policy.select_action
            obs = fn.call_args.args[0]
            assert obs["observation.state"].shape == (7,)
            assert not torch.equal(obs["observation.images.top"], obs["observation.images.wrist"])
            if pi:
                assert obs["task"] and (mode != "fixed" or obs["task"] == "test task")
            else:
                assert "task" not in obs
            assert gripper.update.called
    print(f"PASS {name} {mode}", flush=True)


if __name__ == "__main__":
    torch.set_num_threads(1)
    smoke("ACT", "fixed")
    smoke("π0.5", "fixed")
    smoke("π0.5", "segmented_cosmetics")
