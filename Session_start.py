import argparse
import csv
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE_DIR = Path(__file__).resolve().parent
CONTEXT_DIR = BASE_DIR / "context"
LEDGER_CSV = BASE_DIR / "accounts_ledger.csv"

CHAT_SCRIPT = BASE_DIR / "Claude_chat.py"
CONTEXT_SCRIPT = BASE_DIR / "Claude_context.py"
GUARD_SCRIPT = BASE_DIR / "Claude_guard.py"
LOGIN_SCRIPT = BASE_DIR / "Claude_login.py"
LOGOUT_SCRIPT = BASE_DIR / "Claude_logout.py"
CHECKER_SCRIPT = BASE_DIR / "Usage_checker.py"

CDP_URL = "http://localhost:9222"
LIMIT_PCT = 90.0
POLL_SEC = 2
SESSION_RESET_HOURS = 5  # Adjust if your Claude plan/account uses a different reset window


def parse_args():
    parser = argparse.ArgumentParser(
        prog="session_start.py",
        description="Orchestrate Claude chat sessions, 90% guard, context export, CSV ledger, and account rotation.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_start = sub.add_parser("session", help="Session commands")
    s_sub = p_start.add_subparsers(dest="session_action", required=True)

    p_run = s_sub.add_parser("start", help="Start a session with a topic/name")
    p_run.add_argument("name", help="Session / chat topic name, e.g. accelerators")
    p_run.add_argument("--account", default="current_account", help="Label for initial logged-in account")
    return parser.parse_args()


def ensure_ledger():
    if not LEDGER_CSV.exists():
        with LEDGER_CSV.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["sr_no", "context_file", "account", "replenish_at", "status"])


def load_ledger():
    ensure_ledger()
    with LEDGER_CSV.open("r", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def next_sr_no(rows) -> int:
    if not rows:
        return 1
    nums = []
    for r in rows:
        try:
            nums.append(int(r.get("sr_no", 0)))
        except ValueError:
            pass
    return (max(nums) if nums else len(rows)) + 1


def detect_account_label(fallback: str) -> str:
    """Try pulling logged-in account email/handle from Claude DOM via CDP; fall back cleanly."""
    try:
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(CDP_URL, timeout=2500)
            for ctx in browser.contexts:
                for pg in reversed(ctx.pages):
                    if "claude.ai" in pg.url:
                        found = pg.evaluate("""() => {
                            const txt = document.body ? document.body.innerText : '';
                            const mail = txt.match(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}/);
                            return mail ? mail[0] : '';
                        }""")
                        if found:
                            return found.strip()
    except Exception:
        pass
    return fallback


def parse_replenish_from_page() -> datetime:
    """Look for reset/replenish text on claude.ai, else default to now + SESSION_RESET_HOURS."""
    default_time = datetime.now() + timedelta(hours=SESSION_RESET_HOURS)
    try:
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(CDP_URL, timeout=2500)
            for ctx in browser.contexts:
                for pg in reversed(ctx.pages):
                    if "claude.ai" in pg.url:
                        raw = pg.evaluate("() => document.body ? document.body.innerText : ''") or ""
                        # Example patterns: "resets at 5:00 PM" or "resets in 2 hr 30 min"
                        m_in = re.search(
                            r"reset(?:s)?\s+in\s+(?:(\d+)\s*h(?:r|our)?s?)?\s*(?:(\d+)\s*m(?:in)?s?)?",
                            raw,
                            re.IGNORECASE,
                        )
                        if m_in and (m_in.group(1) or m_in.group(2)):
                            hrs = int(m_in.group(1) or 0)
                            mins = int(m_in.group(2) or 0)
                            return datetime.now() + timedelta(hours=hrs, minutes=mins)
    except Exception:
        pass
    return default_time


def append_ledger_entry(context_file: str, account: str, replenish_at: datetime, status: str = "exhausted"):
    rows = load_ledger()
    sr = next_sr_no(rows)
    with LEDGER_CSV.open("a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            sr,
            context_file,
            account,
            replenish_at.strftime("%Y-%m-%d %H:%M:%S"),
            status,
        ])
    print(f"[LEDGER] Appended sr_no={sr} | file={context_file} | acc={account} | replenish={replenish_at:%Y-%m-%d %H:%M:%S}", flush=True)


def latest_context_file() -> Path | None:
    if not CONTEXT_DIR.exists():
        return None
    txts = [p for p in CONTEXT_DIR.iterdir() if p.is_file() and p.suffix.lower() == ".txt"]
    if not txts:
        return None

    def num_key(p: Path):
        m = re.search(r"(\d+)$", p.stem)
        return int(m.group(1)) if m else -1

    txts.sort(key=lambda p: (num_key(p), p.stat().st_mtime))
    return txts[-1]


def find_ready_account(exclude_account: str | None = None) -> str | None:
    """Check accounts_ledger.csv for any account whose replenish_at <= now (or status == 'ready')."""
    now = datetime.now()
    rows = load_ledger()
    seen = set()
    for r in rows:
        acc = (r.get("account") or "").strip()
        if not acc or acc == exclude_account or acc in seen:
            continue
        seen.add(acc)
        status = (r.get("status") or "").strip().lower()
        rep_str = (r.get("replenish_at") or "").strip()
        if status in {"ready", "available", "active"}:
            return acc
        if rep_str:
            try:
                rep_dt = datetime.strptime(rep_str, "%Y-%m-%d %H:%M:%S")
                if rep_dt <= now:
                    return acc
            except ValueError:
                pass
    return None


