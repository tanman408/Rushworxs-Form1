"""The window version (src/gui.py + gui.html): the local page's API, on fake data in the sandbox."""
import json
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

import pytest

from conftest import atf, queue

import gui


@pytest.fixture
def app(monkeypatch):
    """Start the page's server on a free port with a fresh job; returns call(path, body=None, key=..., host=...)."""
    job = gui.Job()
    monkeypatch.setattr(gui, "JOB", job)
    monkeypatch.setattr(atf, "emit", job.emit)
    monkeypatch.setattr(atf, "ask", job.ask)
    server, link, stop = gui.start(port=0)
    u = urlparse(link)
    key = u.query.split("k=", 1)[1]

    def call(path, body=None, k=None, host=None, kind="application/json"):
        req = urllib.request.Request(f"http://{u.netloc}{path}", method="GET" if body is None else "POST",
                                     data=None if body is None else json.dumps(body).encode())
        req.add_header("X-Key", key if k is None else k)
        if host:
            req.add_header("Host", host)
        if body is not None:
            req.add_header("Content-Type", kind)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, (json.loads(r.read()) if r.headers.get_content_type() == "application/json" else r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")
    call.job = job
    yield call
    server.shutdown()


def test_needs_the_key_and_this_computers_address(configured, app):
    assert app("/api/state")[0] == 200
    assert app("/api/state", k="wrong")[0] == 403
    assert app("/api/state", host="evil.example:80")[0] == 403          # another site pointed at 127.0.0.1 (DNS rebinding)
    assert app("/api/add", {"count": 1}, kind="text/plain")[0] == 415   # a plain form post from another page can't do anything
    status, page = app("/")
    assert status == 200 and b"<title>" in page


def test_home_state_is_screenshot_safe(configured, app):
    queue(("S1", "9", "filed", "123456789"), ("S2", "22"))
    status, s = app("/api/state")
    assert status == 200
    assert [r["serial"] for r in s["rows"]] == ["S1", "S2"] and s["rows"][0]["app"] == "…6789"
    assert s["queued"] == ["S2"] and s["counts"]["queued"] == 1 and s["counts"]["in_progress"] == 1
    assert s["setup"] and s["settings_problems"] == []
    assert "DOE" not in json.dumps(s).upper()                                    # no trust name anywhere
    assert "123456789" not in json.dumps(s)
    assert s["brand"]["name"] == gui.BRAND["name"]


def test_first_run_says_setup_comes_first(sandbox, app):
    assert not atf.SUPP.exists()                                        # a brand-new folder: no inventory file yet
    s = app("/api/state")[1]
    assert s["setup"] is False and s["rows"] == [] and s["problem"] == ""
    assert atf.SUPP.exists()


def test_add_a_run_of_serials(configured, app):
    queue(("A101", "9"))
    assert app("/api/preview", {"count": 3, "serial": "A102"})[1] == {"serials": ["A102", "A103", "A104"], "taken": []}
    assert app("/api/preview", {"count": 2, "serial": "A100"})[1]["taken"] == ["A101"]
    assert app("/api/preview", {"count": 3, "serial": "stinkyfarts1"})[1]["serials"] == ["stinkyfarts1", "stinkyfarts2", "stinkyfarts3"]
    assert app("/api/state")[1]["add_defaults"]["serial"] == "A102"          # the next serial, filled in for you
    status, r = app("/api/add", {"count": "3", "serial": "A102", "caliber": "9", "length": "7.5"})
    assert status == 200 and r["added"] == ["A102", "A103", "A104"]
    rows = atf.load_rows()
    assert [x["serial_number"] for x in rows] == ["A101", "A102", "A103", "A104"] and rows[-1]["overall_length"] == "7.5"
    status, r = app("/api/add", {"count": "2", "serial": "A104", "caliber": "9", "length": "7.5"})   # A104 is taken
    assert status == 400 and "A104" in r["error"] and len(atf.load_rows()) == 4                       # nothing added
    for bad in ({"count": "0", "serial": "X1", "caliber": "9", "length": "7"}, {"count": "1", "serial": "", "caliber": "9", "length": "7"},
                {"count": "1", "serial": "X1", "caliber": "", "length": "7"}, {"count": "1", "serial": "X1", "caliber": "9", "length": "long"},
                {"count": "2", "serial": "NODIGITS", "caliber": "9", "length": "7"}):
        assert app("/api/add", bad)[0] == 400
    assert len(atf.load_rows()) == 4


def test_prepare_shows_what_will_be_filed(configured, app):
    queue(("S1", "9"), ("S2", "22", "filed", "123456789"))
    status, p = app("/api/prepare", {"serials": ["S1", "S2"]})
    assert status == 200 and p["serials"] == ["S1"]                    # a filed one is never filed again from here
    assert p["items"][0].startswith("S1  caliber 9") and p["individual"] is False
    assert app("/api/prepare", {"serials": ["S2"]})[0] == 400
    assert atf.load_rows()[0]["status"] == ""                           # nothing changed


def test_prepare_blocks_on_unfinished_settings(sandbox, app):
    (sandbox / "data" / "trust.yaml").write_text("applicant_type: trust\n", encoding="utf-8")
    queue(("S1", "9"))
    p = app("/api/prepare", {"serials": ["S1"]})[1]
    assert p["blocked"] == "Fix these in Settings first" and p["problems"]


def test_filing_needs_the_tick(configured, app):
    queue(("S1", "9"))
    status, r = app("/api/file", {"serials": ["S1"], "affirm": False})
    assert status == 400 and "Tick" in r["error"] and app.job.id is None


def _run_job(app, answer=lambda q: "", limit=90):
    """Poll like the page does, answering each question, until the run ends. Returns all events + the result."""
    since, events, end = 0, [], time.time() + limit
    while time.time() < end:
        v = app(f"/api/job?since={since}")[1]
        events += v["events"]
        since += len(v["events"])
        if v["question"]:
            assert app("/api/answer", {"id": v["question"]["id"], "text": answer(v["question"])})[0] == 200
        if not v["running"]:
            return events, v["result"]
        time.sleep(0.1)
    raise AssertionError("the run didn't finish")


def test_file_one_through_the_fake_portal(configured, app, portal):
    queue(("S1", "9"))
    state = portal([("S1", "9")])
    asked = []
    status, r = app("/api/file", {"serials": ["S1"], "affirm": True, "ssn": False})
    assert status == 200 and r["id"]
    assert app("/api/file", {"serials": ["S1"], "affirm": True})[0] == 400   # a second run can't start while one goes
    events, result = _run_job(app, lambda q: asked.append(q["prompt"]) or "")
    kinds = [e["kind"] for e in events]
    assert "section" in kinds and "expect" in kinds and "banner" in kinds
    done = [e for e in events if e["kind"] == "done"]
    assert len(done) == 1 and done[0]["number"].startswith("…")         # last 4 only
    assert not [e for e in events if e["kind"] == "expect" and not e["ok"]]
    assert atf.load_rows()[0]["status"] == "filed"
    assert result["filed"] == ["S1"] and result["rows"][0]["status"] == "filed"
    assert state["logged_out"] is True                                   # eForms allows one session: always log out
    assert any("Log in" in q for q in asked) and any("log out" in q for q in asked)
    assert "DOE" not in json.dumps(events).upper()                       # the trust name is checked, never shown
    assert not [e for e in events if e["kind"] == "step"]                # portal actions carry personal values
    assert app("/api/state")[1]["job"] == {"id": app.job.id, "running": False}


def test_a_mismatch_stops_before_submitting(configured, app, portal):
    queue(("S1", "9"))
    state = portal([("S1", "9")], shown_caliber="45")                    # eForms shows another caliber
    app("/api/file", {"serials": ["S1"], "affirm": True})
    events, result = _run_job(app)
    assert any(e["kind"] == "expect" and not e["ok"] for e in events)
    assert atf.load_rows()[0]["status"] == ""                           # still queued: nothing was submitted
    assert result["filed"] == [] and state["logged_out"] is True


def test_quit_waits_for_a_run(configured, app, monkeypatch):
    monkeypatch.setattr(app.job, "running", True)
    assert app("/api/quit", {})[0] == 400
    monkeypatch.setattr(app.job, "running", False)
    assert app("/api/quit", {})[0] == 200


def test_open_only_files_this_run_made(configured, app, tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(gui.ui, "open_file", opened.append)
    assert app("/api/open", {"key": "nope"})[0] == 400
    f = tmp_path / "packet.pdf"
    f.write_bytes(b"%PDF")
    app.job.openable["abc"] = f
    assert app("/api/open", {"key": "abc"})[0] == 200 and opened == [f]


def test_branding_only_in_brand():
    """An unbranded copy is one edit: the page itself names no one."""
    page = gui.PAGE.read_text(encoding="utf-8")
    assert "Rushworxs" not in page and "rushworxs" not in page


def test_logo_comes_with_the_brand(configured, app):
    b = app("/api/state")[1]["brand"]
    assert b["logo"].startswith("data:image/png;base64,")                 # the page loads nothing from elsewhere
