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
import os
import secrets
import socket
import sys
import threading
import traceback
import urllib.request
import webbrowser
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import atf
import gui_settings
import ui
import update

BRAND = {"name": "Rushworxs Form 1 Helper", "by": "Rushworxs", "url": "https://rushworxs.com",
         "credit": "Based on eforms-form1 by SK360 (MIT)",
         "promo": "Need an NFA gun trust? Ours is $70, yours to revise yourself any time (amendments included), with free notarization for the buyer. Interested? Email", "promo_email": "sales@rushworxs.com"}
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
    update.check_in_background()  # due (every 6 h) = ask GitHub now; the next home screen shows the answer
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
        "pending": [r["serial_number"] for r in rows if r["status"] == "pending"],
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
def _picked(serials, force=False):
    """Row indices for these serials, queued ones only, in inventory order. force (Re-file): one filed or disapproved
    row, on purpose (never a pending one: that needs Resolve)."""
    rows = atf.load_rows()
    want = {str(s).upper() for s in serials}
    if force:
        idx = [i for i, r in enumerate(rows) if r["serial_number"].upper() in want and r["status"] in ("filed", "disapproved")]
        if len(idx) != 1:
            raise Refused("Re-file one filed or disapproved Form 1 at a time")
        return rows, idx
    idx = [i for i, r in enumerate(rows) if r["serial_number"].upper() in want and r["status"] not in atf.SKIP]
    if not idx:
        raise Refused("Pick at least one queued item to file")
    return rows, idx


