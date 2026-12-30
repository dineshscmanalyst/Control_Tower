"""Local Control Tower pilot. Run beside Siddiq/index.html with Python 3.10+.
Install: python -m pip install fastapi uvicorn
Start: python uniware.py   |   Browse: http://127.0.0.1:8765
Use a company-approved API account. Never log request URLs, headers or bodies.
"""
import getpass
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler
from urllib.error import HTTPError
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
import uvicorn

IST = timezone(timedelta(hours=5, minutes=30))
TOKEN = '/oauth/token'
SEARCH = '/services/rest/v1/oms/saleOrder/search'
PORT = 8765


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Uniware:
    def __init__(self, tenant, user, password):
        if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', tenant):
            raise ValueError('Enter only the tenant prefix, without https or dots.')
        if not user or not password:
            raise ValueError('API login required.')
        self.base = 'https://' + tenant + '.unicommerce.com'
        self.login = {'username': user, 'password': password}
        self.opener = build_opener(ProxyHandler({}), NoRedirect())
        self.access = self.refresh = None
        self.expiry = self.limit = 0
        self.lock = Lock()
        self.next_check = 0
        self.last = {}
        self.state = 'Waiting for first check'

    def call(self, path, headers, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = Request(self.base + path, data=data,
                      headers={'Content-Type': 'application/json', **headers})
        with self.opener.open(req, timeout=12) as response:
            return json.load(response)

    def token(self, force=False):
        now = time.monotonic()
        if not force and self.access and now < self.expiry:
            return self.access
        renew = bool(self.refresh and now < self.limit)
        params = {'client_id': 'my-trusted-client',
                  'grant_type': 'refresh_token' if renew else 'password'}
        if renew:
            params['refresh_token'] = self.refresh
        try:
            result = self.call(TOKEN + '?' + urlencode(params), {} if renew else self.login)
        except HTTPError as exc:
            if renew and exc.code in (400, 401):
                self.refresh = None
                return self.token(True)
            raise
        ttl = int(result['expires_in'])
        access = result['access_token']
        if not isinstance(access, str) or not access or ttl <= 0:
            raise ValueError()
        if not renew:
            self.limit = now + 30 * 86400
        self.refresh = result.get('refresh_token') or (self.refresh if renew else None)
        self.access = access
        self.expiry = now + ttl - min(120, ttl / 5)
        return access

    def count(self, now):
        def utc(t):
            return t.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
        body = {'dateType':'CREATED', 'fromDate':utc(now.replace(hour=0, minute=0, second=0, microsecond=0)),
                'toDate':utc(now), 'searchOptions':{'displayStart':0,'displayLength':1,'getCount':True}}
        token = self.token()
        try:
            data = self.call(SEARCH, {'Authorization':'bearer ' + token}, body)
        except HTTPError as exc:
            if exc.code != 401:
                raise
            data = self.call(SEARCH, {'Authorization':'bearer ' + self.token(True)}, body)
        n = data.get('totalRecords')
        if data.get('successful') is not True or data.get('warnings') or type(n) is not int or n < 0:
            raise ValueError()
        return n

    def snapshot(self):
        with self.lock:
            if time.monotonic() >= self.next_check:
                delay = 60
                now = datetime.now(IST)
                try:
                    n = self.count(now)
                    self.last = {'orders':n,'asOf':now.strftime('%d %b %Y, %H:%M:%S IST')}
                    self.state = 'Connected'
                except HTTPError as exc:
                    self.state = 'Uniware HTTP ' + str(exc.code)
                    if exc.code in (400,401,403,429):
                        delay = 900
                except Exception:
                    self.state = 'Network or response error'
                self.next_check = time.monotonic() + delay
            return dict(self.last, state=self.state)


PANEL = """
<section style="background:#102442;color:white;padding:20px 24px;border-radius:16px;margin-bottom:24px">
<div style="color:#8ce5d1;font-weight:700">UNICOMMERCE &nbsp; / &nbsp; READ ONLY</div>
<h2 style="margin:12px 0;font-size:22px;letter-spacing:0">Orders created since midnight IST</h2>
<div id="ucStatus" role="status">Checking connection…</div>
<div style="margin-top:12px;font-size:13px;color:#cddbea">All accessible channels and statuses. Only this panel uses Uniware. The cards below use separate demo or imported data.</div>
</section>
<script>
(async function checkUniware(){
 const status=document.getElementById('ucStatus');
 try{
  const r=await fetch('/api/uniware/orders',{cache:'no-store'});
  if(!r.ok)throw Error();
  const d=await r.json();
  const label=d.state==='Connected'?'Connected':d.state+' • Stale snapshot';
  status.textContent=Number.isInteger(d.orders)
    ? label+' · '+d.orders.toLocaleString('en-IN')+' orders · '+d.asOf
    : d.state+' · No verified count available';
 }catch{status.textContent='Local API unavailable · No verified count available'}
 finally{setTimeout(checkUniware,10000)}
})();
</script>
"""


def create_app(client):
    page = Path(__file__).with_name('index.html').read_text(encoding='utf-8')
    heading = '<h1>Combined overview</h1>'
    if page.count(heading) != 1:
        raise ValueError('Expected Control_Tower Siddiq index.html beside uniware.py')
    page = page.replace(heading, heading + PANEL)
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1'])
    headers = {'Cache-Control':'no-store','X-Frame-Options':'DENY',
               'Cross-Origin-Resource-Policy':'same-origin'}
    @app.get('/')
    def dashboard():
        return HTMLResponse(page, headers=headers)

    @app.get('/api/uniware/orders')
    def orders():
        return JSONResponse(client.snapshot(), headers=headers)
    return app


if __name__ == '__main__':
    tenant = input('Uniware tenant prefix only: ').strip().lower()
    user = input('Approved API username: ').strip()
    password = getpass.getpass('API password (hidden): ')
    uvicorn.run(create_app(Uniware(tenant,user,password)),host='127.0.0.1',port=PORT,access_log=False)
