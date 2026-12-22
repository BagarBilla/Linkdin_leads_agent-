# LinkedIn Leads Agent

An automated LinkedIn HR outreach and placement lifecycle agent built with **LangGraph**, **Playwright**, **Google Gemini**, **ChromaDB**, **SQLite**, and a **Streamlit** control dashboard.

The agent discovers HR professionals on LinkedIn, sends connection requests, personalizes initial campus-placement outreach with a RAG knowledge base and attached brochure PDF, monitors ongoing conversations on a scheduled heartbeat, and pauses for **human-in-the-loop (HITL)** approval before sending replies or 48-hour follow-ups.

---

## Key Features

- **Connection Requests Workflow (`connection_graph`)**: Searches LinkedIn People by extracted keywords and sends connection requests up to your target count.
- **Initial Placement Outreach (`discovery_graph`)**: Searches 1st-degree HR connections, checks existing chat history to avoid duplicates, retrieves university details from ChromaDB, drafts a personalized outreach message with Gemini, and sends it with `data/resumes/Srinath_University_Placement_Brochure.pdf` attached.
- **Automated Heartbeat & HR Lifecycle (`hr_graph`)**: Periodically scans active leads in `app/database/leads.db`, detects new HR replies or 48-hour follow-up eligibility, drafts contextual responses, and pauses at a LangGraph `interrupt` for human approval.
- **Stacked Human Approval Queue (Streamlit UI)**: View and triage multiple queued approval interrupts across all active HR threads—inspect full conversation history, approve as-is, edit before sending, or reject drafts.
- **Leads & Knowledge Base Management**: Explore SQLite lead statuses and checkpoint conversation logs, re-ingest the placement brochure PDF into ChromaDB, and test semantic retrieval.

---

## Requirements

- **OS**: Windows, macOS, or Linux (with a graphical desktop environment for LinkedIn login and visible Playwright browser automation)
- **Python**: 3.11 or newer
- **Google Gemini API Key**: Required for LLM message generation (`gemini-2.5-flash`) and embeddings (`models/gemini-embedding-001`)
- **LinkedIn Account**: Used inside a persistent Chromium profile (`browser_data/linkedin_profile`)
- **Placement Brochure PDF**: Placed at `data/resumes/Srinath_University_Placement_Brochure.pdf`

---

## Installation

### 1. Clone the repository

```bash
git clone <your-repo-url>
cd Linkdin_leeds_agent
```

### 2. Create and activate a Python environment

Using `conda`:

```bash
conda create -n linkedin-agent python=3.11 -y
conda activate linkedin-agent
```

Or using `venv`:

```bash
python -m venv .venv
# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
source .venv/bin/activate
```

### 3. Install Python dependencies

```bash
pip install -r requirements.txt
```

### 4. Install Playwright Chromium browser

```bash
playwright install chromium
```

### 5. Configure environment variables

Create a `.env` file in the project root:

```env
GOOGLE_API_KEY=your_google_gemini_api_key_here
EMBEDDING_MODEL=models/gemini-embedding-001
```

> **Note:** Never commit `.env`, `checkpoints.db`, `app/database/leads.db`, `data/chroma_db/`, or `browser_data/` to Git. These are excluded in `.gitignore`.

---

## First-Time Setup

### 1. Ingest the Placement Brochure into ChromaDB

