import subprocess
import sys
import time
from pathlib import Path
from playwright.sync_api import sync_playwright

CHECKER = Path(__file__).with_name("usage_checker.py")
CDP_URL = "http://localhost:9222"
LIMIT_PCT = 85.0
INTERVAL_SEC = 30

# Set this to your next script/command, e.g. [sys.executable, "claude_logout.py"] or None
NEXT_PROCESS = None


def parse_usage_output(raw: str):
    s_pct = None
    w_pct = None
    for part in raw.strip().split():
        if part.startswith("session="):
            val = part.split("=", 1)[1]
            if val != "None":
                s_pct = float(val)
        elif part.startswith("weekly="):
            val = part.split("=", 1)[1]
            if val != "None":
                w_pct = float(val)
    return s_pct, w_pct


def lock_claude_prompts(reason: str):
    """Block typing/sending prompts in open claude.ai tabs so no more tokens get burned."""
    script = """(msg) => {
        if (window.__claudePromptLockInstalled) return;
        window.__claudePromptLockInstalled = true;

        const blockEvent = (e) => {
            const target = e.target;
            if (!target) return;
            const isComposer = target.closest?.('[contenteditable="true"], textarea, form');
            if (isComposer) {
                e.preventDefault();
                e.stopPropagation();
                e.stopImmediatePropagation?.();
                if (target.isContentEditable) target.textContent = '';
                if ('value' in target) target.value = '';
            }
        };

        document.addEventListener('keydown', blockEvent, true);
        document.addEventListener('beforeinput', blockEvent, true);
        document.addEventListener('input', blockEvent, true);
        document.addEventListener('paste', blockEvent, true);
        document.addEventListener('click', blockEvent, true);
        document.addEventListener('submit', blockEvent, true);

        const banner = document.createElement('div');
        banner.id = 'claude-guard-lock-banner';
        banner.textContent = msg;
        banner.style.cssText = [
            'position:fixed',
            'top:12px',
            'left:50%',
            'transform:translateX(-50%)',
            'z-index:999999',
            'background:#7f1d1d',
            'color:#fff',
            'padding:8px 14px',
            'border-radius:8px',
            'font:600 13px/1.3 sans-serif',
            'box-shadow:0 4px 16px rgba(0,0,0,.4)'
        ].join(';');
        document.body.appendChild(banner);
    }"""

    try:
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(CDP_URL, timeout=2500)
            for ctx in browser.contexts:
                for pg in ctx.pages:
                    if "claude.ai" in pg.url:
                        try:
                            pg.evaluate(script, reason)
                        except Exception:
                            pass
    except Exception as err:
        print(f"[LOCK WARN] Could not attach to lock prompts: {err}", flush=True)


def run_next_process():
    if not NEXT_PROCESS:
        return
    print(f"[NEXT] Starting: {' '.join(NEXT_PROCESS)}", flush=True)
    subprocess.Popen(NEXT_PROCESS)


def main():
    print(f"Polling {CHECKER.name} every {INTERVAL_SEC}s -> lock prompts & hand off at {LIMIT_PCT}%", flush=True)
    while True:
        try:
            proc = subprocess.run(
                [sys.executable, str(CHECKER)],
                capture_output=True,
                text=True,
                timeout=8,
            )
            out = (proc.stdout or "").strip()
            if proc.returncode == 0 and out:
                s_pct, w_pct = parse_usage_output(out)
                print(f"[{time.strftime('%H:%M:%S')}] Session: {s_pct}% | Weekly: {w_pct}%", flush=True)

                if (s_pct is not None and s_pct >= LIMIT_PCT) or (
                    w_pct is not None and w_pct >= LIMIT_PCT
                ):
                    msg = f"USAGE LIMIT >= {LIMIT_PCT}% (Session: {s_pct}%, Weekly: {w_pct}%) — Prompts Locked"
                    print(f"[TRIPPED] {msg}", flush=True)
                    lock_claude_prompts(msg)
                    run_next_process()
                    break
            else:
                print(f"[{time.strftime('%H:%M:%S')}] {out or 'waiting for meter'}", flush=True)
        except KeyboardInterrupt:
            print("\nStopped.", flush=True)
            break
        except Exception as err:
            print(f"[{time.strftime('%H:%M:%S')}] Retry: {err}", flush=True)

        time.sleep(INTERVAL_SEC)


if __name__ == "__main__":
    main()