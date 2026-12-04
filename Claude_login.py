import sys
import time
import subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright

BRAVE_EXE = r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"
MAIN_PROFILE = Path.home() / "AppData/Local/BraveSoftware/Brave-Browser/User Data"
CDP_PORT = 9222

ACCOUNTS = {
    1: "samipsorathia@gmail.com",
    2: "samipsorathia.241ec248@nitk.edu.in",
    3: "d2202587@gmail.com",
    4: "daafyyii@gmail.com",
    5: "samipsorathia08@gmail.com",
}

def get_browser(p):
    try:
        return p.chromium.connect_over_cdp(f"http://localhost:{CDP_PORT}")
    except Exception:
        subprocess.Popen([
            BRAVE_EXE,
            f"--user-data-dir={MAIN_PROFILE}",
            f"--remote-debugging-port={CDP_PORT}",
            "--new-window",
            "https://claude.ai/login"
        ])
        time.sleep(3)
        return p.chromium.connect_over_cdp(f"http://localhost:{CDP_PORT}")

def main():
    if len(sys.argv) < 2 or not sys.argv[1].isdigit() or int(sys.argv[1]) not in ACCOUNTS:
        print(f"Usage: python claude_login.py <1-{len(ACCOUNTS)}>")
        sys.exit(1)

    slot = int(sys.argv[1])
    target_email = ACCOUNTS[slot]

    with sync_playwright() as p:
        browser = get_browser(p)
        ctx = browser.contexts[0]

        claude_pages = [pg for pg in ctx.pages if "claude.ai" in pg.url]
        page = claude_pages[-1] if claude_pages else ctx.new_page()
        page.bring_to_front()

        if "/login" not in page.url:
            page.goto("https://claude.ai/login", wait_until="domcontentloaded")

        # 1. Click "Continue with Google" and catch the popup window
        google_btn = page.locator('button:has-text("Continue with Google")')
        google_btn.wait_for(timeout=10000)

        with ctx.expect_page(timeout=15000) as popup_info:
            google_btn.click()

        chooser = popup_info.value
        chooser.wait_for_load_state("domcontentloaded")

        # 2. Match the exact clickable account tile by data-identifier attribute
        acc_tile = chooser.locator(f'[data-identifier="{target_email}"]').first
        acc_tile.wait_for(timeout=15000)
        acc_tile.click()

        # 3. Click "Continue" on the Google consent screen if it appears
        continue_btn = chooser.locator('button:has-text("Continue"), span:has-text("Continue")').last
        if continue_btn.is_visible(timeout=5000):
            continue_btn.click()

        # 4. Wait until Claude finishes loading
        page.wait_for_function(
            "() => window.location.hostname === 'claude.ai' && !window.location.pathname.startsWith('/login')",
            timeout=25000
        )
        print(f"Logged into Slot #{slot}: {target_email}")

if __name__ == "__main__":
    main()
    