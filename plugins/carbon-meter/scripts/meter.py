#!/usr/bin/env python3
"""Carbon Meter v0.3.1: token counts from Claude Code transcripts, converted to energy,
CO2e and water only with published figures, and shown as a share of one day of an average
person's footprint (see sources.json and METHODOLOGY.md).

  meter.py record          Stop / SubagentStop / SessionEnd hook. Reads hook JSON on stdin.
  meter.py report [scope] [full]  scope: session | today | week | all (default: today);
                           a short summary unless "full" is given
  meter.py statusline <session_id>  one line for the status bar: this session and today
  meter.py history [days]  one line per day for the last N days (default 30; "all" for every day)

Reports read every session log Claude Code keeps in ~/.claude/projects, as ccusage does, so they
cover sessions from before the plugin was installed. Claude Code deletes those logs after
cleanupPeriodDays (30 by default); the hook's own copy keeps a session after its log is gone.

Stored per session: one row per API response with the model id, four token counts and,
when the transcript reports it, the thinking-token part of the output.
No prompt or response text is stored, and the script makes no network calls.
Data lives in $CLAUDE_PLUGIN_DATA. Slash commands do not get that variable, so without it the
script uses the newest ~/.claude/plugins/data/carbon-meter-* folder (or ~/.carbon-meter).

Changes from v0.2: per-person daily baseline (sources.json "baseline"), share-of-day line in the
report and the per-turn message, thinking tokens counted when present, SessionEnd final pass.
"""
import glob
import json
import math
import os
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))


def find_data():
    """Hooks get $CLAUDE_PLUGIN_DATA; slash commands do not, so look for the folder hooks wrote to."""
    env = os.environ.get("CLAUDE_PLUGIN_DATA")
    if env:
        return env
    root = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    found = glob.glob(os.path.join(root, "plugins", "data", "carbon-meter-*", "last_session"))
    if found:
        return os.path.dirname(max(found, key=os.path.getmtime))
    return os.path.expanduser("~/.carbon-meter")


DATA = find_data()
SESS_DIR = os.path.join(DATA, "sessions")
KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
G_PER_LB = 453.59237  # exact, by definition of the international avoirdupois pound
G_PER_TONNE = 1_000_000  # metric tonne
DAYS_PER_YEAR = 365


OPTION_PREFIX = "CLAUDE_PLUGIN_OPTION_"


def saved_options():
    """Settings as the last hook saw them (slash commands do not get CLAUDE_PLUGIN_OPTION_*)."""
    try:
        with open(os.path.join(DATA, "options.json")) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def option(name, default=""):
    key = OPTION_PREFIX + name
    if key in os.environ:
        return os.environ[key]
    return str(saved_options().get(key, default))


def load_sources():
    with open(os.path.join(HERE, "sources.json")) as f:
        return json.load(f)


# ---------- measured: token counts from the transcript ----------

def thinking_of(usage):
    d = usage.get("output_tokens_details")
    if isinstance(d, dict):
        v = d.get("thinking_tokens")
        if isinstance(v, (int, float)):
            return int(v)
    return 0


def tally_transcript(paths):
    """One row per unique assistant message:
    [model, input, cache_write, cache_read, output, thinking_part_of_output, first_timestamp, message_id].

    Streaming can write the same message on several lines; for each message id the
    largest value seen for each counter is kept, so a message is counted once."""
    per_msg = {}
    first_ts = last_ts = None
    for path in paths:
        try:
            fh = open(path, encoding="utf-8", errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict) or rec.get("type") != "assistant":
                    continue
                msg = rec.get("message") or {}
                usage = msg.get("usage") or {}
                if not isinstance(usage, dict) or not usage:
                    continue
                mid = msg.get("id") or rec.get("requestId") or rec.get("uuid")
                cur = per_msg.setdefault(mid, {"model": msg.get("model") or "unknown",
                                               "thinking": 0, "ts": None, **{k: 0 for k in KEYS}})
                for k in KEYS:
                    v = usage.get(k) or 0
                    if isinstance(v, (int, float)) and v > cur[k]:
                        cur[k] = int(v)
                cur["thinking"] = max(cur["thinking"], thinking_of(usage))
                ts = rec.get("timestamp")
                if isinstance(ts, str) and (cur["ts"] is None or ts < cur["ts"]):
                    cur["ts"] = ts
                if isinstance(ts, str):
                    first_ts = ts if first_ts is None or ts < first_ts else first_ts
                    last_ts = ts if last_ts is None or ts > last_ts else last_ts
    rows = [[m["model"]] + [m[k] for k in KEYS] + [m["thinking"], m["ts"], mid] for mid, m in per_msg.items()]
    return rows, first_ts, last_ts


