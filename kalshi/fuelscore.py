"""Mechanical daily model race off the AAA journal. Stdlib only; no network
unless --settled.

The judgment step scores three mechanical forecasts of tomorrow's AAA print
every run and gates drift trades on a bar. They need no judgment, so they
need no frozen pre-reg either: every day the journal holds is scorable,
including days a dead run never pre-registered.

  python3 kalshi/fuelscore.py regular             # gas (KXAAAGASD/W/M)
  python3 kalshi/fuelscore.py diesel --window 10  # diesel (KXDIESELD/W)
  python3 kalshi/fuelscore.py regular --days 30   # more scored rows
  python3 kalshi/fuelscore.py regular --settled   # + KXAAAGASD/KXDIESELD
                                                  # finals the journal lacks
  python3 kalshi/fuelscore.py diesel --moves 7 --since 2026-09-24 --need 7.08

  RW     tomorrow = today
  MOM    tomorrow = today + today's change
  DRIFT  tomorrow = today + mean of the last N daily changes (--window, 5)
  bar    2 x sample sd / sqrt(N) of those changes; drift clears when
         |mean| > bar

Rows print newest first: actual, then each model's forecast and its error
(actual − forecast) in cents. A model is never scored across a missing day
('-' instead). The '# n=' summary is MAE and wins over days all three models
scored (ties win for each tied model); '# next' is tomorrow's forecasts and
the drift bar. Prices come from the journal's exact strings via Decimal.

--settled fills days the journal lacks (it starts 9/24) from Kalshi's
settled daily markets, whose expiration_value is the exact AAA print dated
by the event ticker. The journal wins any day both hold; '# settled' reports
how many days were added and any day the two disagree. Slow: it pages every
settled strike (~1-2 min).

--moves K replaces the race with the distribution of every K-day change
whose two ends are both printed (never across a gap): min / p10 / median /
p90 / max and mean in cents, the three largest rises and falls with their
dates, and with --need C (cents) how many windows moved at least C (a
negative C counts falls of at least |C|), smoothed (hits + 0.5) / (n + 1).
--since keeps windows starting on or after that day (a regime cut).

--ahead K races the same models K prints out (the weekly/monthly settle
print): each row scores the forecast made K days before it, MOM and DRIFT
carrying their one-day step K times, and '# next' is dated K days ahead.
The drift bar is left out. Watchlist 11/26 projected "DRIFT x4 ~3.472" and
"MOM path ~5.565" by hand, with no record. The log-only WKDAY rides along
K prints out, each step today's change scaled by that step's weekday (brief
11/28: "both models put the Monday print below 3.50 ... the weekday-blind
artifact", unscored).

--by-margin (regular/diesel, with --moves) adds the same windows in thirds
by the retail-wholesale margin each started at (its first print minus the
newest RB/HO front-month settle dated before it, as `futures.py margin`
reads the futures journal): each third's margin range, n, median and --need
hits, then the windows that started at or above the latest print's margin,
or the widest start if none did. Brief 11/24 left "the 41.5c margin gap
... say the fall accelerates" to judgment against a 0-of-56 move count.

--start DAY (Mon..Sun, with --moves) keeps only windows whose first print
falls on DAY, lists each (newest first) with the start day's own one-print
change and the window's ratio to it, and scales today's change by the
ratio range when today is DAY. Brief 11/28: "the Sunday+Monday gas fall
after each Saturday ... 0 of 9 reached the -3.05c needed" and "Sunday+
Monday has run 1.4-2.0x the Saturday move", both counted by hand. The
'# projected print' line turns that projection into print levels, and
--strike P (a price, with --start) counts how many of those ratios land at
or above P, smoothed. Brief 11/29 read "Monday at 3.5075-3.5129" and
"roughly 7/9" for the 3.51 strike off the ratios by hand.
"""

import json
import os
import pathlib
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal

import futures
import kalshi

DATA = pathlib.Path(os.environ.get("KALSEER_DATA_DIR",
                                   pathlib.Path(__file__).parents[1] / "data"))
JOURNAL = DATA / "aaa" / "prints.jsonl"

GRADES = ("regular", "mid_grade", "premium", "diesel")
MODELS = ("RW", "MOM", "DRIFT")
# WKDAY is log-only (never in MODELS, so the race's wins don't move); each
# weekday needs this many observed changes before it scales a forecast
WKDAY_MIN = 3
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
CENT = Decimal(100)
SETTLED = {"regular": "KXAAAGASD", "diesel": "KXDIESELD"}
MARGIN = {"regular": "rbob", "diesel": "ulsd"}  # futures journal per grade


