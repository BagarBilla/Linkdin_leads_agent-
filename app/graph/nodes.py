from datetime import datetime, timezone, timedelta
from typing import Any
from urllib.parse import quote_plus

from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.runnables import RunnableConfig

from langgraph.types import interrupt

from app.graph.state import DiscoveryState, HRState, HRMessage, ConnectionState
from app.browser.queue import BrowserQueue
from langgraph.types import interrupt
import hashlib
import json

from app.knowledge.retriever import retrieve_context
from app.database.leads import (
    save_lead,
    mark_followup_sending,
    mark_followup_sent,
    mark_hr_replied,
)

from dotenv import load_dotenv
from app.database.leads import (
    init_db,
    is_processed,
)
load_dotenv()
from pydantic import BaseModel, Field


class SearchConfig(BaseModel):

    search_keywords: str = Field(
        description="Concise LinkedIn search keywords for finding HR professionals."
    )

    target_count: int = Field(
        default=10,
        ge=1,
        description="Number of HR professionals requested by the user."
    )

# LLM
llm = ChatGoogleGenerativeAI(
    model="gemini-2.5-flash",
    temperature=0.7
)

def classify_conversation(conversation):

    if not conversation:
        return "NEW"

    hr_messages = [
        message
        for message in conversation
        if message["is_from_hr"]
    ]

    my_messages = [
        message
        for message in conversation
        if not message["is_from_hr"]
    ]

    if hr_messages and my_messages:
        return "PRE_EXISTING_CHAT"

    if hr_messages and not my_messages:
        return "NEEDS_ATTENTION"

    return "NEW"



async def generate_initial_message(lead: dict) -> str:

    hr_name = lead.get("name") or "there"
    headline = lead.get("headline") or "Not available"
    company = lead.get("company") or "Not available"

    retrieval_query = """
    Retrieve information about Srinath University's academic programs,
    student specializations, and placement capabilities, specifically
    related to Information Technology and Computer Science recruitment.
    
    Prioritize information about:
    - Computer Science and Engineering.
    - BCA and MCA programs.
    - Software Development and Web Development.
    - Artificial Intelligence and Generative AI.
    - Cybersecurity and Cloud Computing.
    - Other relevant IT and technology specializations.
    
    Also retrieve relevant information about:
    - Campus placement activities and recent placement drives.
    - Corporate associates and IT hiring partners.
    - Industry exposure, practical learning, and technical skills.
    - Placement infrastructure and student readiness.
    
    Use the retrieved information to draft a SHORT, professional,
    and personalized initial LinkedIn outreach message to an HR
    professional working in the IT industry.
    
    MESSAGE REQUIREMENTS:
    1. Keep the message concise, ideally 5–6 sentences.
    2. Introduce Srinath University briefly.
    3. Highlight relevant IT programs and student capabilities.
    4. Briefly mention placement activities or corporate associations
       wherever relevant.
    5. Express interest in exploring campus placement or recruitment
       opportunities with their organization.
    6. End with a polite, natural call to action.
    
    IMPORTANT:
    - Focus exclusively on IT and technology-related recruitment.
    - Do not include information about unrelated departments.
    - Avoid lengthy university introductions and excessive details.
    - Do not make the message sound overly promotional or robotic.
    - Keep the tone professional, friendly, and conversational.
    - Make the message suitable for a first-degree LinkedIn connection.
    - Do not exceed 6 sentences.
    
    The final output should be ready to send as an initial LinkedIn
    message without requiring significant editing.
    """

    # Retrieve relevant information from ChromaDB
    college_context = retrieve_context(
        query=retrieval_query,
        k=4
    )

    prompt = f"""
    You are an experienced college placement coordinator
    representing Srinath University.

    Your task is to write a personalized LinkedIn outreach
    message to an HR professional to explore campus placement
    and recruitment opportunities for university students.

    HR INFORMATION:
    Name: {hr_name}
    Job Title: {headline}
    Company: {company}

    UNIVERSITY INFORMATION RETRIEVED FROM THE KNOWLEDGE BASE:
    {college_context}

    INSTRUCTIONS:

    1. Introduce yourself as a placement coordinator
       representing Srinath University.

    2. Personalize the message based on the HR professional's
       role and company, wherever relevant.

    3. Highlight relevant academic programs, student
       specializations, or institutional strengths from
       the retrieved information.

    4. Express interest in exploring campus recruitment,
       placement drives, internships, or suitable hiring
       opportunities.

    5. Mention that the university placement brochure
       is attached for reference.

    6. Keep the message professional, natural and concise
       (approximately 70-100 words).

    7. Use only facts supported by the retrieved information.

    8. Never invent student skills, placement statistics,
       company relationships, or recruitment opportunities.

    9. Do not claim that the company has previously recruited
       from the university unless explicitly established.

    10. Return only the LinkedIn message. No explanation
        or quotation marks.

    Write the LinkedIn message now.
    """

    response = await llm.ainvoke(prompt)

    message =  response.content[0]["text"]

    if not isinstance(message, str):
        raise TypeError(
            "Gemini returned an unexpected response format."
        )

    message = message.strip()

    if not message:
        raise ValueError("Gemini generated an empty message.")

    return message