def prepare(body):
    """The confirmation screen's contents (what the menu shows before 'Confirm and open the browser?'). Changes nothing."""
    probs = atf.settings_problems()
    if probs:
        return {"blocked": "Fix these in Settings first", "problems": probs}
    rows, idx = _picked(body.get("serials") or [], bool(body.get("force")))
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
            "force": bool(body.get("force")), "refile_status": rows[idx[0]]["status"] if body.get("force") else "",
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
        self.id, self.running, self.events, self.question, self.result, self.kind = None, False, [], None, None, ""
        self._answer, self._answered = None, threading.Event()
        self.openable = {}

    def summary(self):
        with self.lock:
            return {"id": self.id, "running": self.running, "kind": self.kind} if self.id else None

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
                    "result": self.result, "kind": self.kind}

    def start(self, body):
        with self.lock:
            if self.running:
                raise Refused("Something is already running in eForms: wait for it to finish")
        if body.get("affirm") is not True:
            raise Refused("Tick the box to confirm first")
        prep = prepare(body)
        if prep.get("blocked"):
            raise Refused(prep["blocked"] + ": " + "; ".join(prep["problems"]))
        if prep["force"] and body.get("refile_ok") is not True:
            raise Refused("Tick that you understand re-filing makes a new application")
        return self._launch("file", lambda: self._run(prep["serials"], bool(body.get("ssn")), prep["force"]))

    def _launch(self, kind, target):
        with self.lock:
            if self.running:
                raise Refused("Something is already running in eForms: wait for it to finish")
            self.reset()
            self.id, self.running, self.kind = secrets.token_hex(6), True, kind
        threading.Thread(target=target, daemon=True).start()
        return {"id": self.id}

    def _guarded(self, fn):
        """Run fn() as the job, with the same error handling as the others; its return value is the result."""
        result = {}
        try:
            result = fn() or {}
        except Refused as e:
            self.add("error", str(e))
        except SystemExit as e:
            if e.code not in (None, 0):
                self.add("error", str(e.code) if not isinstance(e.code, int) else "Stopped.")
        except Exception as e:
            atf.OUT.mkdir(exist_ok=True)
            (atf.OUT / "last_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            self.add("error", f"Something went wrong: {str(e).splitlines()[0] if str(e) else type(e).__name__} "
                              "(details in out/last_error.txt). Any browser it opened has been closed.")
        finally:
            with self.lock:
                self.result, self.running, self.question = result, False, None

    def start_practice(self, body):
        if atf.settings_problems():
            raise Refused("Fix your Settings first")
        rows = atf.load_rows()
        serial = str(body.get("serial") or "")
        idx = [i for i, r in enumerate(rows) if r["serial_number"].upper() == serial.upper() and r["status"] not in atf.SKIP]
        if not idx:
            raise Refused("Pick a queued item to practice with")
        if body.get("go") is not True:
            raise Refused("Click Open the browser to start")
        return self._launch("practice", lambda: self._guarded(lambda: practice_run(self, idx[0])))

    def start_cleo(self, body):
        serials = [str(x) for x in body.get("serials") or []]
        if not serials:
            raise Refused("Pick at least one")
        return self._launch("cleo", lambda: self._guarded(lambda: cleo_run(self, serials)))

    def start_update(self, body):
        if not update.available():
            raise Refused("No newer version to install")
        probs = update.blockers()
        if probs:
            raise Refused("Not now: " + "; ".join(probs))
        return self._launch("update", lambda: self._guarded(lambda: update_run(self)))

    def start_approvals(self, body):
        if not (atf.DATA / "trust.yaml").exists():
            raise Refused("Set up your details first (Settings)")
        return self._launch("approvals", self._approvals)

    def _approvals(self):
        self._guarded(lambda: approvals_run(self))

    def _run(self, serials, ssn, force=False):
        before, indices = {}, []
        try:
            rows, indices = _picked(serials, force)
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
            before = {rows[i]["serial_number"]: (rows[i]["status"], rows[i]["application_number"]) for i in indices}
            opts = SimpleNamespace(dry=False, submit=True, auto_affirm=True, skip_ssn=not ssn, capture=False, force=force, cleo=True)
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
        filed = [r["serial_number"] for r in mine if r["status"] == "filed"
                 and (before[r["serial_number"]][0] != "filed" or before[r["serial_number"]][1] != r["application_number"])]
        result = {"rows": [_row_out(r) for r in mine], "filed": filed, "packets": [], "packet_note": ""}
        if filed:
            if atf.cleo_packet_after_batch():
                try:
                    result["packets"] = self.packets(filed)
                except Exception as e:
                    result["packet_note"] = (f"The CLEO packet couldn't be made ({str(e).splitlines()[0]}): "
                                             "use More > Make CLEO packets.")
            else:
                waiting = len(atf.cleo_unpacked(after))
                result["packet_note"] = (f"CLEO copies saved for later. {waiting} filed form{'s' if waiting != 1 else ''} "
                                         "in no CLEO packet yet: Advanced > Make CLEO packets makes one for all of them.")
        with self.lock:
            self.result, self.running, self.question = result, False, None

    def packets(self, serials):
        """Build the CLEO packets for these serials; each can be opened from the page (only files made here)."""
        out = []
        for n, path, apps, missing in atf.cleo_packets(serials):
            key = secrets.token_hex(4) if path else ""
            if path:
                self.openable[key] = Path(path)
            out.append({"whose": "your CLEO" if n == 1 else f"responsible person {n}'s CLEO (they mail it)",
                        "apps": apps, "missing": list(missing or []), "open": key})
        return out

    def open_file(self, key):
        path = self.openable.get(str(key))
        if not path or not path.exists():
            raise Refused("That file isn't there any more")
        ui.open_file(path)
        return {"ok": True}


def _yes(job, prompt):
    """A Yes/No question on the page (default Yes, like the menu's)."""
    return job.ask(prompt + " [Y/n]").strip().lower() not in ("n", "no")


