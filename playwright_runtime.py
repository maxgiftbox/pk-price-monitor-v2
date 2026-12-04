"""Shared Playwright launch configuration for local and hosted crawlers."""

from __future__ import annotations

import os
from typing import Any, Dict


def chromium_launch_options(*, headless: bool = True) -> Dict[str, Any]:
    """Build launch options, allowing self-hosted runners to use system Chrome."""
    options: Dict[str, Any] = {"headless": headless}
    channel = os.getenv("PLAYWRIGHT_BROWSER_CHANNEL", "").strip()
    executable_path = os.getenv("PLAYWRIGHT_BROWSER_EXECUTABLE_PATH", "").strip()
    if channel and executable_path:
        raise RuntimeError(
            "Set only one of PLAYWRIGHT_BROWSER_CHANNEL or "
            "PLAYWRIGHT_BROWSER_EXECUTABLE_PATH"
        )
    if channel:
        options["channel"] = channel
    elif executable_path:
        options["executable_path"] = executable_path
    return options


def launch_chromium(playwright: Any, *, headless: bool = True) -> Any:
    """Launch Chromium with the runner-specific browser override, when configured."""
    return playwright.chromium.launch(**chromium_launch_options(headless=headless))