def session_paths(transcript_path):
    paths = [transcript_path]
    stem = os.path.splitext(transcript_path)[0]
    paths += sorted(glob.glob(os.path.join(stem, "subagents", "*.jsonl")))
    return paths


# ---------- conversion with published figures only ----------

def reference_model(model_id, src):
    fam = src["benchmark"]["reference_for_family"]
    return fam["haiku"] if "haiku" in (model_id or "").lower() else fam["default"]


def bracket(fresh_in, full_in, out, ref, src):
    """Bracket one response between two of the benchmark's published prompt classes.

    ceiling: smallest class at least as large as the response's full context (cache reads counted as
             processed input) and its output.
    floor:   largest class no larger than its fresh input (cache reads free) and its output; 0 Wh if
             the response is smaller than every class.
    Returns (floor_wh, ceiling_wh), or None when the full context or the output is larger than every
    class, so the benchmark gives no ceiling."""
    classes = src["benchmark"]["prompt_classes"]  # ordered small to large in both dims
    table = src["benchmark"]["models"][ref]
    ceiling = None
    for c in classes:
        if c["input_tokens"] >= full_in and c["output_tokens"] >= out:
            ceiling = table[c["name"]]
            break
    if ceiling is None:
        return None
    floor = 0.0
    for c in classes:
        if c["input_tokens"] <= fresh_in and c["output_tokens"] <= out:
            floor = table[c["name"]]
    return floor, ceiling


def per_token_fit(src):
    """Wh per input token and per output token for each reference row: the least-squares line through
    the origin and the benchmark's three published classes. An extrapolation, not a published figure."""
    classes = src["benchmark"]["prompt_classes"]
    fit = {}
    for ref, table in src["benchmark"]["models"].items():
        xs = [c["input_tokens"] for c in classes]
        ys = [c["output_tokens"] for c in classes]
        es = [table[c["name"]] for c in classes]
        sxx = sum(x * x for x in xs)
        syy = sum(y * y for y in ys)
        sxy = sum(x * y for x, y in zip(xs, ys))
        sxe = sum(x * e for x, e in zip(xs, es))
        sye = sum(y * e for y, e in zip(ys, es))
        det = sxx * syy - sxy * sxy
        fit[ref] = ((sxe * syy - sye * sxy) / det, (sye * sxx - sxe * sxy) / det)
    return fit


def cache_read_factor():
    """Energy of a cache-read token as a fraction of a fresh input token, for the estimate only."""
    try:
        f = float(option("CACHE_READ_FACTOR", "0.1"))
    except ValueError:
        return 0.1
    if not math.isfinite(f):
        return 0.1
    return min(max(f, 0.0), 1.0)


def show_estimate():
    return option("SHOW_ESTIMATE", "true").strip().lower() not in ("0", "false", "no", "off")


def grid_rate(src):
    """Returns (g CO2e per kWh, label)."""
    custom = option("GRID_G_PER_KWH_CUSTOM")
    try:
        v = float(custom)
        if v > 0:
            return v, "your own value of %g g CO2e/kWh" % v
    except ValueError:
        pass
    region = (option("GRID_REGION") or "US").strip().upper()
    table = src["grid"]["lb_per_mwh_co2e"]
    if region not in table:
        region = "US"
    lb = table[region]
    g = lb * G_PER_LB / 1000.0
    name = src["grid"]["names"].get(region, region)
    return g, "eGRID2023 %s, %s lb/MWh = %.1f g CO2e/kWh" % (name, lb, g)


def baseline(src):
    """Returns (g per person per day, option dict)."""
    b = src["baseline"]
    key = (option("BASELINE") or b["default"]).strip().upper()
    if key not in b["options"]:
        key = b["default"]
    opt = b["options"][key]
    g_day = opt["t_per_person_per_year"] * G_PER_TONNE / DAYS_PER_YEAR
    return g_day, opt