def series(grade: str) -> list[tuple[str, Decimal]]:
    """[(date, price)] oldest first; the last row for a date wins (the
    prompt reads the last line as today's print)."""
    by_day = {}
    for line in JOURNAL.read_text().splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        cell = ((rec.get("prices") or {}).get("current") or {}).get(grade)
        if cell:
            by_day[rec["date"]] = Decimal(cell.lstrip("$"))
    return sorted(by_day.items())


def settled_prints(grade: str) -> dict[str, Decimal]:
    """{date: print} from the grade's settled daily series. The API drops
    trailing zeros ('4.347'); pad back to AAA's 4 places."""
    out = {}
    for m in kalshi.settled_markets(SETTLED[grade]):
        value, event = m.get("expiration_value"), m.get("event_ticker") or ""
        if value in (None, "") or "-" not in event:
            continue
        day = datetime.strptime(event.split("-")[1], "%y%b%d").date()
        out[day.isoformat()] = Decimal(value).quantize(Decimal("0.0001"))
    return out


def _back(day: str, n: int) -> str:
    return (date.fromisoformat(day) - timedelta(days=n)).isoformat()


def _changes(prices: dict, day: str, n: int) -> list[Decimal] | None:
    """The n daily changes ending on `day`, or None if any print is missing."""
    run = [prices.get(_back(day, k)) for k in range(n, -1, -1)]
    if None in run:
        return None
    return [b - a for a, b in zip(run, run[1:])]


def forecasts(prices: dict, day: str, window: int, k: int = 1) -> dict:
    """Each model's forecast for the print k days after `day` (None if
    unscorable): MOM and DRIFT carry their one-day step k times."""
    last = prices.get(day)
    if last is None:
        return dict.fromkeys(MODELS)
    mom, drift = _changes(prices, day, 1), _changes(prices, day, window)
    return {"RW": last,
            "MOM": last + k * mom[0] if mom else None,
            "DRIFT": last + k * sum(drift) / window if drift else None}


def wkday(prices: dict, day: str, k: int = 1) -> Decimal | None:
    """Log-only WKDAY forecast for the print k days after `day`: each step
    is today's change scaled by the mean |change| on that step's weekday
    over today's, from changes ending on or before `day` (None short of
    WKDAY_MIN of today's or any step's weekday)."""
    last, mom = prices.get(day), _changes(prices, day, 1)
    if last is None or not mom:
        return None
    seen = {}
    for d in prices:
        ch = _changes(prices, d, 1) if d <= day else None
        if ch:
            seen.setdefault(date.fromisoformat(d).weekday(), []).append(
                abs(ch[0]))
    today = date.fromisoformat(day).weekday()
    days = [seen.get((today + i) % 7, []) for i in range(k + 1)]
    if min(len(a) for a in days) < WKDAY_MIN or not sum(days[0]):
        return None
    base = sum(days[0]) / len(days[0])
    return last + sum(mom[0] * (sum(b) / len(b)) / base for b in days[1:])


def _bar(prices: dict, day: str, window: int) -> str | None:
    ch = _changes(prices, day, window)
    if not ch or window < 2:
        return None
    mean = sum(ch) / window
    sd = (sum((c - mean) ** 2 for c in ch) / (window - 1)).sqrt()
    bar = 2 * sd / Decimal(window).sqrt()
    verdict = "drift clears" if abs(mean) > bar else "no drift"
    return (f"last-{window} mean {mean * CENT:+.2f}c sd {sd * CENT:.2f}c "
            f"bar {bar * CENT:.2f}c -> {verdict}")


def moves(prices: dict, k: int, since: str | None = None,
          start: int | None = None) -> list[tuple[str, str, Decimal]]:
    """[(start, end, change)] for every k-day window with both ends
    printed, oldest first; with `since`, only windows starting on or after
    it; with `start` (0 = Monday), only windows starting on that weekday."""
    out = []
    for day in sorted(prices):
        end = _back(day, -k)
        if (end in prices and (since is None or day >= since)
                and (start is None
                     or date.fromisoformat(day).weekday() == start)):
            out.append((day, end, prices[end] - prices[day]))
    return out


def _quantile(xs: list[Decimal], q: float) -> Decimal:
    s = sorted(xs)
    return s[round(q * (len(s) - 1))]