async def process_hr_profile(
    browser_queue: BrowserQueue,
    lead: dict,
) -> dict[str, Any]:

    profile_url = lead["profile_url"]

    try:
        # 1. Read conversation
        conversation = await browser_queue.submit(
            browser_queue.browser.read_conversation,
            profile_url
        )

        # 2. Classify conversation
        classification = classify_conversation(conversation)

        # 3. Skip existing conversations
        if classification != "NEW":
            return {
                "profile_url": profile_url,
                "hr_name": lead.get("hr_name") or lead.get("name"),
                "status": classification,
                "sent": False,
                "conversation_history": conversation
            }

        # 4. Generate personalized message
        message = await generate_initial_message(
            lead,
        )

        # 5. Send message with PDF
        result = await browser_queue.submit(
            browser_queue.browser.send_initial_message,
            profile_url,
            message
        )

        if result.get("status") != "send_clicked":
            raise RuntimeError(
                f"Initial message was not confirmed as sent: {profile_url}"
            )

        return {
            "profile_url": profile_url,
            "hr_name": lead.get("hr_name") or lead.get("name"),
            "status": "INITIAL_SENT",
            "sent": True,
            "initial_message": message,
            "conversation_history": conversation
        }

    except Exception as error:
        return {
            "profile_url": profile_url,
            "hr_name": lead.get("hr_name") or lead.get("name"),
            "status": "ERROR",
            "sent": False,
            "error": str(error)
        }



