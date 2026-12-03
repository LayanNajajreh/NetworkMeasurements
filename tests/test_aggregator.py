import unittest

from app.core.aggregator import Aggregator

US = 1_000_000


def pkt(seq, send, rtt, size=100, flag="ok"):
    return {"ev": "pkt", "seq": seq, "send_us": send, "recv_us": send + rtt, "rtt_us": rtt,
            "bytes": size, "flag": flag}


class AggregatorTest(unittest.TestCase):
    def build(self):
        """2-second test at 4 pps. seq 2 is lost, seq 5 arrives out of order."""
        a = Aggregator(duration_s=2, timeout_ms=1000)
        a.feed({"ev": "start", "test_id": 1, "rate": 4, "size": 100, "duration": 2, "timeout_ms": 1000})
        evs = [
            pkt(0, 0, 1000), pkt(1, 250_000, 3000),
            pkt(3, 750_000, 1000),
            pkt(4, 1_000_000, 2000), pkt(6, 1_500_000, 2000), pkt(5, 1_250_000, 300_000, flag="ooo"),
            pkt(7, 1_750_000, 2000),
        ]
        closed = []
        for e in evs:
            closed += a.feed(e)
        closed += a.feed({"ev": "tick", "t": 1, "sent": 4, "pps_tx": 4})
        closed += a.feed({"ev": "lost", "seq": 2, "send_us": 500_000})
        closed += a.feed({"ev": "tick", "t": 2, "sent": 8, "pps_tx": 4})
        return a, closed

    def test_samples_close_after_lag(self):
        a, closed = self.build()
        self.assertEqual([s.t_s for s in closed], [0])          # tick 2 closes second 0 only
        s0 = closed[0]
        self.assertEqual((s0.sent, s0.lost, s0.received), (4, 1, 3))
        self.assertAlmostEqual(s0.loss_pct, 25.0)
        self.assertAlmostEqual(s0.rtt_avg_ms, (1 + 3 + 1) / 3)
        self.assertAlmostEqual(s0.jitter_ms, 2.0)               # only pair (0,1); 2 is lost
        self.assertAlmostEqual(s0.throughput_kbps, 3 * 100 * 8 / 1000)

    def test_done_closes_rest_and_summary(self):
        a, _ = self.build()
        a.feed({"ev": "report", "available": True, "server_rx": 8, "server_dup": 0, "server_ooo": 0})
        closed = a.feed({"ev": "done", "sent": 8, "received": 7})
        self.assertEqual([s.t_s for s in closed], [1])
        self.assertEqual(closed[0].received, 4)
        sm = a.summary()
        t = sm["totals"]
        self.assertEqual((t["sent"], t["received"], t["lost"], t["out_of_order"]), (8, 7, 1, 1))
        self.assertAlmostEqual(t["loss_pct"], 12.5)
        self.assertEqual((t["upstream_lost"], t["downstream_lost"]), (0, 1))
        st = sm["statistics"]
        self.assertEqual(st["rtt_ms"]["n"], 7)
        self.assertEqual(st["rtt_ms"]["max"], 300.0)
        # jitter pairs: (0,1)=2, (3,4)=1, (4,5)=298, (5,6)=298, (6,7)=0
        self.assertEqual(st["jitter_ms"]["n"], 5)
        self.assertAlmostEqual(st["jitter_ms"]["mean"], (2 + 1 + 298 + 298 + 0) / 5)
        self.assertIsNone(st["jitter_ms"]["min"])               # not applicable per blueprint
        self.assertEqual(st["throughput_kbps"]["n"], 2)          # only seconds < duration
        self.assertEqual(len(a.packet_rows()), 8)
        self.assertEqual(dict((r[0], r[4]) for r in a.packet_rows())[2], "lost")

    def test_duplicates_and_late_counted(self):
        a = Aggregator(duration_s=5)
        a.feed({"ev": "dup", "seq": 3})
        a.feed({"ev": "late", "seq": 4, "rtt_us": 1_200_000})
        self.assertEqual((a.duplicates, a.late), (1, 1))


if __name__ == "__main__":
    unittest.main()
