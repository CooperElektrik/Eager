"""Headless story virtual machine for Eager."""

import sys as _sys

import eager.vm.runtime as _runtime
from eager.vm.runtime import PCG32, EagerRuntimeError, StoryRuntimeError, StoryVM

_sys.modules.setdefault("eager.vm.rng", _runtime)

__all__ = [
    "PCG32",
    "EagerRuntimeError",
    "StoryRuntimeError",
    "StoryVM",
]