def create_discovery_node(
    browser_queue: BrowserQueue,
):

    # Create database tables if they don't exist.
    init_db()

    async def discover_connected_hrs(
        state: DiscoveryState,
        config: RunnableConfig
    ) -> dict[str, Any]:

        keywords = state["search_keywords"]
        target_count = state["target_count"]

        page = state.get("search_page", 1)

        discovered_hrs = list(state.get("discovered_hrs", []))
        processed_urls = set(state.get("processed_urls", []))

        sent_count = state.get("sent_count", 0)
        skipped_count = state.get("skipped_count", 0)

        errors = list(state.get("errors", []))

        has_more_pages = True

        # Prevent repeated pages from causing an infinite loop.
        seen_page_signatures = set()

        print(f"\nStarting HR discovery: {keywords}")
        print(f"Target successful messages: {target_count}")

        while sent_count < target_count:

            print(f"\nSearching LinkedIn page {page}...")

            # 1. Search one LinkedIn page.
            try:
                leads = await browser_queue.submit(
                    browser_queue.browser.search_connected_hrs,
                    keywords,
                    page
                )

            except Exception as error:
                errors.append(
                    f"Search failed on page {page}: {str(error)}"
                )
                break

            # 2. Check whether LinkedIn has more results.
            if not leads:
                has_more_pages = False
                print("No more LinkedIn results.")
                break

            # Detect LinkedIn returning the exact same page repeatedly.
            page_signature = tuple(sorted(
                lead.get("profile_url", "")
                for lead in leads
                if lead.get("profile_url")
            ))

            if page_signature in seen_page_signatures:
                has_more_pages = False
                errors.append(
                    f"Repeated search results detected on page {page}."
                )
                break

            seen_page_signatures.add(page_signature)

            # 3. Process each HR individually.
            for lead in leads:

                if sent_count >= target_count:
                    break

                profile_url = lead.get("profile_url")

                if not profile_url:
                    continue

                hr_name = lead.get("name")

                # Prevent duplicates within this discovery run.
                if profile_url in processed_urls:
                    continue

                # Check persistent SQLite database.
                try:
                    if is_processed(profile_url):
                        processed_urls.add(profile_url)
                        skipped_count += 1
                        continue

                except Exception as error:
                    errors.append(
                        f"Database check failed for {profile_url}: {str(error)}"
                    )
                    processed_urls.add(profile_url)
                    skipped_count += 1
                    continue

                print(f"\nProcessing HR: {hr_name}")

                # Mark as processed in this run.
                processed_urls.add(profile_url)

                try:

                    # 4. Read conversation history.
                    conversation = await browser_queue.submit(
                        browser_queue.browser.read_conversation,
                        profile_url
                    )

                    # 5. Classify conversation.
                    classification = classify_conversation(
                        conversation
                    )

                    if classification != "NEW":

                        status = (
                            "PRE_EXISTING_CHAT"
                            if classification == "PRE_EXISTING_CHAT"
                            else "NEEDS_ATTENTION"
                        )

                        save_lead(
                            profile_url=profile_url,
                            hr_name=hr_name,
                            status=status,
                            has_hr_replied=False
                        )

                        skipped_count += 1

                        print(
                            f"Skipped {hr_name}: {status}"
                        )

                        continue

                    # 6. Generate personalized message.
                    message = await generate_initial_message(
                        lead,
                    )

                    print(f"\nGenerated message for {hr_name}:")
                    print(message)

                    # 7. Send message and PDF attachment.
                    result = await browser_queue.submit(
                        browser_queue.browser.send_initial_message,
                        profile_url,
                        message
                    )

                    if result.get("status") != "send_clicked":
                        raise RuntimeError(
                            "Initial message sending was not confirmed."
                        )

                    # 8. Save successful outreach.
                    save_lead(
                        profile_url=profile_url,
                        hr_name=hr_name,
                        status="INITIAL_SENT",
                        initial_message=message,
                        has_hr_replied=False
                    )

                    sent_count += 1

                    print(
                        f"Successfully contacted {hr_name} "
                        f"({sent_count}/{target_count})"
                    )

                except Exception as error:

                    errors.append(
                        f"Processing failed for {profile_url}: {str(error)}"
                    )

                    try:
                        save_lead(
                            profile_url=profile_url,
                            hr_name=hr_name,
                            status="ERROR",
                            error=str(error),
                            has_hr_replied=False
                        )
                    except Exception as db_error:
                        errors.append(
                            f"Could not save error for {profile_url}: {str(db_error)}"
                        )

                    skipped_count += 1

                    print(
                        f"Failed to process {hr_name}: {error}"
                    )

            # 9. Move to the next LinkedIn page.
            if sent_count < target_count:
                page += 1

        # 10. Final discovery report.
        if sent_count >= target_count:
            has_more_pages = False

        print("\n========== DISCOVERY SUMMARY ==========")
        print(f"Target: {target_count}")
        print(f"Successfully sent: {sent_count}")
        print(f"Skipped/failed: {skipped_count}")
        print(f"Pages searched: {page}")
        print("========================================")

        return {
            "discovered_hrs": discovered_hrs,
            "processed_urls": list(processed_urls),
            "sent_count": sent_count,
            "skipped_count": skipped_count,
            "search_page": page,
            "has_more_pages": has_more_pages,
            "errors": errors
        }

    return discover_connected_hrs


