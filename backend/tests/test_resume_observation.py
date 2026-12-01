import json
import pytest
from farm import resume_observation as obs


def test_existing_server_read_whitelists_ping_then_hierarchy(monkeypatch):
    calls=[]
    def request(serial, operation):
        calls.append((serial,operation))
        return b'pong' if operation=='ping' else json.dumps({'jsonrpc':'2.0','id':1,'result':'<hierarchy rotation="0"><node /></hierarchy>'}).encode()
    monkeypatch.setattr(obs,'_request',request)
    assert obs.read_hierarchy('emulator-5554').startswith('<hierarchy')
    assert calls==[('emulator-5554','ping'),('emulator-5554','hierarchy')]


@pytest.mark.parametrize('bad', [b'not pong', b'', b'{"result":"pong"}'])
def test_inactive_or_wrong_endpoint_never_attempts_hierarchy(monkeypatch,bad):
    calls=[]
    def request(serial,operation): calls.append(operation);return bad
    monkeypatch.setattr(obs,'_request',request)
    with pytest.raises(obs.ObservationUnavailable): obs.read_hierarchy('emulator-5554')
    assert calls==['ping']


@pytest.mark.parametrize('payload', [
    {'id':1,'error':{'code':-1}}, {'id':2,'result':'<hierarchy><node /></hierarchy>'},
    {'id':1,'result':'<hierarchy />'}, {'id':1,'result':'<bad><node /></bad>'},
    {'id':1,'result':'<hierarchy rotation="1"><node /></hierarchy>'},
    {'id':1,'result':'broken'},
])
def test_unknown_rpc_or_xml_fails_without_retry(monkeypatch,payload):
    calls=[]
    def request(serial,operation): calls.append(operation);return b'pong' if operation=='ping' else json.dumps(payload).encode()
    monkeypatch.setattr(obs,'_request',request)
    with pytest.raises(obs.ObservationUnavailable): obs.read_hierarchy('emulator-5554')
    assert calls==['ping','hierarchy']


def test_connection_failure_never_starts_adb_or_uiautomator(monkeypatch):
    import subprocess
    calls=[]
    def unavailable(*a,**k): raise OSError('refused')
    def forbidden(*a,**k): calls.append('process');raise AssertionError('must not launch')
    monkeypatch.setattr(obs.socket,'create_connection',unavailable)
    monkeypatch.setattr(subprocess,'Popen',forbidden)
    with pytest.raises(obs.ObservationUnavailable): obs.read_hierarchy('emulator-5554')
    assert calls==[]


def test_no_arbitrary_rpc_or_endpoint(monkeypatch):
    def forbidden(*a,**k): pytest.fail('must validate before connecting')
    monkeypatch.setattr(obs.socket,'create_connection',forbidden)
    with pytest.raises(obs.ObservationUnavailable): obs._request('emulator-5554','click')


def test_raw_adb_http_connection_is_read_and_closed(monkeypatch):
    import io
    class Socket:
        def __init__(self):
            self.responses=io.BytesIO(b'OKAYOKAYHTTP/1.1 200 OK\r\nContent-Length: 4\r\nConnection: close\r\n\r\npong')
            self.sent=[];self.closed=False
        def settimeout(self,value): pass
        def sendall(self,value): self.sent.append(value)
        def recv(self,n): return self.responses.read(n)
        def makefile(self,*args,**kwargs): return self.responses
        def close(self): self.closed=True
    sock=Socket()
    monkeypatch.setattr(obs.socket,'create_connection',lambda address,timeout:sock)
    assert obs._request('emulator-5554','ping')==b'pong'
    assert sock.sent[0].endswith(b'host:transport:emulator-5554')
    assert sock.sent[1].endswith(b'tcp:9008')
    assert sock.sent[2].startswith(b'GET /ping HTTP/1.1\r\n')
    assert sock.closed


def test_single_raw_failure_screenshot_is_validated(monkeypatch,tmp_path):
    import io
    from PIL import Image
    from farm import adb
    data=io.BytesIO();Image.new('RGB',(20,30),'green').save(data,format='PNG')
    calls=[]
    def capture(serial,command,timeout): calls.append(command);return data.getvalue()
    monkeypatch.setattr(adb,'exec_out',capture)
    path=tmp_path/'99_failure.jpg'
    obs.capture_failure('emulator-5554',path)
    assert calls==[['screencap','-p']]
    with Image.open(path) as image: assert image.format=='JPEG' and image.size==(20,30)


def test_invalid_raw_screenshot_produces_no_file_or_retry(monkeypatch,tmp_path):
    from farm import adb
    calls=[]
    def capture(*args,**kwargs): calls.append(1);return b'not png'
    monkeypatch.setattr(adb,'exec_out',capture)
    path=tmp_path/'99_failure.jpg'
    with pytest.raises(Exception): obs.capture_failure('emulator-5554',path)
    assert calls==[1] and not path.exists()


def wire_socket(response):
    import io
    class Socket:
        def __init__(self):
            self.responses=io.BytesIO(b'OKAYOKAY'+response)
            self.sent=[];self.closed=False
        def settimeout(self,value): pass
        def sendall(self,value): self.sent.append(value)
        def recv(self,n): return self.responses.read(n)
        def makefile(self,*args,**kwargs): return self.responses
        def close(self): self.closed=True
    return Socket()


def test_raw_rpc_has_only_fixed_active_root_method(monkeypatch):
    response=b'{"id":1,"result":"ok"}'
    sock=wire_socket(b'HTTP/1.1 200 OK\r\nContent-Length: '+str(len(response)).encode()+b'\r\n\r\n'+response)
    addresses=[]
    def connect(address,timeout): addresses.append((address,timeout));return sock
    monkeypatch.setattr(obs.socket,'create_connection',connect)
    assert obs._request('emulator-5554','hierarchy')==response
    assert addresses==[(('127.0.0.1',5037),10)]
    assert sock.sent[0]==b'001chost:transport:emulator-5554'
    assert sock.sent[1]==b'0008tcp:9008'
    assert sock.sent[2].startswith(b'POST /jsonrpc/0 HTTP/1.1\r\n')
    assert json.loads(sock.sent[3])=={'jsonrpc':'2.0','id':1,'method':'dumpWindowHierarchy','params':[False,50,True]}
    assert sock.closed


@pytest.mark.parametrize('status,body,operation', [
    (500,b'error','ping'),(200,b'pong'*10,'ping'),(200,b'x'*20,'hierarchy'),
])
def test_raw_http_error_or_oversize_closes_without_retry(monkeypatch,status,body,operation):
    wire=(f'HTTP/1.1 {status} Status\r\nContent-Length: {len(body)}\r\n\r\n'.encode()+body)
    sock=wire_socket(wire);calls=[]
    def connect(*args,**kwargs):calls.append(1);return sock
    monkeypatch.setattr(obs.socket,'create_connection',connect)
    monkeypatch.setattr(obs,'MAX_RESPONSE',8)
    with pytest.raises(obs.ObservationUnavailable):obs._request('emulator-5554',operation)
    assert calls==[1] and sock.closed
