import unittest

from app.core.event_parser import ParseError, parse_line


class ParserTest(unittest.TestCase):
    def test_valid_pkt(self):
        ev = parse_line('{"ev":"pkt","seq":41,"send_us":4100233,"recv_us":4100851,'
                        '"rtt_us":618,"bytes":512,"flag":"ok"}\r\n')
        self.assertEqual(ev["seq"], 41)
        self.assertEqual(ev["rtt_us"], 618)

    def test_valid_control_events(self):
        self.assertTrue(parse_line('{"ev":"probe","ok":true,"rtt_us":612}')["ok"])
        self.assertFalse(parse_line('{"ev":"report","available":false}')["available"])
        self.assertEqual(parse_line('{"ev":"error","msg":"server unreachable"}')["msg"], "server unreachable")

    def test_rejections(self):
        bad = [
            "", "not json", "[1,2]", '{"seq":1}', '{"ev":"nope"}',
            '{"ev":"lost","seq":1}',                                  # missing send_us
            '{"ev":"tick","t":true,"sent":1}',                        # bool is not a number
            '{"ev":"tick","t":-1,"sent":1}',                          # negative
            '{"ev":"pkt","seq":1,"send_us":1,"recv_us":2,"rtt_us":1,"bytes":64,"flag":"bad"}',
            '{"ev":"probe","ok":1}',
        ]
        for line in bad:
            with self.subTest(line=line), self.assertRaises(ParseError):
                parse_line(line)


if __name__ == "__main__":
    unittest.main()
