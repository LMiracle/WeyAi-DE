"""TLS passthrough for an internal-only Docker network. No TLS termination."""
import asyncio
import os
import ipaddress
import ssl

ALLOWED = {'api.weytoken.com', 'kb.weytoken.com'}


async def hello(reader):
    # Only use SNI to select from fixed public upstreams. No key or trust changes.
    names = []
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.sni_callback = lambda sock, host, context: names.append(host) or ssl.ALERT_DESCRIPTION_ACCESS_DENIED
    buf = ssl.MemoryBIO()
    tls = ctx.wrap_bio(buf, ssl.MemoryBIO(), server_side=True)
    data = bytearray()
    while not names and len(data) < 65536:
        part = await reader.read(8192)
        if not part:
            raise ValueError('EOF')
        data.extend(part)
        buf.write(part)
        try:
            tls.do_handshake()
        except ssl.SSLWantReadError:
            continue
        except ssl.SSLError:
            break
    if not names or names[0] not in ALLOWED:
        raise ValueError('not allowed')
    return names[0], bytes(data)


async def pump(src, dst):
    while data := await asyncio.wait_for(src.read(65536), 360):
        dst.write(data)
        await dst.drain()


async def connection(client, downstream):
    upstream = None
    tasks = []
    try:
        if downstream.get_extra_info('sockname')[1] == 443:
            host, data = await asyncio.wait_for(hello(client), 10)
            # Docker resolves the internal network aliases to this relay itself.
            # Connect to independently resolved origins; client TLS still checks SNI.
            target = ipaddress.ip_address(os.environ[{'api.weytoken.com':'API_IP','kb.weytoken.com':'KB_IP'}[host]])
            if not target.is_global:
                raise ValueError('invalid public upstream')
            host, port = str(target), 443
        else:
            host, port, data = os.environ['CONTROL_IP'], 8443, b''
        remote, upstream = await asyncio.wait_for(asyncio.open_connection(host, port), 12)
        upstream.write(data)
        tasks = [asyncio.create_task(pump(client, upstream)), asyncio.create_task(pump(remote, downstream))]
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except (OSError, TimeoutError, ValueError):
        pass
    finally:
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        downstream.close()
        if upstream:
            upstream.close()


async def main():
    listeners = [await asyncio.start_server(connection, '0.0.0.0', port) for port in (443, 8443)]
    await asyncio.gather(*(s.serve_forever() for s in listeners))


if __name__ == '__main__':
    asyncio.run(main())