def print_moves(grade: str, prices: dict, k: int, since: str | None,
                need: Decimal | None, start: int | None = None,
                strike: Decimal | None = None):
    got = moves(prices, k, since, start)
    on = f" from {DAYS[start]} prints" if start is not None else ""
    if not got:
        print(f"# no {k}-print windows in {grade}{on}"
              + (f" since {since}" if since else ""))
        return
    ch = [c for _, _, c in got]
    print(f"# {grade} {k}-print moves{on} (windows starting {got[0][0]}.."
          f"{got[-1][0]}): n={len(ch)}  "
          + "  ".join(f"{name} {_quantile(ch, q) * CENT:+.2f}c"
                      for name, q in (("min", 0), ("p10", 0.1),
                                      ("median", 0.5), ("p90", 0.9),
                                      ("max", 1)))
          + f"  mean {sum(ch) / len(ch) * CENT:+.2f}c")
    by = sorted(got, key=lambda w: w[2])
    for name, ws in (("rises", by[::-1][:3]), ("falls", by[:3])):
        print(f"# {name}: " + "  ".join(f"{c * CENT:+.2f}c {a}->{b}"
                                        for a, b, c in ws))
    if start is not None:
        print_walk(prices, k, got, start)
    if need is not None:
        hit = _hits(ch, need)
        print(f"# need {need * CENT:+.2f}c: {hit} of {len(ch)} windows "
              f"reached it (smoothed {(hit + 0.5) / (len(ch) + 1):.2f})")
    if start is not None:
        print_start(prices, k, got, start, strike)


def print_start(prices: dict, k: int, got: list, start: int,
                strike: Decimal | None = None):
    """Each window from a `start` weekday against the start day's own
    change, and today's change scaled by the ratio range when today is
    that weekday (brief 11/28: "Sunday+Monday has run 1.4-2.0x the
    Saturday move", by hand)."""
    cells, ratios = [], {"falls": [], "rises": []}
    for a, _, c in reversed(got):
        own = _changes(prices, a, 1)
        r = c / own[0] if own and own[0] else None
        if r is not None:
            ratios["falls" if own[0] < 0 else "rises"].append(r)
        cells.append((f"{a} {own[0] * CENT:+.2f}c" if own else f"{a} -")
                     + f" -> {c * CENT:+.2f}c ("
                     + ("-" if r is None else f"{r:.2f}x") + ")")
    print(f"# each {DAYS[start]} (newest first; start-day change -> next "
          f"{k} prints, ratio): " + "  ".join(cells))
    # a ratio only means "kept going / slowed" against a start day that
    # moved the same way as today; mixing signs gives a meaningless range
    parts, spans = [], {}
    for side, rs in ratios.items():
        text = f"after {DAYS[start]} {side} n={len(rs)}"
        if rs:
            spans[side] = tuple(_quantile(rs, q) for q in (0, 0.5, 1))
            text += (" min {:.2f}x median {:.2f}x max {:.2f}x"
                     .format(*spans[side]))
        parts.append(text)
    text = "# ratio " + " | ".join(parts)
    last = max(prices)
    own = _changes(prices, last, 1)
    side = own and own[0] and ("falls" if own[0] < 0 else "rises")
    if side in spans and date.fromisoformat(last).weekday() == start:
        m, (lo, mid, hi) = own[0] * CENT, spans[side]
        text += (f"; today {last} ({DAYS[start]}) moved {m:+.2f}c -> next "
                 f"{k} prints {m * lo:+.2f}c..{m * hi:+.2f}c (median "
                 f"{m * mid:+.2f}c, from the {side})")
    print(text)
    if side in spans and date.fromisoformat(last).weekday() == start:
        print_levels(prices[last], own[0], last, k, ratios[side], side,
                     strike)


def print_levels(price: Decimal, own: Decimal, last: str, k: int,
                 rs: list[Decimal], side: str, strike: Decimal | None):
    """The ratio projection as print levels, and with `strike` how many of
    the same-direction ratios land at or above it (brief 11/29: "puts
    Monday at 3.5075-3.5129 ... the daily 3.5100 YES at 0.64 against
    roughly 7/9", by hand)."""
    q = Decimal("0.0001")
    levels = sorted((price + own * r).quantize(q) for r in rs)
    mid = (price + own * _quantile(rs, 0.5)).quantize(q)
    day = (date.fromisoformat(last) + timedelta(days=k)).isoformat()
    text = (f"# projected print {day} ({k} prints after {last} {price}): "
            f"{levels[0]}..{levels[-1]} (median {mid}, from the {side})")
    if strike is not None:
        hit = sum(lv >= strike for lv in levels)
        text += (f"; at or above {strike.quantize(q)}: {hit} of "
                 f"{len(levels)} (smoothed "
                 f"{(hit + 0.5) / (len(levels) + 1):.2f})")
    print(text)


