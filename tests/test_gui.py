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
    call.link = link
    yield call
    server.shutdown()
    server.server_close()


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
    assert app("/api/state")[1]["job"] == {"id": app.job.id, "running": False, "kind": "file"}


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


def test_trust_line_comes_with_the_brand(configured, app):
    """The footer offers our NFA gun trusts (Tanner, Dec 1 2026); the words live in BRAND, not the page."""
    b = app("/api/state")[1]["brand"]
    assert "trust" in b["promo"].lower() and b["promo_email"] == "sales@rushworxs.com"
    assert "b.promo" in gui.PAGE.read_text(encoding="utf-8")


def test_logo_comes_with_the_brand(configured, app):
    b = app("/api/state")[1]["brand"]
    assert b["logo"].startswith("data:image/png;base64,")                 # the page loads nothing from elsewhere


# ---------- stage 3: check approvals, resolve, SBRs ----------
from test_approvals import FORMS, dashboard  # noqa: E402,F401  (the fake eForms dashboard)


def test_check_approvals_in_the_window(configured, app, dashboard):
    queue(("T201", "22", "filed", "1"), ("T204", "22", "filed", "4"))
    dashboard(FORMS[:5])
    assert app("/api/approvals", {})[0] == 200
    asked = []
    events, result = _run_job(app, lambda q: asked.append(q["prompt"]) or "")   # Enter = the default answer (Yes)
    rep = next(e["report"] for e in events if e["kind"] == "report")
    assert rep["count"] == 5 and rep["suppressors"] == 3 and rep["nfa"] == "2 SBRs"
    assert [r["serial"] for r in rep["matched"]] == ["T201"] and len(rep["unknown"]) == 2
    assert any("Add the 2 approved suppressor(s)" in a for a in asked)
    assert any("Inventory updated: 1 approval(s) recorded, 2 suppressor(s) added" in l for l in result["lines"])
    assert result["waiting"] == ["T204"]
    assert "DOE" not in json.dumps(events).upper() + json.dumps(result).upper()
    rows = {r["serial_number"]: r for r in atf.load_rows()}
    assert rows["T201"]["status"] == "approved" and len(rows) == 4


def test_check_approvals_no_keeps_unknown_out(configured, app, dashboard):
    dashboard(FORMS[:5])
    app("/api/approvals", {})
    _run_job(app, lambda q: "n" if "Add the" in q["prompt"] else "")
    assert atf.load_rows() == []


def test_resolve_a_pending_row(configured, app):
    queue(("P1", "9", "pending"), ("P2", "9", "pending"), ("Q1", "9"))
    assert app("/api/state")[1]["pending"] == ["P1", "P2"]
    assert app("/api/resolve", {"serial": "P1", "filed": True, "number": "12ab"})[0] == 400
    assert app("/api/resolve", {"serial": "Q1", "filed": False})[0] == 400                 # not pending
    assert app("/api/resolve", {"serial": "P1", "filed": True, "number": "123456789"})[1]["msg"] == "P1 marked filed (#…6789)"
    assert app("/api/resolve", {"serial": "P2", "filed": False})[1]["msg"] == "P2 is back in the queue"
    rows = {r["serial_number"]: r for r in atf.load_rows()}
    assert (rows["P1"]["status"], rows["P1"]["application_number"], rows["P2"]["status"]) == ("filed", "123456789", "")


SBR = {"type": "SHORT BARRELED RIFLE", "serial_number": "XYZ123", "mfr_name": "Aero Precision", "mfr_address": "Tacoma, WA",
       "mfr_country": "UNITED STATES", "model": "M4E1", "caliber": "5.56", "barrel_length": "10.3", "overall_length": "30",
       "description": ""}


def test_add_an_sbr(configured, app):
    status, r = app("/api/add-nfa", {**SBR, "caliber": "MULTI", "barrel_length": "short", "model": ""})
    assert status == 400 and set(r["fields"]) == {"caliber", "barrel_length", "model"} and atf.load_rows() == []
    status, r = app("/api/add-nfa", SBR)
    assert status == 200 and r == {"added": "XYZ123", "kind": "SBR"}
    row = atf.load_rows()[0]
    assert atf.is_nfa_row(row) and row["mfr_name"] == "AERO PRECISION" and row["unit"] == "CALIBER" and atf.nfa_row_problems(row) == []
    assert app("/api/add-nfa", SBR)[1]["fields"] == {"serial_number": "That serial is already in your list"}


# ---------- stage 4: practice run, re-file, CLEO packets, edit/remove, builds, export, update ----------
def test_practice_run_submits_nothing(configured, app, portal):
    queue(("S1", "9"))
    state = portal([("S1", "9")])
    assert app("/api/practice", {"serial": "S1"})[0] == 400                     # needs the button press
    assert app("/api/practice", {"serial": "S1", "go": True})[0] == 200
    events, result = _run_job(app)
    assert not [e for e in events if e["kind"] in ("banner", "done")]          # never reached Sign & Submit
    assert atf.load_rows()[0]["status"] == "" and "NOT submitted" in result["lines"][0]
    assert state["logged_out"] is True


