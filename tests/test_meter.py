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


class Convert(unittest.TestCase):
    def test_bracketing_grid_and_share_of_a_day(self):
        src = meter.load_sources()
        rows = [
            ["claude-opus-5-6", 50, 0, 0, 100, 0, None],        # below short: floor 0, ceiling 0.95 Wh
            ["claude-opus-5-6", 400, 600, 9999, 1000, 0, None],  # medium exactly (cache read ignored): 2.989 Wh
            ["claude-opus-5-6", 20000, 0, 0, 100, 0, None],      # above long input: not converted
        ]
        r = meter.convert(rows, src)
        self.assertEqual((r["covered"], r["outside"]), (2, 1))
        self.assertAlmostEqual(r["floor_wh"], 2.989)
        self.assertAlmostEqual(r["ceiling_wh"], 0.95 + 2.989)
        g_per_kwh = 770.9 * 453.59237 / 1000
        self.assertAlmostEqual(r["floor_g"], 2.989 / 1000 * g_per_kwh)
        g_day = 17.5e6 / 365
        self.assertAlmostEqual(r["ceiling_pct_day"], 100 * (3.939 / 1000 * g_per_kwh) / g_day)

    def test_haiku_uses_the_haiku_row(self):
        r = meter.convert([["claude-haiku-5-5", 1000, 0, 0, 1000, 0, None]], meter.load_sources())
        self.assertAlmostEqual(r["ceiling_wh"], 4.464)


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

    def test_statusline_shows_grams_and_share(self):
        write_log("p-status", "s-status", [assistant("st1", 400, 1000, cache_write=600)])
        out = self.run_meter("statusline", "s-status")
        self.assertEqual(out.returncode, 0)
        self.assertTrue(out.stdout.startswith("CO2e this session 1.0-1.0 g ("), out.stdout)  # medium class: 2.989 Wh
        self.assertIn("% of a person's day) · today ", out.stdout)

    def test_record_never_fails_on_bad_input(self):
        out = self.run_meter("record", stdin="not json")
        self.assertEqual(out.returncode, 0)


if __name__ == "__main__":
    unittest.main()
