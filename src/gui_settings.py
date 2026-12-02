"""Settings for the window version (src/gui.py): the same answers as the menu's setup wizard (ui.settings_flow), on one
page instead of question by question.

Files: a browser can't hand over a file's path, only its contents. Picked files are uploaded to out/gui-uploads/ (a
staging folder, emptied as they're used) and, on Save, copied into data/files/ (personal, never shared, backed up with
data/); settings point there. 5320.23 templates go to forms/ exactly as the menu puts them. Nothing is written until
Save, so leaving the page changes nothing.
"""
import re
import secrets
from datetime import date, datetime
from pathlib import Path

import yaml

import atf
import ui

UPLOAD_MAX = 25 * 1024 * 1024  # EFT up to 12 MB (eForms), trust PDFs can be larger
KINDS = {"pdf": (".pdf",), "eft": (".eft",), "photo": (".jpg", ".jpeg", ".png"), "any": ()}
_STAGED = {}  # upload token -> (path, original name)


class FieldErrors(Exception):
    """{field: message}: shown next to each box. Nothing was saved."""

    def __init__(self, fields):
        super().__init__("Fix the boxes marked in red")
        self.fields = fields


def _staging():
    d = atf.OUT / "gui-uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_name(name):
    name = Path(str(name or "file")).name
    stem, suffix = Path(name).stem, Path(name).suffix.lower()
    stem = re.sub(r"[^A-Za-z0-9._ -]+", "", stem).strip(" .") or "file"
    return stem[:60] + re.sub(r"[^a-z0-9.]", "", suffix)[:6]


def upload(name, data, kind="any"):
    """Keep an uploaded file in the staging folder. Returns {token, name}."""
    if not data:
        raise ValueError("That file is empty")
    if len(data) > UPLOAD_MAX:
        raise ValueError("That file is over 25 MB")
    name = _safe_name(name)
    want = KINDS.get(kind, ())
    if want and Path(name).suffix.lower() not in want:
        raise ValueError(f"Expected a {' or '.join(want)} file")
    token = secrets.token_hex(8)
    path = _staging() / f"{token}{Path(name).suffix.lower()}"
    path.write_bytes(data)
    _STAGED[token] = (path, name)
    return {"token": token, "name": name}


def _staged(token):
    got = _STAGED.get(str(token or ""))
    if not got or not got[0].exists():
        raise ValueError("A file you picked is gone: pick it again")
    return got


def _keep_file(token):
    """Copy a staged upload into data/files/ (a new name if one is taken). Returns its path as a string."""
    path, name = _staged(token)
    folder = atf.DATA / "files"
    folder.mkdir(parents=True, exist_ok=True)
    dest, n = folder / name, 1
    while dest.exists() and dest.read_bytes() != path.read_bytes():
        n += 1
        dest = folder / f"{Path(name).stem}-{n}{Path(name).suffix}"
    if not dest.exists():
        dest.write_bytes(path.read_bytes())
    return str(dest)


def _file_out(path):
    """How the page shows a saved file: its name and whether it's still there (never the folder)."""
    path = str(path or "")
    return {"name": Path(path).name if path else "", "ok": bool(path) and Path(path).is_file(), "keep": True} if path else None


def _person_out(p):
    pob = p.get("place_of_birth") or {}
    addr = p.get("home_address") or {}
    return {"title": p.get("title", ""), "first_name": p.get("first_name", ""), "middle_name": p.get("middle_name", ""),
            "last_name": p.get("last_name", ""), "suffix": p.get("suffix", ""), "email": p.get("email", ""),
            "dob": p.get("dob", ""), "sex": str(p.get("sex") or "Male").title(), "race": atf.races(p),
            "born_us": atf.born_in_us(p), "birth_state": pob.get("state", "") if atf.born_in_us(p) else "",
            "birth_country": "" if atf.born_in_us(p) else str(pob.get("country") or "").upper(),
            "street": addr.get("street", ""), "zip": str(addr.get("zip") or ""), "city": addr.get("city", ""),
            "state": addr.get("state", ""), "eft": _file_out(p.get("eft")), "photo": _file_out(p.get("photo")),
            "template": {"name": p["template"], "ok": (atf.FORMS / p["template"]).is_file(), "keep": True}
            if p.get("template") else None, "template_name": p.get("template", "")}


