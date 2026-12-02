#!/usr/bin/env python3
"""The window version of the helper: the same engine as the menu (src/ui.py), shown as a page in your own browser.

Double-click "Rushworxs Form 1 Helper" (or run ./atf gui). A small web server starts on THIS computer only
(127.0.0.1, never the network), opens its page in your browser and stays until you close it (Quit on the page, or the
black window). Every request needs the random key made for this run, and the Host header must be this computer's
address (so another website can't talk to it). Nothing goes to the internet; the page loads nothing from anywhere else.

Stage 1: home (inventory), Add suppressors, File with a live progress screen (pages ticked off, read-back checks,
"your turn" for the emailed code and PIN, questions the engine asks). Stage 2: setup / Settings (gui_settings.py).
Check approvals and the other menus are still in ./atf.

Branding lives only in BRAND below (and nowhere in gui.html), so an unbranded copy is one edit.
"""
import hmac
import json
import secrets
import sys
import threading
import traceback
import webbrowser
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import atf
import gui_settings
import ui
import update

BRAND = {"name": "Rushworxs Form 1 Helper", "by": "Rushworxs", "url": "https://rushworxs.com",
         "credit": "Based on eforms-form1 by SK360 (MIT)"}
PAGE = Path(__file__).with_name("gui.html")
LOGO = Path(__file__).resolve().parent.parent / "brand" / "logo.png"  # white on clear, for the dark header (optional)


def brand():
    """BRAND plus the logo as a data: link (the page loads nothing from anywhere else). No file = the name in text."""
    out = dict(BRAND)
    if LOGO.exists():
        import base64
        out["logo"] = "data:image/png;base64," + base64.b64encode(LOGO.read_bytes()).decode()
    return out
PORT = 8766
MAX_BODY = 20000


# ---------- What the page shows ----------
def _status(r):
    return r["status"] or "queued"


def _row_out(r):
    """One inventory row for the page. Application numbers / eForm IDs as last 4 (screens get shared); no trust name."""
    nfa = atf.is_nfa_row(r)
    return {"serial": r["serial_number"], "caliber": r["caliber"], "length": r["overall_length"], "status": _status(r),
            "filed": r["filed_date"], "approved": r["approved_date"], "days": atf.wait_days(r),
            "app": ui.short(r["application_number"]) or (f"eForm {ui.short(r['eform_id'])}" if r["eform_id"] else ""),
            "built": atf.is_built(r), "conditions": bool(r["conditions"]),
            "kind": atf.nfa_short(r["type"].upper()) if nfa else ""}


def state():
    """Everything the home screen needs, in one answer."""
    try:
        atf.run_backups()  # the menu does this before every home screen: cheap, only writes when something changed
    except Exception:
        pass
    try:
        _ensure_inventory()
        rows = atf.load_rows()
        problem = ""
    except Exception as e:  # e.g. the inventory server can't be reached and nothing was seen yet
        rows, problem = [], str(e).splitlines()[0] if str(e) else type(e).__name__
    sup = [r for r in rows if not atf.is_nfa_row(r)]
    count = lambda *st: sum(1 for r in sup if r["status"] in st)  # noqa: E731
    try:
        sbrs = atf.load_sbrs()
    except Exception:
        sbrs = []
    setup = (atf.DATA / "trust.yaml").exists()
    try:
        probs = atf.settings_problems() if setup else []
    except Exception as e:
        probs = [str(e)]
    last = rows[-1] if rows else {"serial_number": "", "caliber": "", "overall_length": ""}
    new = update.available()
    st = atf.SERVER_STATE if atf.server_settings() else {}
    return {
        "brand": brand(), "version": atf.__version__, "problem": problem, "setup": setup, "settings_problems": probs,
        "rows": [_row_out(r) for r in sorted(rows, key=lambda r: atf.serial_key(r["serial_number"]))],
        "counts": {"suppressors": len(sup), "approved": count("approved"), "in_progress": count(*ui.IN_PROGRESS),
                   "queued": count(""), "disapproved": count("disapproved"), "pending": count("pending"),
                   "built": sum(1 for r in sup if atf.is_built(r)), "other_queued": len(rows) - len(sup),
                   "other_nfa": atf.nfa_counts(sbrs) if sbrs else ""},
        "waits": atf.approval_waits(rows),
        "queued": [r["serial_number"] for r in rows if r["status"] not in atf.SKIP],
        "add_defaults": {"serial": ui.next_serial(last["serial_number"]), "caliber": last["caliber"],
                         "length": last.get("overall_length") or str((_settings().get("firearm") or {}).get("overall_length") or "12")},
        "update": new["version"] if new else "",
        "server": ({"online": bool(st.get("online")), "seen": st.get("seen") or "", "address": st.get("address") or ""}
                   if atf.server_settings() else None),
        "outbox": [{"serial": e["serial"], "number": ui.short(e["number"])} for e in atf.outbox()],
        "job": JOB.summary(),
    }


