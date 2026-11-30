"""fuelscore.py --moves K --start DAY: a walk-forward record of the ratio rule.

Brief 11/29 froze diesel MINE 5.6440 as "the Sun->Mon ratio median" and
set a gas test on "SUNRATIO", but the ratio projection has no record: each
past window was never projected off only the ratios known before it. These
tests pin the `# walk-forward` line against MOM (K x the start day's
change, as --ahead carries it) and RW (no change).
"""

import pathlib
import sys
from datetime import date, timedelta
from decimal import Decimal

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from test_fuelscore import fuelscore, journal, row  # noqa: F401


def build(journal, sundays):
    """Sun 9/27 .. Sun 11/1: weekdays -1.00c, each Sat -1.00c, the Sunday
    after it `ratio` x -1.00c."""
    price, day, rows = Decimal("4.0000"), date(2026, 9, 27), []
    cent = Decimal("-0.01")
    rows.append(row(day.isoformat(), f"${price}"))
    for ratio in sundays:
        for step in [cent] * 6 + [cent * Decimal(ratio)]:
            day += timedelta(days=1)
            price += step
            rows.append(row(day.isoformat(), f"${price:.4f}"))
    journal(rows)


def walk(capsys, *args):
    fuelscore.main(["regular", "--moves", "1", "--start", "Sat", *args])
    return [l for l in capsys.readouterr().out.splitlines()
            if l.startswith("# walk-forward")]


def test_walk_forward_scores_each_window_off_earlier_ratios(journal,
                                                            capsys):
    # Saturdays 10/3..10/31; ratios 0.5 0.5 0.5 then 1.0, 0.5. Week 4 is
    # projected 0.5x (-0.50c, actual -1.00c), week 5 off [.5 .5 .5 1] ->
    # 0.5x (exact); MOM is -1.00c both times; RW 0
    build(journal, ["0.5", "0.5", "0.5", "1.0", "0.5"])
    assert walk(capsys) == [
        "# walk-forward Sat ratio rule (each window projected off the earlier "
        "same-direction Sat ratios, >= 3 before it): n=2  MAE RATIO 0.25c "
        "MOM 0.25c RW 0.75c; RATIO closer than MOM 1-1 (ties 0)"]


def test_walk_forward_needs_three_earlier_ratios(journal, capsys):
    build(journal, ["0.5", "0.5", "0.5"])
    assert walk(capsys) == [
        "# walk-forward Sat ratio rule (each window projected off the earlier "
        "same-direction Sat ratios, >= 3 before it): n=0"]


def test_walk_forward_only_with_start(journal, capsys):
    build(journal, ["0.5", "0.5", "0.5", "1.0", "0.5"])
    fuelscore.main(["regular", "--moves", "1"])
    assert "walk-forward" not in capsys.readouterr().out


def test_prompt_names_walk_forward():
    prompt = (pathlib.Path(fuelscore.__file__).parents[1] / "bin"
              / "daily-prompt.md").read_text()
    assert "# walk-forward" in prompt