def view():
    """The settings page's starting values (from data/trust.yaml, with the wizard's defaults) and its choices."""
    path = atf.DATA / "trust.yaml"
    t = (yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}) if path.exists() else {}
    g = lambda p, d="": atf._get(t, p) or d  # noqa: E731
    rp = (t.get("responsible_persons") or [{}])[0] or {}
    me = _person_out(rp)
    cl = t.get("cleo") or {}
    ca = cl.get("address") or {}
    tpl = atf.FORMS / "5320.23.pdf"
    form = {
        "kind": atf.applicant_type(t), "trust_name": g("trust.name"), "title": rp.get("title") or "Settlor",
        "dob": me["dob"], "sex": me["sex"], "race": me["race"], "born_us": me["born_us"], "birth_state": me["birth_state"],
        "birth_country": me["birth_country"], "home_state": (rp.get("home_address") or {}).get("state", ""),
        "answers": atf.answers_11(t), "upin": atf.upin(t) if t else "",
        "cleo": {"department": cl.get("department", ""), "official": cl.get("official", ""),
                 "title": cl.get("title") or "CHIEF OF POLICE", "street": ca.get("street", ""), "zip": str(ca.get("zip") or ""),
                 "city": ca.get("city", ""), "county": ca.get("county", ""), "state": ca.get("state", "")},
        "model": str(g("firearm.model", "N/A")), "overall_length": str(g("firearm.overall_length", "12")),
        "description": g("firearm.description", ui.DEFAULT_DESCRIPTION),
        "files": {"eft": _file_out(g("files.eft")), "photo": _file_out(g("files.photo")),
                  "trust_document": _file_out(g("files.trust_document"))},
        "template": {"name": "5320.23.pdf", "ok": True, "keep": True} if tpl.exists() else None,
        "docs": [{"name": Path(d.get("path", "")).name, "ok": Path(d.get("path", "")).is_file(), "keep": True, "index": i,
                  "description": d.get("description", "")} for i, d in enumerate(t.get("docs") or [])],
        "others": [_person_out(p) for p in (t.get("responsible_persons") or [])[1:]],
    }
    return {"form": form, "first": not path.exists(), "states": ui.STATES, "races": atf.RACES,
            "questions": [{"id": q, "text": text} for q, text in atf.QUESTIONS_11], "suffixes": atf.NAME_SUFFIXES,
            "disclaimer": ui.DISCLAIMER, "generator": ui.GENERATOR_URL, "description_max": atf.DESCRIPTION_MAX}


# ---------- Reading a 5320.23 template ----------
_MINE = {"trust.name": "trust_name", "responsible_persons.0.dob": "dob", "responsible_persons.0.home_address.state": "home_state",
         "firearm.model": "model", "cleo.department": "cleo.department", "cleo.official": "cleo.official",
         "cleo.title": "cleo.title", "cleo.address.street": "cleo.street", "cleo.address.zip": "cleo.zip",
         "cleo.address.city": "cleo.city", "cleo.address.state": "cleo.state",
         "responsible_persons.0.place_of_birth.state": "birth_state",
         "responsible_persons.0.place_of_birth.country": "birth_country"}
_THEIRS = {"first_name": "first_name", "middle_name": "middle_name", "last_name": "last_name", "suffix": "suffix",
           "email": "email", "dob": "dob", "home_address.street": "street", "home_address.zip": "zip",
           "home_address.city": "city", "home_address.state": "state", "place_of_birth.state": "birth_state",
           "place_of_birth.country": "birth_country"}


def _state_name(v):
    v = str(v or "").strip()
    full = {s.upper(): s for s in ui.STATES}
    return full.get(v.upper()) or full.get(str(atf.US_STATES.get(v.upper(), "")).upper(), v)


