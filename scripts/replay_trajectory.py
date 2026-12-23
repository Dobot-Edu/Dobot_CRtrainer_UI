"""Inspect a completed recording, or replay its six measured joint angles."""
import argparse
import json
import math
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dobot_control.config import load_master_project_config
from dobot_control.safety_supervisor import SafetySupervisor


def distance(a, b):
    return max(abs(x - y) for x, y in zip(a, b, strict=True))


def finite_six(values):
    return isinstance(values, (list, tuple)) and len(values) == 6 and all(map(math.isfinite, values))


def load_episode(path):
    cfg = load_master_project_config()
    mapping = cfg["master_hand"]["mapping"]
    safety = SafetySupervisor(cfg)
    meta = json.loads((path / "metadata.json").read_text(encoding="utf-8"))
    if meta["status"] != "complete" or not meta.get("valid"):
        raise ValueError("轨迹未完整保存或标记为无效")
    frames = []
    period = cfg["robot"]["servo_period_s"]
    with (path / "frames.jsonl").open(encoding="utf-8") as stream:
        for index, line in enumerate(stream):
            row = json.loads(line)
            obs = row["observation"]
            t, q, pose = row["elapsed_s"], obs["robot_joint_positions_deg"], obs["robot_tcp_pose_mm_deg"]
            if (row["frame_index"] != index or not math.isfinite(t) or t < 0
                    or obs["error_status"] or obs["collision_state"] or not finite_six(q)
                    or not finite_six(pose) or not safety.pose_in_workspace(pose)):
                raise ValueError(f"第 {index} 帧反馈异常或超出工作空间")
            if not all(lo <= v <= hi for lo, v, hi in zip(mapping["joint_min_deg"], q,
                                                          mapping["joint_max_deg"], strict=True)):
                raise ValueError(f"第 {index} 帧超出关节限位")
            if frames:
                dt = t - frames[-1][0]
                if not 0 < dt <= cfg["safety"]["watchdog_timeout_s"]:
                    raise ValueError(f"第 {index} 帧时间戳不连续")
                if distance(q, frames[-1][1]) > min(mapping["max_step_deg"],
                                                     mapping["max_speed_deg_s"] * max(dt, period)):
                    raise ValueError(f"第 {index} 帧关节变化超限")
            frames.append((t, q))
    if len(frames) < 2 or len(frames) != meta["frame_count"]:
        raise ValueError("轨迹帧数不完整")
    return frames


def replay(frames):
    from data_collection.workflow import create_robot, wait_robot_state
    cfg = load_master_project_config()
    mapping = cfg["master_hand"]["mapping"]
    safety = SafetySupervisor(cfg)
    robot = create_robot(cfg)
    period = cfg["robot"]["servo_period_s"]
    running = False
    try:
        robot.connect()
        wait_robot_state(robot)
        previous = frames[0][0]
        sent = 0.0
        for i, (timestamp, joints) in enumerate(frames):
            if not safety.pose_in_workspace(robot.positive_kinematics(joints)):
                raise RuntimeError("复现目标超出工作空间")
            time.sleep(max(0, sent + max(period, timestamp - previous) - time.monotonic()))
            state = robot.state()
            if (not state.connected or not state.enabled or state.error_status or state.collision_state
                    or not finite_six(state.q_actual_deg) or not finite_six(state.pose_mm_deg)
                    or not safety.pose_in_workspace(state.pose_mm_deg)
                    or not 0 <= state.feedback_age_s <= safety.feedback_timeout_s):
                raise RuntimeError("需要已使能且反馈正常的机械臂")
            limit = mapping["max_command_lead_deg"] if i else mapping["alignment_tolerance_deg"]
            if distance(state.q_actual_deg, joints) > limit:
                raise RuntimeError("关节偏差过大，请核对复现起点及反馈")
            if i and time.monotonic() - sent > cfg["safety"]["watchdog_timeout_s"]:
                raise RuntimeError("复现控制超时")
            running = True
            sent, previous = time.monotonic(), timestamp
            robot.servo_j(joints, t=period, aheadtime=mapping["servo_aheadtime"], gain=mapping["servo_gain"])
            if i % 6 == 0:
                print("@xtrainer:" + json.dumps(dict(event="replay", data=dict(
                    step=i, joints_deg=list(state.q_actual_deg)))), flush=True)
        time.sleep(period)
    finally:
        try:
            if running:
                robot.stop()
        finally:
            robot.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("episode", type=Path)
    parser.add_argument("--execute", action="store_true", help="Follow the recorded joints, leaving the gripper unchanged")
    args = parser.parse_args()
    frames = load_episode(args.episode)
    print(f"frames={len(frames)} start_deg={frames[0][1]}")
    if args.execute:
        replay(frames)