def create_send_connection_req(
    browser_queue: BrowserQueue
):

    async def send_connection_req(
        state: ConnectionState
    ) -> dict[str, Any]:

        keywords = state["search_keywords"]
        target_count = state["target_count"]

        page = state.get("search_page", 1)
        sent_count = state.get("sent_count", 0)

        errors = list(state.get("errors", []))

        seen_page_signatures = set()

        print(f"\nStarting HR discovery: {keywords}")
        print(f"Target connection requests: {target_count}")

        while sent_count < target_count:

            print(f"\nSearching LinkedIn page {page}...")

            try:
                leads = await browser_queue.submit(
                    browser_queue.browser.search_hr_and_connect,
                    keywords,
                    page
                )

            except Exception as error:
                errors.append(
                    f"Search failed on page {page}: {str(error)}"
                )
                break

            if not leads:
                print("No more LinkedIn results.")
                break

            page_signature = tuple(sorted(
                lead.get("profile_url", "")
                for lead in leads
                if lead.get("profile_url")
            ))

            if page_signature in seen_page_signatures:
                errors.append(
                    f"Repeated search results detected on page {page}."
                )
                break

            seen_page_signatures.add(page_signature)

            for lead in leads:

                if lead.get("status") == "Success":
                    sent_count += 1

                    print(
                        f"Connection request clicked: "
                        f"{lead.get('name')} ({sent_count}/{target_count})"
                    )

                if sent_count >= target_count:
                    break

            page += 1

        print("\n========== CONNECTION SUMMARY ==========")
        print(f"Target: {target_count}")
        print(f"Connection requests clicked: {sent_count}")
        print(f"Pages searched: {page - state.get('search_page', 1) + 1}")
        print("========================================")

        return {
            "sent_count": sent_count
        }
    return send_connection_req


async def monitor_conversation(
    state: HRState,
    browser_queue: BrowserQueue
):
    conversation = await browser_queue.submit(
        browser_queue.browser.read_conversation,
        state["profile_url"]
    )

    return {
        "conversation_history": conversation
    }


def get_message_fingerprint(message: dict) -> str:

    raw_message = "|".join([
        str(message.get("sender") or ""),
        str(message.get("message") or ""),
        str(message.get("timestamp") or "")
    ])

    return hashlib.sha256(
        raw_message.encode("utf-8")
    ).hexdigest()


def detect_reply(state: HRState):

    conversation = state.get("conversation_history", [])

    hr_messages = [
        message
        for message in conversation
        if message["is_from_hr"]
    ]

    # No HR messages in conversation
    if not hr_messages:
        return {
            "latest_hr_message": None,
            "has_hr_replied": state.get("has_hr_replied", False),
            "status": "AWAITING_REPLY"
        }

    latest_message = hr_messages[-1]

    latest_timestamp = latest_message.get("timestamp")
    latest_fingerprint = get_message_fingerprint(latest_message)

    last_processed_timestamp = state.get(
        "last_processed_hr_timestamp"
    )

    last_processed_fingerprint = state.get(
        "last_processed_hr_fingerprint"
    )

    # Check whether this message was already processed
    already_processed = (
        latest_fingerprint == last_processed_fingerprint
        or (
            latest_timestamp
            and latest_timestamp == last_processed_timestamp
        )
    )

    if already_processed:
        return {
            "latest_hr_message": None,
            "has_hr_replied": True,
            "status": "REPLIED"
        }

    # New HR message detected
    return {
        "latest_hr_message": latest_message["message"],
        "last_message_at": latest_timestamp,
        "last_processed_hr_timestamp": latest_timestamp,
        "last_processed_hr_fingerprint": latest_fingerprint,
        "has_hr_replied": True,
        "status": "REPLIED"
    }