def read_template(token, person=False):
    """What a picked 5320.23 says, as page fields (never the SSN). Also whether it's the right copy."""
    path, _ = _staged(token)
    try:
        pre = atf.read_person(path) if person else atf.read_template(path)
    except Exception:
        pre = {}
    out = {}
    for k, v in pre.items():
        key = (_THEIRS if person else _MINE).get(k)
        if key:
            out[key] = _state_name(v) if key.endswith("state") else v
    count = len(out)
    if "birth_country" in out:
        out["born_us"] = False
    elif "birth_state" in out:
        out["born_us"] = True
    try:
        kind = atf.copy_kind(path)
    except Exception:
        kind = None
    warn = ("This is the CLEO copy: pick the ATF copy the generator made (the CLEO copy is for later)." if kind == "CLEO" else
            "" if out else "Couldn't read answers from it (was it made with the generator?): type them in.")
    return {"fields": out, "count": count, "warn": warn}


# ---------- Saving ----------
def _need(errors, key, value, msg="Required"):
    if not str(value or "").strip():
        errors[key] = msg
    return str(value or "").strip()


def _date(errors, key, value):
    value = _need(errors, key, value)
    if value and key not in errors:
        try:
            datetime.strptime(value, "%m/%d/%Y")
        except ValueError:
            errors[key] = "Use MM/DD/YYYY, e.g. 04/27/1985"
    return value


def _state(errors, key, value):
    full = {s.upper(): s for s in ui.STATES}
    v = str(value or "").strip()
    if v.upper() not in full:
        errors[key] = "Pick a state"
        return v
    return full[v.upper()]


def _races(errors, key, value):
    picked = [r for r in (value or []) if r in atf.RACES]
    if not picked:
        errors[key] = "Tick at least one"
    return picked[0] if len(picked) == 1 else picked


def _birthplace(errors, prefix, b, saved):
    if b.get("born_us", True):
        return {**(saved or {}), "country": "United States of America", "state": _state(errors, prefix + "birth_state", b.get("birth_state"))}
    c = str(b.get("birth_country") or "").strip().upper()
    if not c:
        errors[prefix + "birth_country"] = "Type the country"
    elif atf.born_in_us({"place_of_birth": {"country": c}}):
        errors[prefix + "birth_country"] = "That's the United States: tick Born in the United States instead"
    return {**(saved or {}), "country": c, "state": ""}


def _file(errors, key, value, kind, required=True):
    """A file box: {keep: true} (the saved one) or {token} (newly picked). Returns (path or None to keep, staged token)."""
    value = value or {}
    if value.get("token"):
        try:
            path, name = _staged(value["token"])
            want = KINDS.get(kind, ())
            if want and Path(name).suffix.lower() not in want:
                errors[key] = f"Expected a {' or '.join(want)} file"
        except ValueError as e:
            errors[key] = str(e)
        return value["token"]
    if not value.get("keep") and required:
        errors[key] = "Pick the file"
    return None


