import time
import subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright

BRAVE_EXE = r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"
MAIN_PROFILE = Path.home() / "AppData/Local/BraveSoftware/Brave-Browser/User Data"
CDP_PORT = 9222

def ensure_brave_cdp(p):
    try:
        return p.chromium.connect_over_cdp(f"http://localhost:{CDP_PORT}")
    except Exception:
        # If Brave isn't already running with CDP, relaunch it with the debug port
        subprocess.run(["taskkill", "/F", "/IM", "brave.exe"], capture_output=True)
        time.sleep(1)
        subprocess.Popen([
            BRAVE_EXE,
            f"--user-data-dir={MAIN_PROFILE}",
            f"--remote-debugging-port={CDP_PORT}",
            "--new-window",
            "https://claude.ai"
        ])
        time.sleep(3)
        return p.chromium.connect_over_cdp(f"http://localhost:{CDP_PORT}")

def main():
    with sync_playwright() as p:
        browser = ensure_brave_cdp(p)
        ctx = browser.contexts[0]

        # Clear only claude.ai cookies so your Google accounts stay signed in
        ctx.clear_cookies(domain="claude.ai")
        ctx.clear_cookies(domain=".claude.ai")

        # Navigate any open Claude tab (or open a new one) to verify logout
        claude_pages = [pg for pg in ctx.pages if "claude.ai" in pg.url]
        page = claude_pages[-1] if claude_pages else ctx.new_page()
        page.goto("https://claude.ai/login", wait_until="domcontentloaded")

        print("Logged out of Claude! Google sessions remain intact.")

if __name__ == "__main__":
    main()