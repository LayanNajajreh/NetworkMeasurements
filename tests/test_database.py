import tempfile
import unittest
from pathlib import Path

from app.db.database import Database


class DatabaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def _session(self):
        sid = self.db.create_session("127.0.0.1", 5005, "custom", 10, 512, 100, "baseline")
        self.db.add_sample(sid, {"t_s": 0, "sent": 100, "received": 100, "lost": 0, "bytes_rx": 51200,
                                 "throughput_kbps": 409.6, "rtt_avg_ms": 0.6, "jitter_ms": 0.1,
                                 "pps_tx": 100.0, "pps_rx": 100.0})
        stats = {"rtt_ms": {"n": 2, "min": 0.5, "max": 0.7, "mean": 0.6, "median": 0.6,
                            "stddev": 0.14, "p95": 0.7}, "iat_ms": None}
        totals = {"sent": 2, "received": 1, "server_received": 2, "duplicates": 0, "out_of_order": 0}
        self.db.finish_session(sid, "completed", totals, [(0, 0, 500, 500, "ok"), (1, 10000, None, None, "lost")], stats)
        return sid

    def test_round_trip(self):
        sid = self._session()
        data = self.db.load_session(sid)
        self.assertEqual(data["session"]["status"], "completed")
        self.assertEqual(data["session"]["note"], "baseline")
        self.assertEqual(data["session"]["server_received"], 2)
        self.assertEqual(len(data["samples"]), 1)
        self.assertEqual(set(data["statistics"]), {"rtt_ms"})     # None metrics are skipped
        self.assertEqual(len(self.db.load_packets(sid)), 2)
        listed = self.db.list_sessions()
        self.assertEqual(listed[0]["rtt_mean_ms"], 0.6)

    def test_delete_cascades(self):
        sid = self._session()
        self.assertTrue(self.db.delete_session(sid))
        for table in ("samples", "packets", "statistics"):
            n = self.db.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            self.assertEqual(n, 0, table)

    def test_running_sessions_marked_failed(self):
        sid = self.db.create_session("127.0.0.1", 5005, "custom", 10, 512, 100)
        self.assertEqual(self.db.mark_interrupted(), 1)
        self.assertEqual(self.db.load_session(sid)["session"]["status"], "failed")


if __name__ == "__main__":
    unittest.main()
