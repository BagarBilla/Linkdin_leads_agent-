
import asyncio
import logging

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from app.browser.queue import BrowserQueue
from app.graph.workflow import (
    build_discovery_graph,
    build_hr_lifecycle_graph,
    build_connection_graph
)
from app.graph.nodes import create_initial_state, create_connection_initial_state
from app.database.leads import init_db
from app.scheduler.heartbeat import heartbeat_loop


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s"
)


async def main():

    # 1. Initialize leads database
    init_db()

    # 2. Create shared browser queue
    browser_queue = BrowserQueue()

    browser_task = None
    heartbeat_task = None

    try:
        # 3. Start browser queue
        browser_task = asyncio.create_task(
            browser_queue.start()
        )

        # 4. Wait until browser is ready
        while not browser_queue.running:

            if browser_task.done():
                await browser_task

            await asyncio.sleep(0.1)

        print("Browser queue is ready.")

        # 5. Keep checkpointer alive for the application's lifetime
        async with AsyncSqliteSaver.from_conn_string(
            "checkpoints.db"
        ) as checkpointer:

            # 6. Build graphs
            discovery_graph = build_discovery_graph(
                browser_queue=browser_queue
            )

            hr_graph = build_hr_lifecycle_graph(
                browser_queue=browser_queue,
                checkpointer=checkpointer
            )
            connection_graph = build_connection_graph(
                browser_queue=browser_queue
            )

            print("All Three LangGraph workflows initialized.")

            # 7. Start heartbeat scheduler
            heartbeat_task = asyncio.create_task(
                heartbeat_loop(hr_graph)
            )

            print("Heartbeat scheduler started.")


            # 8. Accept user prompts
            while True:
            
                print("\n========== SELECT WORKFLOW ==========")
                print("1. Send connection requests")
                print("2. Initial placement outreach")
                print("3. Exit")

                choice = await asyncio.to_thread(
                    input,
                    "\nChoose workflow (1/2/3): "
                )

                if choice == "3":
                    print("Shutting down application.")
                    break
                
                if choice not in ["1", "2"]:
                    print("Invalid choice.")
                    continue
                
                user_prompt = await asyncio.to_thread(
                    input,
                    "\nEnter your LinkedIn search request: "
                )

                if not user_prompt.strip():
                    continue
                
                try:
                
                    # GRAPH 0: Connection requests
                    if choice == "1":
                    
                        initial_state = create_connection_initial_state(
                            user_prompt
                        )

                        graph = connection_graph
                        workflow_name = "connection requests"

                    # GRAPH 1: Initial placement outreach
                    else:
                    
                        initial_state = create_initial_state(
                            user_prompt
                        )

                        graph = discovery_graph
                        workflow_name = "initial placement outreach"

                    print("\nWorkflow configuration:")
                    print(initial_state)

                    confirmation = await asyncio.to_thread(
                        input,
                        f"\nStart {workflow_name}? (yes/no): "
                    )

                    if confirmation.strip().lower() != "yes":
                        print("Workflow cancelled.")
                        continue
                    
                    print(f"\nStarting {workflow_name}...")

                    result = await graph.ainvoke(initial_state)

                    print("\nWorkflow completed.")
                    print(result)

                except Exception:
                    logging.exception("Workflow execution failed.")


    except asyncio.CancelledError:
        logging.info("Application shutdown requested.")

    finally:
        # 12. Stop heartbeat first
        if heartbeat_task and not heartbeat_task.done():

            heartbeat_task.cancel()

            await asyncio.gather(
                heartbeat_task,
                return_exceptions=True
            )

        # 13. Stop browser queue
        if browser_task and not browser_task.done():

            await browser_queue.stop()
            await browser_task

        print("Application shutdown complete.")


if __name__ == "__main__":
    asyncio.run(main())