def convert(rows, src):
    g_per_kwh, grid_label = grid_rate(src)
    g_day, base = baseline(src)
    w = src["water"]
    fit = per_token_fit(src)
    f = cache_read_factor()
    res = {"responses": len(rows), "covered": 0, "outside": 0, "covered_output": 0,
           "floor_wh": 0.0, "ceiling_wh": 0.0, "est_wh": 0.0, "refs": {},
           "tokens": {k: 0 for k in KEYS}, "outside_tokens": {k: 0 for k in KEYS},
           "thinking_tokens": 0, "fit": fit, "cache_read_factor": f,
           "models": {}, "grid_g_per_kwh": g_per_kwh, "grid_label": grid_label,
           "baseline_g_day": g_day, "baseline": base}
    for row in rows:
        model, inp, cw, cr, out = row[:5]
        thinking = row[5] if len(row) > 5 else 0  # v0.2 rows have no thinking column
        for k, v in zip(KEYS, (inp, cw, cr, out)):
            res["tokens"][k] += v
        res["thinking_tokens"] += thinking
        res["models"][model] = res["models"].get(model, 0) + 1
        ref = reference_model(model, src)
        a, b_out = fit[ref]
        res["est_wh"] += a * (inp + cw + f * cr) + b_out * out
        b = bracket(inp + cw, inp + cw + cr, out, ref, src)
        if b is None:
            res["outside"] += 1
            for k, v in zip(KEYS, (inp, cw, cr, out)):
                res["outside_tokens"][k] += v
            continue
        res["covered"] += 1
        res["covered_output"] += out
        res["refs"][ref] = res["refs"].get(ref, 0) + 1
        res["floor_wh"] += b[0]
        res["ceiling_wh"] += b[1]
    total_out = res["tokens"]["output_tokens"]
    if total_out:
        res["coverage_pct"] = 100.0 * res["covered_output"] / total_out
    else:
        res["coverage_pct"] = 100.0 * res["covered"] / res["responses"] if res["responses"] else 100.0
    for case in ("floor", "ceiling", "est"):
        kwh = res[case + "_wh"] / 1000.0
        res[case + "_g"] = kwh * g_per_kwh
        res[case + "_l"] = (kwh / w["pue"]) * w["wue_onsite_l_per_kwh"] + kwh * w["wue_offsite_l_per_kwh"]
        res[case + "_pct_day"] = 100.0 * res[case + "_g"] / g_day
    return res


# ---------- formatting ----------

def fmt_g(g):
    return "%.1f kg" % (g / 1000) if g >= 1000 else ("%.1f g" % g if g >= 0.1 else "%.2f g" % g)


def fmt_wh(wh):
    return "%.2f kWh" % (wh / 1000) if wh >= 1000 else "%.1f Wh" % wh


def fmt_pct(p):
    """Two significant figures; never rounds a non-zero share down to 0."""
    if p == 0:
        return "0%"
    if p >= 1:
        return "%.1f%%" % p
    return "%s%%" % ("%.2g" % p if p >= 1e-4 else "%.1e" % p)


def fmt_range(lo, hi, fmt):
    """'0-4.2 g' style: the unit once when both ends share it."""
    a, b = fmt(lo), fmt(hi)
    if hi == 0:
        return "0 " + b.split()[1]
    if lo == 0:
        return "0-" + b
    if a.split()[1] == b.split()[1]:
        return a.split()[0] + "-" + b
    return a + "-" + b


def fmt_pct_range(lo, hi):
    """'0.031-0.18%': the percent sign once."""
    if hi == 0:
        return "0%"
    return fmt_pct(lo).rstrip("%") + "-" + fmt_pct(hi)


def fmt_cover(r):
    """Share of output tokens inside the benchmark's range, never rounded to 0% or 100% when it is not."""
    c = r["coverage_pct"]
    if 0 < c < 1:
        return "<1%"
    if 99 < c < 100:
        return ">99%"
    return "%.0f%%" % c


def fmt_range_g(lo, hi):
    return fmt_range(lo, hi, fmt_g)


def share_line(r):
    return "%s to %s of one day of the %s" % (fmt_pct(r["floor_pct_day"]), fmt_pct(r["ceiling_pct_day"]),
                                             r["baseline"]["label"])


# ---------- hook ----------

