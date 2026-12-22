
import asyncio
from pathlib import Path

from playwright.async_api import async_playwright


# Project root
BASE_DIR = Path(__file__).resolve().parents[2]

# Persistent browser profile
BROWSER_PROFILE = BASE_DIR / "browser_data" / "linkedin_profile"


async def start_browser():
    async with async_playwright() as playwright:

        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(BROWSER_PROFILE),
            headless=False,
            viewport={"width": 1440, "height": 900},
            slow_mo=100,
        )

        page = context.pages[0] if context.pages else await context.new_page()

        await page.goto(
            "https://www.linkedin.com/",
            wait_until="domcontentloaded"
        )

        print("\nBrowser launched successfully!")
        print("Complete LinkedIn login manually if required.")

        await asyncio.to_thread(
            input,
            "\nAfter login, press ENTER here to close the browser..."
        )

        await context.close()


if __name__ == "__main__":
    asyncio.run(start_browser())
