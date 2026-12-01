"""Real local TLS/HTTP smoke with a trusted test certificate and no verification bypass."""
import http.client
import json
from pathlib import Path
import socket
import ssl
import subprocess
from threading import Event,Thread
import time
import pytest
from farm.verification_network import sign,validate_receipt
from tools.diagnostic_probe import ProbeServer,ProbeHandler


@pytest.fixture
def probe_tls(tmp_path):
    cert=tmp_path/'server.pem';key=tmp_path/'server.key';config=tmp_path/'openssl.cnf'
    config.write_text('[req]\nprompt=no\ndistinguished_name=dn\nx509_extensions=v3\n[dn]\nCN=localhost\n[v3]\nsubjectAltName=DNS:localhost\nbasicConstraints=critical,CA:TRUE\nkeyUsage=critical,digitalSignature,keyEncipherment,keyCertSign\nextendedKeyUsage=serverAuth\n')
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-config',str(config),'-keyout',str(key),'-out',str(cert)],check=True,capture_output=True,timeout=10)
    server_context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.minimum_version=ssl.TLSVersion.TLSv1_2
    server_context.load_cert_chain(cert,key)
    client_context=ssl.create_default_context(cafile=str(cert))
    assert client_context.check_hostname and client_context.verify_mode==ssl.CERT_REQUIRED
    return server_context,client_context


def test_stalled_handshake_does_not_block_authenticated_https_probe(probe_tls):
    server_context,client_context=probe_tls
    handshake_started=Event()
    class RecordingTLS:
        def wrap_socket(self,*args,**kwargs):
            handshake_started.set()
            return server_context.wrap_socket(*args,**kwargs)
    server=ProbeServer(('127.0.0.1',0),ProbeHandler)
    server.tls_context=RecordingTLS();server.secret=b'probe-test-key-only'*2
    worker=Thread(target=server.serve_forever,daemon=True);worker.start()
    stalled=socket.create_connection(server.server_address,timeout=2)
    connection=None
    try:
        assert handshake_started.wait(2),'server never accepted the stalled connection'
        # The first client deliberately sends no ClientHello. The second must
        # complete before the stalled client's eight-second handshake deadline.
        connection=http.client.HTTPSConnection('localhost',server.server_address[1],timeout=2,context=client_context)
        now=int(time.time());session='smoke-'+str(time.monotonic_ns());nonce='c'*43
        token=sign({'kind':'request','session_id':session,'nonce':nonce,'iat':now,'exp':now+60},server.secret)
        connection.request('POST','/probe',body=json.dumps({'token':token}),headers={'Content-Type':'application/json'})
        response=connection.getresponse();body=json.loads(response.read())
        assert response.status==200
        receipt=validate_receipt(body['receipt'],server.secret,session,nonce,now,now+60)
        assert receipt['ip']=='127.0.0.1'
        assert receipt['tls_version'] in {'TLSv1.2','TLSv1.3'}
        assert receipt['cipher']
        connection.close()
        connection=http.client.HTTPSConnection('localhost',server.server_address[1],timeout=2,context=client_context)
        connection.request('POST','/probe',body=json.dumps({'token':token}),headers={'Content-Type':'application/json'})
        response=connection.getresponse()
        assert response.status==409
        assert json.loads(response.read())=={'error':'already_used'}
    finally:
        if connection:connection.close()
        stalled.close();server.shutdown();server.server_close();worker.join(timeout=3)
