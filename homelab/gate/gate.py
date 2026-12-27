"""Forward proxy: the only way out of the runner container. Public internet only.

Every destination is resolved here and refused unless all its addresses are
public, so agents cannot reach this server, the LAN or the tailnet.
"""
import asyncio, ipaddress, socket
from urllib.parse import urlsplit

PORTS = {80, 443}


async def public_addr(host, port):
    if port not in PORTS:
        raise PermissionError(f"port {port} not allowed")
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addrs = [i[4][0] for i in infos]
    for a in addrs:
        ip = ipaddress.ip_address(a.split("%")[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not ip.is_global or ip.is_multicast:
            raise PermissionError(f"{host} is not a public address")
    v4 = [a for a in addrs if ":" not in a]
    return (v4 or addrs)[0]


async def pump(r, w):
    try:
        while data := await r.read(65536):
            w.write(data)
            await w.drain()
        if w.can_write_eof():
            w.write_eof()
    except (OSError, RuntimeError):
        w.close()


async def handle(r, w):
    up = None
    try:
        head = await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), 30)
        line, _, rest = head.partition(b"\r\n")
        method, target, version = line.decode("latin1").split(" ", 2)
        if method == "CONNECT":
            host, _, port = target.rpartition(":")
            host, port = host.strip("[]"), int(port)
        else:
            u = urlsplit(target)
            if u.scheme != "http" or not u.hostname:
                raise PermissionError("unsupported request")
            host, port = u.hostname, u.port or 80
        addr = await public_addr(host, port)
        ur, up = await asyncio.wait_for(asyncio.open_connection(addr, port), 30)
        if method == "CONNECT":
            w.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            await w.drain()
        else:
            # One request per connection, so a reused one can't switch host.
            path = (u.path or "/") + (f"?{u.query}" if u.query else "")
            hdrs = [h for h in rest.split(b"\r\n") if h and not h.lower().startswith(
                (b"proxy-", b"connection:", b"keep-alive:"))]
            up.write(f"{method} {path} {version}\r\n".encode("latin1")
                     + b"\r\n".join(hdrs + [b"Connection: close"]) + b"\r\n\r\n")
        await asyncio.gather(pump(r, up), pump(ur, w))
    except Exception as e:
        code = b"403 Forbidden" if isinstance(e, PermissionError) else b"502 Bad Gateway"
        print(f"refused: {type(e).__name__}: {e}")
        try:
            w.write(b"HTTP/1.1 " + code + b"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            await w.drain()
        except OSError:
            pass
    finally:
        for x in (w, up):
            if x:
                x.close()


async def main():
    s = await asyncio.start_server(handle, "0.0.0.0", 3128)
    async with s:
        await s.serve_forever()

asyncio.run(main())