def launch_chat(topic_name: str, context_path: Path | None = None):
    if not CHAT_SCRIPT.exists():
        print(f"[WARN] Missing {CHAT_SCRIPT.name}; skipping chat launch.", flush=True)
        return None
    cmd = [sys.executable, str(CHAT_SCRIPT), topic_name]
    if context_path is not None and context_path.exists():
        cmd.extend(["--context-file", str(context_path)])
    print(f"[CHAT] Launching: {' '.join(cmd)}", flush=True)
    return subprocess.Popen(cmd)


def run_context_capture() -> str:
    if CONTEXT_SCRIPT.exists():
        print(f"[CONTEXT] Running {CONTEXT_SCRIPT.name}...", flush=True)
        subprocess.run([sys.executable, str(CONTEXT_SCRIPT)], timeout=120)
    latest = latest_context_file()
    if latest:
        return f"context/{latest.name}"
    return "context/none.txt"


def lock_prompts_cdp(reason: str):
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
        for (const ev of ['keydown', 'beforeinput', 'input', 'paste', 'click', 'submit']) {
            document.addEventListener(ev, blockEvent, true);
        }
        const banner = document.createElement('div');
        banner.textContent = msg;
        banner.style.cssText = 'position:fixed;top:12px;left:50%;transform:translateX(-50%);z-index:999999;background:#7f1d1d;color:#fff;padding:8px 14px;border-radius:8px;font:600 13px/1.3 sans-serif;';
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
    except Exception:
        pass


def poll_usage_once():
    """Run Usage_checker.py if present, else return (None, None)."""
    if not CHECKER_SCRIPT.exists():
        return None, None
    proc = subprocess.run(
        [sys.executable, str(CHECKER_SCRIPT)],
        capture_output=True,
        text=True,
        timeout=8,
    )
    out = (proc.stdout or "").strip()
    s_pct = None
    w_pct = None
    for part in out.split():
        if part.startswith("session="):
            v = part.split("=", 1)[1]
            if v != "None":
                s_pct = float(v)
        elif part.startswith("weekly="):
            v = part.split("=", 1)[1]
            if v != "None":
                w_pct = float(v)
    return s_pct, w_pct


def watch_until_limit(guard_proc=None):
    print(f"[GUARD] Watching usage every {POLL_SEC}s until >= {LIMIT_PCT}%...", flush=True)
    try:
        while True:
            try:
                s_pct, w_pct = poll_usage_once()
                if s_pct is not None or w_pct is not None:
                    print(f"[{time.strftime('%H:%M:%S')}] Session: {s_pct}% | Weekly: {w_pct}%", flush=True)
                    if (s_pct is not None and s_pct >= LIMIT_PCT) or (
                        w_pct is not None and w_pct >= LIMIT_PCT
                    ):
                        lock_prompts_cdp(f"LIMIT >= {LIMIT_PCT}% — Rotating Session")
                        return s_pct, w_pct
            except Exception as err:
                print(f"[{time.strftime('%H:%M:%S')}] Poll retry: {err}", flush=True)
            time.sleep(POLL_SEC)
    finally:
        if guard_proc is not None and guard_proc.poll() is None:
            guard_proc.terminate()


def logout_and_login(next_account: str | None):
    if LOGOUT_SCRIPT.exists():
        print(f"[LOGOUT] Running {LOGOUT_SCRIPT.name}...", flush=True)
        subprocess.run([sys.executable, str(LOGOUT_SCRIPT)], timeout=60)
    if next_account and LOGIN_SCRIPT.exists():
        print(f"[LOGIN] Logging into {next_account} via {LOGIN_SCRIPT.name}...", flush=True)
        subprocess.run([sys.executable, str(LOGIN_SCRIPT), next_account], timeout=90)


def main():
    args = parse_args()
    ensure_ledger()

    topic = args.name
    current_acc = detect_account_label(args.account)
    handoff_file: Path | None = None
    first_turn = True

    while True:
        print(f"\n=== SESSION START: '{topic}' | ACCOUNT: {current_acc} ===", flush=True)
        if first_turn:
            # Already logged in on initial run: do NOT call Claude_login.py
            launch_chat(topic, context_path=None)
            first_turn = False
        else:
            launch_chat(topic, context_path=handoff_file)

        guard_proc = None
        if GUARD_SCRIPT.exists():
            guard_proc = subprocess.Popen([sys.executable, str(GUARD_SCRIPT)])

        watch_until_limit(guard_proc)

        # Limit reached: grab context, log to CSV, logout, and check for ready account
        ctx_rel = run_context_capture()
        rep_time = parse_replenish_from_page()
        append_ledger_entry(ctx_rel, current_acc, rep_time, status="exhausted")

        next_acc = find_ready_account(exclude_account=current_acc)
        logout_and_login(next_acc)

        if not next_acc:
            print("[DONE] Logged out. No other accounts replenished yet in accounts_ledger.csv.", flush=True)
            break

        current_acc = next_acc
        cand = BASE_DIR / ctx_rel
        handoff_file = cand if cand.exists() else latest_context_file()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[STOPPED] Interrupted by user.", flush=True)
        sys.exit(0)