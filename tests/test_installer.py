"""The Windows installer (installer/setup.iss), checked as text: the build itself runs on GitHub's Windows machines."""
from pathlib import Path

ISS = (Path(__file__).resolve().parents[1] / "installer" / "setup.iss").read_text(encoding="utf-8")


def test_redirection_guard_off_so_uv_can_make_its_python_junction():
    # With it on, install.cmd (run by Setup) failed on a normal user's PC: uv's minor-version junction under .uv\python
    # "cannot be traversed because it contains an untrusted mount point (os error 448)".
    assert "\nRedirectionGuard=no" in ISS


def test_per_user_install_keeps_records():
    assert "PrivilegesRequired=lowest" in ISS and "{localappdata}\\Programs" in ISS
    assert "\\data\\*" in ISS and "\\forms\\*" in ISS and "\\out\\*" in ISS          # never shipped over the records
    for kept in ("data", "forms", "out"):
        assert f'Name: "{{app}}\\{kept}"' not in ISS                              # never deleted on uninstall
