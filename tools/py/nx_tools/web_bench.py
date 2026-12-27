"""Frame times and the time of a first search in headless Chromium.

Run in the sandbox after scripts/web-build.sh and scripts/web-serve.sh on a real pack:
    uv run --with playwright python -m nx_tools.web_bench

NX_URL is the served app, NX_QUERY a token that many neurons have.
"""

import json
import os
import re
import time

from playwright.sync_api import sync_playwright

from nx_tools.web_e2e import click, wait_text

BASE = os.environ.get("NX_URL", "http://localhost:8080/")
QUERY = os.environ.get("NX_QUERY", " the")


def bench(browser):
    page = browser.new_page(viewport={"width": 1280, "height": 720})
    page.goto(BASE + "?bench=600")
    result = page.wait_for_function("() => window.__nxBench", timeout=900_000).json_value()
    page.close()
    return result


def search(browser):
    """From Enter to the first result, in a context with an empty cache."""
    context = browser.new_context(viewport={"width": 1280, "height": 720})
    page = context.new_page()
    page.goto(BASE + "?hud=1&debug=1")
    wait_text(page, r"^map chunks (\d+) of \1$", 120_000)
    page.wait_for_timeout(2000)
    sizes = {}

    def record(response):
        if "/packs/" in response.url:
            key = response.url.split("/packs/")[1] + " " + response.request.headers.get("range", "")
            sizes[key] = int(response.headers.get("content-length", 0))

    page.on("response", record)
    click(page, page.get_by_role("textbox"))
    page.keyboard.type(QUERY)
    start = time.monotonic()
    page.keyboard.press("Enter")
    hit = page.get_by_role("button", name=re.compile(r"^L\d\d .*(exact|prefix|substring)")).first
    hit.wait_for(state="attached", timeout=120_000)
    seconds = time.monotonic() - start
    context.close()
    return {
        "query": QUERY,
        "seconds": round(seconds, 2),
        "requests": len(sizes),
        "bytes": sum(sizes.values()),
        "largest": max(sizes.values(), default=0),
    }


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        print(json.dumps({"bench": bench(browser), "search": [search(browser) for _ in range(3)]}, indent=1))
        browser.close()


if __name__ == "__main__":
    main()
