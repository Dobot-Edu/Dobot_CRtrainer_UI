from dataclasses import dataclass


@dataclass
class TeleopRuntimeConfig:
    servo_period_s: float
    servo_t_s: float
    servo_aheadtime: float
    servo_gain: float
    speed_factor_percent: int | None = None
    execute: bool = False
    enable_robot: bool = False
