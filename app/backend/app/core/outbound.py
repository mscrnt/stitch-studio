"""The one way to read something from an address that a person typed in.

Only public addresses on the standard web ports are reached. The address that was
checked is the address that is connected to, at every redirect, so a name that
answers differently the second time gains nothing. No cookies, no credentials, no
proxy settings, and hard limits on size and time.
"""
import asyncio
import ipaddress
import socket
import zlib
from dataclasses import dataclass

import httpx

# Says what this is. Sites that do not want to be read by programs can refuse it.
AGENT = "StitchStudio/1.0 (reads one page on request)"
REDIRECTS = 5
SECONDS = 12
LONGEST_URL = 2000
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_tls = None


class OutboundError(Exception):
    """code: invalid_url, not_allowed, unavailable, too_large or wrong_type."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class Answer:
    url: str
    status: int
    type: str = ""
    charset: str | None = None
    body: bytes = b""


def web_address(text) -> httpx.URL:
    """A web address without credentials. Nothing is looked up."""
    try:
        if not isinstance(text, str) or len(text) > LONGEST_URL:
            raise ValueError
        url = httpx.URL(text.strip())
        if url.scheme not in ("http", "https") or not url.host or url.userinfo:
            raise ValueError
    except (ValueError, httpx.InvalidURL):
        raise OutboundError("invalid_url", "This is not a web address") from None
    return url


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if ip.version == 6:
        inner = ip.ipv4_mapped or ip.sixtofour or (ipaddress.ip_address(int(ip) & 0xFFFFFFFF) if ip in _NAT64 else None)
        if inner:
            return is_public(str(inner))
    return ip.is_global and not ip.is_multicast


def resolve(host: str, port: int) -> list[str]:
    return list(dict.fromkeys(info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)))


async def _destination(url: httpx.URL) -> list[str]:
    if url.port not in (None, 80, 443):
        raise OutboundError("not_allowed", "This address is not allowed")
    host = url.raw_host.decode("ascii").strip("[]")
    try:
        addresses = await asyncio.to_thread(resolve, host, url.port or (443 if url.scheme == "https" else 80))
    except (OSError, UnicodeError):
        raise OutboundError("unavailable", "This address was not found") from None
    # One private address among them is enough to refuse: which one is used is not left to chance.
    if not addresses or not all(is_public(address) for address in addresses):
        raise OutboundError("not_allowed", "This address is not allowed")
    return addresses


async def _read(response: httpx.Response, limit: int) -> bytes:
    encoding = response.headers.get("content-encoding", "identity").strip().lower()
    if encoding not in ("identity", "", "gzip"):
        raise OutboundError("wrong_type", "The answer is packed in an unknown way")
    unpack = zlib.decompressobj(31) if encoding == "gzip" else None
    body = bytearray()
    async for chunk in response.aiter_raw():
        body += unpack.decompress(chunk, limit + 1 - len(body)) if unpack else chunk
        if len(body) > limit:
            raise OutboundError("too_large", "The answer is too large")
    return bytes(body)


async def _ask(url: httpx.URL, address: str, types: tuple[str, ...], limit: int | dict[str, int]) -> Answer | httpx.URL:
    global _tls
    if _tls is None:
        _tls = httpx.create_ssl_context()
    host = url.raw_host.decode("ascii")
    pinned = url.copy_with(host=f"[{address}]" if ":" in address else address, fragment=None)
    async with httpx.AsyncClient(verify=_tls, trust_env=False, timeout=httpx.Timeout(6, connect=4)) as client:
        # The certificate is still checked against the name, not against the number.
        async with client.stream("GET", pinned, extensions={"sni_hostname": host}, headers={
                "Host": host, "User-Agent": AGENT, "Accept": ", ".join(types), "Accept-Encoding": "identity",
                "Accept-Language": "en, *;q=0.5"}) as response:
            if response.has_redirect_location:
                return url.join(response.headers["location"])
            if response.status_code != 200:
                return Answer(str(url), response.status_code)
            kind = response.headers.get("content-type", "").partition(";")[0].strip().lower()
            if kind not in types:
                raise OutboundError("wrong_type", "The answer is of an unexpected type")
            return Answer(str(url), 200, kind, response.charset_encoding, await _read(response, limit[kind] if isinstance(limit, dict) else limit))


async def fetch(address: str, types: tuple[str, ...], limit: int | dict[str, int], seconds: float | None = None) -> Answer:
    """Reads one address, or raises OutboundError. An answer other than 200 has no body.
    limit is the most bytes to read, or one such number for each type."""
    url = web_address(address)
    try:
        async with asyncio.timeout(seconds or SECONDS):
            for _ in range(REDIRECTS + 1):
                places = await _destination(url)
                for place in places[:3]:
                    try:
                        answer = await _ask(url, place, types, limit)
                        break
                    except httpx.ConnectError:
                        if place == places[:3][-1]:
                            raise
                if isinstance(answer, Answer):
                    return answer
                following = web_address(str(answer))
                if url.scheme == "https" and following.scheme == "http":
                    raise OutboundError("not_allowed", "The page leads to an unprotected address")
                url = following
    except TimeoutError:
        raise OutboundError("unavailable", "The page took too long to answer") from None
    except (httpx.HTTPError, httpx.InvalidURL, zlib.error):
        raise OutboundError("unavailable", "The page could not be read") from None
    raise OutboundError("unavailable", "The page keeps sending its visitors on")
