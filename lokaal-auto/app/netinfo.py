from __future__ import annotations

import socket


def lan_urls(port: int) -> list[str]:
    found: list[str] = []
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip.startswith("127."):
                continue
            url = f"http://{ip}:{port}"
            if url not in found:
                found.append(url)
    except OSError:
        pass
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("1.1.1.1", 80))
        ip = probe.getsockname()[0]
        probe.close()
        url = f"http://{ip}:{port}"
        if not ip.startswith("127.") and url not in found:
            found.insert(0, url)
    except OSError:
        pass
    return found


def is_local(host: str | None) -> bool:
    if not host:
        return False
    return host in {"127.0.0.1", "::1", "localhost", "testclient"}
