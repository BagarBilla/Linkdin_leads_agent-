
import asyncio

from app.browser.queue import BrowserQueue


async def main():

    browser_queue = BrowserQueue()

    worker = asyncio.create_task(browser_queue.start())

    # Wait for browser initialization
    while not browser_queue.running:
        await asyncio.sleep(0.1)

    try:
        await browser_queue.submit(
            browser_queue.browser.open_linkedin
        )

        print("\nBrowser is ready.")

       

        profile_url = "https://www.linkedin.com/in/suraj-sharma62055/"
        result = await browser_queue.submit(
                browser_queue.browser.read_conversation,
                profile_url,
        )
        print(result)
            

    finally:
        await browser_queue.stop()
        await worker


if __name__ == "__main__":
    asyncio.run(main())