def approvals_run(job):
    """The menu's Check approvals (ui.approvals_flow) with the page as its screen. Returns the result card's contents."""
    others, in_process = [], []
    found, problems = atf.fetch_approved(others, in_process)
    records, more = atf.read_approved(found)
    rejected, more_rejected = atf.read_approved(others)
    submitted, more_submitted = atf.read_approved(in_process)
    more += more_rejected + more_submitted
    rep = atf.approval_report(records, atf.load_rows(), atf.load_trust())
    sup = sum(1 for r in records if "SILENCER" in r["type"].upper())
    nfa = [{"type": " ".join(r["type"].upper().split())} for r in records if atf.is_other_nfa(r)]
    unread = sum(rep["skipped"].values())
    table = lambda items: [{"serial": r["serial"] or "?", "caliber": r["caliber"], "length": r["overall_length"],  # noqa: E731
                            "approved": r["approval_date"], "notes": "; ".join(notes)} for r, notes in items]
    out = {"count": len(records), "suppressors": sup, "nfa": atf.nfa_counts(nfa) if nfa else "", "unread": unread,
           "matched": table(rep["matched"]), "differs": table(rep["differs"]), "unknown": table(rep["unknown"]),
           "disapproved": [], "notes": [], "in_process": [], "lines": [], "alerts": [], "waiting": []}
    updated, added = atf.apply_approvals(records)
    nrep = atf.not_approved_report(rejected, atf.load_rows())
    marked = atf.record_disapprovals([row["serial_number"] for row, _ in nrep["disapproved"]])
    out["disapproved"] = [{"serial": row["serial_number"], "caliber": row["caliber"], "filed": row["filed_date"],
                           "says": rec["status"].lower()} for row, rec in nrep["disapproved"]]
    for key, what in (("correction", "returned for correction: open it in eForms to see what ATF wants (nothing changed here)"),
                      ("unsure", "not approved in eForms, but its dates don't show whether that's this filing (nothing changed here)")):
        out["notes"] += [f"{row['serial_number']}: {what}" for row, _ in nrep[key]]
    irep = atf.in_process_report(submitted, atf.load_rows())
    todo = irep["unknown"] + [rec for _row, rec in irep["queued"]]
    for rec in irep["unknown"]:
        f = atf._in_process_fields(rec)
        out["in_process"].append({"serial": rec["serial"], "caliber": f["caliber"], "length": f["overall_length"],
                                  "filed": f["filed_date"], "here": "not in your records"})
    for row, rec in irep["queued"]:
        f = atf._in_process_fields(rec)
        out["in_process"].append({"serial": rec["serial"], "caliber": f["caliber"], "length": f["overall_length"], "filed": f["filed_date"],
                                  "here": "queued: filing it would file it twice" if row["status"] == "" else "disapproved"})
    out["notes"] += [f"{row['serial_number']}: pending here and in process on eForms, so it was submitted: use Resolve "
                     "and choose It was filed." for row, _ in irep["pending"]]
    if irep["other"]:
        out["notes"].append(f"{len(irep['other'])} other NFA item(s) in process that aren't in your queue: listed once approved.")
    job.add("report", report=out)
    recorded = []
    if todo:
        serials = [r["serial"] for r in todo]
        names = ", ".join(serials[:6]) + (", …" if len(serials) > 6 else "")
        if _yes(job, f"Record the {len(todo)} item(s) already submitted on eForms ({names}) as filed?"):
            try:
                recorded = atf.record_in_process(todo)
            except Exception as e:
                out["alerts"].append(f"Couldn't record them: {str(e).splitlines()[0]}")
        elif irep["queued"]:
            out["alerts"].append("Not recorded. The queued ones are still queued: remove them or File would submit them again.")
    out["waiting"] = [r["serial_number"] for r in atf.approval_report(records, atf.load_rows(), atf.load_trust())["waiting"]
                      if r["serial_number"] not in marked]
    out["alerts"] += ([f"serial {s} is on more than one approved Form 1" for s in rep["duplicates"]]
                      + [f"serial {s} is on more than one submitted/in process Form 1 (filed twice? see eForms)" for s in irep["duplicates"]]
                      + problems + more)
    if rep["unknown"]:
        serials = [r["serial"] for r, _ in rep["unknown"]]
        names = ", ".join(serials[:6]) + (", …" if len(serials) > 6 else "")
        if _yes(job, f"Add the {len(serials)} approved suppressor(s) that aren't in your records ({names}) to your inventory?"):
            more_updated, added = atf.apply_approvals(records, import_unknown=True)
            updated += more_updated
    new_nfa = atf.record_sbrs(records)
    misread = atf.drop_misread_nfa(records)
    if atf.server_settings():
        sent = atf.send_approval_pdfs(records)
        if sent:
            out["lines"].append(f"{sent} approval PDF(s) saved on your server.")
    if marked:
        out["lines"].append(f"{len(marked)} marked disapproved. Find out why first (eForms has ATF's letter), fix it, then file them again.")
    if updated or added:
        out["lines"].append(f"Inventory updated: {len(updated)} approval(s) recorded, {len(added)} suppressor(s) added.")
    if recorded:
        out["lines"].append(f"{len(recorded)} item(s) in process on eForms recorded as filed: they wait for approval here.")
    if new_nfa:
        out["lines"].append(f"{atf.nfa_label(atf.load_sbrs())}: {new_nfa} added.")
    if misread:
        out["lines"].append(f"{misread} suppressor(s) that an older version listed as other NFA items were taken off that list.")
    return out