async def draft_reply(state: HRState):

    latest_message = state.get("latest_hr_message")

    if not latest_message:
        raise ValueError("No new HR message available.")

    # Build a query using the HR's latest message
    retrieval_query = f"""
    Retrieve university information that can help answer
    the following question from an HR professional.

    HR Name: {state.get("hr_name") or "there"}

    HR's Latest Message:
    {latest_message}

    Previous Conversation:
    {state.get("conversation_history", [])}

    Find relevant information about:
    - Academic programs.
    - Student specializations.
    - Placement activities.
    - Institutional facilities.
    - Recruitment-related information.
    """

    # Retrieve relevant university information
    college_context = retrieve_context(
        query=retrieval_query,
        k=4
    )

    prompt = f"""
    You are a professional college placement coordinator
    representing Srinath University.

    You are responding to an HR professional on LinkedIn
    regarding campus recruitment and placement opportunities.

    HR NAME:
    {state.get("hr_name") or "there"}

    LATEST MESSAGE FROM HR:
    {latest_message}

    PREVIOUS CONVERSATION:
    {state.get("conversation_history", [])}

    RELEVANT UNIVERSITY INFORMATION:
    {college_context}

    INSTRUCTIONS:

    1. Respond directly to the HR's latest message.

    2. Maintain a professional, polite and natural tone.

    3. Use relevant university information retrieved
       from the knowledge base.

    4. Answer factual questions using only the available
       university information.

    5. If the requested information is unavailable,
       acknowledge that it is not currently available.
       Never invent an answer.

    6. Keep the response concise and suitable for LinkedIn.

    7. Maintain the context of the previous conversation.

    8. Do not make commitments regarding student availability,
       placement schedules, or recruitment arrangements
       unless explicitly established.

    9. Return only the LinkedIn reply.

    """

    response = await llm.ainvoke(prompt)

    drafted_reply = response.content[0]["text"]

    if not isinstance(drafted_reply, str):
        raise TypeError(
            "Gemini returned an unexpected response format."
        )

    drafted_reply = drafted_reply.strip()

    if not drafted_reply:
        raise ValueError("Gemini generated an empty reply.")

    return {
        "drafted_reply": drafted_reply,
        "approval_status": "pending",
        "pending_message_type": "reply"
    }


def approval_node(state: HRState):

    drafted_reply = state.get("drafted_reply")

    if not drafted_reply:
        raise ValueError("No drafted reply available for approval.")

    decision = interrupt({
        "message": "Review the generated LinkedIn reply.",
        "hr_name": state.get("hr_name"),
        "profile_url": state["profile_url"],
        "drafted_reply": drafted_reply,
        "options": ["approve", "edit", "reject"]
    })

    action = decision.get("action")

    if action == "approve":

        return {
            "approved_reply": drafted_reply,
            "approval_status": "approved"
        }

    elif action == "edit":

        edited_reply = decision.get("edited_reply", "").strip()

        if not edited_reply:
            raise ValueError("Edited reply cannot be empty.")

        return {
            "approved_reply": edited_reply,
            "approval_status": "edited"
        }

    elif action == "reject":

        return {
            "approved_reply": None,
            "approval_status": "rejected"
        }

    else:
        raise ValueError("Invalid approval decision.")


async def send_reply(
    state: HRState,
    browser_queue: BrowserQueue
):

    # 1. Verify approval
    if state.get("approval_status") not in ["approved", "edited"]:
        raise PermissionError(
            "Cannot send reply: message has not been approved."
        )

    # 2. Retrieve the approved message
    approved_reply = state.get("approved_reply")

    if not approved_reply or not approved_reply.strip():
        raise ValueError("Approved reply is empty.")

    # 3. Send through the centralized BrowserQueue
    result = await browser_queue.submit(
        browser_queue.browser.send_reply_message,
        state["profile_url"],
        approved_reply,
        True
    )

    # 4. Verify browser action result
    if result.get("status") != "send_clicked":
        raise RuntimeError("LinkedIn reply sending was not confirmed.")

    # 5. Update LangGraph state
    return {
        "approval_status": state["approval_status"],
        "status": "REPLIED",
        "last_message_at": datetime.now(timezone.utc).isoformat()
    }



