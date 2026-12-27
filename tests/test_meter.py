"""Tests for plugins/carbon-meter/scripts/meter.py. Run: python3 -m unittest discover tests"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "plugins", "carbon-meter", "scripts")
METER = os.path.join(SCRIPTS, "meter.py")

# meter.py reads its folders when imported, so point them at a scratch folder first.
TMP = tempfile.mkdtemp()
CONFIG = os.path.join(TMP, "claude")
DATA = os.path.join(TMP, "data")
for k in [k for k in os.environ if k.startswith("CLAUDE_PLUGIN_OPTION_")]:
    del os.environ[k]
os.environ["CLAUDE_CONFIG_DIR"] = CONFIG
os.environ["CLAUDE_PLUGIN_DATA"] = DATA
sys.path.insert(0, SCRIPTS)
import meter  # noqa: E402


def assistant(mid, inp, out, cache_read=0, cache_write=0, ts="2026-12-27T15:00:00Z", model="claude-opus-5-6"):
    return {"type": "assistant", "timestamp": ts, "requestId": "req_" + mid,
            "message": {"id": mid, "model": model,
                        "usage": {"input_tokens": inp, "cache_creation_input_tokens": cache_write,
                                  "cache_read_input_tokens": cache_read, "output_tokens": out}}}


def write_log(project, sid, records, subagent=None):
    folder = os.path.join(CONFIG, "projects", project)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, sid + ".jsonl")
    with open(path, "w") as fh:
        for r in records:
            fh.write(json.dumps(r) + "\n")
    if subagent:
        sub = os.path.join(folder, sid, "subagents")
        os.makedirs(sub, exist_ok=True)
        with open(os.path.join(sub, "agent-a1.jsonl"), "w") as fh:
            for r in subagent:
                fh.write(json.dumps(r) + "\n")
    return path


class Tally(unittest.TestCase):
    def test_streamed_lines_count_once_and_bad_lines_are_skipped(self):
        path = os.path.join(TMP, "stream.jsonl")
        with open(path, "w") as fh:
            fh.write(json.dumps(assistant("m1", 10, 5)) + "\n")
            fh.write("not json\n")
            fh.write(json.dumps(assistant("m1", 10, 40)) + "\n")  # same message, later chunk
            fh.write(json.dumps({"type": "user", "message": {"content": "hi"}}) + "\n")
        rows, _, _ = meter.tally_transcript([path])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1:5], [10, 0, 0, 40])
        self.assertEqual(rows[0][7], "m1")

    def test_subagent_logs_are_included(self):
        path = write_log("p-sub", "s-sub", [assistant("main1", 10, 10)], subagent=[assistant("sub1", 20, 20)])
        rows, _, _ = meter.tally_transcript(meter.session_paths(path))
        self.assertEqual(sorted(r[7] for r in rows), ["main1", "sub1"])


class Dedupe(unittest.TestCase):
    def test_a_resumed_session_does_not_count_copied_responses_twice(self):
        write_log("p-resume", "s-original", [assistant("r1", 10, 10, ts="2026-12-27T10:00:00Z")])
        write_log("p-resume", "s-resumed", [assistant("r1", 10, 10, ts="2026-12-27T10:00:00Z"),
                                            assistant("r2", 10, 10, ts="2026-12-27T11:00:00Z")])
        by_id = {s["session_id"]: [r[7] for r in s["requests"]] for s in meter.load_sessions()}
        self.assertEqual(by_id["s-original"], ["r1"])
        self.assertEqual(by_id["s-resumed"], ["r2"])

    def test_rows_without_an_id_are_kept(self):
        old = [{"session_id": "v3", "first": "a", "requests": [["m", 1, 0, 0, 1, 0, "2026-12-01T00:00:00Z"]]}]
        self.assertEqual(len(meter.dedupe(old)[0]["requests"]), 1)


ROWS = [
    ["claude-opus-5-6", 50, 0, 0, 100, 0, None],        # A: below short: floor 0, ceiling short 0.95 Wh
    ["claude-opus-5-6", 400, 600, 500, 1000, 0, None],  # B: fresh 1,000 = medium floor; full 1,500 = long ceiling
    ["claude-opus-5-6", 20000, 0, 0, 100, 0, None],     # C: above the long class: outside the range
]


class Convert(unittest.TestCase):
    def tearDown(self):
        os.environ.pop("CLAUDE_PLUGIN_OPTION_CACHE_READ_FACTOR", None)

    def test_bracketing_by_fresh_input_and_full_context(self):
        r = meter.convert(ROWS, meter.load_sources())
        self.assertEqual((r["covered"], r["outside"]), (2, 1))
        self.assertAlmostEqual(r["floor_wh"], 2.989)
        self.assertAlmostEqual(r["ceiling_wh"], 0.95 + 5.671)
        g_per_kwh = 770.9 * 453.59237 / 1000
        self.assertAlmostEqual(r["floor_g"], 2.989 / 1000 * g_per_kwh)
        g_day = 17.5e6 / 365
        self.assertAlmostEqual(r["ceiling_pct_day"], 100 * (6.621 / 1000 * g_per_kwh) / g_day)

    def test_context_over_the_largest_class_is_outside_even_when_fresh_input_is_small(self):
        r = meter.convert([["claude-opus-5-6", 5, 50, 200000, 300, 0, None]], meter.load_sources())
        self.assertEqual((r["covered"], r["outside"]), (0, 1))
        self.assertEqual(r["coverage_pct"], 0)

    def test_coverage_is_the_share_of_output_tokens_in_range(self):
        r = meter.convert(ROWS, meter.load_sources())
        self.assertAlmostEqual(r["coverage_pct"], 100 * 1100 / 1200)
        self.assertEqual(meter.fmt_cover(r), "92%")

    def test_haiku_uses_the_haiku_row(self):
        r = meter.convert([["claude-haiku-5-5", 1000, 0, 0, 1000, 0, None]], meter.load_sources())
        self.assertAlmostEqual(r["ceiling_wh"], 4.464)


class Estimate(unittest.TestCase):
    def tearDown(self):
        os.environ.pop("CLAUDE_PLUGIN_OPTION_CACHE_READ_FACTOR", None)

    def test_fit_stays_close_to_the_published_classes(self):
        src = meter.load_sources()
        fit = meter.per_token_fit(src)
        for ref, table in src["benchmark"]["models"].items():
            a, b = fit[ref]
            self.assertGreater(a, 0)
            self.assertGreater(b, 0)
            for c in src["benchmark"]["prompt_classes"]:
                pred = a * c["input_tokens"] + b * c["output_tokens"]
                # Within 10% at medium and long; the Haiku row's short class sits 31% below the line.
                limit = 0.35 if c["name"] == "short" else 0.10
                self.assertLess(abs(pred - table[c["name"]]) / table[c["name"]], limit, (ref, c["name"]))

    def test_every_response_is_estimated_with_cache_reads_at_the_factor(self):
        src = meter.load_sources()
        a, b = meter.per_token_fit(src)["Claude-3.7 Sonnet"]
        expected = sum(a * (r[1] + r[2] + 0.1 * r[3]) + b * r[4] for r in ROWS)
        self.assertAlmostEqual(meter.convert(ROWS, src)["est_wh"], expected)
        os.environ["CLAUDE_PLUGIN_OPTION_CACHE_READ_FACTOR"] = "1"
        self.assertAlmostEqual(meter.convert(ROWS, src)["est_wh"], expected + a * 0.9 * 500)

    def test_bad_factor_values(self):
        for value, want in (("abc", 0.1), ("nan", 0.1), ("inf", 0.1), ("-2", 0.0), ("7", 1.0), ("0.25", 0.25)):
            os.environ["CLAUDE_PLUGIN_OPTION_CACHE_READ_FACTOR"] = value
            self.assertEqual(meter.cache_read_factor(), want)


class Format(unittest.TestCase):
    def test_ranges(self):
        self.assertEqual(meter.fmt_range_g(0, 0), "0 g")
        self.assertEqual(meter.fmt_range_g(0, 4.2), "0-4.2 g")
        self.assertEqual(meter.fmt_range_g(0.3, 5.2), "0.3-5.2 g")
        self.assertEqual(meter.fmt_range(900, 1500, meter.fmt_wh), "900.0 Wh-1.50 kWh")
        self.assertEqual(meter.fmt_pct_range(0, 0), "0%")
        self.assertEqual(meter.fmt_pct_range(0.031, 0.18), "0.031-0.18%")


class Commands(unittest.TestCase):
    def run_meter(self, *args, stdin=None):
        return subprocess.run([sys.executable, METER, *args], input=stdin, capture_output=True, text=True,
                              env=dict(os.environ))

    def test_statusline_shows_the_estimate_by_default(self):
        write_log("p-status", "s-status", [assistant("st1", 400, 1000, cache_write=600)])
        out = self.run_meter("statusline", "s-status")
        self.assertEqual(out.returncode, 0)
        self.assertTrue(out.stdout.startswith("CO2e ~1.1 g session ("), out.stdout)  # fit: 3.04 Wh
        self.assertIn("% of a person's day) · ~", out.stdout)
        self.assertIn("benchmarked", out.stdout)

    def test_statusline_without_the_estimate_shows_the_range(self):
        write_log("p-status", "s-status2", [assistant("st2", 400, 1000, cache_write=600)])
        os.environ["CLAUDE_PLUGIN_OPTION_SHOW_ESTIMATE"] = "false"
        try:
            out = self.run_meter("statusline", "s-status2")
        finally:
            del os.environ["CLAUDE_PLUGIN_OPTION_SHOW_ESTIMATE"]
        self.assertTrue(out.stdout.startswith("CO2e 1.0-1.0 g session ("), out.stdout)

    def test_reports_run(self):
        for args in (("report",), ("report", "all", "full"), ("history",), ("history", "all")):
            out = self.run_meter(*args)
            self.assertEqual(out.returncode, 0, (args, out.stderr))

    def test_record_never_fails_on_bad_input(self):
        out = self.run_meter("record", stdin="not json")
        self.assertEqual(out.returncode, 0)


if __name__ == "__main__":
    unittest.main()
