"""Child process entry points. The HTTP service never imports the device SDK."""
import argparse
import json
import os
import runpy
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from dobot_control.config import load_master_project_config, load_project_config
from frames import FrameSlot, WebPreview


def emit(event, **values):
    print("@xtrainer:" + json.dumps({"event":event, "data":values}, allow_nan=False), flush=True)


def camera_owner(directory):
    import cv2
    from dobot_control.cameras.camera import CameraConfig, CameraGroup, create_camera
    cfg = load_project_config()
    cams = [create_camera(CameraConfig.from_mapping(dict(c, preview=False, required=True)))
            for c in (cfg["camera"], cfg["cameras"]["wrist"])]
    if [cam.name for cam in cams] != ["top","wrist"] or not all(c.config.enabled for c in cams):
        raise ValueError("请在 teleop.ini 启用 top 和 wrist 相机")
    group = CameraGroup(cams)
    slots = {c.name: FrameSlot(directory, c.config, True) for c in cams}
    preview = WebPreview(directory)
    seen = {}
    last = 0
    try:
        group.start()
        while True:
            group.raise_if_failed()
            now = time.monotonic()
            update = now - last >= .19
            data = {}
            for name, frame in group.latest_frames().items():
                if frame is None or frame.age_s > .25:
                    data["camera_"+name] = dict(state="reconnecting", error="等待相机新帧")
                    continue
                if seen.get(name) != frame.sequence:
                    slots[name].put(frame)
                    seen[name] = frame.sequence
                if update:
                    data["camera_"+name] = dict(state="ready", time=time.time())
                    if preview.show_img:
                        ok, jpeg = cv2.imencode(".jpg", frame.color_bgr)
                        if ok:
                            tmp = directory/(name+".tmp")
                            tmp.write_bytes(jpeg.tobytes())
                            tmp.replace(directory/(name+".jpg"))
                            data["preview_"+name] = dict(state="ready", time=time.time())
            if update:
                emit("frames", **data)
                last = now
            time.sleep(.004)
    finally:
        group.stop()
        for slot in slots.values():
            slot.close()


def calibrate():
    from data_collection.workflow import calibration_from_raw, create_master, wait_master_sample
    cfg = load_master_project_config()
    master = create_master(cfg)
    try:
        master.connect()
        rows = []
        for _ in range(20):
            sample = wait_master_sample(master)
            if sample.age_s > .25 or not sample.tracking_valid or len(sample.raw_positions) < 7:
                raise ValueError("主手反馈无效")
            rows.append(sample.raw_positions[:7])
            time.sleep(.02)
        profile = master.profile
        cal = calibration_from_raw([statistics.fmean(x) for x in zip(*rows)],
            cfg["master_hand"]["robot_pose_init"]["home_joint_deg"],
            profile.joint_signs, master.config.position_units_per_pi)
        emit("result", side=profile.name, calibration=cal, master=dict(offsets=cal["joint_offsets_rad"],
             gripper=[cfg["master_hand"]["profiles"][profile.name]["gripper_id"],
                      cal["gripper_closed_deg"], cal["gripper_open_deg"]]))
    finally:
        master.close(release_torque=False)


def collect(directory, payload):
    from data_collection.run_control import main
    root = Path(payload["root"])
    emit("collection", camera_check="checking")
    deadline = time.monotonic()+24
    while not all((directory/(name+".rgb")).is_file() and
                  (directory/(name+".rgb")).stat().st_size > 0 for name in ("top","wrist")):
        if time.monotonic()>deadline:
            raise RuntimeError("相机启动超时")
        time.sleep(.1)
    from dobot_control.cameras.camera import create_camera, CameraConfig
    cfg = load_master_project_config()
    for c in (cfg["camera"],cfg["cameras"]["wrist"]):
        cam = create_camera(CameraConfig.from_mapping(c))
        while True:
            try:
                cam.start()
                cam.stop()
                break
            except (OSError, RuntimeError, ValueError):
                cam.stop()
                if time.monotonic()>deadline:
                    raise RuntimeError("相机无新帧，取消采集")
                time.sleep(.1)
    os.environ["CR_TASK_PROMPT"] = payload.get("task","")
    sys.argv = ["run_control.py","--no-camera-preview","--dataset-dir",str(root.parent),
                "--task",root.name,"--speed-factor",str(cfg["robot"].get("speed_factor_percent",100))]
    emit("collection", camera_check="ready")
    main()


def inference(payload, check_only):
    from Run_Inference.start_pose import check_checkpoint
    policy = payload.get("policy", "ACT")
    check_checkpoint(payload["checkpoint"], policy)
    from Run_Inference.run_inference_pi05 import run_workbench
    return run_workbench(policy, payload["checkpoint"], payload.get("device","cuda"),
        payload["state_center"] if payload.get("initialPose") else None,
        not check_only, check_only, payload.get("taskMode","fixed"), payload.get("prompt",""))


def check_pose(payload, preflight):
    from data_collection.workflow import create_robot, wait_robot_state
    from Run_Inference.start_pose import read_start_pose
    from dobot_control.safety_supervisor import SafetySupervisor
    cfg = load_project_config()
    target = read_start_pose(payload["state_center"]) if payload.get("initialPose") else None
    if preflight:
        inference(payload, True)
    robot = create_robot(cfg)
    if cfg["robot"].get("user_index",0) or cfg["robot"].get("tool_index",0):
        raise RuntimeError("只读检查仅支持默认坐标系")
    try:
        robot.connect()
        state = wait_robot_state(robot)
        current = list(state.q_actual_deg)
        safety = SafetySupervisor(cfg)
        if (state.error_status or state.collision_state or state.feedback_age_s > safety.feedback_timeout_s
                or not safety.pose_in_workspace(state.pose_mm_deg)):
            raise RuntimeError("请检查机械臂反馈、报警及工作空间")
        joints = target["joints_deg"] if target else current
        if target and not safety.pose_in_workspace(robot.positive_kinematics(joints)):
            raise RuntimeError("目标超出工作空间")
        emit("result", ok=True, joints_deg=current, episode=(target or {}).get("episode"),
             rows=[dict(arm="CR5A",current=current,target=joints,delta=[b-a for a,b in zip(current,joints)])],
             note="关节角单位为度。未发送运动指令。")
    finally:
        robot.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("kind")
    parser.add_argument("--payload", type=Path, required=True)
    args = parser.parse_args()
    kind = args.kind
    payload = json.loads(args.payload.read_text())
    directory = Path(os.environ["XTRAINER_UI_FRAMES"])
    if kind in {"collection","inference"}:
        os.environ["CR_SHARED_FRAMES"] = str(directory)
    if kind == "cameras":
        camera_owner(directory)
    elif kind in {"scan","debug"}:
        path = ROOT/"data_collection"/("1_find_port.py" if kind=="scan" else "3_just_buttonA.py")
        sys.argv = [str(path)]
        runpy.run_path(str(path),run_name="__main__")
    elif kind == "calibration":
        calibrate()
    elif kind == "collection":
        collect(directory,payload)
    elif kind in {"pose","preflight"}:
        check_pose(payload,kind=="preflight")
    elif kind == "inference":
        raise SystemExit(inference(payload, False))
    elif kind == "replay_inspect":
        from scripts.replay_trajectory import load_episode
        frames = load_episode(Path(payload["episode"]))
        emit("result", frames=len(frames), start_joints=frames[0][1], ok=True)
    else:
        raise ValueError(kind)


if __name__ == "__main__":
    main()
