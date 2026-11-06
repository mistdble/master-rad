"""Controlled hard-exit child used by the durability test; no provider calls."""
import os
from arm_api.settings import Settings
from arm_api.worker import Worker


class Crash:
    def process(self, request):
        os._exit(17)


if __name__ == "__main__":
    Worker(Settings.from_env(), lambda: Crash()).run_once()
    raise SystemExit("Crash processor was not reached")
