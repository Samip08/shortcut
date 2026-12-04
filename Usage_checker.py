import re
import sys
from playwright.sync_api import sync_playwright

CDP_URL = "http://localhost:9222"


def get_usage(page):
    text = page.evaluate(
        """() => {
        const out = [];
        function walk(node) {
            if (!node) return;
            if (node.nodeType === Node.TEXT_NODE) {
                const t = node.nodeValue && node.nodeValue.trim();
                if (t) out.push(t);
                return;
            }
            if (node.nodeType === Node.ELEMENT_NODE) {
                const tag = node.tagName;
                if (tag === "SCRIPT" || tag === "STYLE") return;
                if (node.shadowRoot) walk(node.shadowRoot);
            }
            for (const child of node.childNodes || []) {
                walk(child);
            }
        }
        walk(document.body);
        return out.join(" ");
    }""",
    )

    if not text or "Session" not in text:
        return None, None

    s = re.search(r"Session\s+(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    w = re.search(r"Weekly\s+(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)

    session_pct = float(s.group(1)) if s else None
    weekly_pct = float(w.group(1)) if w else None
    return session_pct, weekly_pct


def check_once():
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP_URL, timeout=2500)
        pages = [
            pg
            for ctx in browser.contexts
            for pg in ctx.pages
            if "claude.ai" in pg.url
        ]
        for pg in reversed(pages):
            try:
                s_pct, w_pct = get_usage(pg)
            except Exception:
                continue
            if s_pct is not None or w_pct is not None:
                return s_pct, w_pct
    return None, None


if __name__ == "__main__":
    try:
        s_pct, w_pct = check_once()
        print(f"session={s_pct} weekly={w_pct}", flush=True)
        sys.exit(0 if (s_pct is not None or w_pct is not None) else 2)
    except Exception as err:
        print(f"error={err}", flush=True)
        sys.exit(1)