def save(body):
    """Check every answer like the wizard does, then write data/trust.yaml (and copy files in). Returns
    {"problems": [...]} (what still blocks filing, e.g. a template that doesn't stamp) or {"shame": True}."""
    path = atf.DATA / "trust.yaml"
    first = not path.exists()
    t = (yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}) if path.exists() else {}
    if first:
        if body.get("accept") is not True:
            raise FieldErrors({"accept": "Tick this to go on"})
        if body.get("rarebreed") is True:  # the original author's first-run rule (ui._rare_breed_check): nothing saved
            return {"shame": True}
    f = body.get("form") or {}
    errors = {}
    kind = "individual" if f.get("kind") == "individual" else "trust"
    trust_filing = kind == "trust"
    trust = dict(t.get("trust") or {})
    rp = dict((t.get("responsible_persons") or [{}])[0] or {})
    tpl_token = None
    if trust_filing:
        tpl_token = _file(errors, "template", f.get("template"), "pdf")
        trust["name"] = _need(errors, "trust_name", f.get("trust_name"))
        rp["title"] = _need(errors, "title", f.get("title"))
    rp["dob"] = _date(errors, "dob", f.get("dob"))
    rp["sex"] = "Female" if f.get("sex") == "Female" else "Male"
    rp["race"] = _races(errors, "race", f.get("race"))
    rp["place_of_birth"] = _birthplace(errors, "", f, rp.get("place_of_birth"))
    rp["home_address"] = {**(rp.get("home_address") or {}), "state": _state(errors, "home_state", f.get("home_state"))}
    ind = dict(t.get("individual") or {})
    if not trust_filing:
        answers = f.get("answers") or {}
        ind["answers"] = {}
        for q, _ in atf.QUESTIONS_11:
            a = answers.get(q)
            if a not in ("No", "Yes"):
                errors["answers." + q] = "Answer this"
            ind["answers"][q] = a or ""
        ind["upin"] = atf.upin({"individual": {"upin": str(f.get("upin") or "").strip()}})
    c = f.get("cleo") or {}
    cl = dict(t.get("cleo") or {})
    for k in ("department", "official", "title"):
        cl[k] = _need(errors, "cleo." + k, c.get(k))
    addr = dict(cl.get("address") or {})
    for k in ("street", "city"):
        addr[k] = _need(errors, "cleo." + k, c.get(k))
    z = _need(errors, "cleo.zip", c.get("zip"))
    addr["zip"] = addr.get("zip") if str(addr.get("zip")) == z else z
    addr["county"] = re.sub(r"(?i)\s+county$", "", _need(errors, "cleo.county", c.get("county")))
    addr["state"] = _state(errors, "cleo.state", c.get("state"))
    cl["address"] = addr
    fa = dict(t.get("firearm") or {})
    fa["model"] = _need(errors, "model", f.get("model"))
    length = str(f.get("overall_length") or "").strip()
    if not length.replace(".", "", 1).isdigit():
        errors["overall_length"] = "A number of inches, e.g. 12 or 6.5"
    fa["overall_length"] = length
    fa.pop("manufacturer_code", None)
    desc = str(f.get("description") or "").strip()
    if not desc:
        errors["description"] = "Type a description"
    elif len(desc) > atf.DESCRIPTION_MAX:
        errors["description"] = f"{len(desc)} characters: the Form 1 PDF eForms makes prints only the first {atf.DESCRIPTION_MAX}"
    fa["description"] = desc
    files = dict(t.get("files") or {})
    ff = f.get("files") or {}
    tokens = {"eft": _file(errors, "files.eft", ff.get("eft"), "eft"), "photo": _file(errors, "files.photo", ff.get("photo"), "photo")}
    if trust_filing:
        tokens["trust_document"] = _file(errors, "files.trust_document", ff.get("trust_document"), "pdf")
        files["trust_document_desc"] = files.get("trust_document_desc") or "TRUST"
    old_docs = list(t.get("docs") or [])
    docs = []
    for i, d in enumerate(f.get("docs") or []):
        desc_d = _need(errors, f"docs.{i}", d.get("description"), "Type a short description").upper()
        if d.get("token"):
            docs.append({"token": d["token"], "description": desc_d})
            _file(errors, f"docs.{i}", d, "any")
        elif d.get("keep") and isinstance(d.get("index"), int) and 0 <= d["index"] < len(old_docs):
            docs.append({"path": old_docs[d["index"]]["path"], "description": desc_d})
    old_others = list((t.get("responsible_persons") or [])[1:])
    others, other_files = [], []
    if trust_filing:
        for i, o in enumerate(f.get("others") or []):
            others.append(_other(errors, f"others.{i}.", o, old_others, others, other_files))
    if errors:
        raise FieldErrors(errors)
    # everything checked: now copy files in and write the settings (as the menu: templates only on save)
    for k, tok in tokens.items():
        if tok:
            files[k] = _keep_file(tok)
    for d in docs:
        if d.get("token"):
            d["path"] = _keep_file(d.pop("token"))
    for person, eft_tok, photo_tok, tpl_tok in other_files:
        if eft_tok:
            person["eft"] = _keep_file(eft_tok)
        if photo_tok:
            person["photo"] = _keep_file(photo_tok)
        if tpl_tok:
            atf.FORMS.mkdir(parents=True, exist_ok=True)
            (atf.FORMS / person["template"]).write_bytes(_staged(tpl_tok)[0].read_bytes())
    if trust_filing and tpl_token:
        atf.FORMS.mkdir(parents=True, exist_ok=True)
        (atf.FORMS / "5320.23.pdf").write_bytes(_staged(tpl_token)[0].read_bytes())
    if kind == "individual" or "applicant_type" in t:
        t["applicant_type"] = kind
    t.update({"trust": trust, "responsible_persons": [rp] + others, "cleo": cl, "firearm": fa, "files": files, "docs": docs})
    if not trust_filing:
        t["individual"] = ind
    if not t.get("trust"):
        t.pop("trust", None)
    if first:
        t["accepted_disclaimer"] = date.today().isoformat()
    ui._save_settings(t)
    if not atf.server_settings() and not atf.SUPP.exists():
        atf.save_rows([])
    _clear_staging()
    probs = atf.settings_problems(t) + (ui._check_template(others) if trust_filing else [])
    if not trust_filing and any(a == "Yes" for a in ind["answers"].values()):
        probs.append("You answered Yes to a question 11: this helper only files when every answer is No. "
                     "File this application yourself in eForms.")
    return {"problems": probs, "trust": trust_filing, "people": 1 + len(others)}


