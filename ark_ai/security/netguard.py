"""Protección SSRF para las herramientas web.

Antes de conectar a una URL se resuelve el nombre y se comprueba que TODAS las
IP sean públicas. Luego se conecta a esa IP ya validada (así no se puede cambiar
la respuesta DNS entre la comprobación y la conexión).
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit

ALLOWED_PORTS = {80, 443, 8080, 8443}


class BlockedAddress(Exception):
    """La dirección no es pública o no está permitida."""


def check_url(url: str, allowed_ports: set[int] | None = ALLOWED_PORTS) -> tuple[str, str, int]:
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError as e:
        raise BlockedAddress("URL mal formada.") from e
    if u.scheme not in ("http", "https"):
        raise BlockedAddress("Solo se permiten direcciones http y https.")
    if u.username or u.password:
        raise BlockedAddress("No se permiten usuario/contraseña dentro de la URL.")
    if not u.hostname:
        raise BlockedAddress("La URL no tiene dominio.")
    port = port or (443 if u.scheme == "https" else 80)
    if allowed_ports is not None and port not in allowed_ports:
        raise BlockedAddress(f"Puerto {port} no permitido.")
    return u.scheme, u.hostname, port


def resolve_public(host: str, port: int) -> str:
    """Devuelve una IP pública para `host` o lanza BlockedAddress."""
    try:
        addrs = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror as e:
            raise BlockedAddress(f"No se pudo resolver {host}.") from e
        addrs = [ipaddress.ip_address(i[4][0].split("%")[0]) for i in infos]
    if not addrs:
        raise BlockedAddress(f"No se pudo resolver {host}.")
    for a in addrs:
        if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped:
            a = a.ipv4_mapped
        if not a.is_global:
            raise BlockedAddress("Esa dirección apunta a la red local o privada y está bloqueada.")
    return str(addrs[0])
