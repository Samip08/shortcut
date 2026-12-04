import sys
import time
from playwright.sync_api import sync_playwright

CDP_PORT = 9222

def ensure_sidebar_visible(page):
    """Expand the sidebar if it is currently collapsed."""
    toggle = page.locator('button[aria-label*="sidebar" i], button[aria-label*="menu" i]').first
    try:
        if toggle.is_visible(timeout=1000):
            expanded = toggle.get_attribute("aria-expanded")
            if expanded == "false":
                toggle.click()
                time.sleep(0.3)
    except Exception:
        pass

def find_existing_chat(page, chat_name: str) -> bool:
    """Search sidebar chat links for an existing chat matching chat_name and open it."""
    ensure_sidebar_visible(page)
    target = chat_name.strip().lower()

    # Scroll sidebar slightly if needed to load visible recent chats
    links = page.locator('a[href*="/chat/"]')
    count = links.count()
    for i in range(count):
        item = links.nth(i)
        try:
            label = (item.inner_text() or "").strip()
            if not label:
                continue
            lines = [ln.strip().lower() for ln in label.splitlines() if ln.strip()]
            if target in lines or any(target == ln for ln in lines):
                item.scroll_into_view_if_needed()
                item.click()
                page.wait_for_url("**/chat/**", timeout=10000)
                return True
        except Exception:
            continue
    return False

def rename_current_chat(page, chat_name: str) -> bool:
    """Rename the active chat via header dropdown or sidebar row menu."""
    # Method 1: Click chat title in top header bar
    title_btn = page.locator('header button, [data-testid="chat-title-button"]').first
    try:
        if title_btn.is_visible(timeout=2000):
            title_btn.click()
            time.sleep(0.3)
            rename_opt = page.locator('[role="menuitem"]:has-text("Rename"), button:has-text("Rename")').first
            if rename_opt.is_visible(timeout=2000):
                rename_opt.click()
                inp = page.locator('input[type="text"], input:focus').first
                inp.wait_for(timeout=3000)
                inp.fill(chat_name)
                inp.press("Enter")
                return True
    except Exception:
        pass

    # Method 2: Hover active chat link in sidebar and click its options button
    try:
        if "/chat/" in page.url:
            ensure_sidebar_visible(page)
            chat_id = page.url.split("/chat/")[-1].split("?")[0]
            row = page.locator(f'a[href*="/chat/{chat_id}"]').first
            row.hover()
            time.sleep(0.2)
            menu_btn = row.locator('xpath=..').locator('button').last
            menu_btn.click(timeout=2000)
            rename_opt = page.locator('[role="menuitem"]:has-text("Rename"), button:has-text("Rename")').first
            rename_opt.click(timeout=2000)
            inp = page.locator('input[type="text"], input:focus').first
            inp.wait_for(timeout=3000)
            inp.fill(chat_name)
            inp.press("Enter")
            return True
    except Exception:
        pass

    return False

def main():
    if len(sys.argv) < 2:
        print("Usage: python claude_chat.py <chat_name>")
        sys.exit(1)

    chat_name = " ".join(sys.argv[1:]).strip()

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(f"http://localhost:{CDP_PORT}")
        ctx = browser.contexts[0]

        claude_pages = [pg for pg in ctx.pages if "claude.ai" in pg.url]
        page = claude_pages[-1] if claude_pages else ctx.new_page()
        page.bring_to_front()

        if "claude.ai" not in page.url:
            page.goto("https://claude.ai/new", wait_until="domcontentloaded")
            page.wait_for_timeout(1500)

        # 1. Enter existing chat if already present
        if find_existing_chat(page, chat_name):
            print(f"Entered existing chat: '{chat_name}'")
            return

        # 2. Otherwise start a new chat and initialize the thread
        if "/new" not in page.url:
            page.goto("https://claude.ai/new", wait_until="domcontentloaded")

        editor = page.locator('div.ProseMirror[contenteditable="true"]').first
        editor.wait_for(timeout=15000)

        editor.fill(f"Session topic: {chat_name}. Ready.")
        editor.press("Enter")

        page.wait_for_url("**/chat/**", timeout=20000)
        time.sleep(2.5)

        # 3. Rename the new chat to chat_name
        if rename_current_chat(page, chat_name):
            print(f"Created and named new chat: '{chat_name}'")
        else:
            print(f"Created new chat for '{chat_name}' (could not auto-rename).")

if __name__ == "__main__":
    main()