def _settings():
    try:
        return atf.load_trust() or {}
    except Exception:
        return {}


# ---------- Adding ----------
class Refused(Exception):
    """A request the page should show as a red line (nothing was changed)."""


def add_suppressors(body):
    try:
        n = int(str(body.get("count", "1")).strip())
    except ValueError:
        raise Refused("How many: a number from 1 to 100")
    if not 1 <= n <= 100:
        raise Refused("How many: a number from 1 to 100")
    first = str(body.get("serial") or "").strip()
    cal = str(body.get("caliber") or "").strip()
    length = str(body.get("length") or "").strip()
    if not first:
        raise Refused("Enter a serial number")
    if not cal:
        raise Refused("Enter a caliber")
    if ui._inches(length) is not True:
        raise Refused("Overall length: a number of inches, e.g. 12 or 6.5")
    serials = ui.serial_run(first, n)
    if not serials:
        raise Refused("To add several, the serial needs a number to count up from (like A101)")
    taken = {r["serial_number"].upper() for r in atf.load_rows()}
    clash = [x for x in serials if x.upper() in taken]
    if clash:
        raise Refused(f"Already in your list: {', '.join(clash)}. Nothing added.")
    atf.add_queued([{"caliber": cal, "serial_number": x, "overall_length": length, "status": ""} for x in serials])
    return {"added": serials}


def preview_serials(body):
    try:
        n = max(1, min(100, int(str(body.get("count", "1")).strip() or "1")))
    except ValueError:
        n = 1
    run = ui.serial_run(str(body.get("serial") or "").strip(), n)
    taken = {r["serial_number"].upper() for r in atf.load_rows()}
    return {"serials": run, "taken": [x for x in run if x.upper() in taken]}


# ---------- Filing ----------
def _picked(serials):
    """Row indices for these serials, queued ones only, in inventory order."""
    rows = atf.load_rows()
    want = {str(s).upper() for s in serials}
    idx = [i for i, r in enumerate(rows) if r["serial_number"].upper() in want and r["status"] not in atf.SKIP]
    if not idx:
        raise Refused("Pick at least one queued item to file")
    return rows, idx


def prepare(body):
    """The confirmation screen's contents (what the menu shows before 'Confirm and open the browser?'). Changes nothing."""
    probs = atf.settings_problems()
    if probs:
        return {"blocked": "Fix these in Settings first", "problems": probs}
    rows, idx = _picked(body.get("serials") or [])
    nfa_probs = [p for i in idx for p in atf.nfa_row_problems(rows[i])]
    if nfa_probs:
        return {"blocked": "Not ready to file", "problems": nfa_probs}
    settings = _settings()
    individual = atf.applicant_type(settings) == "individual"
    others = atf.other_rps(settings)
    deflen = str((settings.get("firearm") or {}).get("overall_length") or "12")
    items = []
    for i in idx:
        r = rows[i]
        if atf.is_nfa_row(r):
            items.append(f"{r['serial_number']}  {atf.nfa_short(r['type'].upper())}, {r['mfr_name']} {r['model']}, {r['caliber']}, "
                         f"{r['barrel_length']}\" barrel, {r['overall_length']}\" overall")
        else:
            items.append(f"{r['serial_number']}  caliber {r['caliber']}, {r['overall_length'] or deflen}\" overall")
    cleo_made = 0
    if not individual:  # how many CLEO copies per form would be made (templates present), without stamping anything
        cleo_made = sum(1 for p in [None] + others if atf.cleo_template(p).exists())
    return {"serials": [rows[i]["serial_number"] for i in idx], "items": items, "individual": individual,
            "others": [p.get("title", "") for p in others],
            "ssn_whose": "your SSN" if not others else "the SSNs (yours and each other responsible person's)",
            "cleo": ui._cleo_line(individual, cleo_made).strip(),
            "answers": ui._answers_line(settings).strip() if individual else ""}


