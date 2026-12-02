"""The window version in a real browser: a brand-new folder shows the setup note, no errors, no stray text."""
from conftest import atf
import gui
from test_gui import app  # noqa: F401

def test_new_folder_page_is_clean(sandbox, app):
    from playwright.sync_api import sync_playwright
    import gc
    srv = [s for s in gc.get_objects() if isinstance(s, gui.ThreadingHTTPServer)][-1]
    key = [c.cell_contents for c in srv.RequestHandlerClass._allowed.__closure__ if isinstance(c.cell_contents, str)][0]
    with sync_playwright() as pw:
        b = pw.chromium.launch(); pg = b.new_page()
        pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/?k={key}"); pg.wait_for_selector("text=Your Form 1s")
        body = pg.inner_text("body"); b.close()
    assert "null" not in body and "No such file" not in body and "First time?" in body


def test_add_fills_in_the_next_serial(configured, app):
    from playwright.sync_api import sync_playwright
    import gc
    srv = [s for s in gc.get_objects() if isinstance(s, gui.ThreadingHTTPServer)][-1]
    key = [c.cell_contents for c in srv.RequestHandlerClass._allowed.__closure__ if isinstance(c.cell_contents, str)][0]
    with sync_playwright() as pw:
        b = pw.chromium.launch(); pg = b.new_page()
        pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/?k={key}"); pg.wait_for_selector("text=Your Form 1s")
        pg.click("text=+ Add suppressors")
        pg.fill("#serial", "STINKY1"); pg.fill("#count", "3"); pg.fill("#cal", "9"); pg.fill("#len", "7")
        pg.wait_for_selector("text=STINKY3")                                   # shows every serial it will add
        pg.click("text=Add to the queue"); pg.wait_for_selector("text=Added STINKY1")
        assert pg.input_value("#serial") == "STINKY4"                         # next one filled in
        pg.uncheck(".check input"); pg.fill("#serial", "X9"); pg.fill("#count", "1"); pg.click("text=Add to the queue")
        pg.wait_for_selector("text=Added X9")
        assert pg.input_value("#serial") == ""                                # switched off: left blank
        b.close()
    assert [r["serial_number"] for r in atf.load_rows()] == ["STINKY1", "STINKY2", "STINKY3", "X9"]


def test_first_run_setup_in_the_browser(sandbox, app, tmp_path):
    """A new user: Start setup, accept, pick the template (answers read in), fill the rest, pick files, Save."""
    from playwright.sync_api import sync_playwright
    import gc
    import os
    from conftest import FIXTURE
    for name, data in (("prints.eft", b"1.001:x"), ("me.jpg", b"\xff\xd8x"), ("trust.pdf", b"%PDF-1.4 x")):
        (tmp_path / name).write_bytes(data)
    srv = [s for s in gc.get_objects() if isinstance(s, gui.ThreadingHTTPServer)][-1]
    key = [c.cell_contents for c in srv.RequestHandlerClass._allowed.__closure__ if isinstance(c.cell_contents, str)][0]
    shots = os.environ.get("GUI_SHOTS")
    with sync_playwright() as pw:
        b = pw.chromium.launch(); pg = b.new_page(viewport={"width": 1200, "height": 900})
        pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/?k={key}"); pg.wait_for_selector("text=First time?")
        pg.click("text=Start setup"); pg.wait_for_selector("text=Welcome")
        pg.set_input_files("input[type=file][accept='.pdf'] >> nth=0", str(FIXTURE))
        pg.wait_for_selector("text=Read 12 answers")
        assert "null" not in pg.inner_text("body")
        assert pg.input_value(".fld:has-text('Trust name') input") == "DOE FAMILY TRUST"
        pg.check("label:has-text('Asian') input")
        pg.fill(".fld:has-text('County') input", "Clark")
        pg.set_input_files("input[accept='.eft']", str(tmp_path / "prints.eft")); pg.wait_for_selector("text=prints.eft (new)")
        pg.set_input_files("input[accept='.jpg,.jpeg,.png']", str(tmp_path / "me.jpg")); pg.wait_for_selector("text=me.jpg (new)")
        pg.set_input_files(".fld:has-text('Trust document') input[type=file]", str(tmp_path / "trust.pdf"))
        pg.wait_for_selector("text=trust.pdf (new)")
        if shots:
            pg.screenshot(path=f"{shots}/setup.png", full_page=True)
        pg.click("text=Save settings")
        pg.wait_for_selector("text=Tick this to go on")                               # the disclaimer wasn't ticked
        pg.check("label:has-text('I understand and accept') input")
        pg.click("text=Save settings")
        pg.wait_for_selector("text=Settings saved")
        assert pg.is_visible("text=template stamps correctly")
        if shots:
            pg.screenshot(path=f"{shots}/setup_saved.png")
        b.close()
    assert atf.settings_problems() == []


def _page(pw):
    import gc
    srv = [s for s in gc.get_objects() if isinstance(s, gui.ThreadingHTTPServer)][-1]
    key = [c.cell_contents for c in srv.RequestHandlerClass._allowed.__closure__ if isinstance(c.cell_contents, str)][0]
    b = pw.chromium.launch()
    pg = b.new_page(viewport={"width": 1200, "height": 900})
    pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/?k={key}")
    pg.wait_for_selector("text=Your Form 1s")
    return b, pg


