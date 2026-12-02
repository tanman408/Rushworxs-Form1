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