def start_margins(prices: dict, grade: str) -> dict[str, Decimal]:
    """{day: print minus the newest settle dated before it} of the grade's
    front month, as `futures.py margin` reads it; days with no settle
    before them are left out."""
    name = MARGIN[grade]
    out = {}
    for day, price in prices.items():
        got = futures._settle_before(name, day)
        if got and got[1] is not None:
            out[day] = (price - Decimal(str(got[2]))).quantize(
                Decimal("0.0001"))
    return out


# the ratio rule needs this many earlier same-direction ratios to project
WALK_MIN = 3


def print_walk(prices: dict, k: int, got: list, start: int):
    """Walk the `start` windows oldest first, projecting each off the
    median of the earlier same-direction ratios only, and score it against
    MOM (k x the start day's change) and RW (brief 11/29 froze diesel MINE
    off "the Sun->Mon ratio median" with no record behind it)."""
    seen = {"falls": [], "rises": []}
    errs = {"RATIO": [], "MOM": [], "RW": []}
    wins = [0, 0, 0]  # RATIO closer, MOM closer, tie
    # the same windows with WKDAY too (brief 11/30 weighed "Mon-ratio
    # walk-forward 2-3 vs MOM" against "Tue WKDAY 5-1", two records on
    # different windows)
    three = {"RATIO": [], "WKDAY": [], "MOM": []}
    best = {"RATIO": 0, "WKDAY": 0, "MOM": 0, "tie": 0}
    for a, _, c in got:
        own = _changes(prices, a, 1)
        if not own or not own[0]:
            continue
        side = "falls" if own[0] < 0 else "rises"
        if len(seen[side]) >= WALK_MIN:
            got_err = {"RATIO": c - own[0] * _quantile(seen[side], 0.5),
                       "MOM": c - k * own[0], "RW": c}
            for name, e in got_err.items():
                errs[name].append(abs(e))
            r, m = abs(got_err["RATIO"]), abs(got_err["MOM"])
            wins[0 if r < m else 1 if m < r else 2] += 1
            w = wkday(prices, a, k)
            if w is not None:
                e3 = {"RATIO": r, "WKDAY": abs(c - (w - prices[a])), "MOM": m}
                for name, e in e3.items():
                    three[name].append(e)
                low = [n for n, e in e3.items() if e == min(e3.values())]
                best[low[0] if len(low) == 1 else "tie"] += 1
        seen[side].append(c / own[0])
    n = len(errs["RATIO"])
    text = (f"# walk-forward {DAYS[start]} ratio rule (each window projected "
            f"off the earlier same-direction {DAYS[start]} ratios, >= {WALK_MIN} "
            f"before it): n={n}")
    if n:
        text += "  MAE " + " ".join(
            f"{name} {sum(es) / n * CENT:.2f}c" for name, es in errs.items())
        text += (f"; RATIO closer than MOM {wins[0]}-{wins[1]} "
                 f"(ties {wins[2]})")
    print(text)
    n3 = len(three["RATIO"])
    text = (f"# three-way {DAYS[start]} race (RATIO / WKDAY / MOM on the same "
            f"walk-forward windows, WKDAY off prints up to the start day): "
            f"n={n3}")
    if n3:
        text += "  MAE " + " ".join(
            f"{name} {sum(es) / n3 * CENT:.2f}c" for name, es in three.items())
        text += (f"; closest RATIO-WKDAY-MOM {best['RATIO']}-{best['WKDAY']}-"
                 f"{best['MOM']} (ties {best['tie']})")
    print(text)


def _hits(ch: list[Decimal], need: Decimal) -> int:
    """Windows that moved at least `need` (a negative need counts falls)."""
    return sum(c >= need if need >= 0 else c <= need for c in ch)


def _band(ch: list[Decimal], need: Decimal | None) -> str:
    text = f"n={len(ch)} median {_quantile(ch, 0.5) * CENT:+.2f}c"
    if need is not None:
        text += f" need {_hits(ch, need)}/{len(ch)}"
    return text


