"""One D405 owner. Preserve BGR frames and their acquisition timestamps."""
import fcntl
import mmap
import os
from pathlib import Path
import struct
import time


class WebPreview:
    def __init__(self, directory):
        self.path = Path(directory) / "preview.enabled"

    @property
    def show_img(self):
        return self.path.is_file()

    @show_img.setter
    def show_img(self, enabled):
        if enabled:
            self.path.touch(exist_ok=True)
        else:
            self.path.unlink(missing_ok=True)


HEADER = struct.Struct("=Qdd")


class FrameSlot:
    def __init__(self, directory, config, write=False):
        self.shape = (config.height, config.width, 3)
        self.size = HEADER.size + config.height * config.width * 3
        self.file = (Path(directory) / (config.name + ".rgb")).open("w+b" if write else "rb")
        if write:
            self.file.truncate(self.size)
        self.buf = mmap.mmap(self.file.fileno(), self.size, access=mmap.ACCESS_WRITE if write else mmap.ACCESS_READ)

    def put(self, frame):
        if frame.color_bgr.shape != self.shape or frame.color_bgr.dtype.name != "uint8":
            raise ValueError("相机分辨率与 teleop.ini 不一致")
        data = frame.color_bgr.tobytes()
        fcntl.flock(self.file, fcntl.LOCK_EX)
        try:
            self.buf[HEADER.size:] = data
            HEADER.pack_into(self.buf, 0, frame.sequence, frame.timestamp_unix_s, frame.captured_monotonic)
        finally:
            fcntl.flock(self.file, fcntl.LOCK_UN)

    def get(self):
        import numpy as np
        from dobot_control.cameras.camera import CameraFrame
        fcntl.flock(self.file, fcntl.LOCK_SH)
        try:
            seq, stamp, captured = HEADER.unpack_from(self.buf)
            if not captured or time.monotonic() - captured > 0.25:
                raise RuntimeError("相机帧超时")
            return CameraFrame(seq, stamp, captured, np.frombuffer(self.buf[HEADER.size:], np.uint8).reshape(self.shape))
        finally:
            fcntl.flock(self.file, fcntl.LOCK_UN)

    def close(self):
        self.buf.close()
        self.file.close()


class SharedCamera:
    def __init__(self, config):
        self.config = config
        self.name = config.name
        self.slot = None

    def start(self):
        self.slot = FrameSlot(os.environ["CR_SHARED_FRAMES"], self.config)
        self.latest()

    def latest(self):
        return self.slot.get()

    def raise_if_failed(self):
        self.latest()

    def stop(self):
        if self.slot:
            self.slot.close()
            self.slot = None

    def show_preview(self, **kwargs):
        pass
