"""Times the Leads page in a real (headless) browser against a big TEST database.

    python stress/browser_timing.py --web http://localhost:5198 --token <admin token>

Prints how long a salesperson waits for each step, as the median of 5 tries.
"""
import argparse
import asyncio
import statistics
import time

from playwright.async_api import async_playwright


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--web", required=True)
    ap.add_argument("--token", required=True)
    a = ap.parse_args()
    timings: dict[str, list[float]] = {}

    def note(step: str, t0: float):
        timings.setdefault(step, []).append((time.perf_counter() - t0) * 1000)

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        for _ in range(5):
            ctx = await browser.new_context(timezone_id="Asia/Kolkata")
            page = await ctx.new_page()
            rows = page.locator(".ld-table tbody tr")

            t0 = time.perf_counter()
            await page.goto(a.web)
            await page.get_by_label("Admin token").fill(a.token)
            await page.get_by_role("button", name="Open").click()
            await rows.first.wait_for()
            note("open page + log in → first list shown", t0)

            t0 = time.perf_counter()
            await page.get_by_role("tab", name="🎯 Prospects").click()
            await page.wait_for_function("document.querySelector('.ld-pager span')?.textContent.includes('of')")
            await rows.nth(49).wait_for()
            note("switch to Prospects (50 rows)", t0)

            before = await page.locator(".ld-pager span").text_content()
            t0 = time.perf_counter()
            await page.get_by_label("Search").fill("trading 1")
            await page.wait_for_function("t => document.querySelector('.ld-pager span')?.textContent !== t", arg=before)
            note("type a search → list updates", t0)

            before = await page.locator(".ld-pager span").text_content()
            t0 = time.perf_counter()
            await page.get_by_label("Search").fill("")
            await page.get_by_label("Date found").select_option("today")
            await page.wait_for_function("t => document.querySelector('.ld-pager span')?.textContent !== t", arg=before)
            note("Date found = Today → list updates", t0)

            t0 = time.perf_counter()
            await rows.first.click()
            await page.get_by_role("dialog", name="Lead details").get_by_role("heading", level=3, name="Contacts").wait_for()
            note("open a lead's details", t0)
            await page.get_by_role("button", name="Close").click()

            t0 = time.perf_counter()
            await page.get_by_role("button", name="Next").click()
            await page.wait_for_function("document.querySelector('.ld-pager span')?.textContent.startsWith('51')")
            note("next page", t0)

            t0 = time.perf_counter()
            await page.get_by_role("tab", name="Reports").click()
            await page.locator(".ld-card").first.wait_for()
            note("open Reports", t0)

            mem = await page.evaluate("performance.memory ? performance.memory.usedJSHeapSize / 1e6 : 0")
            timings.setdefault("page memory (MB)", []).append(mem)
            await ctx.close()
        await browser.close()

    for step, ms in timings.items():
        unit = "" if "MB" in step else " ms"
        print(f"  {step:45} median {statistics.median(ms):7.0f}{unit}   worst {max(ms):7.0f}{unit}")


if __name__ == "__main__":
    asyncio.run(main())
