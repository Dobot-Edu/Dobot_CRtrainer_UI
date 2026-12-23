"""Dual-view ACT. Share the CR5A execution loop, without RTC or language tasks."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


from Run_Inference.start_pose import check_checkpoint


def run(checkpoint, device="cuda", start_pose=None, execute=False, check_only=False):
    check_checkpoint(checkpoint)
    from Run_Inference import run_inference_pi05 as loop
    return loop.run_workbench("ACT", checkpoint, device, start_pose, execute, check_only)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--device", choices=("cpu","cuda"), default="cuda")
    parser.add_argument("--start-pose")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--check-only", action="store_true")
    raise SystemExit(run(**vars(parser.parse_args())))
