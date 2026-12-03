"""A saved run finds its PCB after its project folder is copied or moved."""

import json
import shutil
from pathlib import Path

import numpy as np

from quirket.viewer.session import find_pcb, open_result

MINI = Path(__file__).parent / "fixtures" / "kicad_mini"


def _folder(root):
    (root / "board" / "runs" / "1").mkdir(parents=True)
    (root / "kicad").mkdir()
    (root / "board" / "quirket.toml").write_text("")
    (root / "kicad" / "b.kicad_pcb").write_text("")
    return root / "board" / "runs" / "1" / "result.qres"


def test_the_copied_projects_own_pcb_is_found(tmp_path):
    q = _folder(tmp_path / "a")
    want = (tmp_path / "a" / "kicad" / "b.kicad_pcb").resolve()
    for old in ("/mnt/x/a", "C:\\work\\a"):  # recorded on another computer
        sep = "\\" if "\\" in old else "/"
        rec = [old + p.replace("/", sep) for p in ("/board/../kicad/b.kicad_pcb", "/board/quirket.toml")]
        assert find_pcb(*rec, q) == want
    # a copy beside the original uses its own file; the original's only when it has none
    copy = _folder(tmp_path / "c")
    rec = [str(tmp_path / "a" / "board" / ".." / "kicad" / "b.kicad_pcb"), str(tmp_path / "a" / "board" / "quirket.toml")]
    assert find_pcb(*rec, copy) == (tmp_path / "c" / "kicad" / "b.kicad_pcb").resolve()
    (tmp_path / "c" / "kicad" / "b.kicad_pcb").unlink()
    assert find_pcb(*rec, copy).resolve() == want
    # a run kept outside any project: the recorded path, or nothing
    loose = tmp_path / "r.qres"
    assert find_pcb(*rec, loose).resolve() == want
    assert find_pcb("/mnt/x/b.kicad_pcb", "/mnt/x/quirket.toml", loose) is None
    assert find_pcb("", "", loose) is None


def test_a_moved_run_opens_with_its_board(tmp_path):
    from quirket.project import load

    old = tmp_path / "old"
    old.mkdir()
    for f in ("mini.net", "mini.kicad_pcb"):
        shutil.copy(MINI / f, old / f)
    (old / "quirket.toml").write_text('[board]\nnetlist = "mini.net"\npcb = "mini.kicad_pcb"\n[run]\nstop = 1e-6\n')
    (old / "runs").mkdir()
    load(old / "quirket.toml").run(save_to=old / "runs" / "result.qres")
    new = tmp_path / "new"
    old.rename(new)
    q = new / "runs" / "result.qres"
    info = open_result(q).info()
    assert info["has_pcb"] and not info["pcb_missing"] and info["board_to_sim"]
    (new / "mini.kicad_pcb").unlink()
    info = open_result(q).info()
    assert not info["has_pcb"] and info["pcb_missing"][0].endswith("mini.kicad_pcb")


def test_a_moved_systems_boards_are_found(tmp_path):
    from quirket.core.circuit import Circuit
    from quirket.results import save

    q = _folder(tmp_path / "s")
    shutil.copy(MINI / "mini.kicad_pcb", tmp_path / "s" / "kicad" / "b.kicad_pcb")
    c = Circuit("s")
    from quirket.blocks import Resistor

    c.add(Resistor("R1", a="A/SIG", b="GND", r=1.0))
    c.hierarchy = {"boards": {"A": {"pcb": "/mnt/x/kicad/b.kicad_pcb"}}, "alias": {}}
    save(c.run(1e-9), q, {"project": "/mnt/x/board/quirket.toml", "system": True, "pcb": "/mnt/x/kicad/b.kicad_pcb"})
    info = open_result(q).info()
    assert [b["name"] for b in info["boards"]] == ["A"] and not info["pcb_missing"]
    assert json.loads(bytes(np.load(q)["info"]).decode())["hierarchy"]["boards"]["A"]["pcb"].startswith("/mnt")