def test_refile_a_disapproved_one(configured, app, portal):
    queue(("S1", "9", "disapproved"), ("S2", "9", "filed", "111111111"))
    portal([("S1", "9")])
    assert app("/api/prepare", {"serials": ["S1"]})[0] == 400                    # not queued: only with force
    p = app("/api/prepare", {"serials": ["S1"], "force": True})[1]
    assert p["force"] is True and p["refile_status"] == "disapproved"
    assert app("/api/prepare", {"serials": ["S1", "S2"], "force": True})[0] == 400  # one at a time
    assert app("/api/file", {"serials": ["S1"], "affirm": True, "force": True})[0] == 400   # the re-file tick
    assert app("/api/file", {"serials": ["S1"], "affirm": True, "force": True, "refile_ok": True})[0] == 200
    events, result = _run_job(app)
    assert result["filed"] == ["S1"] and atf.load_rows()[0]["status"] == "filed"


def test_edit_and_remove_queued(configured, app):
    queue(("S1", "9"), ("S2", "22", "filed", "1"))
    st, r = app("/api/edit", {"serial": "S1", "serial_number": "S2", "caliber": "", "overall_length": "x"})
    assert st == 400 and set(r["fields"]) == {"serial_number", "caliber", "overall_length"}
    assert app("/api/edit", {"serial": "S1", "serial_number": "S1A", "caliber": "45", "overall_length": "8"})[1]["msg"] == "Updated S1A"
    r = atf.load_rows()[0]
    assert (r["serial_number"], r["caliber"], r["overall_length"]) == ("S1A", "45", "8")
    assert app("/api/edit", {"serial": "S2", "caliber": "45"})[0] == 400         # filed rows are locked
    assert app("/api/remove", {"serial": "S2"})[0] == 400
    assert app("/api/remove", {"serial": "S1A"})[1]["msg"] == "Removed S1A"
    assert [x["serial_number"] for x in atf.load_rows()] == ["S2"]


def test_row_detail_builds_and_finder(configured, app):
    queue(("A1", "9", "approved", "123456789"), ("A2", "9", "approved", "2"))
    rows = atf.load_rows()
    rows[0]["overall_length"], rows[1]["overall_length"] = "7", "9"
    atf.save_rows(rows)
    d = app("/api/row", {"serial": "A1"})[1]
    assert d["status"] == "approved" and d["app"] == "…6789" and d["pdf"] is False
    assert app("/api/open-approved", {"serial": "A1"})[0] == 400               # no PDF saved yet
    f = app("/api/build-finder", {"caliber": "9", "length": "8"})[1]
    assert [x["serial"] for x in f["fits"]] == ["A2"]                           # a longer approval covers a shorter build
    assert app("/api/builds", {"designs": {"A2": "PCC Short"}})[1]["msg"] == "Recorded 1 as built"
    assert atf.is_built(atf.load_rows()[1]) and atf.load_rows()[1]["design"] == "PCC Short"
    assert app("/api/build-finder", {"caliber": "9", "length": "8"})[1]["fits"] == []
    app("/api/builds", {"clear": "A2"})
    assert not atf.is_built(atf.load_rows()[1])
    queue(("Q1", "9"))
    assert app("/api/builds", {"designs": {"Q1": ""}})[0] == 400                 # only approved ones can be built


def test_export_and_update(configured, app, monkeypatch):
    queue(("S1", "9"))
    opened = []
    monkeypatch.setattr(gui.ui, "open_file", opened.append)
    assert "opened it" in app("/api/export", {})[1]["msg"] and opened[0].suffix == ".xlsx"
    assert app("/api/update", {})[0] == 400                                     # nothing newer


def test_cleo_packets(configured, app, monkeypatch):
    queue(("F1", "9", "filed", "1"), ("F2", "9", "filed", "2"))
    rows = atf.load_rows()
    rows[0]["filed_date"] = rows[1]["filed_date"] = "11/20/2026"
    atf.save_rows(rows)
    lst = app("/api/cleo-list", {})[1]["rows"]
    assert [(r["serial"], r["pick"]) for r in lst] == [("F1", True), ("F2", True)]
    fetched = []
    monkeypatch.setattr(atf, "fetch_cleo_form1s", lambda need: fetched.append(need) or ({}, []))
    assert app("/api/cleo", {"serials": ["F1"]})[0] == 200
    events, result = _run_job(app, lambda q: "n")                               # don't open eForms for the Form 1 copies
    assert fetched == [] and result["packets"][0]["missing"]


def test_second_start_brings_up_the_open_copy_instead_of_sharing_its_port(sandbox, monkeypatch):
    """Dec 1 2026, Tanner's PC: Setup opened the helper, the Start menu opened it again, and Windows let both copies
    listen on the same port: the browser's requests landed on either one and the page said 'from an earlier run'."""
    opened = []
    monkeypatch.setattr(gui.webbrowser, "open", opened.append)
    first, link, stop = gui.start()
    gui._save_link(link)
    try:
        assert gui.running_link() == link
        gui.main()                                              # the second start
        assert opened == [link]                                 # shows the one that's open; no second server
        second, link2, _ = gui.start(port=first.server_address[1])
        assert second.server_address[1] != first.server_address[1]   # never the same port
        second.shutdown(); second.server_close()
    finally:
        first.shutdown(); first.server_close()
    assert gui.running_link() is None                           # closed copy: a new start makes its own


def test_old_tab_gets_a_page_not_raw_json(app):
    from urllib.parse import urlparse
    import urllib.request
    import urllib.error
    u = urlparse(app.link)
    try:
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://{u.netloc}/?k=old-key", timeout=10)
        assert False, "should be refused"
    except urllib.error.HTTPError as e:
        assert e.code == 403 and "text/html" in e.headers.get("Content-Type", "")
        assert "before the helper was restarted" in e.read().decode()
