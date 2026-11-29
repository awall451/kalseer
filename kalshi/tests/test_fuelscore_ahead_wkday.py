"""fuelscore.py --ahead K: the log-only WKDAY carried K prints out.

Brief 11/28, on the Monday weekly gas settle two prints out: "`fuelscore
--ahead 2` gives MOM 3.4963 and DRIFT 3.4881, so both models put the Monday
print *below* 3.50. I think that's the weekday-blind artifact" (the weekend
prints move less). WKDAY is the weekday-aware model, but --ahead left it
out as a one-print model, so the suspicion had no record. These tests pin
the K-print WKDAY (each step is today's change scaled by that step's
weekday's mean |change| over today's) and its log-only race at --ahead K.
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from test_fuelscore_wkday import (Decimal, by_day, damped_series,  # noqa
                                  fuelscore, journal, lines)


def test_one_print_wkday_is_unchanged(journal):
    prices = dict(fuelscore.series("regular"))
    assert fuelscore.wkday(prices, "2026-10-24", 1) == \
        fuelscore.wkday(prices, "2026-10-24")


def test_k_print_wkday_scales_each_step_by_its_weekday(journal):
    prices = dict(fuelscore.series("regular"))
    # Fri 10/23 moved -2c; Sat steps -2c x 2/2, Sun -2c x 1/2, Mon -2c x 2/2
    assert fuelscore.wkday(prices, "2026-10-23", 3) == \
        prices["2026-10-23"] - Decimal("0.05")
    # Sat 10/24 -> Mon 10/26: Sun -1c then Mon -2c
    assert fuelscore.wkday(prices, "2026-10-24", 2) == \
        prices["2026-10-24"] - Decimal("0.03")


def test_k_print_wkday_needs_every_weekday_it_crosses(journal):
    # through Fri 10/16 only two Sundays are seen, so a path across Sunday
    # is None; by Thu 10/22 every weekday has three
    prices = dict(fuelscore.series("regular"))
    assert fuelscore.wkday(prices, "2026-10-16", 2) is None
    assert fuelscore.wkday(prices, "2026-10-22", 2) == \
        prices["2026-10-22"] - Decimal("0.04")


def test_ahead_rows_carry_the_k_print_wkday(journal, capsys):
    fuelscore.main(["regular", "--ahead", "2"])
    rows = by_day(lines(capsys))
    # Mon 10/26 isn't journaled; Sun 10/25 from Fri 10/23: Sat -2c, Sun -1c
    assert "WKDAY 4.0600 +0.00" in rows["2026-10-25"]
    assert "MOM 4.0500 +1.00" in rows["2026-10-25"]


def test_ahead_log_only_line_races_and_dates_next_k_out(journal, capsys):
    fuelscore.main(["regular", "--ahead", "2"])
    out = lines(capsys)
    race = next(l for l in out if l.startswith("# n="))
    assert "WKDAY" not in race
    log = next(l for l in out if l.startswith("# log-only WKDAY"))
    assert log.startswith("# log-only WKDAY (not in the race, ahead 2): n=")
    # from Sun 10/25 4.0600 (-1c): Mon -2c, Tue -2c
    assert log.endswith("next 2026-10-27 WKDAY 4.0200")
    assert any(l.startswith("# WKDAY vs MOM by weekday") for l in out)


def test_prompt_names_ahead_wkday():
    prompt = (pathlib.Path(fuelscore.__file__).parents[1] / "bin"
              / "daily-prompt.md").read_text()
    assert "WKDAY K prints out" in prompt
