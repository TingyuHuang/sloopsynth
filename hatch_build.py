# Builds libsloopsynth (make) before the wheel, so `uv tool install .` gives a working command.
import subprocess
from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class MakeHook(BuildHookInterface):
    def initialize(self, version, build_data):
        subprocess.run(["make"], cwd=self.root, check=True)
        build_data["pure_python"] = False
        build_data["infer_tag"] = True