Run the ingestion script once (or click **Re-ingest placement brochure into ChromaDB** inside the Streamlit UI's **Knowledge base** page):

```bash
python -m app.knowledge.ingest
```

This extracts text from `data/resumes/Srinath_University_Placement_Brochure.pdf`, splits it into chunks, generates Gemini embeddings, and stores them in `data/chroma_db/`.

### 2. Log in to LinkedIn (Save Persistent Browser Session)

Before running any automated workflow, initialize the Playwright browser profile and log in manually:

```bash
python -m app.browser.session
```

1. A Chromium window opens at `https://www.linkedin.com/`.
2. Sign in to your LinkedIn account (complete any 2FA/security verification if prompted).
3. Return to the terminal and press **Enter** to save the session under `browser_data/linkedin_profile/` and close the browser.

---

## How to Run & Use

### Option A: Streamlit Web UI (Recommended)

Launch the Streamlit dashboard from the project root:

```bash
streamlit run streamlit_app.py
```

#### Using the UI

1. **Start the Agent Runtime (Sidebar)**:
   - Configure whether the **Auto-heartbeat scheduler** should run and set the interval (default: `4.0` hours).
   - Click **Start runtime** to initialize Playwright (`BrowserQueue`), `checkpoints.db`, all three LangGraph workflows, and the optional heartbeat loop.
2. **Agent control & workflows**:
   - View live KPIs (tracked leads, pending approvals, awaiting reply, replied/follow-up sent).
   - Choose **Connection requests** or **Initial placement outreach**, type a natural-language request (e.g., *"Find 10 HR recruiters at software companies in Pune"*), click **Preview configuration** to verify extracted keywords and target count, and click **Start** to run it in the background.
   - Monitor running tasks and runtime logs in real time.
3. **Approval queue (Human-in-the-Loop Stack)**:
   - Whenever the heartbeat detects an HR reply or a due 48-hour follow-up, LangGraph pauses at `approval_node` and queues the draft here.
   - When multiple leads generate drafts at once, they appear in the left-hand **Approval stack**.
   - Select any item to review the full LinkedIn conversation history, edit the drafted message if desired, and click **Approve & send**, **Save edit & send**, or **Reject draft**.
   - Resolving an item automatically advances to the next pending approval in the stack.
4. **Leads & pipeline**:
   - Search and filter all leads in `app/database/leads.db` by name, URL, or lifecycle status.
   - Click any row to inspect metadata, initial outreach text, errors, and LangGraph checkpoint conversation history.
5. **Knowledge base**:
   - Check brochure PDF and ChromaDB chunk status, trigger re-ingestion, and test semantic retrieval queries.

> **Important:** Stop the runtime from the sidebar (**Stop**) before exiting or running the CLI runner so the persistent Playwright browser profile lock is released cleanly.

### Option B: CLI Runner (Headless Terminal Mode)

If you prefer the original terminal prompt runner:

```bash
python -m app.api.main
```

---

## Project Structure

```text
Linkdin_leeds_agent/
├── app/
│   ├── api/main.py                # CLI application entrypoint
│   ├── browser/
│   │   ├── actions.py             # Playwright LinkedIn automation actions
│   │   ├── queue.py               # Centralized async BrowserQueue worker
│   │   └── session.py             # One-time manual LinkedIn login helper
│   ├── database/leads.py          # SQLite persistence for tracked leads
│   ├── graph/
│   │   ├── nodes.py               # LangGraph nodes, LLM prompts, HITL approval_node
│   │   ├── state.py               # TypedDict states (Connection, Discovery, HR)
│   │   └── workflow.py            # Compiled LangGraph workflows
│   ├── knowledge/
│   │   ├── ingest.py              # PDF chunking & ChromaDB ingestion
│   │   └── retriever.py           # Semantic context retrieval
│   └── scheduler/heartbeat.py     # Periodic lead monitoring & lifecycle runner
├── app_pages/                     # Streamlit multipage views
│   ├── workflows.py
│   ├── approvals.py
│   ├── leads.py
│   └── knowledge.py
├── ui/
│   ├── data.py                    # Read-only SQLite, Chroma, and env helpers
│   └── runtime.py                 # Background asyncio runtime & HITL manager
├── .streamlit/config.toml         # Streamlit dual-mode theme configuration
├── data/resumes/                  # Placement brochure PDF
├── streamlit_app.py               # Streamlit UI entrypoint
├── requirements.txt               # Python dependencies
├── .gitignore
└── README.md
```

---

## Troubleshooting

- **Playwright profile lock / browser fails to launch**: Make sure no other Chromium window or `app.api.main` / `app.browser.session` process is using `browser_data/linkedin_profile/`. Stop the runtime or close stray browser processes and retry.
- **LinkedIn redirects to login**: Re-run `python -m app.browser.session` to refresh your saved LinkedIn session cookies.
- **Approve / Edit button is disabled in Approval Queue**: Ensure you clicked **Start runtime** in the sidebar, since sending an approved reply or follow-up requires an active Playwright browser session. (You can still inspect or **Reject** drafts while stopped.)
- **Gemini API errors**: Verify `GOOGLE_API_KEY` is valid in `.env` and that your quota is active.
