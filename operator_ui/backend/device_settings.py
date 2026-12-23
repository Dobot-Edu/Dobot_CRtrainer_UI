import math
import re
from dobot_control.config import read_ini as read_config, update_config, revision


def public_settings(data):
    return {
        "camera": {"top": data["camera"]["serial"], "wrist": data["cameras"]["wrist"]["serial"]},
        "workspace": {k[:-3]: v for k, v in data["master_hand"]["safety"]["workspace"].items()
                      if k.endswith("_mm")},
    }


def save_device_settings(path, body):
    expected = revision(path)
    old = public_settings(read_config(path))
    camera = {**old["camera"], **body.get("camera", {})}
    if set(camera) != {"top", "wrist"} or camera["top"] == camera["wrist"] or not all(
            re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", str(value)) for value in camera.values()):
        raise ValueError("请填写两个不同的相机序列号")
    ws = {**old["workspace"], **body.get("workspace", {})}
    if set(ws) != set(old["workspace"]) or not all(math.isfinite(float(v)) for v in ws.values()):
        raise ValueError("工作空间参数无效")
    for axis in "xyz":
        if float(ws[axis+"_min"]) >= float(ws[axis+"_max"]):
            raise ValueError("工作空间下界必须小于上界")
    update_config({"camera":{"serial":camera["top"]}, "cameras":{"wrist":{"serial":camera["wrist"]}},
                   "master_hand":{"safety":{"workspace":{k+"_mm":float(v) for k,v in ws.items()}}}},
                  path, expected)
    return public_settings(read_config(path))
