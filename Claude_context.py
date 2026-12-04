import sys
import time
from pathlib import Path
from playwright.sync_api import sync_playwright

CDP_URL = "http://localhost:9222"
CONTEXT_DIR = Path(__file__).with_name("context")
PREFIX = "context"

MASTER_PROMPT = """Write a strict handoff summary of this entire thread in around 500 words (hard cap: 550 words). Use ONLY these six exact headings and concise bullet points under each—no intro, no outro, no fluff, no filler prose. Preserve exact file names, flags, ports, URLs, thresholds, metrics, commands, and constraints.

## Goal
* State the primary objective, target system/workflow, and key operational constraints.

## Current Status
* List what is currently built, configured, running, or working right now.
* Note exact scripts, files, ports, thresholds, or active states.

## Decisions/Paths
* List architectural choices, approaches chosen, and approaches explicitly rejected or avoided.
* Include exact names, flags, intervals, or handoff choices.

## What Went Wrong
* List every bug, failure, timeout, side effect, or false lead encountered.
* Include exact error messages, symptoms, or behavioral mismatches.

## Positive Debugging Steps
* List every diagnostic check, fix, or workaround that narrowed down or solved an issue.
* Include what worked and why.

## Next Step
* Give the immediate concrete action(s) to execute next, in order.
* Include exact commands, edits, or handoff instructions for the next chat/account."""


def next_context_file(folder: Path, prefix: str = "context") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    max_idx = 0
    for item in folder.iterdir():
        if item.is_file() and item.suffix.lower() == ".txt" and item.stem.startswith(prefix):
            suffix = item.stem[len(prefix):]
            if suffix.isdigit():
                max_idx = max(max_idx, int(suffix))
    return folder / f"{prefix}{max_idx + 1}.txt"


def get_claude_page(browser):
    for ctx in browser.contexts:
        for pg in reversed(ctx.pages):
            if "claude.ai" in pg.url:
                return pg
    return None


def get_assistant_messages(page):
    return page.evaluate("""() => {
        const nodes = Array.from(document.querySelectorAll(
            '[data-testid="assistant-message"], .font-claude-response, [class*="assistant"]'
        ));
        const texts = nodes
            .map(el => (el.innerText || '').trim())
            .filter(t => t.length > 0);
        if (texts.length > 0) return texts;

        const main = document.querySelector('main');
        return main ? [(main.innerText || '').trim()] : [];
    }""")


def wait_for_reply(page, prev_count, prev_last_text, timeout_sec=90, settle_sec=2.5):
    deadline = time.time() + timeout_sec
    last_change = time.time()
    latest = ""

    while time.time() < deadline:
        msgs = get_assistant_messages(page)
        if msgs:
            curr_last = msgs[-1]
            changed = (len(msgs) > prev_count) or (curr_last != prev_last_text)
            if changed and curr_last != latest:
                latest = curr_last
                last_change = time.time()
            elif latest and (time.time() - last_change) >= settle_sec:
                return latest
        time.sleep(0.5)

    return latest


def send_and_capture(prompt_text: str) -> str:
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP_URL, timeout=5000)
        page = get_claude_page(browser)
        if page is None:
            raise RuntimeError("No open claude.ai tab found over CDP.")

        page.bring_to_front()

        before_msgs = get_assistant_messages(page)
        prev_count = len(before_msgs)
        prev_last = before_msgs[-1] if before_msgs else ""

        composer = page.locator('[contenteditable="true"], textarea').last
        composer.wait_for(state="visible", timeout=5000)
        composer.click()
        page.keyboard.press("Control+A")
        page.keyboard.press("Backspace")
        page.keyboard.insert_text(prompt_text)
        page.keyboard.press("Enter")

        reply = wait_for_reply(page, prev_count, prev_last)
        if not reply:
            raise RuntimeError("Timed out waiting for Claude response.")

        try:
            page.evaluate("(txt) => navigator.clipboard?.writeText(txt)", reply)
        except Exception:
            pass

        return reply


def main():
    print("Injecting 500-word master handoff prompt into active claude.ai tab...", flush=True)
    result = send_and_capture(MASTER_PROMPT).strip()
    out_path = next_context_file(CONTEXT_DIR, PREFIX)
    out_path.write_text(result + "\n", encoding="utf-8")
    words = len(result.split())
    print(f"Dumped {words} words to {out_path}", flush=True)
    print("\n--- CAPTURED HANDOFF ---\n", flush=True)
    print(result, flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)