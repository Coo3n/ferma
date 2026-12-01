"""Standalone HTTPS probe. Exposes no farm/device controls. Run only on your own host."""
import json
import os
from pathlib import Path
import socket
import ssl
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from threading import BoundedSemaphore,Lock
import time
from farm.verification_network import make_receipt,unpack,secret_key,ProbeError

_seen={};_lock=Lock()

class ProbeHandler(BaseHTTPRequestHandler):
    server_version='DiagnosticProbe/1'
    def log_message(self,*args):pass  # No IP/token access logs.
    def setup(self):
        super().setup();self.connection.settimeout(8)
    def reply(self,status,data):
        encoded=json.dumps(data).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(encoded)));self.end_headers();self.wfile.write(encoded)
    def do_POST(self):
        if self.path!='/probe':return self.reply(404,{'error':'not_found'})
        try:
            if self.headers.get('Transfer-Encoding') or len(self.headers.get_all('Content-Length',[]))!=1:raise ValueError()
            length=int(self.headers['Content-Length'])
            if not 0<length<=8192:raise ValueError()
            data=json.loads(self.rfile.read(length));token=data['token'];now=int(time.time())
            request=unpack(token,self.server.secret,now=now,kind='request')
            identity=request['session_id']+':'+request['nonce']
            with _lock:
                for key in list(_seen):
                    if _seen[key]<=now:_seen.pop(key,None)
                if identity in _seen:return self.reply(409,{'error':'already_used'})
                if len(_seen)>=10000:return self.reply(429,{'error':'busy'})
                _seen[identity]=request['exp']
            cipher=self.connection.cipher()
            try:mss=self.connection.getsockopt(socket.IPPROTO_TCP,socket.TCP_MAXSEG)
            except OSError:mss=None
            receipt=make_receipt(token,self.server.secret,self.client_address[0],self.connection.version(),cipher[0] if cipher else None,mss,now=now)
            self.reply(200,{'receipt':receipt})
        except (ValueError,TypeError,KeyError,UnicodeError,OSError):
            self.reply(400,{'error':'invalid_request'})

class ProbeServer(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,address,handler):
        self.slots=BoundedSemaphore(32);super().__init__(address,handler)
    def get_request(self):
        # Accept must never wait for ClientHello: TLS work belongs to a bounded worker.
        raw,address=super().get_request();raw.settimeout(8)
        return raw,address
    def process_request(self,request,address):
        if not self.slots.acquire(False):request.close();return
        try:super().process_request(request,address)
        except Exception:self.slots.release();raise
    def process_request_thread(self,request,address):
        try:
            request=self.tls_context.wrap_socket(request,server_side=True)
            super().process_request_thread(request,address)
        except OSError:
            # Invalid/abandoned TLS handshakes do not emit IPs or stack traces.
            pass
        finally:
            request.close()
            self.slots.release()


def main():
    key=secret_key()
    if key is None:raise SystemExit('Set FARM_DIAGNOSTICS_PROBE_SECRET_FILE to a file containing at least 32 random bytes.')
    cert=os.environ['FARM_DIAGNOSTICS_TLS_CERT'];private_key=os.environ['FARM_DIAGNOSTICS_TLS_KEY']
    server=ProbeServer((os.getenv('FARM_DIAGNOSTICS_PROBE_BIND','127.0.0.1'),int(os.getenv('FARM_DIAGNOSTICS_PROBE_PORT','8443'))),ProbeHandler)
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.minimum_version=ssl.TLSVersion.TLSv1_2;context.load_cert_chain(cert,private_key)
    server.tls_context=context;server.secret=key
    server.serve_forever()

if __name__=='__main__':main()
