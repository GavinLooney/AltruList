"""Drive the real widget and admin page in Microsoft Edge (Playwright, no browser download).
Usage: python scripts/browser_check.py http://127.0.0.1:8765 [admin-token]  -> prints PASS/FAIL lines, saves screenshots."""
import sys

from playwright.sync_api import sync_playwright

base = sys.argv[1].rstrip("/")
token = sys.argv[2] if len(sys.argv) > 2 else ""
shots = "data/local/shots/"
results = []


def check(name, ok, extra=""):
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + name + (f"  [{extra}]" if extra else ""))


with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True)
    errors = []
    for label, vp in (("desktop", {"width": 1280, "height": 800}), ("mobile", {"width": 390, "height": 760})):
        ctx = b.new_context(viewport=vp, is_mobile=(label == "mobile"), has_touch=(label == "mobile"))
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(base + "/")
        launcher = page.locator("#truly-widget-host >> .launcher")
        launcher.wait_for(timeout=8000)
        check(f"{label}: launcher visible with 'Ask Truly'", "Ask Truly" in launcher.inner_text())
        check(f"{label}: launcher has accessible name", "Truly" in (launcher.get_attribute("aria-label") or ""))
        page.screenshot(path=f"{shots}{label}-launcher.png")
        launcher.hover()
        page.wait_for_timeout(300)
        launcher.click()
        page.locator("#truly-widget-host >> .quick .qr").first.wait_for(timeout=8000)
        starters = page.locator("#truly-widget-host >> .quick .qr").all_inner_texts()
        check(f"{label}: welcome + five starters", len(starters) == 5 and "Create an RFP" in starters, str(starters))
        check(f"{label}: tagline", "Your AI Nonprofit Concierge" in page.locator("#truly-widget-host >> .tagline").inner_text())
        check(f"{label}: welcome text", "How can I help your nonprofit today?" in page.locator("#truly-widget-host >> .msg.bot").first.inner_text())
        page.screenshot(path=f"{shots}{label}-open.png")
        box = page.locator("#truly-widget-host >> textarea.input")
        box.fill("We are a small nonprofit looking to raise $1 million. Can you help us find the right consultant?")
        page.keyboard.press("Enter")
        page.locator("#truly-widget-host >> .card").first.wait_for(timeout=15000)
        check(f"{label}: recommendation cards render", page.locator("#truly-widget-host >> .card").count() >= 1)
        page.screenshot(path=f"{shots}{label}-results.png")
        box.fill("Compare the first two")
        page.keyboard.press("Enter")
        page.locator("#truly-widget-host >> table.compare").first.wait_for(timeout=15000)
        check(f"{label}: comparison table renders", page.locator("#truly-widget-host >> table.compare").count() >= 1)
        page.screenshot(path=f"{shots}{label}-compare.png")
        box.fill("create an RFP")
        page.keyboard.press("Enter")
        page.locator("#truly-widget-host >> text=Download RFP (.md)").wait_for(timeout=15000)
        with page.expect_download() as dl:
            page.locator("#truly-widget-host >> text=Download RFP (.md)").first.click()
        check(f"{label}: RFP download works", dl.value.suggested_filename.endswith(".md"))
        page.screenshot(path=f"{shots}{label}-rfp.png")
        # keyboard: Escape closes the launcher panel
        page.keyboard.press("Escape")
        check(f"{label}: Escape closes panel", page.locator("#truly-widget-host >> .launcher").is_visible())
        ctx.close()
    ctx = b.new_context(viewport={"width": 1100, "height": 800})
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base + "/truly")
    page.locator("#truly-widget-host >> .quick .qr").first.wait_for(timeout=8000)
    check("/truly page renders full-page chat", page.locator("#truly-widget-host >> .page").count() == 1)
    page.screenshot(path=shots + "truly-page.png")
    page.goto(base + "/vendor-demo")
    page.locator("#truly-widget-host >> .launcher").click()
    page.locator("#truly-widget-host >> .quick .qr").first.wait_for(timeout=8000)
    txt = page.locator("#truly-widget-host >> .msg.bot").first.inner_text()
    check("vendor-specific Ask Truly knows the listing", "Ask me anything about" in txt, txt[:70])
    page.locator("#truly-widget-host >> .quick .qr").nth(2).click()  # "Who should I contact at X?"
    page.wait_for_timeout(2500)
    page.screenshot(path=shots + "vendor-ask.png")
    page.goto(base + "/logos")
    page.screenshot(path=shots + "logos.png", full_page=True)
    check("logo concepts page loads", page.locator("img").count() >= 9)
    if token:
        page.goto(f"{base}/admin?token={token}")
        page.wait_for_timeout(2500)
        page.screenshot(path=shots + "admin.png", full_page=True)
        check("admin page renders cards", page.locator(".card, section, .panel").count() > 3,
              f"{page.locator('.card').count()} cards")
    check("no JavaScript errors", not errors, "; ".join(errors[:3]))
    b.close()
print(f"{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