def resolve(body):
    """A pending row (Sign & Submit clicked, confirmation not seen), after the user checked the eForms dashboard."""
    serial = str(body.get("serial") or "")
    rows = atf.load_rows()
    row = next((r for r in rows if r["serial_number"].upper() == serial.upper()), None)
    if row is None or row["status"] != "pending":
        raise Refused(f"{serial} isn't pending")
    if body.get("filed"):
        num = str(body.get("number") or "").strip()
        if not num.isdigit():
            raise Refused("Application number: digits only (it's on the eForms dashboard)")
        atf.resolve_pending(row["serial_number"], num)
        return {"msg": f"{row['serial_number']} marked filed (#{ui.short(num)})"}
    atf.resolve_pending(row["serial_number"])
    return {"msg": f"{row['serial_number']} is back in the queue"}


NFA_KINDS = {"SHORT BARRELED RIFLE": "CALIBER", "SHORT BARRELED SHOTGUN": "GAUGE", "ANY OTHER WEAPON": "CALIBER"}


def add_nfa(body):
    """Queue one SBR / SBS / AOW made from a receiver that already has a serial (the menu's add_nfa_flow)."""
    why = atf.nfa_server_problem()
    if why:
        raise Refused(f"Can't add an SBR or other NFA item: {why}")
    kind = str(body.get("type") or "")
    if kind not in NFA_KINDS:
        raise gui_settings.FieldErrors({"type": "Pick the type"})
    errors, row = {}, {"type": kind, "unit": NFA_KINDS[kind], "status": ""}
    taken = {r["serial_number"].upper() for r in atf.load_rows()}
    for key in ("serial_number", "mfr_name", "mfr_address", "mfr_country", "model", "caliber", "barrel_length", "overall_length", "description"):
        v = str(body.get(key) or "").strip()
        row[key] = v if key in ("serial_number", "caliber", "barrel_length", "overall_length") else v.upper()
        if not v and key != "description":
            errors[key] = "Required"
    if row["serial_number"] and row["serial_number"].upper() in taken:
        errors["serial_number"] = "That serial is already in your list"
    one = ui._one_caliber(row["caliber"]) if row["caliber"] else True
    if one is not True:
        errors["caliber"] = one
    for key in ("barrel_length", "overall_length"):
        if row[key] and ui._inches(row[key]) is not True:
            errors[key] = "A number of inches, e.g. 10.5"
    if len(row["description"]) > 120:
        errors["description"] = "120 characters max"
    photo = body.get("photo") or {}
    if photo.get("token"):
        try:
            name = gui_settings._staged(photo["token"])[1]
            if Path(name).suffix.lower() not in (".jpg", ".jpeg", ".png", ".pdf"):
                errors["photo"] = "A JPG, PNG or PDF"
        except ValueError as e:
            errors["photo"] = str(e)
    if errors:
        raise gui_settings.FieldErrors(errors)
    row["photo"] = gui_settings._keep_file(photo["token"]) if photo.get("token") else ""
    probs = atf.nfa_row_problems(row)
    if probs:
        raise Refused("; ".join(probs))
    atf.add_queued([row])
    return {"added": row["serial_number"], "kind": atf.nfa_short(kind)}


def practice_run(job, i):
    """Advanced > Practice run: fill one queued row in eForms and stop before signing. Nothing is submitted."""
    rows = atf.load_rows()
    if atf.applicant_type(_settings()) == "trust":
        today = date.today().strftime("%m/%d/%Y")
        for n, (dest, missing) in enumerate(atf.stamp_all(rows[i], today), 1):
            probs = missing + atf._check_5320(dest, rows[i], today)
            if probs:
                raise Refused(f"5320.23 for {rows[i]['serial_number']}: {', '.join(probs)}")
        job.add("ok", "5320.23s made for the practice run")
    atf.file_rows(rows, [i], SimpleNamespace(dry=False, submit=False, auto_affirm=True, skip_ssn=True, capture=False))
    return {"lines": [f"Practice run done: {rows[i]['serial_number']} was filled in eForms and NOT submitted. It's still "
                      "queued. The draft stays on your eForms dashboard (delete it there, or eForms deletes it after 90 days)."]}


