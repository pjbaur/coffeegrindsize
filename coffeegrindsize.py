"""Compatibility shim for Groundscope."""

from groundscope import *  # noqa: F403
from groundscope.qt.app import main

if __name__ == "__main__":
    main()
