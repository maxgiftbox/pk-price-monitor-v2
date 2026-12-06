import pytest

from playwright_runtime import chromium_launch_options


def test_chromium_launch_options_defaults_to_bundled_browser(monkeypatch):
    monkeypatch.delenv("PLAYWRIGHT_BROWSER_CHANNEL", raising=False)
    monkeypatch.delenv("PLAYWRIGHT_BROWSER_EXECUTABLE_PATH", raising=False)

    assert chromium_launch_options() == {"headless": True}


def test_chromium_launch_options_uses_system_channel(monkeypatch):
    monkeypatch.setenv("PLAYWRIGHT_BROWSER_CHANNEL", "chrome")
    monkeypatch.delenv("PLAYWRIGHT_BROWSER_EXECUTABLE_PATH", raising=False)

    assert chromium_launch_options() == {"headless": True, "channel": "chrome"}


def test_chromium_launch_options_rejects_ambiguous_override(monkeypatch):
    monkeypatch.setenv("PLAYWRIGHT_BROWSER_CHANNEL", "chrome")
    monkeypatch.setenv("PLAYWRIGHT_BROWSER_EXECUTABLE_PATH", "/Applications/Chromium")

    with pytest.raises(RuntimeError, match="Set only one"):
        chromium_launch_options()
