"""fuelfreeze.py freeze --late: a second board read for events whose binding
freeze caught an empty book.

aaa-gas-tracking-nov (watchlist, 11/30): "my brief's research-time board
centre 5.6366 missed +0.43c (fuelfreeze prints the freeze centre as
'<5.6600', unusable)". The 13:01Z freeze of KXDIESELD-26NOV30 caught a book
with only two asks, so the diesel daily that broke every ratio rule never
entered the BOARD record (11/5 and 11/12 diesel, 11/11 gas: the same). A
late pass after the judgment step re-reads those books off the same base
print; `score` grades BOARD on that row only when the binding one has no
on-ladder centre, and says so.
"""

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))
import fuelfreeze
from test_fuelfreeze import GASW, apis, frozen_rows, settle  # noqa: F401

EMPTY = [("0.0000", "0.0000"), ("0.0000", "0.0200"), ("0.0000", "0.0000")]


def empty_book():
    saved = [(m["yes_bid_dollars"], m["yes_ask_dollars"]) for m in GASW]
    for m, (bid, ask) in zip(GASW, EMPTY):
        m["yes_bid_dollars"], m["yes_ask_dollars"] = bid, ask
    return saved


def restore(saved):
    for m, (bid, ask) in zip(GASW, saved):
        m["yes_bid_dollars"], m["yes_ask_dollars"] = bid, ask


def test_late_refreezes_only_events_without_an_on_ladder_board(apis):
    saved = empty_book()
    try:
        fuelfreeze.freeze()
    finally:
        restore(saved)
    events, failed = fuelfreeze.freeze(late=True)
    # the weekly's binding board was empty; the diesel weekly's one-strike
    # 0.40/0.60 book is off the ladder ('>6.30'), so it is re-read too, but
    # the re-read is no better and is not journaled
    assert events == ["KXAAAGASW-26OCT20"]
    rows = frozen_rows()
    late = [r for r in rows if r.get("late")]
    assert [r["event"] for r in late] == ["KXAAAGASW-26OCT20"]
    assert late[0]["base_date"] == "2026-10-18"
    assert fuelfreeze.centre(late[0])[0] == ""


def test_late_journals_nothing_when_no_re_read_lands_on_the_ladder(apis):
    fuelfreeze.freeze()
    n = len(frozen_rows())
    events, _ = fuelfreeze.freeze(late=True)
    assert events == []
    assert len(frozen_rows()) == n


def test_late_never_retries_off_a_newer_base(apis):
    saved = empty_book()
    try:
        fuelfreeze.freeze()
    finally:
        restore(saved)
    rows = frozen_rows()
    for r in rows:
        r["base_date"] = "2026-10-17"
    fuelfreeze.JOURNAL.write_text("".join(json.dumps(r) + "\n" for r in rows))
    events, _ = fuelfreeze.freeze(late=True)
    assert events == []


def test_score_grades_board_off_the_late_row_and_tags_it(apis, capsys):
    saved = empty_book()
    try:
        fuelfreeze.freeze()
    finally:
        restore(saved)
    fuelfreeze.freeze(late=True)
    settle("4.2953", {4.29, 4.28})
    fuelfreeze.score()
    out = capsys.readouterr().out
    line = [l for l in out.splitlines() if "KXAAAGASW-26OCT20" in l][0]
    board = (0.155 ** 2 + 0.04 ** 2 + 0.005 ** 2) / 3
    assert f"BOARD {board:.4f}" in line
    assert "late board" in line
    assert "BOARD <" not in line


def test_score_keeps_an_on_ladder_binding_row_over_a_late_one(apis, capsys):
    fuelfreeze.freeze()
    rows = frozen_rows()
    late = dict(rows[0], late=True, strikes=[
        dict(s, yes_bid="0.0100", yes_ask="0.0200") for s in rows[0]["strikes"]])
    with fuelfreeze.JOURNAL.open("a") as f:
        f.write(json.dumps(late) + "\n")
    assert [r for r in fuelfreeze.frozen()
            if r["event"] == rows[0]["event"]][0].get("late") is None


def test_main_freeze_late_prints_what_it_retried(apis, capsys):
    saved = empty_book()
    try:
        fuelfreeze.freeze()
    finally:
        restore(saved)
    capsys.readouterr()
    fuelfreeze.main(["freeze", "--late"])
    out = capsys.readouterr().out
    assert "fuelfreeze late: 1 empty-board events re-read" in out
    assert "KXAAAGASW-26OCT20 centre: BOARD 4.2" in out


def test_prompt_names_the_late_board_tag():
    md = (pathlib.Path(__file__).parents[2] / "bin"
          / "daily-prompt.md").read_text()
    assert "`(late board HH:MMZ)`" in md


def test_daily_runs_the_late_freeze_after_the_judgment_step():
    sh = (pathlib.Path(__file__).parents[2] / "bin" / "daily.sh").read_text()
    step = sh.index("run_step fuelfreeze-late python3 kalshi/fuelfreeze.py "
                    "freeze --late")
    assert sh.index("run_step claude ") < step < sh.index("run_step push ")
