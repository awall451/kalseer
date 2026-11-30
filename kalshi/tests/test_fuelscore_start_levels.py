"""fuelscore.py --moves K --start DAY [--strike P]: the projection as prints.

Brief 11/29 turned the `# ratio` projection into price levels by hand:
"all 9 past Sun->Mon falls ran 0.35x-0.76x the Sunday move, which puts
Monday at 3.5075-3.5129", "the daily 3.5100 YES at 0.64 against roughly
7/9", and froze diesel MINE 5.6440 off "n=8 falls at 0.71x-2.00x give
5.6385-5.6505, median 5.6440". These tests pin the `# projected print`
line and the --strike count over the same-direction ratios.
"""

import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from test_fuelscore import fuelscore, journal, row  # noqa: F401
from test_fuelscore_start import WEEKS, out, weeks  # noqa: F401


def projected(lines):
    return [l for l in lines if l.startswith("# projected")]


def test_projection_prints_the_levels(weeks, capsys):
    # today Sat 10/24 3.8900 moved -1.50c; the falls' ratios 0.50x / 1.50x
    # put the Monday print at 3.8825 / 3.8675, median ratio 0.50x
    assert projected(out(capsys, "--start", "Sat")) == [
        "# projected print 2026-10-26 (2 prints after 2026-10-24 3.8900): "
        "3.8675..3.8825 (median 3.8825, from the falls)"]


def test_strike_counts_ratios_that_land_at_or_above_it(weeks, capsys):
    lines = out(capsys, "--start", "Sat", "--strike", "3.88")
    assert projected(lines)[0].endswith(
        "; at or above 3.8800: 1 of 2 (smoothed 0.50)")
    lines = out(capsys, "--start", "Sat", "--strike", "3.8675")
    assert projected(lines)[0].endswith("at or above 3.8675: 2 of 2 "
                                        "(smoothed 0.83)")


def test_projection_keeps_the_ratio_line_unchanged(weeks, capsys):
    lines = out(capsys, "--start", "Sat", "--strike", "3.88")
    assert [l for l in lines if l.startswith("# ratio")][0].endswith(
        "-0.75c..-2.25c (median -0.75c, from the falls)")


def test_no_projected_line_when_today_is_another_weekday(weeks, capsys):
    lines = out(capsys, "--start", "Sun", "--strike", "3.88")
    assert projected(lines) == []


def test_strike_needs_start(journal):
    with pytest.raises(SystemExit):
        fuelscore.main(["regular", "--moves", "2", "--strike", "3.88"])


def test_prompt_names_strike():
    prompt = (pathlib.Path(fuelscore.__file__).parents[1] / "bin"
              / "daily-prompt.md").read_text()
    assert "--start DAY --strike P" in prompt
    assert "# projected print" in prompt
