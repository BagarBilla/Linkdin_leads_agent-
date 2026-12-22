
from typing import TypedDict, Optional, Literal


#Connection state
class ConnectionState(TypedDict):
        search_keywords: str
        target_count: int
        search_page: int
        sent_count: int
        # Pagination
        has_more_pages: bool

        # Error tracking
        errors: list[str]


# Individual LinkedIn message
class HRMessage(TypedDict):
    sender: str
    message: str
    timestamp: Optional[str]
    is_from_hr: bool


# HR discovered through LinkedIn search
class DiscoveredHR(TypedDict):
    hr_name: Optional[str]
    profile_url: str
    headline: Optional[str]


# State for batch HR discovery and initial outreach
class DiscoveryState(TypedDict):

    # Search configuration
    search_keywords: str
    target_count: int
    search_page: int

    # Discovered HRs
    discovered_hrs: list[DiscoveredHR]
    processed_urls: list[str]

    # Processing counters
    sent_count: int
    skipped_count: int

    # Pagination
    has_more_pages: bool

    # Error tracking
    errors: list[str]


# State for an individual HR lifecycle
class HRState(TypedDict):

    # HR identification
    hr_name: Optional[str]
    profile_url: str

    # Conversation
    conversation_history: list[HRMessage]
    latest_hr_message: Optional[str]
    last_processed_hr_timestamp: Optional[str]
    has_hr_replied: bool
    last_processed_hr_fingerprint: Optional[str]

    # Message generation and HITL
    drafted_reply: Optional[str]
    approved_reply: Optional[str]
    approval_status: Literal[
        "pending",
        "approved",
        "rejected",
        "edited",
        "not_required"
    ]

    # Lifecycle tracking
    status: Literal[
        "CONNECTED",
        "INITIAL_SENT",
        "AWAITING_REPLY",
        "NEEDS_FOLLOWUP",
        "FOLLOWUP_SENT",
        "REPLIED",
        "PRE_EXISTING_CHAT",
        "SENDING_FOLLOWUP",
        "NEEDS_ATTENTION",
    ]

    # Timestamps (ISO format strings)
    initial_message_at: Optional[str]
    last_message_at: Optional[str]
    last_checked_at: Optional[str]
    followup_due_at: Optional[str]
    followup_message: Optional[str]
    followup_sent_at: Optional[str]
    last_observation_at: Optional[str]
    pending_message_type: Optional[Literal["reply", "followup"]]
    followup_due: bool

    # Error tracking
    error: Optional[str]
