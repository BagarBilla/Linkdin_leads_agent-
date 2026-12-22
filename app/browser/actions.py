
from pathlib import Path
from playwright.async_api import async_playwright
from urllib.parse import quote_plus


BASE_DIR = Path(__file__).resolve().parents[2]
BROWSER_PROFILE = BASE_DIR / "browser_data" / "linkedin_profile"

INITIAL_ATTACHMENT_PATH =   BASE_DIR / "data" / "resumes" / "Srinath_University_Placement_Brochure.pdf"


class LinkedInBrowser:

    def __init__(self):
        self.playwright = None
        self.context = None
        self.page = None

    async def start(self):
        self.playwright = await async_playwright().start()

        self.context = await self.playwright.chromium.launch_persistent_context(
            user_data_dir=str(BROWSER_PROFILE),
            headless=False,
            viewport={"width": 1440, "height": 900}
        )

        self.page = (
            self.context.pages[0]
            if self.context.pages
            else await self.context.new_page()
        )

        print("LinkedIn browser started.")

    async def open_linkedin(self):
        await self.page.goto(
            "https://www.linkedin.com/feed/",
            wait_until="domcontentloaded"
        )

        print("LinkedIn opened.")

    async def open_profile(self, profile_url: str):
        if not profile_url.startswith("https://www.linkedin.com/in/"):
            raise ValueError("Invalid LinkedIn profile URL")

        await self.page.goto(
            profile_url,
            wait_until="domcontentloaded"
        )

        await self.page.locator("main").wait_for(timeout=15000)

        print(f"Opened profile: {profile_url}")

   
    
    async def search_hr_and_connect(self, keywords="HR Recruiter",page= 1):
        search_url = (
            "https://www.linkedin.com/search/results/people/"
            f"?keywords={quote_plus(keywords)}"f"&page={page}"
        )

        await self.page.goto(
            search_url,
            wait_until="domcontentloaded"
        )

        await self.page.locator("main").wait_for(
            state="visible",
            timeout=15000
        )

        await self.page.wait_for_timeout(3000)

        profile_links = self.page.locator(
            'main a[href*="/in/"]'
        )

        total = await profile_links.count()

        leads = []
        seen_urls = set()

        for i in range(total):
            profile = profile_links.nth(i)

            paragraphs = await profile.locator("p").all_inner_texts()

            if not paragraphs:
                continue

            name = paragraphs[0].split("•")[0].strip()

            headline = paragraphs[1].strip() if len(paragraphs) > 1 else ""
            location = paragraphs[2].strip() if len(paragraphs) > 2 else ""

            profile_url = await profile.get_attribute("href")

            if not profile_url:
                continue

            if profile_url.startswith("/"):
                profile_url = "https://www.linkedin.com" + profile_url

            if profile_url in seen_urls:
                continue

            seen_urls.add(profile_url)

            button = profile.locator("button").first

            connection_status = (
                (await button.inner_text()).strip()
                if await button.count() > 0
                else "Unknown"
            )


            if connection_status == "Connect":
                try:
                    # 1. Scroll the button into view first
                    await button.scroll_into_view_if_needed()
                    await self.page.wait_for_timeout(500)

                    # 2. Click using force=True (bypasses overlay/intercept issues)
                    await button.click(force=True)
                    await self.page.wait_for_timeout(1000)

                    # 3. Handle LinkedIn's "Add a note" modal if it pops up
                    send_without_note = self.page.get_by_role("button", name="Send without a note")
                    if await send_without_note.is_visible(timeout=2000):
                        await send_without_note.click()
                        await self.page.wait_for_timeout(500)

                    lead_status = "Success"
                except Exception as e:
                    print(f"Failed to click Connect for {name}: {e}")
                    lead_status = "CLICK_FAILED"

            elif connection_status == "Pending":
                lead_status = "REQUEST_SENT"

            elif connection_status in ["Message", "Following"]:
                lead_status = "CONNECTED"

            else:
                lead_status = "UNKNOWN"

            leads.append({
                "name": name,
                "headline": headline,
                "location": location,
                "profile_url": profile_url,
                "connection_status": connection_status,
                "status": lead_status
            })
        return leads
 
    async def search_connected_hrs(self, keywords, page=1):
        """
            Search existing first-degree LinkedIn connections
            and return matching HR professionals.
        """
        search_url = (
               "https://www.linkedin.com/search/results/people/"
               f"?keywords={quote_plus(keywords)}"
               f"&page={page}"
               "&network=%5B%22F%22%5D"
           )

        await self.page.goto(
            search_url,
            wait_until="domcontentloaded"
        )
        
        await self.page.locator("main").wait_for(
            state="visible",
            timeout=15000
        )

        await self.page.wait_for_timeout(3000)

        profile_links = self.page.locator(
            'main a[href*="/in/"]'
        )

        total = await profile_links.count()

        leads = []
        seen_urls = set()

        for i in range(total):
            profile = profile_links.nth(i)

            paragraphs = await profile.locator("p").all_inner_texts()

            if not paragraphs:
                continue

            name = paragraphs[0].split("•")[0].strip()

            profile_url = await profile.get_attribute("href")

            if not profile_url:
                continue

            if profile_url.startswith("/"):
                profile_url = "https://www.linkedin.com" + profile_url

            if profile_url in seen_urls:
                continue

            seen_urls.add(profile_url)

            leads.append({
                "name": name,
                "profile_url": profile_url,
                "connection_status": "CONNECTED"
            })

        print(f"\nFound {len(leads)} connected profiles for: {keywords}")

        for lead in leads:
            print(
                lead["name"],
                lead["profile_url"]
            )

        return leads




    async def open_conversation(self, profile_url):
        """
        Open an existing LinkedIn conversation.
        """

        # Step 1: Open HR profile
        await self.page.goto(
            profile_url,
            wait_until="commit",
            timeout=60000
        )

        # Step 2: Wait for profile content
        await self.page.locator("main").wait_for(
            state="visible",
            timeout=30000
        )

        # Step 3: Find Message link
        message_link = self.page.locator(
            'a[href*="/messaging/compose/"]'
        ).first

        await message_link.wait_for(
            state="attached",
            timeout=15000
        )

        # Step 4: Extract conversation URL
        conversation_url = await message_link.get_attribute("href")

        if not conversation_url:
            raise Exception("Could not find conversation URL")

        print("Opening conversation URL...")

        # Step 5: Navigate directly to conversation
        await self.page.goto(
            conversation_url,
            wait_until="commit",
            timeout=60000
        )

        # Wait for the conversation interface
        await self.page.locator(".msg-thread").wait_for(
            state="visible",
            timeout=30000
        )

        print("Conversation opened successfully!")

        return True

    
    async def send_message(self, message: str, approved: bool = True):

        if not message or not message.strip():
            raise ValueError("Message cannot be empty.")

        if not approved:
            return {
                "status": "awaiting_approval",
                "message": message
            }

        composer = self.page.locator(
            ".msg-form__contenteditable[contenteditable='true']"
        )

        send_button = self.page.locator(
            ".msg-form__send-button"
        )

        await composer.wait_for(
            state="visible",
            timeout=15000
        )

        # Focus the editor and enter text using keyboard input
        await composer.click()
        await composer.fill(message)

        # Allow LinkedIn to process the editor input
        await self.page.wait_for_timeout(1000)

        # Debug: inspect the current editor and button state
        editor_text = await composer.inner_text()
        button_disabled = await send_button.is_disabled()

        print("Editor content:", repr(editor_text))
        print("Send button disabled:", button_disabled)

        if not editor_text.strip():
            raise RuntimeError("Message was not entered into the editor.")

        # Wait for LinkedIn to enable the button
        await self.page.wait_for_function("""
            () => {
                const button = document.querySelector(
                    '.msg-form__send-button'
                );

                return button && !button.disabled;
            }
        """, timeout=10000)

        await send_button.click()

        print("Message sent successfully.")
        await self.page.wait_for_timeout(1000)

        return {
            "status": "sent",
            "message": message
        }




    async def read_conversation(self, profile_url):

        # 1. Open the conversation
        opened = await self.open_conversation(profile_url)

        if not opened:
            raise RuntimeError("Could not open LinkedIn conversation.")

        message_list = self.page.locator(".msg-s-message-list")
        
        try:
            await message_list.wait_for(
                state="attached",
                timeout=5000
            )
        
        except Exception:
            print("No message list found after waiting. Conversation is empty.")
            return []

        # Existing message extraction logic
        messages_locator = self.page.locator(
            'div[data-view-name="message-list-item"]'
        )

        print("\n--- Loading Conversation History ---")

        no_new_messages = 0

        for i in range(20):

            count_before = await messages_locator.count()

            await message_list.hover()
            await self.page.mouse.wheel(0, -1000)

            await self.page.wait_for_timeout(2000)

            count_after = await messages_locator.count()

            print(f"Scroll {i + 1}: {count_before} -> {count_after}")

            if count_after > count_before:
                no_new_messages = 0
            else:
                no_new_messages += 1

            if no_new_messages >= 2:
                break

        print(f"\nTotal messages loaded: {await messages_locator.count()}")

        # Extract messages
        conversation = []
        previous_sender = None

        for i in range(await messages_locator.count()):

            message = messages_locator.nth(i)

            body_locator = message.locator(
                ".msg-s-event-listitem__body"
            )

            if await body_locator.count() == 0:
                continue

            body = (await body_locator.first.inner_text()).strip()

            sender_locator = message.locator(
                ".msg-s-message-group__name"
            )

            timestamp_locator = message.locator(
                ".msg-s-message-group__timestamp"
            )

            sender = (
                (await sender_locator.first.inner_text()).strip()
                if await sender_locator.count() > 0
                else previous_sender
            )

            if sender:
                previous_sender = sender

            timestamp = (
                (await timestamp_locator.first.inner_text()).strip()
                if await timestamp_locator.count() > 0
                else None
            )

            is_from_hr = await message.evaluate(
                "(el) => el.classList.contains('msg-s-event-listitem--other')"
            )

            conversation.append({
                "sender": sender,
                "message": body,
                "timestamp": timestamp,
                "is_from_hr": is_from_hr
            })

        return conversation



    async def send_initial_message(
        self,
        profile_url: str,
        message: str
    ):
        """
        Opens an HR conversation, composes the initial message,
        attaches the predefined PDF and sends everything.
        """
    
        # 1. Validate inputs.
        if not profile_url:
            raise ValueError("Profile URL is required.")
    
        if not message or not message.strip():
            raise ValueError("Initial message cannot be empty.")
    
        if not INITIAL_ATTACHMENT_PATH.is_file():
            raise FileNotFoundError(
                f"Initial attachment not found: {INITIAL_ATTACHMENT_PATH}"
            )
    
        # 2. Open the conversation.
        opened = await self.open_conversation(profile_url)
    
        if not opened:
            raise RuntimeError("Could not open LinkedIn conversation.")
    
        # 3. Locate the message editor.
        composer = self.page.locator(
            ".msg-form__contenteditable[contenteditable='true']"
        )
    
        await composer.wait_for(
            state="visible",
            timeout=15000
        )
    
        # 4. Compose the initial message.
        await composer.click()
        await composer.fill(message)
    
        # 5. Attach the predefined PDF.
        file_input = self.page.locator(
            'input[type="file"][accept*=".pdf"]'
        )
    
        await file_input.wait_for(
            state="attached",
            timeout=10000
        )
    
        await file_input.set_input_files(
            str(INITIAL_ATTACHMENT_PATH)
        )
    
        # 6. Verify the message.
        editor_text = await composer.inner_text()
        editor_content = await composer.text_content()

        expected_text = " ".join(message.split())
        actual_text = " ".join((editor_text or "").split())

        if not actual_text:
            raise RuntimeError("Message editor is empty.")

        if expected_text not in actual_text:
            raise RuntimeError(
                "Message verification failed. See debug output."
            )
    
        # 7. Verify the attachment.
        attachment = self.page.locator(
            ".msg-form__attachment-preview"
        )
    
        await attachment.wait_for(
            state="visible",
            timeout=20000
        )
    
        attachment_text = await attachment.inner_text()
    
        if INITIAL_ATTACHMENT_PATH.name not in attachment_text:
            raise RuntimeError(
                "Initial attachment verification failed."
            )
    
        # 8. Wait until LinkedIn enables the Send button.
        send_button = self.page.locator(
            ".msg-form__send-button"
        )
    
        await send_button.wait_for(
            state="visible",
            timeout=10000
        )
    
        await self.page.wait_for_function("""
            () => {
                const button = document.querySelector(
                    '.msg-form__send-button'
                );
    
                return button && !button.disabled;
            }
        """, timeout=15000)
    
        # 9. Send the initial message and attachment.
        await send_button.click()
    
        print("Initial message sent.")
        print("Attachment:", INITIAL_ATTACHMENT_PATH.name)
    
        return {
            "status": "send_clicked",
            "profile_url": profile_url,
            "message": message,
            "attachment": INITIAL_ATTACHMENT_PATH.name
        }
    

    async def send_reply_message(
        self,
        profile_url: str,
        message: str,
        approved: bool = False
    ):
        """
        Prepare an HR reply and send it only after human approval.
        """

        if not profile_url:
            raise ValueError("Profile URL is required.")

        if not message or not message.strip():
            raise ValueError("Reply message cannot be empty.")

        # 1. Open the HR conversation.
        opened = await self.open_conversation(profile_url)

        if not opened:
            raise RuntimeError("Could not open conversation.")

        # 2. Locate the message editor.
        composer = self.page.locator(
            ".msg-form__contenteditable[contenteditable='true']"
        )

        await composer.wait_for(
            state="visible",
            timeout=15000
        )

        # 3. Compose the reply.
        await composer.click()
        await composer.fill(message)

        # 4. Verify the composed message.
        editor_text = await composer.inner_text()

        expected = " ".join(message.split())
        actual = " ".join((editor_text or "").split())

        if expected not in actual:
            raise RuntimeError("Reply composition failed.")

        # 5. Wait for human approval.
        if not approved:
            return {
                "status": "awaiting_approval",
                "profile_url": profile_url,
                "message": message
            }

        # 6. Send only after approval.
        send_button = self.page.locator(
            ".msg-form__send-button"
        )

        await self.page.wait_for_function("""
            () => {
                const button = document.querySelector(
                    '.msg-form__send-button'
                );

                return button && !button.disabled;
            }
        """, timeout=15000)

        await send_button.click()

        print("Approved reply sent successfully.")

        return {
            "status": "send_clicked",
            "profile_url": profile_url,
            "message": message
        }

    
    
    async def close(self):
        if self.context:
            await self.context.close()

        if self.playwright:
            await self.playwright.stop()

        print("Browser closed.")
