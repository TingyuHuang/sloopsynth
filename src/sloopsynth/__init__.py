# SPDX-License-Identifier: GPL-3.0-only
"""The SLOOP 3 synth engine (isod89/sloop3-fm1) on your computer, for people and AI agents."""
__version__ = "0.1.0"
from .engine import Engine, presets, find_preset  # noqa: E402,F401
from .render import render  # noqa: E402,F401