def record():
    try:
        hook = json.load(sys.stdin)
    except ValueError:
        return 0
    tp = hook.get("transcript_path")
    sid = hook.get("session_id")
    if not tp or not sid or not os.path.exists(tp):
        return 0
    rows, first_ts, last_ts = tally_transcript(session_paths(tp))
    os.makedirs(SESS_DIR, exist_ok=True)
    rec = {"version": 4, "session_id": sid, "project": os.path.basename(hook.get("cwd") or ""),
           "requests": rows, "first": first_ts, "last": last_ts,
           "updated": datetime.now(timezone.utc).isoformat()}
    tmp = os.path.join(SESS_DIR, sid + ".json.tmp")
    with open(tmp, "w") as fh:
        json.dump(rec, fh)
    os.replace(tmp, os.path.join(SESS_DIR, sid + ".json"))
    with open(os.path.join(DATA, "last_session"), "w") as fh:
        fh.write(sid)
    opts = {k: v for k, v in os.environ.items() if k.startswith(OPTION_PREFIX)}
    tmp = os.path.join(DATA, "options.json.tmp")
    with open(tmp, "w") as fh:
        json.dump(opts, fh)
    os.replace(tmp, os.path.join(DATA, "options.json"))
    event = hook.get("hook_event_name") or ""
    if event == "Stop" and option("SHOW_EACH_TURN").lower() in ("1", "true", "yes"):
        r = convert(rows, load_sources())
        msg = ("Carbon Meter, this session: %d responses, %s output tokens (measured). "
               "Benchmark range %s CO2e for %d of them (%s of output)."
               % (r["responses"], "{:,}".format(r["tokens"]["output_tokens"]),
                  fmt_range_g(r["floor_g"], r["ceiling_g"]), r["covered"], fmt_cover(r)))
        if show_estimate():
            msg += " Estimate for all: ~%s, %s of a day's average U.S. footprint." % (
                fmt_g(r["est_g"]), fmt_pct(r["est_pct_day"]))
        print(json.dumps({"systemMessage": msg}))
    return 0


# ---------- report ----------

def load_saved_sessions():
    out = []
    for p in glob.glob(os.path.join(SESS_DIR, "*.json")):
        try:
            with open(p) as fh:
                out.append(json.load(fh))
        except (OSError, ValueError):
            pass
    return out


def transcript_files():
    root = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    return glob.glob(os.path.join(root, "projects", "*", "*.jsonl"))


CACHE_VERSION = 2  # bump when the row layout changes


def dedupe(sessions):
    """Resuming or forking a session can copy earlier responses into a new log. Count each message id
    once, in the session where it first appeared. Rows saved before v0.3.1 carry no id and are kept."""
    seen = set()
    for x in sorted(sessions, key=lambda x: x.get("first") or ""):
        if "requests" not in x:
            continue
        keep = []
        for r in x["requests"]:
            mid = r[7] if len(r) > 7 else None
            if mid is not None:
                if mid in seen:
                    continue
                seen.add(mid)
            keep.append(r)
        x["requests"] = keep
    return sessions


def load_sessions():
    """Every session log on disk, tallied (cached by size and mtime), plus saved sessions whose log is
    gone, with each response counted once across all of them."""
    cache_path = os.path.join(DATA, "transcripts.json")
    try:
        with open(cache_path) as fh:
            cache = json.load(fh)
    except (OSError, ValueError):
        cache = {}
    fresh, out, ids = {}, [], set()
    for tp in transcript_files():
        paths = session_paths(tp)
        try:
            sig = [[os.path.getsize(x), os.path.getmtime(x)] for x in paths]
        except OSError:
            continue
        hit = cache.get(tp)
        if hit and hit.get("sig") == sig and hit.get("v") == CACHE_VERSION:
            entry = hit
        else:
            rows, first_ts, last_ts = tally_transcript(paths)
            entry = {"v": CACHE_VERSION, "sig": sig, "requests": rows, "first": first_ts, "last": last_ts}
        fresh[tp] = entry
        if not entry["requests"]:
            continue
        sid = os.path.splitext(os.path.basename(tp))[0]
        ids.add(sid)
        out.append({"session_id": sid, "project": os.path.basename(os.path.dirname(tp)),
                    "requests": entry["requests"], "first": entry["first"], "last": entry["last"]})
    if fresh != cache:
        try:
            os.makedirs(DATA, exist_ok=True)
            tmp = cache_path + ".tmp"
            with open(tmp, "w") as fh:
                json.dump(fresh, fh)
            os.replace(tmp, cache_path)
        except OSError:
            pass
    out += [x for x in load_saved_sessions() if x.get("session_id") not in ids]
    return dedupe(out)


