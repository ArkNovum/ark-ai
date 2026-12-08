"""Descarga segura de páginas web para las herramientas (anti-SSRF)."""
from __future__ import annotations

import http.client
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urljoin

from ark_ai.net.transport import NetError, _force_close, sync_request
from ark_ai.security.netguard import ALLOWED_PORTS, BlockedAddress, check_url, resolve_public

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) ARK-AI/1.0"


class FetchError(Exception):
    pass


@dataclass
class FetchResult:
    url: str
    status: int
    content_type: str
    body: bytes
    truncated: bool

    def text(self) -> str:
        charset = "utf-8"
        if "charset=" in self.content_type:
            charset = self.content_type.split("charset=")[-1].split(";")[0].strip() or "utf-8"
        try:
            return self.body.decode(charset, "replace")
        except LookupError:
            return self.body.decode("utf-8", "replace")


def safe_fetch(
    url: str,
    *,
    method: str = "GET",
    headers: dict | None = None,
    data: bytes | None = None,
    max_bytes: int = 1_500_000,
    timeout: float = 15.0,
    max_redirects: int = 5,
    resolver: Callable[[str, int], str] = resolve_public,
    allowed_ports: set[int] | None = ALLOWED_PORTS,
) -> FetchResult:
    hdrs = {"User-Agent": USER_AGENT, "Accept": "text/html,text/plain,application/json;q=0.9,*/*;q=0.5"}
    hdrs.update(headers or {})
    current = url
    for _ in range(max_redirects + 1):
        try:
            _, host, port = check_url(current, allowed_ports)
            ip = resolver(host, port)  # IP validada: nos conectamos a ELLA
        except BlockedAddress as e:
            raise FetchError(str(e)) from e
        try:
            conn, resp = sync_request(method, current, hdrs, data, timeout, ip=ip)
        except NetError as e:
            raise FetchError(f"No se pudo conectar: {e}") from e
        try:
            if resp.status in (301, 302, 303, 307, 308):
                location = resp.getheader("Location")
                if not location:
                    raise FetchError("Redirección sin destino.")
                current = urljoin(current, location)
                if resp.status in (301, 302, 303):
                    method, data = "GET", None
                continue
            body = resp.read(max_bytes + 1)
            return FetchResult(
                url=current,
                status=resp.status,
                content_type=resp.getheader("Content-Type", ""),
                body=body[:max_bytes],
                truncated=len(body) > max_bytes,
            )
        except (OSError, http.client.HTTPException) as e:
            raise FetchError(f"Error leyendo la respuesta: {e}") from e
        finally:
            _force_close(conn)
    raise FetchError("Demasiadas redirecciones.")
