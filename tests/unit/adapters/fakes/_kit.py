"""The kit's service module, loaded from tools/runtime.py without editing or running it."""

import importlib.util
from functools import cache

from tests.contract._docs import REPO_ROOT


@cache
def kit_runtime():
    spec = importlib.util.spec_from_file_location("kit_runtime", REPO_ROOT / "tools" / "runtime.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