class Job:
    """One filing run at a time, in a background thread. The engine's emit/ask come here; the page polls."""

    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.id, self.running, self.events, self.question, self.result = None, False, [], None, None
        self._answer, self._answered = None, threading.Event()
        self.openable = {}

    def summary(self):
        with self.lock:
            return {"id": self.id, "running": self.running} if self.id else None

    def add(self, kind, text="", **data):
        with self.lock:
            self.events.append(dict(data, n=len(self.events), kind=kind, text=text))

    # the engine's hooks (atf.emit / atf.ask)
    def emit(self, kind, text, **d):
        msg = str(text or "").strip("\n").strip("* ").strip()
        if kind == "expect":
            if d.get("private"):  # e.g. the trust name: checked, never shown
                self.add("expect", label=d["label"], want="(hidden)", got="matches" if d["ok"] else "differs (see the browser)", ok=d["ok"])
            else:
                self.add("expect", label=d["label"], want=str(d.get("want", "")), got=str(d.get("got", "")), ok=bool(d["ok"]))
        elif kind == "section":
            self.add("section", name=d.get("name") or msg)
        elif kind == "row":
            self.add("row", serial=d.get("serial", ""), caliber=d.get("caliber", ""))
        elif kind == "done":
            self.add("done", number=ui.short(d.get("number", "")))
        elif kind == "banner":
            self.add("banner")
        elif kind == "step":  # each portal action with its values (names, addresses): the menu hides them too
            return
        else:
            self.add(kind if kind in ("info", "ok", "warn", "error") else "info", msg)

    def ask(self, prompt):
        with self.lock:
            qid = secrets.token_hex(4)
            self.question = {"id": qid, "prompt": str(prompt).strip(), "yesno": "[y/N]" in prompt or "[Y/n]" in prompt,
                             "can_stop": "'q'" in prompt or " q " in prompt or "q stops" in prompt}
            self._answered.clear()
        self._answered.wait()
        with self.lock:
            ans, self._answer, self.question = self._answer or "", None, None
        return ans

    def answer(self, qid, text):
        with self.lock:
            if not self.question or self.question["id"] != qid:
                raise Refused("That question was already answered")
            self._answer = str(text or "")[:200]
            self._answered.set()

    def view(self, since):
        with self.lock:
            return {"id": self.id, "running": self.running, "events": self.events[since:], "question": self.question,
                    "result": self.result}

    def start(self, body):
        with self.lock:
            if self.running:
                raise Refused("A filing run is already going")
        if body.get("affirm") is not True:
            raise Refused("Tick the box to confirm first")
        prep = prepare(body)
        if prep.get("blocked"):
            raise Refused(prep["blocked"] + ": " + "; ".join(prep["problems"]))
        with self.lock:
            self.reset()
            self.id, self.running = secrets.token_hex(6), True
        threading.Thread(target=self._run, args=(prep["serials"], bool(body.get("ssn"))), daemon=True).start()
        return {"id": self.id}

    def _run(self, serials, ssn):
        before, indices = {}, []
        try:
            rows, indices = _picked(serials)
            settings = _settings()
            individual = atf.applicant_type(settings) == "individual"
            today = date.today().strftime("%m/%d/%Y")
            if not individual:  # stamp each responsible person's 5320.23 with today's date (as the menu does)
                for i in indices:
                    for n, (dest, missing) in enumerate(atf.stamp_all(rows[i], today), 1):
                        probs = missing + atf._check_5320(dest, rows[i], today)
                        if probs:
                            who = f" (responsible person {n})" if n > 1 else ""
                            raise Refused(f"5320.23{who} for {rows[i]['serial_number']}: {', '.join(probs)}. Nothing was filed.")
                others = atf.other_rps(settings)
                self.add("ok", f"5320.23s made, dated {today}" + (f" ({1 + len(others)} per form)" if others else ""))
                for i in indices:
                    for n, _, probs in atf.stamp_cleo_all(rows[i], today):
                        if probs:
                            who = f" (responsible person {n})" if n > 1 else ""
                            self.add("warn", f"CLEO copy{who} for {rows[i]['serial_number']}: {'; '.join(probs)}")
            before = {rows[i]["serial_number"]: rows[i]["status"] for i in indices}
            opts = SimpleNamespace(dry=False, submit=True, auto_affirm=True, skip_ssn=not ssn, capture=False, force=False, cleo=True)
            atf.file_rows(rows, indices, opts)
        except Refused as e:
            self.add("error", str(e))
        except SystemExit as e:  # the engine stops with sys.exit(message) before or after the browser
            if e.code not in (None, 0):
                self.add("error", str(e.code) if not isinstance(e.code, int) else "Stopped.")
        except Exception as e:
            atf.OUT.mkdir(exist_ok=True)
            (atf.OUT / "last_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            self.add("error", f"Something went wrong: {str(e).splitlines()[0] if str(e) else type(e).__name__} "
                              "(details in out/last_error.txt). Any browser it opened has been closed.")
        finally:
            self._finish(before)

    def _finish(self, before):
        try:
            after = atf.load_rows()
        except Exception:
            after = []
        mine = [r for r in after if r["serial_number"] in before]
        filed = [r["serial_number"] for r in mine if r["status"] == "filed" and before[r["serial_number"]] != "filed"]
        result = {"rows": [_row_out(r) for r in mine], "filed": filed, "packets": [], "packet_note": ""}
        if filed:
            if atf.cleo_packet_after_batch():
                try:
                    for n, path, apps, missing in atf.cleo_packets(filed):
                        key = secrets.token_hex(4) if path else ""
                        if path:
                            self.openable[key] = Path(path)
                        result["packets"].append({"whose": "your CLEO" if n == 1 else f"responsible person {n}'s CLEO (they mail it)",
                                                  "apps": apps, "missing": list(missing or []), "open": key})
                except Exception as e:
                    result["packet_note"] = (f"The CLEO packet couldn't be made ({str(e).splitlines()[0]}): "
                                             "Advanced > Make CLEO packets in the menu version.")
            else:
                waiting = len(atf.cleo_unpacked(after))
                result["packet_note"] = (f"CLEO copies saved for later. {waiting} filed form{'s' if waiting != 1 else ''} "
                                         "in no CLEO packet yet: Advanced > Make CLEO packets makes one for all of them.")
        with self.lock:
            self.result, self.running, self.question = result, False, None

    def open_file(self, key):
        path = self.openable.get(str(key))
        if not path or not path.exists():
            raise Refused("That file isn't there any more")
        ui.open_file(path)
        return {"ok": True}


