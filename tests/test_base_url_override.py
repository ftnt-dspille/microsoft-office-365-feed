"""The API base URL override: empty keeps the real feed host, a URL sends every call to a stub server."""

import importlib
import importlib.util
import json
import logging
import re
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

PACKAGE_DIR = Path(__file__).resolve().parent.parent
ALIAS = 'connector_under_test'


def _install_sdk_stub():
    if 'connectors.core.connector' in sys.modules:
        return

    class ConnectorError(Exception):
        pass

    class Connector:
        def __init__(self, *args, **kwargs):
            pass

    module = types.ModuleType('connectors.core.connector')
    module.Connector = Connector
    module.ConnectorError = ConnectorError
    module.get_logger = logging.getLogger
    for name in ('connectors', 'connectors.core'):
        sys.modules.setdefault(name, types.ModuleType(name))
    sys.modules['connectors.core.connector'] = module



@pytest.fixture(scope='session')
def package():
    """The connector package imported under a fixed name (its folder name has dashes)."""
    _install_sdk_stub()  # here, not at import: the other test modules install their own stand-in first
    spec = importlib.util.spec_from_file_location(
        ALIAS, PACKAGE_DIR / '__init__.py' if (PACKAGE_DIR / '__init__.py').exists() else PACKAGE_DIR / 'connector.py',
        submodule_search_locations=[str(PACKAGE_DIR)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[ALIAS] = module
    spec.loader.exec_module(module)
    return module


class StubServer:
    """Records every request; routes are (method, path regex) -> (status, json body)."""

    def __init__(self):
        self.requests = []
        self.routes = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _serve(self):
                length = int(self.headers.get('Content-Length') or 0)
                body = self.rfile.read(length).decode() if length else ''
                outer.requests.append({'method': self.command, 'path': self.path.split('?')[0], 'query': self.path,
                                       'headers': dict(self.headers), 'body': body})
                for method, pattern, status, payload in outer.routes:
                    if method == self.command and re.fullmatch(pattern, self.path.split('?')[0]):
                        data = json.dumps(payload).encode()
                        self.send_response(status)
                        self.send_header('Content-Type', 'application/json')
                        self.send_header('Content-Length', str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                        return
                self.send_response(404)
                self.send_header('Content-Length', '0')
                self.end_headers()

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _serve

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = 'http://127.0.0.1:%d' % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def route(self, method, pattern, payload, status=200):
        self.routes.append((method, pattern, status, payload))

    def paths(self):
        return [(r['method'], r['path']) for r in self.requests]

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def stub():
    server = StubServer()
    server.route('POST', r'.*/oauth2/v2\.0/token', {'access_token': 'stub-token', 'expires_in': 3600, 'token_type': 'Bearer'})
    yield server
    server.close()


def _ops(package):
    return importlib.import_module(package.__name__ + '.operations')


def test_defaults_unchanged_without_override_field(package):
    ops = _ops(package)
    for config in (None, {}, {'regions': 'Worldwide'}, {'api_base_url': ''}, {'api_base_url': '  '}):
        assert ops.feed_base(config) == 'https://endpoints.office.com'
    url = ops.build_feed_url('endpoints', 'Worldwide', ['All'], 'rid', 'endpoints')
    assert url == 'https://endpoints.office.com/endpoints/Worldwide?ClientRequestId=rid'


def test_operation_reaches_stub_server(package, stub):
    ops = _ops(package)
    stub.route('GET', r'/o365/version/Worldwide', {'instance': 'Worldwide', 'latest': '2026010100'})
    stub.route('GET', r'/o365/endpoints/Worldwide',
               [{'id': 1, 'serviceArea': 'Exchange', 'ips': ['203.0.113.0/24'], 'urls': ['mail.example.com']}])
    config = {'regions': 'Worldwide', 'services': 'All', 'api_base_url': stub.url + '/o365/'}
    result = ops.fetch_indicator(config, {'indicator_type': 'both'})
    assert result['count'] == 2
    assert result['feedURL'].startswith(stub.url + '/o365/endpoints/Worldwide')
    assert ('GET', '/o365/version/Worldwide') in stub.paths()
    assert ops.check_health_ex(config) is True


def test_error_from_stub_surfaces(package, stub):
    ops = _ops(package)
    stub.route('GET', r'/o365/version/Worldwide', {'error': 'down'}, status=503)
    with pytest.raises(Exception, match='HTTP 503'):
        ops.fetch_indicator({'api_base_url': stub.url + '/o365'}, {})


def test_execute_api_request_uses_override(package, stub):
    ops = _ops(package)
    stub.route('GET', r'/o365/version/Worldwide', {'instance': 'Worldwide', 'latest': '1'})
    result = ops.execute_api_request({'api_base_url': stub.url + '/o365'}, {'endpoint': '/version/Worldwide'})
    assert result['status_code'] == 200 and result['body']['latest'] == '1'


@pytest.mark.parametrize('bad', ['ftp://host', 'http://user' + ':pw@host', 'http://host/?a=b', 'not a url', 'http://host/#x'])
def test_malformed_override_rejected(package, bad):
    with pytest.raises(Exception):
        _ops(package).feed_base({'api_base_url': bad})