def parse_ts(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None


def short_report(label, n_sessions, r):
    n = "{:,}".format
    lines = [
        "Carbon Meter · %s (%d session%s)" % (label, n_sessions, "" if n_sessions == 1 else "s"),
        "  %s responses · %s output tokens" % (n(r["responses"]), n(r["tokens"]["output_tokens"])),
    ]
    if show_estimate():
        lines += [
            "  Estimate   ~%s CO2e (%s of an average U.S. person's day) · %s · %.2f L water" % (
                fmt_g(r["est_g"]), fmt_pct(r["est_pct_day"]), fmt_wh(r["est_wh"]), r["est_l"]),
            "             extrapolated from the benchmark, cache reads at %g%% of fresh input" % (
                100 * r["cache_read_factor"]),
        ]
    lines += [
        "  Benchmark  %s CO2e (%s of a day) for %s of %s responses, %s of output" % (
            fmt_range_g(r["floor_g"], r["ceiling_g"]), fmt_pct_range(r["floor_pct_day"], r["ceiling_pct_day"]),
            n(r["covered"]), n(r["responses"]), fmt_cover(r)),
        "",
        "The benchmark range is sourced but covers only responses that fit its largest prompt",
        "(10,000 tokens of context, cache reads included, and 1,500 out)%s." % (
            "; the estimate covers every response" if show_estimate() else ""),
        "Add \"full\" for the method, sources and the token breakdown.",
    ]
    print("\n".join(lines))
    return 0


def statusline(sid):
    """One short line: this session and today since local midnight."""
    src = load_sources()
    sessions = load_sessions()
    rows = [r for x in sessions if x.get("session_id") == sid for r in x.get("requests", [])]
    midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    today = [r for x in sessions for r in x.get("requests", [])
             if len(r) > 6 and (parse_ts(r[6]) or midnight) >= midnight]
    a, b = convert(rows, src), convert(today, src)
    if show_estimate():
        print("CO2e ~%s session (%s of a person's day) · ~%s today (%s) · est., %s benchmarked" % (
            fmt_g(a["est_g"]), fmt_pct(a["est_pct_day"]), fmt_g(b["est_g"]), fmt_pct(b["est_pct_day"]), fmt_cover(b)))
    else:
        print("CO2e %s session (%s of a person's day) · %s today (%s) · %s benchmarked" % (
            fmt_range_g(a["floor_g"], a["ceiling_g"]), fmt_pct_range(a["floor_pct_day"], a["ceiling_pct_day"]),
            fmt_range_g(b["floor_g"], b["ceiling_g"]), fmt_pct_range(b["floor_pct_day"], b["ceiling_pct_day"]),
            fmt_cover(b)))
    return 0


def report(scope, full=False):
    sessions = load_sessions()
    if not sessions:
        print("Carbon Meter found no Claude Code session logs yet.")
        return 0
    now = datetime.now(timezone.utc)
    if scope == "session":
        try:
            sid = open(os.path.join(DATA, "last_session")).read().strip()
        except OSError:
            sid = None
        chosen = [s for s in sessions if s.get("session_id") == sid]
        if not chosen:
            chosen = [max(sessions, key=lambda s: s.get("last") or "")]
        label = "Latest session"
    else:
        days = {"today": 1, "week": 7}.get(scope)
        if days is None:
            chosen, label = sessions, "All sessions"
        else:
            cutoff = now - timedelta(days=days)
            chosen = [s for s in sessions if (parse_ts(s.get("last")) or now) >= cutoff]
            label = "Last 24 hours" if days == 1 else "Last 7 days"
    old = [s for s in chosen if "requests" not in s]
    rows = [r for s in chosen if "requests" in s for r in s["requests"]]
    src = load_sources()
    r = convert(rows, src)
    if not full:
        return short_report(label, len(chosen), r)
    t = r["tokens"]
    n = "{:,}".format
    refs = ", ".join("%s (%d)" % (k, v) for k, v in sorted(r["refs"].items())) or "none"
    models = ", ".join("%s (%d)" % (k, v) for k, v in sorted(r["models"].items())) or "none"
    all_tokens = sum(t.values())
    cr_share = (100.0 * t["cache_read_input_tokens"] / all_tokens) if all_tokens else 0.0
    base = r["baseline"]
    lines = [
        "Carbon Meter · %s (%d session%s)" % (label, len(chosen), "" if len(chosen) == 1 else "s"),
        "",
        "MEASURED, from your session transcripts",
        "  API responses      %s" % n(r["responses"]),
        "  Models             %s" % models,
        "  Output tokens      %s%s" % (n(t["output_tokens"]),
                                       (" (%s of them thinking)" % n(r["thinking_tokens"])) if r["thinking_tokens"] else ""),
        "  Input tokens       %s uncached + %s written to cache" % (n(t["input_tokens"]), n(t["cache_creation_input_tokens"])),
        "  Cache-read tokens  %s (%.0f%% of all tokens)" % (n(t["cache_read_input_tokens"]), cr_share),
        "",
        "BENCHMARK-BASED, third-party figures for older Claude models (not a measurement)",
        "  Responses covered  %s of %s, %s of output tokens" % (n(r["covered"]), n(r["responses"]), fmt_cover(r)),
        "                     floor       ceiling",
        "  Energy          %10s  %10s" % (fmt_wh(r["floor_wh"]), fmt_wh(r["ceiling_wh"])),
        "  CO2e            %10s  %10s" % (fmt_g(r["floor_g"]), fmt_g(r["ceiling_g"])),
        "  Water           %8.2f L  %8.2f L" % (r["floor_l"], r["ceiling_l"]),
        "  Share of a day  %10s  %10s" % (fmt_pct(r["floor_pct_day"]), fmt_pct(r["ceiling_pct_day"])),
        "                  of the %s," % base["label"],
        "                  %s g %s per day; covered responses only" % (n(round(r["baseline_g_day"])), base.get("unit", "CO2e")),
        "",
        "NOT IN THE BENCHMARK RANGE, no published figure",
        "  %s response%s larger than the benchmark's largest prompt (10,000 tokens of context, cache" % (
            n(r["outside"]), "" if r["outside"] == 1 else "s"),
        "  reads included, or 1,500 out), with %s output and %s cache-read tokens" % (
            n(r["outside_tokens"]["output_tokens"]), n(r["outside_tokens"]["cache_read_input_tokens"])),
        "",
        "How to read this: each covered response is placed between two of the benchmark's published",
        "prompt sizes. The floor treats cache reads as free; the ceiling treats them as fresh input. The",
        "range and its share of a day leave out every response above, so they understate the total.",
        "",
    ]
    if show_estimate():
        fa, fb = r["fit"][src["benchmark"]["reference_for_family"]["default"]]
        lines += [
            "ESTIMATE, every response, extrapolated (not a published figure)",
            "  Energy %s · CO2e %s · Water %.2f L" % (fmt_wh(r["est_wh"]), fmt_g(r["est_g"]), r["est_l"]),
            "  Share of a day %s of the %s" % (fmt_pct(r["est_pct_day"]), base["label"]),
            "  Per-token line fitted through the benchmark's three classes: %.3f Wh per 1,000 input tokens," % (fa * 1000),
            "  %.2f Wh per 1,000 output tokens (Claude-3.7 Sonnet row; the Haiku row for Haiku models)." % (fb * 1000),
            "  Cache reads count as %g%% of a fresh input token (setting cache_read_factor; no published value)." % (
                100 * r["cache_read_factor"]),
            "  Context beyond the benchmark's 10,000 tokens is extrapolated along that line.",
            "",
        ]
    lines += [
        "Sources",
        "  Energy:   Jegham et al. 2025, arXiv:2505.09598v6, Table 4. Reference rows used: %s." % refs,
        "            Includes AWS PUE 1.14. No published benchmark covers Claude 4 or 5 models.",
        "  Grid:     %s." % r["grid_label"],
        "  Water:    Jegham et al. 2025, Table 1 (AWS WUE 0.18 on-site, 5.11 off-site L/kWh) and Eq. 4.",
        "  Baseline: %s" % base["citation"],
        "  Full method: METHODOLOGY.md in the plugin folder.",
    ]
    if not base.get("matches_plugin_basis", True):
        lines += ["", "Note: this baseline counts CO2 only, while the plugin reports CO2e, so the share reads high."]
    if old:
        lines += ["", "%d session(s) were recorded by v0.1 without per-response data and are left out." % len(old)]
    print("\n".join(lines))
    return 0


def history(arg):
    """One line per local calendar day: responses, tokens, CO2e floor-ceiling, share of that day."""
    sessions = [s for s in load_sessions() if "requests" in s]
    if not sessions:
        print("Carbon Meter found no Claude Code session logs yet.")
        return 0
    days = None
    if arg != "all":
        try:
            days = max(1, int(arg))
        except ValueError:
            days = 30
    by_day = {}
    undated = 0
    for s in sessions:
        fallback = parse_ts(s.get("last"))
        for row in s["requests"]:
            ts = parse_ts(row[6]) if len(row) > 6 and row[6] else fallback  # v0.2 rows: session end
            if ts is None:
                undated += 1
                continue
            by_day.setdefault(ts.astimezone().date(), []).append(row)
    today = datetime.now().astimezone().date()
    keys = sorted(by_day)
    if days is not None:
        keys = [d for d in keys if (today - d).days < days]
    src = load_sources()
    n = "{:,}".format
    est = show_estimate()
    if est:
        fmt_row = "%-10s %9s %12s %11s %18s %12s %10s"
        head = fmt_row % ("Day", "Responses", "Output tok", "Benchmarked", "Benchmark CO2e", "Est. CO2e", "Est. share")
    else:
        fmt_row = "%-10s %9s %12s %11s %18s %20s"
        head = fmt_row % ("Day", "Responses", "Output tok", "Benchmarked", "Benchmark CO2e", "Share of day")
    lines = ["Carbon Meter · history, %s" % ("all recorded days" if days is None else "last %d days" % days), "",
             head, "-" * len(head)]
    all_rows = []
    for d in reversed(keys):  # newest first
        rows = by_day[d]
        all_rows += rows
        r = convert(rows, src)
        cells = [d.isoformat(), n(r["responses"]), n(r["tokens"]["output_tokens"]), fmt_cover(r),
                 fmt_range_g(r["floor_g"], r["ceiling_g"])]
        if est:
            cells += ["~" + fmt_g(r["est_g"]), fmt_pct(r["est_pct_day"])]
        else:
            cells += [fmt_pct_range(r["floor_pct_day"], r["ceiling_pct_day"])]
        lines.append(fmt_row % tuple(cells))
    if not keys:
        lines.append("(no recorded usage in this period)")
    else:
        t = convert(all_rows, src)
        active = len(keys)
        lines += ["-" * len(head),
                  "Total, %d active day%s: %s responses; benchmark range %s CO2e for %s of output." % (
                      active, "" if active == 1 else "s", n(t["responses"]),
                      fmt_range_g(t["floor_g"], t["ceiling_g"]), fmt_cover(t))]
        if est:
            lines.append("Estimate for every response: ~%s CO2e; average active day %s of one day of the %s." % (
                fmt_g(t["est_g"]), fmt_pct(t["est_pct_day"] / active), t["baseline"]["label"]))
        else:
            lines.append("Average active day: %s of one day of the %s." % (
                fmt_pct_range(t["floor_pct_day"] / active, t["ceiling_pct_day"] / active), t["baseline"]["label"]))
    lines += ["", "Benchmarked = share of output tokens in responses that fit the benchmark's largest prompt",
              "(10,000 tokens of context, cache reads included, and 1,500 out); the benchmark range covers only those."]
    if est:
        lines.append("Est. = extrapolated for every response, cache reads at %g%% of fresh input (not a published figure)." % (
            100 * cache_read_factor()))
    lines.append("Method and sources: /carbon-meter:footprint full.")
    if undated:
        lines.append("%d response(s) had no timestamp and are left out." % undated)
    print("\n".join(lines))
    return 0


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "report"
    if cmd == "record":
        try:
            return record()
        except Exception:
            return 0  # never interrupt the session
    if cmd == "history":
        return history((sys.argv[2] if len(sys.argv) > 2 else "30").lower())
    if cmd == "statusline":
        try:
            return statusline(sys.argv[2] if len(sys.argv) > 2 else "")
        except Exception:
            print("CO2e -")
            return 0
    args = [a.lower() for a in sys.argv[2:]]
    full = "full" in args
    scope = next((a for a in args if a != "full"), "today")
    return report(scope, full)


if __name__ == "__main__":
    sys.exit(main())
