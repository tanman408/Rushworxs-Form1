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