async def draft_followup(state: HRState):

    # 1. Validate follow-up eligibility
    if state.get("has_hr_replied"):
        raise ValueError(
            "Cannot send follow-up: HR has already replied."
        )

    if state.get("followup_sent_at"):
        raise ValueError(
            "Follow-up has already been sent."
        )

    # 2. Retrieve relevant university information
    retrieval_query = """
    Retrieve information about Srinath University
    relevant to campus recruitment and placement opportunities.

    Focus on:
    - Academic programs and student specializations.
    - Campus placement activities.
    - Corporate recruitment opportunities.
    - Institutional strengths relevant to employers.
    """

    college_context = retrieve_context(
        query=retrieval_query,
        k=4
    )

    # 3. Generate follow-up message
    prompt = f"""
    You are a professional college placement coordinator
    representing Srinath University.

    You previously contacted an HR professional on LinkedIn
    regarding campus recruitment and placement opportunities.

    HR NAME:
    {state.get("hr_name") or "there"}

    PREVIOUS CONVERSATION:
    {state.get("conversation_history", [])}

    UNIVERSITY INFORMATION:
    {college_context}

    INSTRUCTIONS:

    1. Write a polite and professional follow-up
       to the previous campus placement outreach.

    2. Briefly remind the HR about the earlier message
       and the university placement brochure.

    3. Express continued interest in discussing
       campus recruitment opportunities.

    4. Keep the message concise, approximately
       40-60 words.

    5. Do not sound pushy or demanding.

    6. Do not assume the HR has seen the previous message.

    7. Do not invent university information or make
       unsupported claims.

    8. Return only the LinkedIn follow-up message.
    """

    response = await llm.ainvoke(prompt)

    followup_message = response.content[0]["text"]

    if not isinstance(followup_message, str):
        raise TypeError(
            "Gemini returned an unexpected response format."
        )

    followup_message = followup_message.strip()

    if not followup_message:
        raise ValueError(
            "Gemini generated an empty follow-up."
        )

    # 4. Save the draft in LangGraph state
    return {
        "followup_message": followup_message,
        "drafted_reply": followup_message,
        "approval_status": "pending",
        "pending_message_type": "followup"
    }





def check_followup_eligibility(state: HRState):

    if state.get("has_hr_replied"):
        return {
            "followup_due": False,
            "status": "REPLIED"
        }

    if state.get("followup_sent_at"):
        return {
            "followup_due": False,
            "status": "FOLLOWUP_SENT"
        }

    initial_message_at = state.get("initial_message_at")

    if not initial_message_at:
        return {
            "followup_due": False,
            "error": "Initial message timestamp is missing."
        }

    try:
        initial_time = datetime.fromisoformat(
            initial_message_at.replace("Z", "+00:00")
        )

        if initial_time.tzinfo is None:
            initial_time = initial_time.replace(
                tzinfo=timezone.utc
            )

    except ValueError:
        raise ValueError("Invalid initial_message_at timestamp.")

    followup_due_at = initial_time + timedelta(hours=48)
    now = datetime.now(timezone.utc)

    if now >= followup_due_at:
        status = "NEEDS_FOLLOWUP"
        followup_due = True
    else:
        status = "AWAITING_REPLY"
        followup_due = False

    save_lead(
        profile_url=state["profile_url"],
        hr_name=state.get("hr_name"),
        status=status,
        has_hr_replied=False,
        followup_due_at=followup_due_at.isoformat()
    )

    return {
        "followup_due": followup_due,
        "followup_due_at": followup_due_at.isoformat(),
        "status": status
    }