def test_resolve_and_sbr_screens(configured, app):
    import os
    from playwright.sync_api import sync_playwright
    from conftest import queue
    queue(("P1", "9", "pending"))
    shots = os.environ.get("GUI_SHOTS")
    with sync_playwright() as pw:
        b, pg = _page(pw)
        pg.click("text=Resolve"); pg.wait_for_selector("text=Is it there as submitted?")
        pg.fill("input[placeholder^='Application number']", "123456789"); pg.click("button:has-text('It was filed')")
        pg.wait_for_selector("text=P1 marked filed")
        pg.click("button:text-is('Back')"); pg.wait_for_selector("text=Your Form 1s")
        pg.click("text=+ SBR / SBS / AOW"); pg.wait_for_selector("text=Add an SBR, SBS or AOW")
        pg.fill(".fld:has-text('Serial number') input", "XYZ123")
        pg.fill(".fld:has-text(\"Manufacturer's name\") input", "AERO PRECISION")
        pg.fill(".fld:has-text('city and state') input", "TACOMA, WA")
        pg.fill(".fld:has-text('Model as engraved') input", "M4E1")
        pg.fill("input[placeholder='e.g. 5.56 or 12']", "MULTI")
        pg.fill(".fld:has-text('Barrel length') input", "10.3")
        pg.fill(".fld:has-text('Overall length') input", "30")
        pg.click("text=Add it to the queue"); pg.wait_for_selector("text=One caliber")
        pg.fill("input[placeholder='e.g. 5.56 or 12']", "5.56")
        if shots:
            pg.screenshot(path=f"{shots}/sbr.png", full_page=True)
        pg.click("text=Add it to the queue"); pg.wait_for_selector("text=is in the queue")
        b.close()
    rows = {r["serial_number"]: r for r in atf.load_rows()}
    assert rows["P1"]["status"] == "filed" and atf.is_nfa_row(rows["XYZ123"])



from test_approvals import FORMS, dashboard  # noqa: E402,F401  (the fake eForms dashboard)


def test_check_approvals_screen(configured, app, dashboard):
    """The whole Check approvals run from the page: the fake eForms dashboard runs in the helper's own thread."""
    import os
    from playwright.sync_api import sync_playwright
    from conftest import queue
    queue(("T201", "22", "filed", "1"), ("T204", "22", "filed", "4"))
    dashboard(FORMS[:5])
    shots = os.environ.get("GUI_SHOTS")
    with sync_playwright() as pw:
        b, pg = _page(pw)
        pg.click("button:text-is('Check approvals')"); pg.wait_for_selector("text=Read-only:")
        pg.click("text=Open the browser")
        pg.wait_for_selector("text=I'm logged in", timeout=30000); pg.click("text=I'm logged in")
        pg.wait_for_selector("text=Approved, NOT in your records (2)", timeout=90000)
        pg.wait_for_selector(".ask:has-text('Add the 2 approved')", timeout=30000)
        if shots:
            pg.screenshot(path=f"{shots}/approvals.png", full_page=True)
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.click(".ask button:text-is('Yes')")
        pg.wait_for_selector("text=Back to my Form 1s", timeout=60000)
        assert pg.is_visible("text=2 suppressor(s) added")
        if shots:
            pg.screenshot(path=f"{shots}/approvals_done.png", full_page=True)
        b.close()
    assert errs == [] and len(atf.load_rows()) == 4


def test_stage4_screens(configured, app, monkeypatch):
    import os
    from playwright.sync_api import sync_playwright
    from conftest import queue
    queue(("A1", "9", "approved", "123456781"), ("Q1", "22"), ("D1", "9", "disapproved"))
    rows = atf.load_rows(); rows[0]["overall_length"] = "8"; atf.save_rows(rows)
    shots = os.environ.get("GUI_SHOTS")
    with sync_playwright() as pw:
        b, pg = _page(pw)
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.click("tr:has-text('Q1')"); pg.wait_for_selector("text=Change it")
        pg.fill(".fld:has-text('Caliber') input", "45"); pg.click("text=Save changes"); pg.wait_for_selector("text=Updated Q1")
        pg.click("button:text-is('Back')"); pg.wait_for_selector("text=Your Form 1s")      # quickly: before the refresh
        pg.click("tr:has-text('D1')"); pg.wait_for_selector("text=Disapproved by ATF")
        pg.click("text=Re-file it…"); pg.wait_for_selector("text=Re-filing:")
        assert pg.is_disabled("text=Open the browser and file")
        pg.check(".check:has-text('I affirm') input")
        assert pg.is_disabled("text=Open the browser and file")                  # still needs the re-file tick
        pg.check(".check:has-text('Re-filing') input")
        assert pg.is_enabled("text=Open the browser and file")
        pg.click("button:text-is('Back')"); pg.wait_for_selector("text=Your Form 1s")
        pg.click("text=More…"); pg.wait_for_selector("text=Make CLEO packets")
        if shots:
            pg.screenshot(path=f"{shots}/more.png")
        pg.click("text=Which serial for a build?"); pg.fill(".fld:has-text('Overall length') input", "7")
        pg.click("text=Find the serial"); pg.wait_for_selector("text=Use A1")
        pg.click("text=Open A1 to mark it built"); pg.wait_for_selector("text=Mark it built")
        pg.fill(".fld:has-text('Mark it built') input", "PCC Short"); pg.click("button:text-is('Mark built')")
        pg.wait_for_selector("text=Recorded 1 as built")
        b.close()
    assert errs == []
    r = {x["serial_number"]: x for x in atf.load_rows()}
    assert r["Q1"]["caliber"] == "45" and atf.is_built(r["A1"]) and r["D1"]["status"] == "disapproved"
