"""fuelscore.py --moves K --start DAY: the k-print moves from one weekday.

Brief 11/28 sized the weekly gas 3.50 off a hand count: "From the journal,
the Sunday+Monday gas fall after each Saturday has been -1.06, -1.54, ...
-2.28c: 0 of 9 reached the -3.05c needed", and diesel off another: "Sunday+
Monday has run 1.4-2.0x the Saturday move". These tests pin the weekday
filter (on the window's first print), the per-window list with the start
day's own change and the ratio, and the projection off today's move.
"""

import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from test_fuelscore import fuelscore, journal, row  # noqa: F401

D = fuelscore.Decimal

# Fri 10/09 .. Sat 10/24. The Saturdays 10/10, 10/17, 10/24 moved -1.00c,
# -2.00c, -1.50c; the Sun+Mon after 10/10 fell -1.50c (1.50x) and after
# 10/17 -1.00c (0.50x); 10/24 has no Monday yet
WEEKS = [("2026-10-09", "$4.0000"), ("2026-10-10", "$3.9900"),
         ("2026-10-11", "$3.9850"), ("2026-10-12", "$3.9750"),
         ("2026-10-13", "$3.9700"), ("2026-10-14", "$3.9650"),
         ("2026-10-15", "$3.9600"), ("2026-10-16", "$3.9550"),
         ("2026-10-17", "$3.9350"), ("2026-10-18", "$3.9300"),
         ("2026-10-19", "$3.9250"), ("2026-10-20", "$3.9200"),
         ("2026-10-21", "$3.9150"), ("2026-10-22", "$3.9100"),
         ("2026-10-23", "$3.9050"), ("2026-10-24", "$3.8900")]


@pytest.fixture
def weeks(journal):
    journal([row(d, p) for d, p in WEEKS])


def out(capsys, *args):
    fuelscore.main(["regular", "--moves", "2", *args])
    return capsys.readouterr().out.splitlines()


def test_start_keeps_only_windows_from_that_weekday(weeks):
    prices = dict(fuelscore.series("regular"))
    got = fuelscore.moves(prices, 2, start=5)
    assert [(a, b) for a, b, _ in got] == [("2026-10-10", "2026-10-12"),
                                          ("2026-10-17", "2026-10-19")]
    assert [c * 100 for _, _, c in got] == [D("-1.50"), D("-1.00")]


def test_start_filters_the_distribution_and_need_count(weeks, capsys):
    lines = out(capsys, "--start", "Sat", "--need", "-1.25")
    assert lines[0].startswith("# regular 2-print moves from Sat prints "
                               "(windows starting 2026-10-10..2026-10-17): "
                               "n=2")
    assert "# need -1.25c: 1 of 2 windows reached it" in "\n".join(lines)


def test_start_lists_each_window_with_its_start_day_move_and_ratio(
        weeks, capsys):
    lines = out(capsys, "--start", "sat")
    each = [l for l in lines if l.startswith("# each Sat")]
    assert each == ["# each Sat (newest first; start-day change -> next 2 "
                    "prints, ratio): 2026-10-17 -2.00c -> -1.00c (0.50x)  "
                    "2026-10-10 -1.00c -> -1.50c (1.50x)"]


def test_start_projects_todays_move_by_the_ratio_range(weeks, capsys):
    # today 10/24 is a Saturday that moved -1.50c; the median is the
    # lower of two, as in --moves' own quantiles
    lines = out(capsys, "--start", "Sat")
    proj = [l for l in lines if l.startswith("# ratio")]
    assert proj == ["# ratio after Sat falls n=2 min 0.50x median 0.50x "
                    "max 1.50x | after Sat rises n=0; today 2026-10-24 (Sat) "
                    "moved -1.50c -> next 2 prints -0.75c..-2.25c (median "
                    "-0.75c, from the falls)"]


def test_projection_uses_only_start_days_that_moved_todays_way(journal,
                                                                capsys):
    # 10/17 rose +0.50c then fell -1.50c (-3.00x): a rise, so it stays out
    # of the range projected off today's fall
    rows = dict(WEEKS)
    rows["2026-10-17"] = "$3.9600"
    rows["2026-10-19"] = "$3.9450"
    journal([row(d, p) for d, p in rows.items()])
    lines = out(capsys, "--start", "Sat")
    proj = [l for l in lines if l.startswith("# ratio")][0]
    assert ("after Sat falls n=1 min 1.50x median 1.50x max 1.50x | after "
            "Sat rises n=1 min -3.00x") in proj
    assert "-2.25c..-2.25c (median -2.25c, from the falls)" in proj


def test_no_projection_when_today_is_another_weekday(weeks, capsys):
    lines = out(capsys, "--start", "Sun")
    proj = [l for l in lines if l.startswith("# ratio")]
    assert len(proj) == 1 and "today" not in proj[0]


def test_flat_start_day_has_no_ratio(journal, capsys):
    journal([row(d, p) for d, p in WEEKS[:4]] + [row("2026-10-17", "$3.9750"),
            row("2026-10-16", "$3.9750"), row("2026-10-18", "$3.9700"),
            row("2026-10-19", "$3.9600")])
    lines = out(capsys, "--start", "Sat")
    each = [l for l in lines if l.startswith("# each Sat")][0]
    assert "2026-10-17 +0.00c -> -1.50c (-)" in each
    assert "# ratio after Sat falls n=1 " in "\n".join(lines)


def test_start_rejects_a_bad_day_and_needs_moves(journal):
    with pytest.raises(SystemExit):
        fuelscore.main(["regular", "--moves", "2", "--start", "Funday"])
    with pytest.raises(SystemExit):
        fuelscore.main(["regular", "--start", "Sat"])


def test_prompt_names_start():
    prompt = (pathlib.Path(fuelscore.__file__).parents[1] / "bin"
              / "daily-prompt.md").read_text()
    assert "--moves K --start DAY" in prompt
