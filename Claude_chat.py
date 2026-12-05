import argparse
from pathlib import Path
import time
from playwright.sync_api import sync_playwright

CDP_PORT = 9222


def parse_args():
    parser = argparse.ArgumentParser(description="Open or create a Claude chat and optionally inject context.")
    parser.add_argument("chat_name", nargs="+", help="Name/topic of the chat, e.g. accelerators")
    parser.add_argument("--context-file", type=Path, default=None, help="Optional handoff .txt/.md file to paste")
    args = parser.parse_args()
    return " ".join(args.chat_name).strip(), args.context_file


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


def send_prompt(page, text: str):
    editor = page.locator('div.ProseMirror[contenteditable="true"]').first
    editor.wait_for(timeout=15000)
    editor.click()
    page.keyboard.insert_text(text)
    page.keyboard.press("Enter")


def rename_current_chat(page, chat_name: str) -> bool:
    """Rename the active chat via header dropdown or sidebar row menu."""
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
    chat_name, context_file = parse_args()
    context_text = ""
    if context_file and context_file.exists():
        context_text = context_file.read_text(encoding="utf-8").strip()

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
            if context_text:
                send_prompt(page, f"Continuing '{chat_name}'. Handoff context:\n\n{context_text}")
                time.sleep(1.5)
            return

        # 2. Otherwise start a new chat and initialize the thread
        if "/new" not in page.url:
            page.goto("https://claude.ai/new", wait_until="domcontentloaded")

        init_msg = (
            f"Session topic: {chat_name}. Handoff context:\n\n{context_text}"
            if context_text
            else f"Session topic: {chat_name}. Ready."
        )
        send_prompt(page, init_msg)

        page.wait_for_url("**/chat/**", timeout=20000)
        time.sleep(2.5)

        # 3. Rename the new chat to chat_name
        if rename_current_chat(page, chat_name):
            print(f"Created and named new chat: '{chat_name}'")
        else:
            print(f"Created new chat for '{chat_name}' (could not auto-rename).")


if __name__ == "__main__":
    main()