def cleo_list():
    """Filed / pending Form 1s for Make CLEO packets, with which are in a packet already and which to tick."""
    rows = atf.load_rows()
    filed = [r for r in rows if r["status"] in ("filed", "pending")]
    waiting = {r["serial_number"] for r in atf.cleo_unpacked(rows)}
    dates = [r["filed_date"] for r in filed if r["filed_date"]]
    last = max(dates, key=lambda d: datetime.strptime(d, "%m/%d/%Y"), default="")
    return {"rows": [{"serial": r["serial_number"], "caliber": r["caliber"], "filed": r["filed_date"],
                      "packed": r["serial_number"] not in waiting,
                      "pick": (r["serial_number"] in waiting) if waiting else r["filed_date"] == last,
                      "kind": atf.nfa_short(r["type"].upper()) if atf.is_nfa_row(r) else ""} for r in filed]}


def cleo_run(job, serials):
    """Advanced > Make CLEO packets (ui.cleo_packets_flow) as a job."""
    rows = [r for r in atf.load_rows() if r["serial_number"] in serials and r["status"] in ("filed", "pending")]
    if not rows:
        raise Refused("None of those is filed and waiting at ATF")
    for r in rows:
        if r["filed_date"]:
            for n, _, probs in atf.stamp_cleo_all(r, r["filed_date"]):
                if probs:
                    job.add("warn", f"CLEO copy ({'you' if n == 1 else f'responsible person {n}'}) for {r['serial_number']}: {'; '.join(probs)}")
    need = {r["serial_number"]: r["filed_date"] for r in rows if not atf._form1_cleo_path(r["serial_number"]).is_file()}
    if need:
        job.add("info", f"The Form 1 CLEO copy of {len(need)} isn't saved yet: it comes from eForms (read-only; the form must still be in process).")
        if _yes(job, "Open the browser to get them?"):
            got, probs = atf.fetch_cleo_form1s(need)
            for p in probs:
                job.add("warn", p)
    return {"packets": job.packets([r["serial_number"] for r in rows])}


def update_run(job):
    rel = update.available()
    job.add("section", name=f"Updating to {rel['version']}")
    res = update.apply(rel, say=lambda text: job.add("info", text))
    lines = [f"Updated to {res['version']}." + (" Python packages and Chromium were updated too." if res["packages"] else ""),
             "Close this page and the black helper window, then open the helper again to use the new version."]
    if res["server_api"]:
        lines.append("Your inventory server needs this update too (see server/README.md); until it has it, this helper can't use it.")
    return {"lines": lines, "restart": True}


def edit_queued(body):
    """Change one thing about a QUEUED row (filed/approved rows are the record of what was submitted: locked)."""
    serial = str(body.get("serial") or "")
    rows = atf.load_rows()
    r = next((x for x in rows if x["serial_number"].upper() == serial.upper()), None)
    if r is None or r["status"] != "":
        raise Refused("Only queued items can be changed")
    nfa = atf.is_nfa_row(r)
    allowed = ["serial_number", "caliber", "overall_length"] + (
        ["mfr_name", "mfr_address", "mfr_country", "model", "barrel_length", "description"] if nfa else [])
    changes, errors = {}, {}
    for k in allowed:
        if k not in body:
            continue
        v = str(body.get(k) or "").strip()
        if v == (r.get(k) or ""):
            continue
        if k == "serial_number":
            if not v:
                errors[k] = "Enter a serial number"
            elif v.upper() in {x["serial_number"].upper() for x in rows if x is not r}:
                errors[k] = "That serial is already in the list"
        elif k == "caliber":
            chk = ui._one_caliber(v) if nfa else (bool(v) or "Enter a caliber")
            if chk is not True:
                errors[k] = chk
        elif k in ("overall_length", "barrel_length"):
            if ui._inches(v) is not True:
                errors[k] = "A number of inches, e.g. 12 or 6.5"
        elif k == "description":
            if len(v) > 120:
                errors[k] = "120 characters max"
        elif not v:
            errors[k] = "Required"
        changes[k] = v.upper() if nfa and k in ("mfr_name", "mfr_address", "mfr_country", "model", "description") else v
    if errors:
        raise gui_settings.FieldErrors(errors)
    if not changes:
        return {"msg": "Nothing changed"}
    probs = atf.nfa_row_problems(dict(r, **changes)) if nfa else []
    if probs:
        raise Refused("; ".join(probs))
    atf.edit_queued(r["serial_number"], changes, r.get("version"))
    return {"msg": f"Updated {changes.get('serial_number', r['serial_number'])}"}


