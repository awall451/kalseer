"""fuelscore.py --moves K --start DAY: RATIO, WKDAY and MOM on the same
walk-forward windows.

Brief 11/30 picked diesel MINE off two records kept on different windows:
"the Mon-ratio walk-forward is 2-3 against MOM, so it hasn't earned the
MINE slot", next to "WKDAY has gone 5-1 against MOM on Tuesdays", while the
board sat on both WKDAY 5.6169 and the Mon-ratio median 5.6156. These tests
pin a `# three-way` line that scores all three on the windows the ratio
rule can project, with WKDAY built only from prints up to each start day.
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from test_fuelscore import fuelscore, journal, row  # noqa: F401
from test_fuelscore_start_walk import build


def three(capsys):
    fuelscore.main(["regular", "--moves", "1", "--start", "Sat"])
    return [l for l in capsys.readouterr().out.splitlines()
            if l.startswith("# three-way")]


def test_three_way_scores_ratio_wkday_mom_on_the_same_windows(journal,
                                                               capsys):
    # Sat -1.00c every week; Sundays 0.5 0.5 0.5 1.0 0.5 x that. Week 4
    # (Sat 10/24): RATIO -0.50 (err 0.50), WKDAY -1 x 0.5/1 (err 0.50),
    # MOM exact. Week 5 (Sat 10/31): RATIO 0.5x exact, WKDAY -1 x 0.625
    # (err 0.125), MOM err 0.50
    build(journal, ["0.5", "0.5", "0.5", "1.0", "0.5"])
    assert three(capsys) == [
        "# three-way Sat race (RATIO / WKDAY / MOM on the same walk-forward "
        "windows, WKDAY off prints up to the start day): n=2  MAE RATIO "
        "0.25c WKDAY 0.31c MOM 0.25c; closest RATIO-WKDAY-MOM 1-0-1 "
        "(ties 0)"]


def test_three_way_counts_a_shared_best_as_a_tie(journal, capsys):
    # every Sunday 1.0x: RATIO, WKDAY and MOM all exact on both windows
    build(journal, ["1.0", "1.0", "1.0", "1.0", "1.0"])
    (line,) = three(capsys)
    assert line.endswith("n=2  MAE RATIO 0.00c WKDAY 0.00c MOM 0.00c; "
                         "closest RATIO-WKDAY-MOM 0-0-0 (ties 2)")


def test_three_way_is_empty_before_the_ratio_rule_can_project(journal,
                                                              capsys):
    build(journal, ["0.5", "0.5", "0.5"])
    (line,) = three(capsys)
    assert line.endswith("n=0")


def test_walk_forward_line_is_unchanged(journal, capsys):
    build(journal, ["0.5", "0.5", "0.5", "1.0", "0.5"])
    fuelscore.main(["regular", "--moves", "1", "--start", "Sat"])
    walk = [l for l in capsys.readouterr().out.splitlines()
            if l.startswith("# walk-forward")]
    assert walk == [
        "# walk-forward Sat ratio rule (each window projected off the earlier "
        "same-direction Sat ratios, >= 3 before it): n=2  MAE RATIO 0.25c "
        "MOM 0.25c RW 0.75c; RATIO closer than MOM 1-1 (ties 0)"]


def test_prompt_names_the_three_way_line():
    prompt = (pathlib.Path(fuelscore.__file__).parents[1] / "bin"
              / "daily-prompt.md").read_text()
    assert "`# three-way DAY race`" in prompt
