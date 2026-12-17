"""Optional Playwright smoke test with an isolated, temporary SQLite database."""

import os
import secrets
import socket
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from cryptography.fernet import Fernet
from playwright.sync_api import expect, sync_playwright


def check(base, token):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.getenv("BROWSER_CHANNEL"))
        page = browser.new_page(viewport={"width": 1440, "height": 980})
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.on("dialog", lambda dialog: dialog.accept())
        page.set_default_timeout(10000)
        click = page.click
        page.goto(base)
        expect(page.locator("#error")).to_be_empty()
        page.fill("input[name=key]", token)
        click("dialog form button")
        click("#sample")
        page.wait_for_selector("#composer")
        for width in (390, 820, 1024, 1440):
            page.set_viewport_size({"width": width, "height": 960})
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        click("[data-page=library]")
        click("#newDoc")
        click("#example")
        click("dialog .primary")
        page.wait_for_selector("[data-doc]")
        page.fill("[name=q]", "onboarding")
        click("#searchDoc button")
        page.wait_for_selector("#results .item")
        click("[data-page=queue]")
        click("#create")
        click(".draft summary")
        expect(page.locator(".draft")).to_contain_text("30-minute")
        click("#edit")
        page.fill("input[name=company]", "Blue Square")
        click("dialog .primary")
        expect(page.locator(".head")).to_contain_text("Blue Square")
        click("[data-tab=compose]")
        click("[data-channel=sms]")
        click("#create")
        expect(page.locator(".draft")).to_have_count(2)
        click("[data-view=blocked]")
        expect(page.locator("#detail")).to_contain_text("June Davis")
        click("[data-tab=compose]")
        expect(page.locator("#detail")).to_contain_text("Drafting unavailable")
        click("[data-page=models]")
        click("[data-provider=groq]")
        page.fill("input[name=api_key]", "placeholder-only")
        click("dialog .primary")
        expect(page.locator("#providers")).to_contain_text("Saved")
        click("[data-provider=groq]")
        click("#remove")
        expect(page.locator("#providers")).not_to_contain_text("Saved")
        click("[data-page=queue]")
        click("#add")
        page.fill("input[name=name]", "Test Contact")
        click("dialog .primary")
        page.locator("dialog").wait_for(state="hidden")
        page.fill("#query", "Test Contact")
        expect(page.locator("#leads .row")).to_have_count(1)
        expect(page.locator("#detail .head")).to_contain_text("Test Contact")
        click("#edit")
        click("#delete")
        expect(page.locator("#leads")).to_contain_text("No matches")
        click("#clear")
        click("#import")
        page.locator("input[type=file]").set_input_files("app/static/example.csv")
        click("dialog .primary")
        expect(page.locator("#count")).to_contain_text("11 leads")
        with page.expect_download() as download:
            click("#export")
        assert "Blue Square" in download.value.path().read_text(encoding="utf-8")
        assert not errors, errors
        browser.close()


def run():
    token = secrets.token_urlsafe(32)
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        os.environ.update(
            PYTHON_DOTENV_DISABLED="1",
            APP_ENV="local",
            DB_HOST="",
            ALLOWED_HOSTS="127.0.0.1",
            DATABASE_URL="sqlite:///" + str(Path(tmp) / "smoke.db"),
            CREDENTIAL_KEY=Fernet.generate_key().decode(),
            WORKSPACE_KEYS="default:admin:" + token,
        )
        from app.main import app

        sock.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.1)
            assert server.started
            check(base, token)
        finally:
            server.should_exit = True
            thread.join(10)


if __name__ == "__main__":
    run()