async def send_followup(
    state: HRState,
    browser_queue: BrowserQueue
):

    profile_url = state["profile_url"]

    # 1. Verify human approval
    if state.get("approval_status") not in ["approved", "edited"]:
        raise PermissionError(
            "Cannot send follow-up without approval."
        )

    approved_message = state.get("approved_reply")

    if not approved_message or not approved_message.strip():
        raise ValueError("Approved follow-up message is empty.")

    # 2. Check current conversation again
    conversation = await browser_queue.submit(
        browser_queue.browser.read_conversation,
        profile_url
    )

    hr_messages = [
        message for message in conversation
        if message["is_from_hr"]
    ]

    # 3. Stop if HR has replied
    if hr_messages:

        latest_message = hr_messages[-1]

        latest_timestamp = latest_message.get("timestamp")

        observed_at = datetime.now(timezone.utc).isoformat()

        recorded = mark_hr_replied(
            profile_url=profile_url,
            last_processed_hr_timestamp=latest_timestamp,
            last_observation_at=observed_at
        )

        if not recorded:
            raise RuntimeError(
                "HR reply detected, but database update failed."
            )

        return {
            "conversation_history": conversation,
            "latest_hr_message": latest_message["message"],
            "last_processed_hr_timestamp": latest_timestamp,
            "has_hr_replied": True,
            "last_observation_at": observed_at,
            "status": "REPLIED",
            "followup_due": False,
            "approval_status": "not_required",
            "approved_reply": None,
            "pending_message_type": None
        }

    # 4. Verify follow-up eligibility again
    if state.get("followup_sent_at"):
        raise PermissionError("Follow-up has already been sent.")

    if not state.get("followup_due"):
        raise PermissionError("Follow-up is no longer due.")

    # 5. Atomically claim the follow-up in SQLite
    claimed = mark_followup_sending(profile_url)

    if not claimed:
        raise PermissionError(
            "Follow-up could not be claimed. "
            "Check the database status before retrying."
        )

    # 6. Send through BrowserQueue
    try:
        result = await browser_queue.submit(
            browser_queue.browser.send_reply_message,
            profile_url,
            approved_message,
            True
        )

    except Exception:
        # Leave SENDING_FOLLOWUP in SQLite.
        # The outcome may be uncertain; do not retry automatically.
        raise

    if result.get("status") != "send_clicked":
        raise RuntimeError(
            "Follow-up outcome is uncertain. Manual review required."
        )

    # 7. Persist successful click acknowledgement
    recorded = mark_followup_sent(profile_url)

    if not recorded:
        raise RuntimeError(
            "Send button was clicked, but SQLite update failed. "
            "Manual review required."
        )

    sent_at = datetime.now(timezone.utc).isoformat()

    return {
        "followup_sent_at": sent_at,
        "status": "FOLLOWUP_SENT",
        "followup_due": False,
        "approval_status": "approved",
        "pending_message_type": None
    }



def extract_search_config(user_prompt: str):

    prompt = f"""
    Extract the LinkedIn HR search configuration from the user's request.

    Rules:
    1. Extract concise search keywords suitable for LinkedIn.
    2. Extract the requested number of HR professionals.
    3. If no number is specified, use 10.
    4. Do not invent additional requirements.

    User request:
    {user_prompt}
    """

    structured_llm = llm.with_structured_output(SearchConfig)

    config = structured_llm.invoke(prompt)

    return config.model_dump()

  
def create_initial_state(user_prompt: str) -> DiscoveryState:

    config = extract_search_config(user_prompt)

    initial_state = {
        "search_keywords": config["search_keywords"],
        "target_count": config["target_count"],
        "search_page": 1,

        "discovered_hrs": [],
        "processed_urls": [],

        "sent_count": 0,
        "skipped_count": 0,

        "has_more_pages": True,

        "errors": []
    }

    return initial_state

def create_connection_initial_state(user_prompt: str) -> ConnectionState:

    config = extract_search_config(user_prompt)

    initial_state = {
        "search_keywords": config["search_keywords"],
        "target_count": config["target_count"],
        "search_page": 1,

        "sent_count": 0,

        "has_more_pages": True,

        "errors": []
    }

    return initial_state
