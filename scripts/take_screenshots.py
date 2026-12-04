"""Regenerate the README screenshots from a built report.

Usage (after `uv run retail-review build`):

    uv sync --group docs
    uv run playwright install chromium        # or pass --chrome /path/to/chrome
    uv run python scripts/take_screenshots.py

Writes docs/images/report-overview.png, report-assortment.png and report-forecast-dark.png.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
WIDTH = 1180


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--site", type=Path, default=ROOT / "site")
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "images")
    parser.add_argument("--chrome", help="path to a Chrome or Chromium binary (optional)")
    args = parser.parse_args()
    index = (args.site / "index.html").resolve()
    if not index.exists():
        raise SystemExit(f"No report at {index}; run `uv run retail-review build` first")
    args.out.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chrome)
        light = _open(browser.new_page(**_viewport("light")), index)
        strip = light.locator("#data-trust figure").nth(1).element_handle()
        bottom = light.evaluate("el => el.getBoundingClientRect().bottom + window.scrollY", strip)
        light.screenshot(
            path=str(args.out / "report-overview.png"),
            full_page=True,
            clip={"x": 0, "y": 0, "width": WIDTH, "height": bottom + 24},
        )
        light.locator("#concentration").screenshot(path=str(args.out / "report-assortment.png"))
        dark = _open(browser.new_page(**_viewport("dark")), index)
        dark.locator("#forecast").screenshot(path=str(args.out / "report-forecast-dark.png"))
        browser.close()
    print(f"Screenshots written to {args.out}")


def _viewport(scheme: str) -> dict[str, object]:
    return {
        "viewport": {"width": WIDTH, "height": 1000},
        "color_scheme": scheme,
        "device_scale_factor": 1.25,
    }


def _open(page: Page, index: Path) -> Page:
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(index.as_uri())
    page.wait_for_timeout(300)
    if errors:
        raise SystemExit(f"The report raised script errors: {errors}")
    return page


if __name__ == "__main__":
    main()
