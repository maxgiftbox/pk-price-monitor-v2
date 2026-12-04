"""Fail fast when the browser configured for a self-hosted runner cannot launch."""

from playwright.sync_api import sync_playwright

from playwright_runtime import launch_chromium


def main() -> None:
    with sync_playwright() as playwright:
        browser = launch_chromium(playwright)
        try:
            print(f"Playwright browser ready: {browser.version}")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
