import asyncio
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from app.browser.actions import LinkedInBrowser


@dataclass
class BrowserTask:
    action: Callable[..., Awaitable[Any]]
    args: tuple
    future: asyncio.Future


class BrowserQueue:

    def __init__(self):
        self.queue = asyncio.Queue()
        self.browser = LinkedInBrowser()
        self.running = False

    async def start(self):
        await self.browser.start()
        self.running = True

        print("Browser queue worker started.")

        try:
            while True:
                task = await self.queue.get()

                try:
                    if task is None:
                        break

                    result = await task.action(*task.args)

                    if not task.future.done():
                        task.future.set_result(result)

                except Exception as error:
                    if task is not None and not task.future.done():
                        task.future.set_exception(error)

                finally:
                    self.queue.task_done()

        finally:
            self.running = False
            await self.browser.close()

    async def submit(self, action, *args):
        if not self.running:
            raise RuntimeError("Browser queue is not running")

        future = asyncio.get_running_loop().create_future()

        task = BrowserTask(
            action=action,
            args=args,
            future=future
        )

        await self.queue.put(task)

        return await future

    async def stop(self):
        if self.running:
            await self.queue.put(None)