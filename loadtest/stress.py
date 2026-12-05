"""Stress run: the same mix of people as locustfile.py, with more of them every minute until the site struggles.

Run through run.sh, which sets STRESS=1 so the mix scales by weight: loadtest/run.sh a 0 0 stress
"""

from locust import LoadTestShape
from locustfile import Abuser, Publisher, Researcher, Reviewer, UrduVisitor, Visitor  # noqa: F401


class StepStress(LoadTestShape):
    steps = (20, 50, 100, 150, 200, 300)
    step_seconds = 60

    def tick(self):
        step = int(self.get_run_time() // self.step_seconds)
        if step >= len(self.steps):
            return None
        return self.steps[step], 10