def print_by_margin(grade: str, prices: dict, k: int, since: str | None,
                    need: Decimal | None):
    """The k-print moves in thirds by the margin each window started at,
    and the windows that started at or above the latest margin (brief
    11/24: "the 41.5c margin gap ... say the fall accelerates", by
    judgment)."""
    got = moves(prices, k, since)
    if not got:
        return
    root = futures.ROOTS[MARGIN[grade]]
    margin = start_margins(prices, grade)
    have = sorted(((margin[a], c, a) for a, _, c in got if a in margin),
                  key=lambda w: w[0])
    if not have:
        print(f"# {grade} moves by start margin: no settled {root} closes "
              f"before any window start")
        return
    n = len(have)
    cells = []
    for name, lo, hi in (("low", 0, n // 3), ("mid", n // 3, 2 * n // 3),
                         ("high", 2 * n // 3, n)):
        band = have[lo:hi]
        if band:
            cells.append(f"{name} {band[0][0]:.4f}..{band[-1][0]:.4f} "
                         + _band([c for _, c, _ in band], need))
    print(f"# {grade} {k}-print moves by start margin ({grade} - {root} "
          f"front month; {n} of {len(got)} windows have a settle): "
          + " | ".join(cells))
    last = max(prices)
    if last not in margin:
        return
    latest = margin[last]
    above = [c for m, c, _ in have if m >= latest]
    starts = sorted(a for m, _, a in have if m >= latest)
    text = f"# {grade} latest margin {latest:.4f} ({last}): "
    if above:
        text += (f"{len(above)} of {n} windows started at or above it "
                 f"(starts {starts[0]}..{starts[-1]}, overlapping): "
                 f"median {_quantile(above, 0.5) * CENT:+.2f}c "
                 f"min {min(above) * CENT:+.2f}c "
                 f"max {max(above) * CENT:+.2f}c")
        if need is not None:
            text += f" need {_hits(above, need)}/{len(above)}"
    else:
        widest = have[-1]
        text += (f"no window started at or above it (widest "
                 f"{widest[0]:.4f} on {widest[2]})")
    print(text)


def main(argv: list[str]):
    if not argv or argv[0] not in GRADES:
        sys.exit(__doc__)
    grade, window, days, ahead, opts = argv[0], 5, 10, 1, argv[1:]
    k = since = need = start = strike = None
    use_settled = "--settled" in opts
    by_margin = "--by-margin" in opts
    opts = [o for o in opts if o not in ("--settled", "--by-margin")]
    if by_margin and grade not in MARGIN:
        sys.exit(f"--by-margin: no futures front month for {grade} "
                 f"(only {', '.join(MARGIN)})")
    if use_settled and grade not in SETTLED:
        sys.exit(f"--settled: no daily series for {grade} "
                 f"(only {', '.join(SETTLED)})")
    while opts:
        if (opts[0] in ("--window", "--days", "--moves", "--since", "--need",
                        "--ahead", "--start", "--strike")
                and len(opts) > 1):
            if opts[0] == "--window":
                window = int(opts[1])
            elif opts[0] == "--days":
                days = int(opts[1])
            elif opts[0] == "--ahead":
                ahead = int(opts[1])
            elif opts[0] == "--moves":
                k = int(opts[1])
            elif opts[0] == "--start":
                names = [d.lower() for d in DAYS]
                if opts[1][:3].lower() not in names:
                    sys.exit(f"--start: a weekday ({', '.join(DAYS)})")
                start = names.index(opts[1][:3].lower())
            elif opts[0] == "--strike":
                strike = Decimal(opts[1].lstrip("$"))
            elif opts[0] == "--since":
                since = date.fromisoformat(opts[1]).isoformat()
            else:
                need = Decimal(opts[1]) / CENT
            opts = opts[2:]
        else:
            sys.exit(__doc__)
    if k is not None and k < 1:
        sys.exit("--moves: K must be at least 1")
    if ahead < 1:
        sys.exit("--ahead: K must be at least 1")
    if ahead > 1 and k is not None:
        sys.exit("--ahead: not with --moves")
    if start is not None and k is None:
        sys.exit("--start: only with --moves K")
    if strike is not None and start is None:
        sys.exit("--strike: only with --moves K --start DAY")
    rows = series(grade)
    note = None
    if use_settled:
        journaled = dict(rows)
        finals = settled_prints(grade)
        clash = [f"{d} journal {journaled[d]} vs settled {finals[d]}"
                 for d in sorted(journaled)
                 if d in finals and finals[d] != journaled[d]]
        merged = {**finals, **journaled}
        note = (f"# settled: +{len(merged) - len(journaled)} days from "
                f"{SETTLED[grade]} (journal wins)"
                + (f"; disagree: {'; '.join(clash)}" if clash else ""))
        rows = sorted(merged.items())
    if not rows:
        print(f"# no {grade} prints in {JOURNAL}")
        return
    prices = dict(rows)
    if k is not None:
        if note:
            print(note)
        print_moves(grade, prices, k, since, need, start, strike)
        if by_margin:
            print_by_margin(grade, prices, k, since, need)
        return
    if by_margin:
        sys.exit("--by-margin: only with --moves K")
    errs = {m: [] for m in MODELS}
    wins = dict.fromkeys(MODELS, 0)
    lines, wk = [], []
    for day, actual in rows[1:]:
        fc = forecasts(prices, _back(day, ahead), window, ahead)
        w = wkday(prices, _back(day, ahead), ahead)
        parts = [day, f"{actual}"]
        for m in MODELS:
            parts.append(f"{m} -" if fc[m] is None else
                         f"{m} {fc[m]:.4f} {(actual - fc[m]) * CENT:+.2f}")
        parts.append("WKDAY -" if w is None else
                     f"WKDAY {w:.4f} {(actual - w) * CENT:+.2f}")
        lines.append("  ".join(parts))
        if w is not None and fc["MOM"] is not None:
            wk.append((abs(actual - w) * CENT, abs(actual - fc["MOM"]) * CENT,
                       date.fromisoformat(day).weekday()))
        if None not in fc.values():
            e = {m: abs(actual - fc[m]) * CENT for m in MODELS}
            best = min(e.values())
            for m in MODELS:
                errs[m].append(e[m])
                wins[m] += e[m] == best
    for line in reversed(lines[-days:]):
        print(line)
    if note:
        print(note)
    n = len(errs["RW"])
    if n:
        print(f"# n={n} ({grade}, window {window}"
              + (f", ahead {ahead}" if ahead > 1 else "") + "): "
              + "  ".join(f"{m} MAE {sum(errs[m]) / n:.3f}c wins {wins[m]}"
                          for m in MODELS))
    last = rows[-1][0]
    fc = forecasts(prices, last, window, ahead)
    nxt = [f"{m} {fc[m]:.4f}" for m in MODELS if fc[m] is not None]
    if ahead > 1:
        print(f"# next {_back(last, -ahead)} ({ahead} prints ahead of "
              f"{last}): " + "  ".join(nxt))
    else:
        bar = _bar(prices, last, window)
        print(f"# next {_back(last, -1)}: " + "  ".join(nxt)
              + (f" | {bar}" if bar else ""))
    w = wkday(prices, last, ahead)
    text = ("# log-only WKDAY (not in the race"
            + (f", ahead {ahead}" if ahead > 1 else "") + f"): n={len(wk)}")
    if wk:
        text += (f" WKDAY MAE {sum(a for a, _, _ in wk) / len(wk):.3f}c vs "
                 f"MOM MAE {sum(b for _, b, _ in wk) / len(wk):.3f}c on the "
                 f"same days; closer than MOM {sum(a < b for a, b, _ in wk)}, "
                 f"MOM closer {sum(a > b for a, b, _ in wk)}, tied "
                 f"{sum(a == b for a, b, _ in wk)}")
    else:
        text += f" (each weekday needs {WKDAY_MIN} observed changes)"
    if w is not None:
        text += f"; next {_back(last, -ahead)} WKDAY {w:.4f}"
    print(text)
    if wk:
        print(wkday_split(wk))


def wkday_split(wk: list[tuple[Decimal, Decimal, int]]) -> str:
    """The log-only race per weekday of the scored print, Monday first:
    WKDAY closer-MOM closer-tied and both MAEs (11/5: 'its edge looks
    confined to Sun/Mon/Tue', counted by hand)."""
    cells = []
    for wd in range(7):
        day = [(a, b) for a, b, d in wk if d == wd]
        if day:
            cells.append(
                f"{DAYS[wd]} {sum(a < b for a, b in day)}-"
                f"{sum(a > b for a, b in day)}-{sum(a == b for a, b in day)} "
                f"MAE {sum(a for a, _ in day) / len(day):.3f}/"
                f"{sum(b for _, b in day) / len(day):.3f}c")
    return ("# WKDAY vs MOM by weekday (WKDAY closer-MOM closer-tied, MAE "
            "WKDAY/MOM): " + "  ".join(cells))


if __name__ == "__main__":
    main(sys.argv[1:])
