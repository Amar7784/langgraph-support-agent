"""Regenerate docs/screenshots/ against a running server (default http://localhost:8000).

    pip install playwright && playwright install chromium
    python scripts/take_screenshots.py [base_url] [out_dir]
"""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "docs/screenshots")
OUT.mkdir(parents=True, exist_ok=True)
# Let the main panel grow so a full-page screenshot captures everything.
UNSCROLL = ".layout{height:auto;min-height:100vh}.main{overflow:visible}.sidebar{overflow:visible}"


def sample(page, label: str) -> None:
    page.get_by_role("button", name=label).click()
    page.wait_for_selector(".card h3 >> text=Proposed resolution")


def shot(page, name: str) -> None:
    page.add_style_tag(content=UNSCROLL)
    page.screenshot(path=str(OUT / name), full_page=True)
    print("saved", OUT / name)


with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1400, "height": 900}, device_scale_factor=1)
    page.goto(BASE)
    page.wait_for_selector("#samples button")

    sample(page, "Damaged item, wants refund")
    shot(page, "01-awaiting-approval.png")

    page.click("#approve")
    page.wait_for_selector(".outcome")
    shot(page, "02-approved.png")

    sample(page, "Where is my order?")
    shot(page, "03-auto-resolved.png")

    sample(page, "Refund outside the return window")
    shot(page, "04-refund-declined-by-policy.png")

    sample(page, "Charged twice, mentions bank dispute")
    shot(page, "05-urgent-escalation.png")
    browser.close()
