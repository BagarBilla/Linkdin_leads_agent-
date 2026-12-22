
import asyncio
import logging

from app.database.leads import get_active_leads


logger = logging.getLogger(__name__)


async def run_heartbeat_once(hr_graph):

    active_leads = get_active_leads()

    logger.info("Heartbeat started. Active leads: %s", len(active_leads))

    for lead in active_leads:

        profile_url = lead["profile_url"]

        config = {
            "configurable": {
                "thread_id": profile_url
            }
        }

        try:
            # Retrieve the existing LangGraph checkpoint.
            snapshot = await hr_graph.aget_state(config)

            # Skip threads waiting for human approval.
            has_pending_interrupt = any(
                task.interrupts
                for task in snapshot.tasks
            )

            if has_pending_interrupt:
                logger.info(
                    "Skipping %s: waiting for human approval.",
                    profile_url
                )
                continue

            # Initialize new threads from SQLite.
            if not snapshot.values:

                initial_state = {
                    "profile_url": profile_url,
                    "hr_name": lead.get("hr_name"),
                    "initial_message_at": lead.get("initial_message_at"),
                    "has_hr_replied": bool(lead.get("has_hr_replied")),
                    "last_processed_hr_timestamp": lead.get(
                        "last_processed_hr_timestamp"
                    ),
                    "followup_due_at": lead.get("followup_due_at"),
                    "followup_sent_at": lead.get("followup_sent_at"),
                    "last_observation_at": lead.get("last_observation_at"),
                }

            else:
                # Preserve existing checkpoint data.
                initial_state = {
                    "profile_url": profile_url,
                    "hr_name": lead.get("hr_name")
                }

            # Run the lifecycle graph.
            await hr_graph.ainvoke(
                initial_state,
                config=config
            )

            logger.info("Processed HR: %s", profile_url)

        except Exception:
            logger.exception(
                "Failed to process HR: %s",
                profile_url
            )

    logger.info("Heartbeat completed.")



async def heartbeat_loop(hr_graph, interval_seconds=4 * 60 * 60):

    logger.info(
        "Heartbeat scheduler started. Interval: %s seconds",
        interval_seconds
    )

    try:
        while True:

            try:
                await run_heartbeat_once(hr_graph)

            except Exception:
                logger.exception("Heartbeat execution failed.")

            logger.info(
                "Next heartbeat in %s seconds.",
                interval_seconds
            )

            await asyncio.sleep(interval_seconds)

    except asyncio.CancelledError:
        logger.info("Heartbeat scheduler shutting down.")
        raise
