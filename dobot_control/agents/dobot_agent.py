from .agent import Agent


class DobotAgent(Agent):
    """Keep timestamps, validity flags and calibrated joint values together."""
    def __init__(self, driver):
        self.driver = driver

    def connect(self):
        self.driver.connect()

    def act(self, obs):
        return self.driver.latest()

    def get_keys(self):
        sample = self.act({})
        return None if sample is None else (sample.button_a, sample.button_b)

    def set_torque(self, enabled):
        self.driver.set_locked(enabled)

    set_locked = set_torque

    def close(self, **kwargs):
        self.driver.close(**kwargs)
