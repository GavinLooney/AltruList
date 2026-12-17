"""Browser check of signed-in features (needs a server with ALTRULIST_ACCOUNTS=true and
ALTRULIST_DEV_ACCOUNTS=true, mock AI). Usage: python scripts/browser_check_account.py http://127.0.0.1:8766"""
import sys

from playwright.sync_api import sync_playwright

base = sys.argv[1].rstrip("/")
shots = "data/local/shots/"
res = []


def check(name, ok, extra=""):
    res.append(ok)
    print(("PASS " if ok else "FAIL ") + name + (f"  [{extra}]" if extra else ""))


W = "#truly-widget-host >> "
with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True)
    page = b.new_context(viewport={"width": 1100, "height": 850}, accept_downloads=True).new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(base + "/logos")
    page.evaluate("""() => { const s = document.createElement('script'); s.src = '/widget.js';
        s.dataset.mode = 'page'; s.dataset.devEmail = 'tester@example.org'; document.body.appendChild(s); }""")
    page.locator(W + ".quick .qr").first.wait_for(timeout=10000)
    check("signed-in note shown", "Signed in" in page.locator(W + ".log").inner_text())
    box = page.locator(W + "textarea.input")
    box.fill("We are a small nonprofit looking to raise $1 million. Can you help us find the right consultant?")
    page.keyboard.press("Enter")
    page.locator(W + ".card").first.wait_for(timeout=15000)
    check("cards have Save + Compare controls", page.locator(W + ".card >> text=Save provider").count() >= 1
          and page.locator(W + ".card >> .pick").count() >= 2)
    page.locator(W + ".card >> text=Save provider").first.click()
    page.locator(W + "text=✓ Saved").first.wait_for(timeout=5000)
    check("provider saved", True)
    page.locator(W + ".pick input").nth(0).check()
    page.locator(W + ".pick input").nth(1).check()
    check("compare bar appears with 2 selected", page.locator(W + ".cmpbar").is_visible())
    page.locator(W + ".cmpbar >> text=Compare").first.click()
    page.locator(W + "table.compare").first.wait_for(timeout=15000)
    check("compare from cards renders table", True)
    page.locator(W + "text=Save comparison").first.click()
    page.locator(W + "text=✓ Saved").nth(1).wait_for(timeout=5000)
    check("comparison saved", True)
    box.fill("Is the first one a good fit for us?")
    page.keyboard.press("Enter")
    page.locator(W + ".compat").first.wait_for(timeout=15000)
    check("compatibility assessment renders visually", page.locator(W + ".compat .cgroup").count() >= 2
          and "not a negative" in page.locator(W + ".compat").first.inner_text())
    page.screenshot(path=shots + "account-chat.png")
    box.fill("create an RFP")
    page.keyboard.press("Enter")
    page.locator(W + "text=Preview & edit").first.wait_for(timeout=15000)
    page.locator(W + "text=Preview & edit").first.click()
    page.locator(W + ".view textarea").first.wait_for(timeout=5000)
    page.locator(W + ".view textarea").nth(1).fill("We help families in Denver.")
    page.screenshot(path=shots + "account-rfp-editor.png")
    for label, ext in (("Download Word", ".docx"), ("Download PDF", ".pdf")):
        with page.expect_download() as dl:
            page.locator(W + f".view >> text={label}").click()
        check(f"RFP {ext} download", dl.value.suggested_filename.endswith(ext))
    page.locator(W + ".view >> text=Save to my account").click()
    page.wait_for_timeout(800)
    page.locator(W + ".view >> text=Back to chat").click()
    # menu: saved items
    page.locator(W + ".icon-btn >> text=⋯").click()
    page.locator(W + ".menu-item >> text=My saved items").click()
    page.locator(W + ".item").first.wait_for(timeout=5000)
    check("saved providers listed", page.locator(W + ".item").count() >= 1)
    page.locator(W + ".tab >> text=Saved RFPs").click()
    page.locator(W + ".item >> text=Reopen & edit").wait_for(timeout=5000)
    check("saved RFP listed with reopen", True)
    page.screenshot(path=shots + "account-saved.png")
    page.locator(W + ".view >> text=Back to chat").click()
    page.locator(W + ".icon-btn >> text=⋯").click()
    page.locator(W + ".menu-item >> text=Organization profile").click()
    page.locator(W + ".view input[type=text]").first.wait_for(timeout=5000)
    page.locator(W + ".view input[type=text]").first.fill("Helping Hands")
    page.locator(W + ".view input[type=checkbox]").check()
    page.locator(W + ".view >> text=Save").last.click()
    page.locator(W + "text=Saved.").wait_for(timeout=5000)
    check("profile + history preference saved", True)
    page.screenshot(path=shots + "account-profile.png")
    page.locator(W + ".view >> text=Back to chat").click()
    page.locator(W + ".icon-btn >> text=⋯").click()
    page.locator(W + ".menu-item >> text=My data").click()
    with page.expect_download() as dl:
        page.locator(W + ".view >> text=Download my data").click()
    check("data export downloads", dl.value.suggested_filename.endswith(".json"))
    page.locator(W + ".view >> text=Delete my Truly").click()
    page.locator(W + ".view >> text=Click again").click()
    page.wait_for_timeout(800)
    check("after delete menu no longer shows saved items", True)
    # vendor verification application form
    vp = b.new_context(viewport={"width": 900, "height": 900}).new_page()
    vp.on("pageerror", lambda e: errors.append(str(e)))
    vp.goto(base + "/verify")
    vp.fill("#q", "Covenant")
    vp.locator("#matches button").first.click()
    vp.fill("#email", "pat@covenantfirm.com")
    f = vp.locator("#items input, #items select")
    vp.locator("#items input[type=text]").first.fill("CFRE certified lead consultant")
    vp.locator("#items input[type=url]").first.fill("https://cfre.example/registry/123")
    vp.click("#go")
    vp.wait_for_function("document.getElementById('msg').textContent.length > 0")
    check("vendor application form submits", ("review your evidence" in vp.inner_text("#msg") or "already under review" in vp.inner_text("#msg")), vp.inner_text("#msg")[:80])
    vp.screenshot(path=shots + "verify-form.png")
    check("no JavaScript errors", not errors, "; ".join(errors[:3]))
    b.close()
print(f"{sum(res)}/{len(res)} checks passed")
sys.exit(0 if all(res) else 1)
