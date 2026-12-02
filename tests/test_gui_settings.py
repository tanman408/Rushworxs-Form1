"""The window version's Settings / first-run setup (src/gui_settings.py), on fake data in the sandbox."""
import json
import urllib.request
from urllib.parse import urlparse, quote

import pytest
import yaml

from conftest import FIXTURE, FIXTURE_SSN, OTHER_RP, add_other_rp, atf
from test_gui import app  # noqa: F401  (fixture)

import gui_settings


def upload(app, path, kind, name=None, key=None):
    """POST a file's bytes like the page does; returns (status, json)."""
    srv_url = app("/api/state")  # make sure the server is up
    assert srv_url[0] == 200
    import gc
    import gui
    srv = [s for s in gc.get_objects() if isinstance(s, gui.ThreadingHTTPServer)][-1]
    k = [c.cell_contents for c in srv.RequestHandlerClass._allowed.__closure__ if isinstance(c.cell_contents, str)][0]
    req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/upload?kind={kind}", method="POST",
                                 data=path.read_bytes() if hasattr(path, "read_bytes") else path)
    req.add_header("X-Key", k if key is None else key)
    req.add_header("X-Name", quote(name or path.name))
    req.add_header("Content-Type", "application/octet-stream")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


@pytest.fixture
def files(tmp_path):
    d = tmp_path / "picked"
    d.mkdir()
    for name, data in (("prints.eft", b"1.001:x"), ("me.jpg", b"\xff\xd8x"), ("trust.pdf", b"%PDF-1.4 x"), ("printer.jpg", b"\xff\xd8y"),
                       ("jane.eft", b"1.001:j"), ("jane.jpg", b"\xff\xd8j")):
        (d / name).write_bytes(data)
    return d


def tok(app, path, kind):
    status, r = upload(app, path, kind)
    assert status == 200, r
    return {"token": r["token"], "name": r["name"]}


def first_run_form(app, files):
    """What the page sends after a new user picks their template, fixes nothing it read, and fills the rest."""
    v = app("/api/settings")[1]
    assert v["first"] is True and v["form"]["kind"] == "trust"
    f = v["form"]
    f["template"] = tok(app, FIXTURE, "pdf")
    read = app("/api/template-read", {"token": f["template"]["token"]})[1]
    assert read["fields"]["trust_name"] == "DOE FAMILY TRUST" and read["fields"]["cleo.zip"] == "45502"
    assert FIXTURE_SSN not in json.dumps(read)                                      # never the SSN
    for k, val in read["fields"].items():
        cur = f
        *head, last = k.split(".")
        for h in head:
            cur = cur[h]
        cur[last] = val
    f.update({"race": ["Asian"], "sex": "Male"})
    f["cleo"]["county"] = "Clark"
    f["files"] = {"eft": tok(app, files / "prints.eft", "eft"), "photo": tok(app, files / "me.jpg", "photo"),
                  "trust_document": tok(app, files / "trust.pdf", "pdf")}
    return f


def test_first_run_setup_saves_like_the_wizard(sandbox, app, files):
    f = first_run_form(app, files)
    assert app("/api/settings", {"form": f})[0] == 400                               # the disclaimer must be accepted
    assert not (atf.DATA / "trust.yaml").exists()
    status, r = app("/api/settings", {"form": f, "accept": True, "rarebreed": False})
    assert status == 200 and r["problems"] == [] and r["trust"] is True, r
    t = yaml.safe_load((atf.DATA / "trust.yaml").read_text(encoding="utf-8"))
    assert t["trust"]["name"] == "DOE FAMILY TRUST" and t["responsible_persons"][0]["dob"] == "01/02/1980"
    assert t["cleo"]["address"]["county"] == "Clark" and t["accepted_disclaimer"]
    assert (atf.FORMS / "5320.23.pdf").read_bytes() == FIXTURE.read_bytes()
    eft = t["files"]["eft"]
    assert eft.startswith(str(atf.DATA / "files")) and open(eft, "rb").read() == b"1.001:x"   # kept in data/files
    assert not list((atf.OUT / "gui-uploads").iterdir())                                     # staging emptied
    assert atf.settings_problems() == []
    assert app("/api/state")[1]["setup"] is True


def test_rarebreed_yes_saves_nothing(sandbox, app, files):
    f = first_run_form(app, files)
    status, r = app("/api/settings", {"form": f, "accept": True, "rarebreed": True})
    assert status == 200 and r == {"shame": True}
    assert not (atf.DATA / "trust.yaml").exists() and not (atf.FORMS / "5320.23.pdf").exists()


