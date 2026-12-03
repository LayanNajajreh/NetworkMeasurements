"""End to end: fake client -> runner -> aggregator -> SQLite -> CSV export."""
import tempfile
import unittest
from pathlib import Path

from app.config import ROOT
from app.core.export import export_session
from app.core.runner import TestConfig, probe, run_test, validate
from app.db.database import Database

FAKE = ROOT / "tools" / "fake_client.py"


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "p.db")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_full_run_with_loss(self):
        cfg = TestConfig("127.0.0.1", duration_s=5, packet_size=512, rate_pps=100,
                         note="fake loss 5%", extra_args=["--fast", "--loss", "0.05", "--seed", "3"])
        seen = []
        res = run_test(self.db, cfg, FAKE, on_sample=lambda s, a: seen.append(s.t_s))
        self.assertEqual(res.status, "completed")
        self.assertEqual(res.exit_code, 0)
        t = res.summary["totals"]
        self.assertEqual(t["sent"], 500)
        self.assertTrue(5 <= t["lost"] <= 50, t["lost"])
        self.assertEqual(t["upstream_lost"], 0)                    # fake drops only downstream
        self.assertEqual(t["downstream_lost"], t["lost"])
        self.assertEqual(seen[:5], [0, 1, 2, 3, 4])
        data = self.db.load_session(res.session_id)
        self.assertEqual(data["session"]["packets_sent"], 500)
        self.assertEqual(set(data["statistics"]), {"rtt_ms", "jitter_ms", "throughput_kbps", "pps_rx", "iat_ms"})
        self.assertAlmostEqual(data["statistics"]["rtt_ms"]["mean"], 0.5, delta=0.05)
        self.assertEqual(len(self.db.load_packets(res.session_id)), 500)

        files = export_session(self.db, res.session_id, Path(self.tmp.name) / "out")
        self.assertEqual(len(files), 4)
        self.assertEqual(len(files[3].read_text(encoding="utf-8").splitlines()), 501)   # header + packets

    def test_probe_and_validation(self):
        self.assertTrue(probe(FAKE, TestConfig("127.0.0.1"))["ok"])
        self.assertTrue(validate(TestConfig("127.0.0.1", packet_size=1473)))
        with self.assertRaises(FileNotFoundError):
            run_test(self.db, TestConfig("127.0.0.1"), Path(self.tmp.name) / "missing.exe")


if __name__ == "__main__":
    unittest.main()
