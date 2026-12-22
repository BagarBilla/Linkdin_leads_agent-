
from langgraph.graph import StateGraph, START, END

from app.graph.state import DiscoveryState, HRState, ConnectionState


from app.graph.nodes import (
    create_discovery_node,
    monitor_conversation,
    detect_reply,
    draft_reply,
    draft_followup,
    check_followup_eligibility,
    approval_node,
    send_reply,
    send_followup,
    create_send_connection_req
)


#Graph 0: connection req
def build_connection_graph(browser_queue):

    graph = StateGraph(ConnectionState)

    connection_node = create_send_connection_req(
        browser_queue=browser_queue
    )
    
    graph.add_node(
        "connection_node",
        connection_node
    )

    graph.add_edge(START, "connection_node")
    graph.add_edge("connection_node", END)

    return graph.compile()


# ==========================================
# GRAPH 1: INITIAL HR DISCOVERY AND OUTREACH
# ==========================================

def build_discovery_graph(browser_queue,):

    graph = StateGraph(DiscoveryState)

    discovery_node = create_discovery_node(
        browser_queue=browser_queue,
    )

    graph.add_node("discover_hrs", discovery_node)

    graph.add_edge(START, "discover_hrs")
    graph.add_edge("discover_hrs", END)

    return graph.compile()





# ==========================================
# GRAPH 2: INDIVIDUAL HR LIFECYCLE
# ==========================================

def route_after_detection(state: HRState):

    if state.get("latest_hr_message"):
        return "draft_reply"

    return "check_followup"


def route_after_followup_check(state: HRState):

    if state.get("followup_due"):
        return "draft_followup"

    return "end"


def route_after_approval(state: HRState):

    if state.get("approval_status") not in ["approved", "edited"]:
        return "end"

    if state.get("pending_message_type") == "followup":
        return "send_followup"

    if state.get("pending_message_type") == "reply":
        return "send_reply"

    return "end"



def build_hr_lifecycle_graph(browser_queue, checkpointer):

    graph = StateGraph(HRState)

    # Browser-dependent nodes

    async def monitor_node(state: HRState):
        return await monitor_conversation(state, browser_queue)

    async def send_reply_node(state: HRState):
        return await send_reply(state, browser_queue)

    async def send_followup_node(state: HRState):
        return await send_followup(state, browser_queue)
    
    def route_after_followup_send(state: HRState):
        if state.get("latest_hr_message"):
            return "draft_reply"

        return "end"

    # Register nodes

    graph.add_node("monitor_conversation", monitor_node)
    graph.add_node("detect_reply", detect_reply)
    graph.add_node("check_followup", check_followup_eligibility)
    graph.add_node("draft_reply", draft_reply)
    graph.add_node("draft_followup", draft_followup)
    graph.add_node("approval_node", approval_node)
    graph.add_node("send_reply", send_reply_node)
    graph.add_node("send_followup", send_followup_node)

    # Start

    graph.add_edge(START, "monitor_conversation")
    graph.add_edge("monitor_conversation", "detect_reply")

    # Decide whether HR has sent a new message

    graph.add_conditional_edges(
        "detect_reply",
        route_after_detection,
        {
            "draft_reply": "draft_reply",
            "check_followup": "check_followup"
        }
    )

    # Follow-up eligibility

    graph.add_conditional_edges(
        "check_followup",
        route_after_followup_check,
        {
            "draft_followup": "draft_followup",
            "end": END
        }
    )

    # Both message types use the same approval node

    graph.add_edge("draft_reply", "approval_node")
    graph.add_edge("draft_followup", "approval_node")

    # Choose the correct sending node after approval

    graph.add_conditional_edges(
        "approval_node",
        route_after_approval,
        {
            "send_reply": "send_reply",
            "send_followup": "send_followup",
            "end": END
        }
    )

    graph.add_edge("send_reply", END)
    graph.add_conditional_edges(
    "send_followup",
    route_after_followup_send,
    {
        "draft_reply": "draft_reply",
        "end": END
    }
    )

    return graph.compile(checkpointer=checkpointer)
