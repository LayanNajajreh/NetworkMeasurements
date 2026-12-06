"""Regression tests: build the C binaries first, then python -m unittest discover -s tests -v."""
import hashlib
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from measurements import diagnose, summarize, valid_event, parse_file_list
EXE='.exe' if os.name=='nt' else ''

def free_port():
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
        s.bind(('127.0.0.1',0));return s.getsockname()[1]
def packet(op,block):return struct.pack('!HH',op,block)
def request(op,name):return struct.pack('!H',op)+name.encode()+b'\0octet\0'

class MetricsTests(unittest.TestCase):
    def test_sample_count_weighting(self):
        a=dict(req=5,resp=100,resent=0,rt_n=1,jit_n=0,rt_ms=10,jitter_ms=0)
        b=dict(req=5,resp=1,resent=0,rt_n=3,jit_n=2,rt_ms=20,jitter_ms=4)
        s=summarize([a,b]);self.assertEqual(s['rt'],17.5);self.assertEqual(s['jitter'],4)
    def test_error_never_healthy(self):
        for status in ['protocol_error','forward_error','client_error','timeout','incomplete']:
            self.assertEqual(diagnose(dict(status=status,req=1,resp=1,resent=0,rt=1,jitter=0))[0],'bad')
    def test_repeat_does_not_claim_loss(self):
        s=dict(req=1,resp=1,resent=2,rt=1,jitter=0)
        self.assertEqual(diagnose(s)[1],'Repeated packets observed')
        self.assertNotIn('were lost',diagnose(s)[2])
    def test_missing_timing_not_zero(self):
        s=summarize([dict(req=1,resp=1,resent=0,rt_n=0,jit_n=0,rt_ms=0,jitter_ms=0)])
        self.assertIsNone(s['rt']);self.assertEqual(diagnose(s)[1],'Timing unavailable')
    def test_invalid_events(self):
        for r in [[],{},dict(ev='tick'),dict(ev='start',session_id=1,client='x',req=float('nan'))]:
            self.assertFalse(valid_event(r))
    def test_unsafe_file_lists(self):
        for name in ['../escape','C:\\escape','..','folder/file']:
            with self.assertRaises(ValueError):parse_file_list(('FILES\n'+name+'|3').encode())
        self.assertEqual(parse_file_list(b'FILES\nok.bin|512'),[('ok.bin',512)])

class NetworkTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        ports=set()
        while len(ports)<4:ports.add(free_port())
        self.server_port,self.list_port,self.relay_port,self.telemetry_port=ports
        self.telemetry=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        self.telemetry.bind(('127.0.0.1',self.telemetry_port));self.telemetry.settimeout(.2)
        self.addCleanup(self.telemetry.close)
        self.server=self.launch('tftp_server',self.server_port,self.list_port)
        self.relay=self.launch('network_measurements',self.relay_port,'127.0.0.1',self.server_port,self.telemetry_port)
        self.client=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);self.client.settimeout(2)
        self.addCleanup(self.client.close)
        self.target=('127.0.0.1',self.relay_port)
        time.sleep(.15)
        self.assertIsNone(self.server.poll());self.assertIsNone(self.relay.poll())
    def launch(self,name,*args):
        p=subprocess.Popen([str(ROOT/'c/build'/(name+EXE)),*map(str,args)],cwd=self.tmp.name,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        def stop():
            if p.poll() is None:p.terminate()
            p.wait(timeout=3)
        self.addCleanup(stop);return p
    def exchange(self,data,expected):
        self.client.sendto(data,self.target);reply,_=self.client.recvfrom(65536)
        self.assertEqual(reply,expected)
    def upload(self,name,data):
        self.exchange(request(2,name),packet(4,0))
        block=1
        for off in range(0,len(data)+1,512):
            part=data[off:off+512];self.exchange(packet(3,block)+part,packet(4,block));block+=1
        self.assertEqual((Path(self.tmp.name)/'shared'/name).read_bytes(),data)
    def download(self,name):
        self.client.sendto(request(1,name),self.target);out=bytearray();block=1
        while True:
            data,_=self.client.recvfrom(65536);self.assertEqual(data[:4],packet(3,block));out+=data[4:]
            self.client.sendto(packet(4,block),self.target)
            if len(data)<516:break
            block+=1
        return bytes(out)
    def events(self,need):
        out=[];end=time.monotonic()+3
        while time.monotonic()<end:
            try:r=json.loads(self.telemetry.recv(4096))
            except socket.timeout:continue
            self.assertTrue(valid_event(r),r);out.append(r)
            if len([r for r in out if r['ev']=='done'])>=need:return out
        self.fail('missing completion events: '+repr(out))
    def test_boundary_roundtrips_and_session_reset(self):
        for size in [0,26,511,512,513,1024]:
            data=os.urandom(size);self.upload('boundary.bin',data)
            self.assertEqual(hashlib.sha256(self.download('boundary.bin')).digest(),hashlib.sha256(data).digest())
        events=self.events(12);done=[r for r in events if r['ev']=='done']
        self.assertEqual([r['size'] for r in done],[n for n in [0,26,511,512,513,1024] for _ in range(2)])
        self.assertTrue(all(r['status']=='complete' and r['resent']==0 for r in done))
    def test_request_retry_and_final_ack_retry(self):
        wrq=request(2,'retry.bin');self.exchange(wrq,packet(4,0));self.exchange(wrq,packet(4,0))
        final=packet(3,1)+b'retry me';self.exchange(final,packet(4,1))
        # Simulate losing the first final ACK: retry final DATA via the relay.
        self.exchange(final,packet(4,1))
        done=[r for r in self.events(1) if r['ev']=='done']
        self.assertEqual(len(done),1);self.assertEqual(done[0]['size'],8)
        self.assertGreater(done[0]['resent'],0)
    def test_protocol_error_status(self):
        self.client.sendto(request(1,'missing.bin'),self.target)
        data,_=self.client.recvfrom(4096);self.assertEqual(data[1],5)
        done=[r for r in self.events(1) if r['ev']=='done'][0]
        self.assertEqual(done['status'],'protocol_error')
    def test_second_client_cannot_hijack(self):
        self.exchange(request(2,'a.bin'),packet(4,0))
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as second:
            second.settimeout(1);second.sendto(request(2,'b.bin'),self.target)
            self.assertEqual(second.recvfrom(1024)[0][1],5)
        self.exchange(packet(3,1)+b'first',packet(4,1))
        self.assertEqual((Path(self.tmp.name)/'shared/a.bin').read_bytes(),b'first')
    def test_invalid_frames_and_request_mode(self):
        target=('127.0.0.1',self.server_port)
        for bad in [b'\x00\x03',b'\x01\x03\x00\x01',packet(3,1)+b'x'*513,b'\x00\x04']:
            self.client.sendto(bad,target)
        self.client.sendto(b'\x00\x02bad\x00netascii\x00',target)
        self.assertEqual(self.client.recvfrom(4096)[0][1],5)
        self.assertIsNone(self.server.poll());self.upload('valid.bin',b'ok')
    def test_different_peer_repeated_content_not_repeat(self):
        self.upload('a.bin',b'hello');self.events(1)
        self.client.close();self.client=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);self.client.settimeout(2)
        self.addCleanup(self.client.close)
        self.upload('a.bin',b'hello')
        done=[r for r in self.events(1) if r['ev']=='done'][0];self.assertEqual(done['resent'],0)
    def test_actual_interval_export(self):
        self.upload('tick.bin',b'hi')
        end=time.monotonic()+2
        while time.monotonic()<end:
            try:r=json.loads(self.telemetry.recv(4096))
            except socket.timeout:continue
            if r['ev']=='tick':
                self.assertGreaterEqual(r['interval_s'],1);self.assertLess(r['interval_s'],1.5);return
        self.fail('no tick')
    def test_server_port_conflict_fails(self):
        p=subprocess.run([str(ROOT/'c/build'/('tftp_server'+EXE)),str(self.server_port),str(free_port())],
                         cwd=self.tmp.name,capture_output=True,timeout=3)
        self.assertNotEqual(p.returncode,0);self.assertIn(b'bind()',p.stderr)
    def test_one_mib_roundtrip(self):
        data=os.urandom(1048576);self.upload('large.bin',data)
        self.assertEqual(hashlib.sha256(self.download('large.bin')).digest(),hashlib.sha256(data).digest())
        done=[r for r in self.events(2) if r['ev']=='done']
        self.assertEqual([(r['req'],r['resp']) for r in done],[(2050,2050),(2050,2049)])
    def test_request_retry_after_old_idle_boundary(self):
        wrq=request(2,'delayed.bin');self.exchange(wrq,packet(4,0))
        time.sleep(1.8)
        # Drain the server's first timed retransmission before asking again.
        self.client.recvfrom(1024)
        self.exchange(wrq,packet(4,0))
        self.exchange(packet(3,1)+b'ok',packet(4,1))
        done=[r for r in self.events(1) if r['ev']=='done']
        self.assertEqual(len(done),1);self.assertEqual(done[0]['status'],'complete')
    def test_no_server_times_out_incomplete(self):
        self.server.terminate();self.server.wait(timeout=2)
        self.client.sendto(request(2,'timeout.bin'),self.target)
        end=time.monotonic()+10
        while time.monotonic()<end:
            try:r=json.loads(self.telemetry.recv(4096))
            except socket.timeout:continue
            if r['ev']=='done':
                self.assertEqual(r['status'],'timeout');self.assertEqual(r['size'],0);return
        self.fail('timeout never reported')
    def test_invalid_cli(self):
        for args in [('0','127.0.0.1','69'),('9000','not-an-ip','69'),('abc','127.0.0.1','69')]:
            p=subprocess.run([str(ROOT/'c/build'/('network_measurements'+EXE)),*args],capture_output=True,timeout=3)
            self.assertNotEqual(p.returncode,0)

if __name__=='__main__':unittest.main()
