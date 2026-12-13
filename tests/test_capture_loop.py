"""Advanced > Capture portal pages: Enter pressed while a page is still loading must not end the recording
(Tanner, Dec 13 2026: a sign-in redirect destroyed the page context and the whole browser closed)."""
import json

import atf


class _Page:
    def __init__(self, fails):
        self.fails = fails
        self.url = "https://eforms.atf.gov/x"

    def wait_for_load_state(self, *a, **k):
        pass

    def evaluate(self, js):
        if self.fails:
            self.fails -= 1
            raise RuntimeError("Page.evaluate: Execution context was destroyed, most likely because of a navigation")
        return {"url": self.url, "title": "Form 4", "controls": [], "dialogs": [], "text": ""}


def test_enter_while_loading_says_wait_and_keeps_recording(tmp_path, monkeypatch, capsys):
    answers = iter(["", "", "q"])
    monkeypatch.setattr(atf, "ask", lambda prompt="": next(answers))
    monkeypatch.setattr(atf, "_dump_page", lambda p: p.evaluate(""))
    dest = tmp_path / "capture.jsonl"
    atf._capture_loop(_Page(fails=1), dest)
    out = capsys.readouterr().out
    assert "Wait until it's done loading" in out and "recorded" in out
    lines = dest.read_text().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["url"].startswith("https://eforms")