JOB = Job()


# ---------- The web server (this computer only) ----------
def make_handler(key, port_ref, stop):
    class Handler(BaseHTTPRequestHandler):
        server_version = "atf"

        def log_message(self, *args):  # the default log would print the link, key included
            pass

        def _send(self, code, body, kind="application/json", extra=()):
            data = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body)).encode("utf-8")
            self.send_response(code)
            for k, v in (("Content-Type", kind), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"),
                         ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
                         ("X-Frame-Options", "DENY"), *extra):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _allowed(self, url):
            host = (self.headers.get("Host") or "").lower()
            if host not in (f"127.0.0.1:{port_ref[0]}", f"localhost:{port_ref[0]}"):  # another site pointing its name here
                self._send(403, {"error": "Open the helper from the link it opened for you."})
                return False
            given = (parse_qs(url.query).get("k") or [""])[0] or self.headers.get("X-Key", "")
            if hmac.compare_digest(given.encode(), key.encode()):
                return True
            self._send(403, {"error": "This page is from an earlier run: close it and use the window the helper just opened."})
            return False

        def do_GET(self):
            url = urlparse(self.path)
            if not self._allowed(url):
                return
            if url.path == "/":
                csp = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; "
                       "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
                return self._send(200, PAGE.read_text(encoding="utf-8"), "text/html; charset=utf-8",
                                  [("Content-Security-Policy", csp)])
            if url.path == "/api/state":
                return self._send(200, state())
            if url.path == "/api/settings":
                return self._send(200, gui_settings.view())
            if url.path == "/api/job":
                try:
                    since = max(0, int((parse_qs(url.query).get("since") or ["0"])[0]))
                except ValueError:
                    since = 0
                return self._send(200, JOB.view(since))
            self._send(404, {"error": "not found"})

        def do_POST(self):
            url = urlparse(self.path)
            if not self._allowed(url):
                return
            if url.path == "/api/upload":
                return self._upload(url)
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self._send(415, {"error": "JSON only"})
            try:
                size = int(self.headers.get("Content-Length") or 0)
                if size > MAX_BODY:
                    return self._send(413, {"error": "too big"})
                body = json.loads(self.rfile.read(size) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError
            except (ValueError, TypeError):
                return self._send(400, {"error": "bad request"})
            routes = {"/api/settings": gui_settings.save,
                      "/api/template-read": lambda b: gui_settings.read_template(b.get("token"), bool(b.get("person"))),
                      "/api/add": add_suppressors, "/api/preview": preview_serials, "/api/prepare": prepare,
                      "/api/file": JOB.start, "/api/answer": lambda b: (JOB.answer(b.get("id"), b.get("text")), {"ok": True})[1],
                      "/api/open": lambda b: JOB.open_file(b.get("key")), "/api/quit": lambda b: _quit(stop)}
            fn = routes.get(url.path)
            if fn is None:
                return self._send(404, {"error": "not found"})
            try:
                return self._send(200, fn(body))
            except gui_settings.FieldErrors as e:
                return self._send(400, {"error": str(e), "fields": e.fields})
            except Refused as e:
                return self._send(400, {"error": str(e)})
            except (OSError, ValueError) as e:  # OSError: e.g. the inventory is open in Excel (Windows)
                return self._send(409, {"error": f"Not saved: {e}"})
            except atf.ServerReadOnly as e:
                return self._send(409, {"error": str(e)})
        def _upload(self, url):
            """A picked file's bytes (the page sends them raw). The key must come in the header: a plain form on
            another site can't set one."""
            if not hmac.compare_digest((self.headers.get("X-Key") or "").encode(), key.encode()):
                return self._send(403, {"error": "not allowed"})
            try:
                size = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                size = 0
            if size > gui_settings.UPLOAD_MAX:
                return self._send(413, {"error": "That file is over 25 MB"})
            data = self.rfile.read(size) if size else b""
            from urllib.parse import unquote
            name = unquote(self.headers.get("X-Name") or "file")
            kind = (parse_qs(url.query).get("kind") or ["any"])[0]
            try:
                return self._send(200, gui_settings.upload(name, data, kind))
            except ValueError as e:
                return self._send(400, {"error": str(e)})
    return Handler


def _quit(stop):
    if JOB.running:
        raise Refused("A filing run is going: wait for it to finish (it logs out of eForms by itself)")
    threading.Timer(0.3, stop.set).start()
    return {"ok": True}


def start(port=PORT):
    """Serve on 127.0.0.1 in a background thread. Returns (server, link, stop_event)."""
    key, port_ref, stop = secrets.token_urlsafe(18), [0], threading.Event()
    handler = make_handler(key, port_ref, stop)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    except OSError:  # taken (another copy open?): any free port
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    port_ref[0] = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{port_ref[0]}/?k={key}", stop


def prepare_engine():
    """What the menu does once at start, then route the engine's output here."""
    atf.emit, atf.ask = JOB.emit, JOB.ask
    _ensure_inventory()
    if (atf.DATA / "trust.yaml").exists() and not atf.server_settings():
        try:
            atf.backfill_filed_dates()
        except Exception:
            pass
    try:
        atf.backfill_from_approval_pdfs()
    except Exception:
        pass
    return update.check_in_background()


def _ensure_inventory():
    """A new folder has no inventory file yet (the menu makes it during setup): start an empty one."""
    if not atf.server_settings() and not atf.SUPP.exists():
        atf.DATA.mkdir(parents=True, exist_ok=True)
        atf.save_rows([])


def main(open_browser=True):
    checking = prepare_engine()
    server, link, stop = start()
    print(f"{BRAND['name']} v{atf.__version__} is open in your browser.\n"
          f"If it didn't open, paste this link into your browser:\n  {link}\n"
          "Leave this window open while you use it. Quit on the page (or close this window) when you're done.")
    if open_browser:
        webbrowser.open(link)
    if checking:
        checking.join(2)
    try:
        while not stop.wait(0.5):
            pass
    except KeyboardInterrupt:
        # eForms allows one session: quitting mid-run would leave it logged in (locked ~15-30 min). Wait it out.
        while JOB.running:
            print("A filing run is going: waiting for it to finish and log out (Ctrl-C again to quit anyway).")
            try:
                while JOB.running:
                    stop.wait(0.5)
            except KeyboardInterrupt:
                break
    finally:
        server.shutdown()


if __name__ == "__main__":
    main()
