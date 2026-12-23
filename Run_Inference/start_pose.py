"""Read representative poses produced by the single-arm converter."""
import json
import math
from pathlib import Path
from dobot_control.config import read_ini


def validate_joints(joints):
    mapping = read_ini()["master_hand"]["mapping"]
    if len(joints) != 6 or not all(
        math.isfinite(j) and lo <= j <= hi
        for j, lo, hi in zip(joints, mapping["joint_min_deg"], mapping["joint_max_deg"], strict=True)
    ):
        raise ValueError("关节数据不完整或超出限位")
    return list(joints)


def read_start_pose(path):
    pose = json.loads(Path(path).read_text(encoding="utf-8"))
    validate_joints(pose["joints_deg"])
    if len(pose["tcp_mm_deg"]) != 6 or not all(map(math.isfinite, pose["tcp_mm_deg"])):
        raise ValueError("无效 TCP 位姿")
    return pose



def check_checkpoint(checkpoint, policy="ACT"):
    root = Path(checkpoint)
    cfg = json.loads((root / "config.json").read_text(encoding="utf-8"))
    if cfg.get("type") != {"ACT":"act", "π0.5":"pi05"}[policy] or not (root / "model.safetensors").is_file():
        raise ValueError(f"需要完整的 {policy} pretrained_model 目录")
    inputs = cfg["input_features"]
    if inputs["observation.state"]["shape"] != [7] or cfg["output_features"]["action"]["shape"] != [7]:
        raise ValueError("权重需要 7 维 TCP 和夹爪状态及动作")
    expected = {"observation.images.top", "observation.images.wrist"}
    if {k for k in inputs if k.startswith("observation.images.")} != expected:
        raise ValueError("权重与顶视、腕视双机位不匹配")
    return cfg
