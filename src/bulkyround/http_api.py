import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import logging
import os
from secrets import compare_digest
from urllib.parse import urlsplit

from .desk import principal
from .domain import ROUTE
from .primitives import Problem, decode, record, stable


LIMIT = 512 * 1024
LOG = logging.getLogger(__name__)


def authorized(header, *, write=False):
    if not header:
        if write:
            raise Problem('OPERATOR_TOKEN_REQUIRED', status=401)
        return principal('reader','anonymous')
    kind, _, value = header.partition(' ')
    if kind == 'Bearer' and value.isascii():
        for role in ('operator','reviewer','reader'):
            token = os.environ.get(f'SERVICE_{role.upper()}_TOKEN')
            if token and token.isascii() and compare_digest(value,token):
                if write and role != 'operator':
                    raise Problem('OPERATOR_ROLE_REQUIRED', status=403)
                return principal(role,'http-'+role)
    raise Problem('INVALID_BEARER_TOKEN', status=401)


READS = (ROUTE,ROUTE+'/batch')
WRITES = ('/api/import','/api/publish','/api/rollback','/api/signals')


def dispatch(desk, method, path, data=None, authorization=None):
    if method=='GET':
        match path:
            case '/healthz':
                return 200,desk.health()
            case '/api/state':
                authorized(authorization,write=True)
                return 200,desk.inspect()
            case '/routes':
                return 200,{'reads':['GET /healthz','GET /routes','GET /api/state',*['POST '+route for route in READS]],
                            'operator':['POST '+route for route in WRITES]}
    elif method == 'POST':
        if path in READS:
            principal = authorized(authorization)
            use = desk.lookup if path == ROUTE else desk.lookup_many
            return 200,use(record(data,'body'),principal)
        actions = (desk.stage,desk.release,desk.restore,desk.update)
        if path in WRITES:
            authorized(authorization,write=True)
            return 200,actions[WRITES.index(path)](record(data,'body'))
    if path in (*READS,*WRITES,'/healthz','/api/state','/routes'):
        raise Problem('METHOD_NOT_ALLOWED',status=405)
    raise Problem('ROUTE_NOT_FOUND',status=404)


def read_body(stream, headers):
    if headers.get('Transfer-Encoding') is not None or headers.get_content_type()!='application/json':
        raise Problem('APPLICATION_JSON_REQUIRED',status=415)
    values = headers.get_all('Content-Length',[])
    if len(values)!=1 or re.fullmatch('[0-9]{1,8}',values[0]) is None:
        raise Problem('VALID_CONTENT_LENGTH_REQUIRED',status=411)
    total = int(values[0])
    if not 0 < total <= LIMIT:
        raise Problem('PAYLOAD_TOO_LARGE_OR_EMPTY',status=413)
    content = stream.read(total)
    if len(content) < total:
        raise Problem('INCOMPLETE_REQUEST')
    return decode(content)


def request_handler(desk):
    class Serving(BaseHTTPRequestHandler):
        timeout = 8

        def do_GET(self):
            self.send_json(lambda:None)

        def do_POST(self):
            self.send_json(lambda:read_body(self.rfile,self.headers))

        def send_json(self,get_payload):
            try:
                uri = urlsplit(self.path).path
                response_code,response = dispatch(desk,self.command,uri,get_payload(),self.headers.get('Authorization'))
            except Problem as invalid:
                response_code,response = invalid.status,invalid.response()
            except TimeoutError:
                response_code,response = 408,{'error':'REQUEST_TIMED_OUT'}
            except Exception:
                LOG.exception('failed to complete the request')
                response_code,response = 500,{'error':'INTERNAL_ERROR'}
            raw = stable(response).encode()
            self.send_response(response_code)
            self.send_header('Content-Length',str(len(raw)))
            self.send_header('Cache-Control','no-store')
            self.send_header('Content-Type','application/json; charset=utf-8')
            self.end_headers()
            self.wfile.write(raw)
    return Serving


def server(desk,host,port):
    with ThreadingHTTPServer((host,port),request_handler(desk)) as http:
        print(stable({'listening':str(host),'port':http.server_port,'healthz':'/healthz'}),flush=True)
        http.serve_forever()