def remove_queued(body):
    serial = str(body.get("serial") or "")
    r = next((x for x in atf.load_rows() if x["serial_number"].upper() == serial.upper()), None)
    if r is None or r["status"] != "":
        raise Refused("Only queued items can be removed")
    atf.remove_queued(r["serial_number"], r.get("version"))
    return {"msg": f"Removed {r['serial_number']}"}


def row_detail(body):
    """Everything about one row for its page (application numbers last 4, as everywhere on screen)."""
    serial = str(body.get("serial") or "")
    r = next((x for x in atf.load_rows() if x["serial_number"].upper() == serial.upper()), None)
    if r is None:
        raise Refused("Not in your inventory")
    out = _row_out(r)
    out.update({"design": r["design"], "conditions_text": r["conditions"], "eform": ui.short(r["eform_id"]),
                "pdf": r["status"] == "approved" and atf.approved_pdf_for(r) is not None,
                "nfa": {k: r.get(k, "") for k in ("type", "mfr_name", "mfr_address", "mfr_country", "model", "barrel_length",
                                                  "description", "unit")} if atf.is_nfa_row(r) else None})
    return out


def open_approved(body):
    serial = str(body.get("serial") or "")
    r = next((x for x in atf.load_rows() + atf.load_sbrs() if x["serial_number"].upper() == serial.upper()), None)
    path = atf.approved_pdf_for(r) if r else None
    if path is None:
        raise Refused(f"No saved approval PDF for {serial} yet: run Check approvals")
    ui.open_file(path)
    return {"ok": True}


def export_excel(body):
    path = atf.export_inventory()
    ui.open_file(path)
    return {"msg": f"Saved {Path(path).name} in the out folder and opened it"}


def builds(body):
    """Mark approved suppressors built (with what each is) or clear one. No date is kept anywhere (the author's rule)."""
    if body.get("clear"):
        atf.clear_build(str(body["clear"]))
        return {"msg": f"{body['clear']} is no longer marked built"}
    designs = {str(k): str(v or "").strip()[:200] for k, v in (body.get("designs") or {}).items()}
    if not designs:
        raise Refused("Pick at least one")
    try:
        atf.record_builds(designs)
    except ValueError as e:
        raise Refused(str(e))
    return {"msg": f"Recorded {len(designs)} as built"}


def build_finder(body):
    """Which serial to use for a build: approved, not built, same caliber, approved length >= the build's."""
    rows = atf.load_rows()
    cals = {}
    for r in sorted(rows, key=lambda r: atf.serial_key(r["serial_number"])):
        if r["caliber"] and not atf.is_nfa_row(r):
            cals.setdefault(atf.caliber_key(r["caliber"]), r["caliber"])
    out = {"calibers": [{"caliber": c, "free": len(atf.available_for_build(rows, c, 0))} for c in cals.values()]}
    cal, length = body.get("caliber"), str(body.get("length") or "").strip()
    if cal and length:
        if ui._inches(length) is not True:
            raise Refused("Length: a number of inches")
        fits = atf.available_for_build(rows, cal, float(length))
        out["fits"] = [{"serial": r["serial_number"], "length": r["overall_length"], "approved": r["approved_date"],
                        "conditions": r["conditions"]} for r in fits]
        out["unknown"] = [r["serial_number"] for r in rows if r["status"] == "approved" and not atf.is_built(r)
                          and not r["overall_length"] and atf.caliber_key(r["caliber"]) == atf.caliber_key(cal)]
    return out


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
            if url.path == "/":                         # an old tab or bookmark: a page, not raw JSON
                return self._send(403, STALE_PAGE, "text/html; charset=utf-8",
                                  [("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")])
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
            if url.path == "/api/ping":                   # a second start asks if this copy is still open
                return self._send(200, {"ok": True, "app": "form1-helper"})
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
                      "/api/file": JOB.start, "/api/approvals": JOB.start_approvals, "/api/resolve": resolve,
                      "/api/add-nfa": add_nfa, "/api/practice": JOB.start_practice, "/api/cleo": JOB.start_cleo,
                      "/api/cleo-list": lambda b: cleo_list(), "/api/update": JOB.start_update, "/api/check-update": check_update,
                      "/api/edit": edit_queued, "/api/remove": remove_queued, "/api/row": row_detail,
                      "/api/open-approved": open_approved, "/api/export": export_excel, "/api/builds": builds,
                      "/api/build-finder": build_finder, "/api/answer": lambda b: (JOB.answer(b.get("id"), b.get("text")), {"ok": True})[1],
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


