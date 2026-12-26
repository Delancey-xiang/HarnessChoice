import concurrent.futures
import socket
import ssl

host = "dashscope.aliyuncs.com"
ctx = ssl.create_default_context()
addresses = sorted({a[4][0] for a in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)})
assert addresses, "API host returned no addresses"

def inspect(ip):
    try:
        with socket.create_connection((ip, 443), timeout=8) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as tls:
                cert = tls.getpeercert()
                issuer = next((v for r in cert["issuer"] for k, v in r if k == "commonName"), "?")
                tls.sendall(
                    f"HEAD /apps/anthropic/v1/messages HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode()
                )
                status = tls.recv(256).split(b"\r\n", 1)[0].decode()
                print(ip, tls.version(), issuer, "expires", cert["notAfter"], status, flush=True)
                return status.startswith("HTTP/") and " 429 " not in status
    except (OSError, UnicodeError) as exc:
        print(ip, type(exc).__name__, getattr(exc, "verify_message", ""), flush=True)
        return False

with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
    healthy = list(pool.map(inspect, addresses))
if not all(healthy):
    raise SystemExit(1)

