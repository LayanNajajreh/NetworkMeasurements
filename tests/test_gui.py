"""Run with the project's .venv Python; Qt uses an offscreen platform."""
import importlib.util
import json
import os
from pathlib import Path
import socket
import sys
import time
import unittest
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
QT=bool(importlib.util.find_spec('PySide6')) and bool(importlib.util.find_spec('pyqtgraph'))
if QT:
    from PySide6.QtWidgets import QApplication
    from gui import Window

@unittest.skipUnless(QT,'Run with the project virtual environment to test Qt')
class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.window=Window();self.addCleanup(self.window.close)
    def done(self,status):
        return dict(ev='done',session_id=1,name='test.bin',dir='upload',client='127.0.0.1:1111',
                    status=status,size=0,secs=.01,mbps=0,up=20,down=20,req=1,resp=1,resent=0,
                    rt_n=1,jit_n=0,rt_ms=1,jitter_ms=0)
    def test_error_reply_is_failed_not_healthy(self):
        self.window.on_done(self.done('protocol_error'))
        self.assertEqual(self.window.files.item(0,10).text(),'Transfer failed')
        self.assertEqual(self.window.progress.value(),0)
    def test_completion_uses_session_totals_not_ticks(self):
        self.window.transfer_ticks=[dict(req=0)]
        self.window.on_done(self.done('complete'))
        self.assertEqual(self.window.files.item(0,10).text(),'Transfer complete')
    def test_malformed_telemetry_does_not_crash(self):
        for data in [b'{bad',b'{}',b'[]',b'{"ev":"tick"}']:
            self.window.inbox.put(data)
        self.window.poll()
        self.assertEqual(self.window.files.rowCount(),0)
    def test_restart_resets_history_and_rows(self):
        self.window.on_done(self.done('complete'))
        if self.window.tool:self.window.start_stop()
        self.window.recent.append(dict(req=1))
        self.window.start_stop()
        self.assertEqual(self.window.files.rowCount(),0);self.assertFalse(self.window.recent)
    def test_custom_listen_port_blocks_native_tftp(self):
        self.window.listen.setText('9000')
        self.window.run_tftp(['PUT','unused'],'test',0)
        self.assertIsNone(self.window.tftp)
        self.assertIn('requires relay listen port 69',self.window.log.item(self.window.log.count()-1).text())

if __name__=='__main__':unittest.main()
