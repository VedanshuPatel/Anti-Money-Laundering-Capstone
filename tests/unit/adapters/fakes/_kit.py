"""The kit's own modules, loaded from tools/ without editing or running them."""

import importlib.util
from functools import cache

from tests.contract._docs import REPO_ROOT


@cache
def _load(name):
    spec = importlib.util.spec_from_file_location(f"kit_{name}", REPO_ROOT / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def kit_runtime():
    return _load("runtime")


def kit_checker():
    return _load("evaluate")