def _other(errors, pre, o, old_others, done, other_files):
    """One other responsible person from the page -> their settings entry (files copied in on save)."""
    name = str(o.get("template_name") or "")
    old = next((x for x in old_others if name and x.get("template") == name), {})
    p = dict(old)
    p["title"] = _need(errors, pre + "title", o.get("title"))
    p["first_name"] = _need(errors, pre + "first_name", o.get("first_name"))
    p["middle_name"] = str(o.get("middle_name") or "").strip()
    p["last_name"] = _need(errors, pre + "last_name", o.get("last_name"))
    p["suffix"] = o.get("suffix") if o.get("suffix") in atf.NAME_SUFFIXES else ""
    p["email"] = str(o.get("email") or "").strip()
    p["dob"] = _date(errors, pre + "dob", o.get("dob"))
    p["sex"] = "Female" if o.get("sex") == "Female" else "Male"
    p["race"] = _races(errors, pre + "race", o.get("race"))
    p["place_of_birth"] = _birthplace(errors, pre, o, p.get("place_of_birth"))
    addr = dict(p.get("home_address") or {})
    addr["street"] = _need(errors, pre + "street", o.get("street"))
    z = _need(errors, pre + "zip", o.get("zip"))
    addr["zip"] = addr.get("zip") if str(addr.get("zip")) == z else z
    addr["city"] = _need(errors, pre + "city", o.get("city"))
    addr["state"] = _state(errors, pre + "state", o.get("state"))
    p["home_address"] = addr
    eft = _file(errors, pre + "eft", o.get("eft"), "eft")
    photo = _file(errors, pre + "photo", o.get("photo"), "photo")
    tpl = _file(errors, pre + "template", o.get("template"), "pdf")
    if not p.get("template"):  # forms/5320.23_<name>.pdf, unique among the trust's responsible persons (as the menu)
        taken = {x.get("template") for x in done}
        tag = ui._slug(f"{p['first_name']} {p['last_name']}")
        n, fname = 1, f"5320.23_{tag}.pdf"
        while fname in taken:
            n += 1
            fname = f"5320.23_{tag}-{n}.pdf"
        p["template"] = fname
    other_files.append((p, eft, photo, tpl))
    return p


def _clear_staging():
    for token, (path, _) in list(_STAGED.items()):
        try:
            path.unlink()
        except OSError:
            pass
        _STAGED.pop(token, None)
