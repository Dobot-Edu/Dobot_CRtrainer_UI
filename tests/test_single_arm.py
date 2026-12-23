"""Offline contracts for the single-arm workbench. Never opens a real device."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from dobot_control.config import CONFIG_PATH, read_ini, revision, update_config, load_project_config, load_master_project_config
from Run_Inference.start_pose import check_checkpoint
from scripts.replay_trajectory import load_episode

ROOT = CONFIG_PATH.parents[1]
sys.path.insert(0, str(ROOT / "operator_ui/backend"))
from commands import training_argv, conversion_argv, remote_training
from core import RequestError, episodes
from device_settings import public_settings, save_device_settings


class Contracts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name).resolve()
        self.config = self.temp / "dobot_config" / "teleop.ini"
        self.config.parent.mkdir()
        shutil.copyfile(CONFIG_PATH, self.config)

    def test_round_trip_and_conflict(self):
        initial = read_ini(self.config)
        stamp = revision(self.config)
        new = save_device_settings(self.config, {"camera":{"wrist":"001122"},
                                                 "workspace":{"x_min":-421}})
        self.assertEqual(new["camera"]["wrist"], "001122")
        self.assertEqual(load_master_project_config(self.config)["safety"]["workspace"]["x_min_mm"], -421)
        self.assertEqual(load_project_config(self.config)["safety"], initial["safety"])
        self.assertEqual(read_ini(self.config)["master_hand"]["profiles"],initial["master_hand"]["profiles"])
        backup, = (self.temp / "outputs/config_backups").glob("*.ini")
        self.assertEqual(backup.read_bytes(), CONFIG_PATH.read_bytes())
        with self.assertRaises(ValueError):
            update_config({"robot_network":{"ip":"10.1.1.1"}}, self.config, stamp)
        self.assertEqual(public_settings(read_ini(self.config)), new)

    def test_reject_bad_settings(self):
        for changes in [{"camera":{"top":"1","wrist":"1"}},{"workspace":{"x_min":99999}},
                        {"workspace":{"z_min":"NaN"}}]:
            with self.assertRaises(ValueError):
                save_device_settings(self.config, changes)
        self.assertEqual(self.config.read_bytes(), CONFIG_PATH.read_bytes())

    def test_policy_contract(self):
        config = dict(input_features={"observation.state":{"shape":[7]},"observation.images.top":{},
                                      "observation.images.wrist":{}},output_features={"action":{"shape":[7]}})
        (self.temp / "model.safetensors").touch()
        for name, kind in (("π0.5","pi05"),("ACT","act")):
            (self.temp / "config.json").write_text(json.dumps(dict(config,type=kind)))
            check_checkpoint(self.temp,name)
            with self.assertRaises(ValueError):
                check_checkpoint(self.temp,"ACT" if kind=="pi05" else "π0.5")
        config["output_features"]["action"]["shape"]=[14]
        (self.temp / "config.json").write_text(json.dumps(dict(config,type="pi05")))
        with self.assertRaises(ValueError):
            check_checkpoint(self.temp,"π0.5")

    def test_training(self):
        params=dict(batch=2,steps=100,save=25,log=5,workers=0,chunk=50)
        data=dict(job="sample",params=params,dataset=str(self.temp),output=str(self.temp/"run"),mode="local")
        self.assertTrue(training_argv(data,sys.executable)[2].endswith("train_act.py"))
        data["policy"]="π0.5"
        with self.assertRaises(RequestError):
            training_argv(data,sys.executable)
        data.update(mode="remote",pretrained=str(self.temp))
        self.assertTrue(training_argv(data,"python",dataset=self.temp)[2].endswith("train_pi0.5.py"))
        for host in ("127.0.0.1", "localhost", "::1"):
            remote=dict(host=host,root=str(ROOT),path=str(self.temp),python=sys.executable,user="test")
            with self.assertRaisesRegex(RequestError, "另一台主机"):
                remote_training(dict(data,remote=remote))
        env=os.environ.copy()
        env.pop("SSH_CONNECTION", None)
        run=subprocess.run([sys.executable,"-B",str(ROOT/"ModelTrain/train_pi0.5.py")],
                           capture_output=True,text=True,env=env)
        self.assertIn("仅支持远程",run.stderr)
        self.assertNotEqual(run.returncode,0)

    def test_episode_rules(self):
        root=self.temp/"task/episodes"
        episode=root/"episode_20260101_123456_001"
        episode.mkdir(parents=True)
        meta=episode/"metadata.json"
        data=dict(source=str(root),destination=str(self.temp/"converted"),prompt="Pick item")
        meta.write_text(json.dumps(dict(status="recording")))
        with self.assertRaises(RequestError):
            conversion_argv(data,"python")
        meta.write_text(json.dumps(dict(status="complete",valid=True,frame_count=2)))
        self.assertEqual(episodes(root.parent)["count"],1)
        argv=conversion_argv(data,"python")
        self.assertIn("--no-overwrite",argv)
        self.assertIn("--use-videos",argv)
        self.assertEqual(argv[argv.index("--video-encoding-batch-size")+1],"1")
        self.assertIn("--cosmetics-stage-labels",conversion_argv(dict(data,taskMode="cosmetics"),"python"))
        path=episode/"frames.jsonl"
        obs=dict(robot_joint_positions_deg=[90,0,90,0,-90,-90],robot_tcp_pose_mm_deg=[141,-473,469,180,0,-90],
                 error_status=0,collision_state=0)
        def record():
            path.write_text("\n".join(json.dumps(dict(frame_index=i,elapsed_s=i/30,observation=obs)) for i in range(2)))
        record()
        self.assertEqual(len(load_episode(episode)),2)
        obs["collision_state"]=1
        record()
        with self.assertRaises(ValueError):
            load_episode(episode)

    @unittest.skipUnless(os.name=="posix","Linux shared frames")
    def test_frame_handoff(self):
        import numpy as np
        from frames import FrameSlot
        from dobot_control.cameras.camera import CameraConfig, CameraFrame, create_camera
        for name in ("top","wrist"):
            cfg=CameraConfig(name=name,width=32,height=24)
            writer=FrameSlot(self.temp,cfg,True)
            self.addCleanup(writer.close)
            pixels=np.full((24,32,3),123,dtype=np.uint8)
            frame=CameraFrame(21,time.time(),time.monotonic(),pixels)
            writer.put(frame)
            with patch.dict(os.environ,CR_SHARED_FRAMES=str(self.temp)):
                consumer=create_camera(cfg)
                consumer.start()
                self.addCleanup(consumer.stop)
                read=consumer.latest()
                self.assertEqual(read.sequence,21)
                self.assertEqual(read.timestamp_unix_s,frame.timestamp_unix_s)
                self.assertTrue(np.array_equal(read.color_bgr,pixels))
                writer.put(CameraFrame(22,time.time(),time.monotonic()-1,pixels))
                with self.assertRaises(RuntimeError):
                    consumer.raise_if_failed()

    @unittest.skipUnless(os.name=="posix","Linux task manager")
    def test_web_policy_dispatch(self):
        from server import Application
        app=Application(self.temp/"runtime")
        self.addCleanup(shutil.rmtree,app.frames_dir,ignore_errors=True)
        with self.assertRaisesRegex(RequestError,"仅支持远程"):
            app.action("/api/training/start",dict(policy="π0.5",mode="local"))
        app.manager.tasks["cameras"]=dict(id="c",state="running",telemetry={
            "camera_"+k:dict(state="ready",time=time.time()) for k in ("top","wrist")})
        with patch.object(app,"worker",side_effect=lambda kind,*a,**kw:kind):
            for policy,mode in (("ACT","fixed"),("π0.5","fixed"),("π0.5","segmented_cosmetics")):
                data=dict(policy=policy,checkpoint=str(self.temp),taskMode=mode,prompt="pick")
                self.assertEqual(app.action("/api/inference/check",data),"preflight")
                app.manager.tasks["preflight"]=dict(state="done",result={"ok":True})
                self.assertEqual(app.action("/api/inference/start",data),"inference")
                with self.assertRaisesRegex(RequestError,"重新执行"):
                    app.action("/api/inference/start",dict(data,prompt="move"))
            with self.assertRaisesRegex(RequestError,"提示词"):
                app.action("/api/inference/check",dict(data,taskMode="fixed",prompt=" "))

if __name__=="__main__":
    unittest.main()
