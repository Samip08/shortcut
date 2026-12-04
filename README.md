pip install -r requirements.txt
playwright install chromium


### Enabling Chrome DevTools Protocol (CDP) on Brave

Playwright connects to your live Brave session over `localhost:9222` so scripts can log in, log out, manage chats, and extract context without closing or restarting your browser. Because Chromium locks the remote debugging port at startup, Brave needs the `--remote-debugging-port=9222` launch flag.

#### Shortcut Target Configuration
In your Brave shortcut **Properties → Target**, keep existing flags (such as `--source-shortcut-location=taskbar`) and append `--remote-debugging-port=9222` at the end:

```text
"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe" --source-shortcut-location=taskbar --remote-debugging-port=9222