def test_bad_answers_are_marked_and_nothing_is_saved(configured, app):
    before = (atf.DATA / "trust.yaml").read_text(encoding="utf-8")
    f = app("/api/settings")[1]["form"]
    assert f["trust_name"] == "DOE FAMILY TRUST" and f["files"]["eft"]["name"] == "prints.eft"
    f.update({"dob": "1980-01-02", "race": [], "home_state": "Ohioo", "overall_length": "long", "description": "X" * 101})
    f["cleo"]["zip"] = ""
    status, r = app("/api/settings", {"form": f})
    assert status == 400
    assert set(r["fields"]) >= {"dob", "race", "home_state", "overall_length", "description", "cleo.zip"}
    assert (atf.DATA / "trust.yaml").read_text(encoding="utf-8") == before


def test_saving_unchanged_keeps_everything(configured, app):
    add_other_rp()
    t0 = yaml.safe_load((atf.DATA / "trust.yaml").read_text(encoding="utf-8"))
    t0["icn_serial"] = False                                                        # a setting this page doesn't show
    (atf.DATA / "trust.yaml").write_text(yaml.safe_dump(t0), encoding="utf-8")
    f = app("/api/settings")[1]["form"]
    assert f["others"][0]["first_name"] == "Jane" and f["others"][0]["template_name"] == "5320.23_jane-roe.pdf"
    status, r = app("/api/settings", {"form": f})
    assert status == 200 and r["problems"] == [] and r["people"] == 2, r
    t = yaml.safe_load((atf.DATA / "trust.yaml").read_text(encoding="utf-8"))
    assert t["icn_serial"] is False
    for k in ("trust", "cleo", "firearm", "files", "docs"):
        assert t[k] == t0[k], k
    assert t["responsible_persons"][1] == t0["responsible_persons"][1]


def test_add_another_responsible_person(configured, app, files):
    f = app("/api/settings")[1]["form"]
    tpl = tok(app, FIXTURE, "pdf")
    read = app("/api/template-read", {"token": tpl["token"], "person": True})[1]["fields"]
    assert FIXTURE_SSN not in json.dumps(read)
    person = {"title": "Co-Trustee", "first_name": "Jane", "middle_name": "", "last_name": "Roe", "suffix": "", "email": "",
              "dob": "03/04/1985", "sex": "Female", "race": ["White"], "born_us": True, "birth_state": "Ohio",
              "street": "300 ELM ST", "zip": "45503", "city": "Springfield", "state": "Ohio",
              "eft": tok(app, files / "jane.eft", "eft"), "photo": tok(app, files / "jane.jpg", "photo"), "template": tpl}
    f["others"] = [person]
    status, r = app("/api/settings", {"form": f})
    assert status == 200 and r["problems"] == [] and r["people"] == 2, r
    t = yaml.safe_load((atf.DATA / "trust.yaml").read_text(encoding="utf-8"))
    p = t["responsible_persons"][1]
    assert p["template"] == "5320.23_jane-roe.pdf" and (atf.FORMS / p["template"]).exists()
    assert p["home_address"]["city"] == "Springfield" and p["race"] == "White"


def test_individual_answers(configured, app):
    f = app("/api/settings")[1]["form"]
    f["kind"] = "individual"
    status, r = app("/api/settings", {"form": f})
    assert status == 400 and "answers.11.A" in r["fields"]
    f["answers"] = {q["id"]: "No" for q in app("/api/settings")[1]["questions"]}
    f["upin"] = "N/A"
    status, r = app("/api/settings", {"form": f})
    assert status == 200 and r["problems"] == [], r
    t = yaml.safe_load((atf.DATA / "trust.yaml").read_text(encoding="utf-8"))
    assert t["applicant_type"] == "individual" and t["individual"]["upin"] == "" and "trust" in t   # kept, unused


def test_uploads_need_the_header_key_and_the_right_kind(sandbox, app, files):
    assert upload(app, files / "me.jpg", "photo", key="wrong")[0] == 403
    assert upload(app, files / "me.jpg", "eft")[0] == 400                            # not an .eft
    assert upload(app, b"", "any", name="empty.pdf")[0] == 400
    assert upload(app, files / "me.jpg", "photo", name="../../evil.jpg")[1]["name"] == "evil.jpg"
