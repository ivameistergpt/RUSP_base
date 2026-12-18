"""Bounded public HTTPS client. No cookies, files, redirects or persistent trust changes."""
from hashlib import sha256
from http.client import HTTPException
import json
import re
import ssl
import time
from urllib.error import URLError
from urllib.request import build_opener, HTTPSHandler, HTTPRedirectHandler, Request

FUND = "https://protect.gost.ru"
REGISTER = "https://xn--e1ahdbdflckekkc.xn--p1ai"
API = REGISTER + "/api/visary/PublicNtdRequirement/"
ROOT_URL = "https://gu-st.ru/content/lending/russian_trusted_root_ca_pem.crt"
FINGERPRINT = "d26d2d0231b7c39f92cc738512ba54103519e4405d68b5bd703e9788ca8ecf31"

FAILURES = (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError,
            HTTPException, OverflowError, RecursionError)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("Источник изменил адрес. Проверьте переход вручную")


def registry_context(pem):
    der = ssl.PEM_cert_to_DER_cert(pem.strip())
    if pem.count("BEGIN CERTIFICATE") != 1 or sha256(der).hexdigest() != FINGERPRINT:
        raise ValueError("Не совпал отпечаток корневого сертификата реестра")
    return ssl.create_default_context(cadata=ssl.DER_cert_to_PEM_cert(der))


def reason(exc):
    if isinstance(exc, URLError) and isinstance(exc.reason, ssl.SSLCertVerificationError):
        return "ошибка проверки сертификата"
    if hasattr(exc, "code"):
        return "HTTP " + str(exc.code)
    if type(exc) is ValueError and re.match("[А-ЯЁ]", str(exc)):
        return str(exc)[:165]
    return "источник недоступен или изменил формат (" + type(exc).__name__ + ")"


class Client:
    def __init__(self, *, system_only=False):
        self.default = build_opener(NoRedirect())
        self.registry = self.default
        self.system_only = system_only
        self.trust = "system"
        self.started = time.monotonic()
        self.requests = 0

    def _raw(self, opener, url, body=None, limit=8_000_000):
        if not (url.startswith(FUND + "/") or url.startswith(API) or url == ROOT_URL):
            raise ValueError("Неподдерживаемый источник")
        if body is not None and not url.startswith(API + "Search?"):
            raise ValueError("Отправка данных разрешена только для поиска в реестре")
        remaining = 120 - (time.monotonic() - self.started)
        if self.requests >= 36 or remaining < 1:
            raise ValueError("Лимит запросов или времени. Обзор частичный")
        if self.requests:
            time.sleep(.28)
        self.requests += 1
        data = json.dumps(body).encode() if body is not None else None
        headers = {"User-Agent": "RUSP_base/0.7 public lookup", "Accept-Encoding": "identity"}
        if data:
            headers["Content-Type"] = "application/json"
        with opener.open(Request(url, data=data, headers=headers), timeout=min(20, remaining)) as r:
            if r.status != 200 or r.geturl() != url:
                raise ValueError("Непредвиденный ответ сайта")
            raw = r.read(limit + 1)
            if len(raw) > limit or (r.getheader("Content-Length") and
                                    int(r.getheader("Content-Length")) != len(raw)):
                raise ValueError("Ответ слишком большой или неполный")
            return raw

    def html(self, path):
        return self._raw(self.default, FUND + path).decode("utf-8-sig")

    def api(self, path, body=None):
        try:
            raw = self._raw(self.registry, API + path, body)
        except URLError as exc:
            if (self.system_only or self.registry is not self.default or
                    not isinstance(exc.reason, ssl.SSLCertVerificationError)):
                raise
            pem = self._raw(self.default, ROOT_URL, limit=16384).decode("ascii")
            ctx = registry_context(pem)
            self.registry = build_opener(NoRedirect(), HTTPSHandler(context=ctx))
            self.trust = "pinned_registry_only"
            raw = self._raw(self.registry, API + path, body)
        obj = json.loads(raw)
        if not isinstance(obj, dict):
            raise ValueError("Неверная структура ответа реестра")
        return obj