STALE_PAGE = """<!doctype html><meta charset="utf-8"><title>Rushworxs Form 1 Helper</title>
<body style="font:16px/1.5 system-ui,sans-serif;max-width:560px;margin:60px auto;padding:0 20px;color:#1b1d21">
<h2>This tab is from before the helper was restarted</h2>
<p>Close this tab. To open the helper, start <b>Rushworxs Form 1 Helper</b> again (Start menu, desktop, or the
file in its folder): it opens a fresh tab, or brings back the one that's already running.</p></body>"""


class _Server(ThreadingHTTPServer):
    # Windows' SO_REUSEADDR lets a SECOND copy bind the same port, and the browser's requests then land on either
    # copy: the one with the other key answers "earlier run" (Tanner's PC, Dec 1 2026). Never share the port.
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def _link_file():
    return atf.OUT / "gui-link.txt"


def running_link(timeout=1.5):
    """The link of a copy of the helper that's already open for this folder, else None."""
    try:
        link = _link_file().read_text(encoding="utf-8").strip()
    except OSError:
        return None
    u = urlparse(link)
    if u.scheme != "http" or u.hostname != "127.0.0.1" or "k=" not in u.query:
        return None
    req = urllib.request.Request(f"http://{u.netloc}/api/ping", headers={"X-Key": u.query.split("k=", 1)[1]})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout) as r:
            return link if json.loads(r.read()).get("app") == "form1-helper" else None
    except Exception:
        return None


def _save_link(link):
    try:
        atf.OUT.mkdir(parents=True, exist_ok=True)
        f = _link_file()
        f.write_text(link, encoding="utf-8")
        if os.name != "nt":
            os.chmod(f, 0o600)
    except OSError:
        pass


def _forget_link(link):
    try:
        if _link_file().read_text(encoding="utf-8").strip() == link:
            _link_file().unlink()
    except OSError:
        pass


def start(port=PORT):
    """Serve on 127.0.0.1 in a background thread. Returns (server, link, stop_event)."""
    key, port_ref, stop = secrets.token_urlsafe(18), [0], threading.Event()
    handler = make_handler(key, port_ref, stop)
    try:
        server = _Server(("127.0.0.1", port), handler)
    except OSError:  # taken (another copy open?): any free port
        server = _Server(("127.0.0.1", 0), handler)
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


def check_update(body=None):
    """More… > Check for updates: ask GitHub now, whatever the last check said."""
    try:
        update.check_now()
    except update.UpdateError as e:
        return {"ok": False, "msg": f"Couldn't check: {e}. Check the internet connection and try again."}
    new = update.available()
    if new:
        return {"ok": True, "update": new.get("version"),
                "msg": f"Version {new.get('version')} is out (you have {atf.__version__}). Use Update now on the home page."}
    return {"ok": True, "update": None, "msg": f"You have the newest version ({atf.__version__})."}


def _ensure_inventory():
    """A new folder has no inventory file yet (the menu makes it during setup): start an empty one."""
    if not atf.server_settings() and not atf.SUPP.exists():
        atf.DATA.mkdir(parents=True, exist_ok=True)
        atf.save_rows([])


def main(open_browser=True):
    already = running_link()
    if already:                       # started twice: show the copy that's open (two copies = two eForms sessions)
        print(f"{BRAND['name']} is already open. Bringing it up in your browser:\n  {already}")
        if open_browser:
            webbrowser.open(already)
        return
    checking = prepare_engine()
    server, link, stop = start()
    _save_link(link)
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
        _forget_link(link)
        server.shutdown()


if __name__ == "__main__":
    main()
