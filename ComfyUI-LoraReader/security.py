"""Apply to both Comfy route mounts, including other optional slices."""

from ipaddress import ip_address
from urllib.parse import urlsplit


def loopback(value):
    try:
        return ip_address(value).is_loopback
    except ValueError:
        return value == "localhost"


def guard(headers, host, scheme, remote, listen, local):
    origin = headers.get("Origin")
    if headers.get("Sec-Fetch-Site", "").lower() == "cross-site" or (
        origin is not None and origin != f"{scheme}://{host}"
    ):
        raise PermissionError("禁止跨站访问")
    if local and not (
        loopback(remote)
        and loopback(urlsplit("//" + host).hostname)
        and all(loopback(v.strip()) for v in listen.split(","))
        and not any(k in headers for k in ("Forwarded", "X-Forwarded-For", "X-Real-IP"))
    ):
        raise PermissionError(
            "仅本机回环监听与访问可连接 Reader 或访问本机图片，请使用便携配方"
        )


def install(app, listen):
    from aiohttp import web

    @web.middleware
    async def protect(request, handler):
        path = request.path.removeprefix("/api")
        if path.startswith("/lorareader/v1/"):
            action = path.removeprefix("/lorareader/v1/")
            local = (
                "X-Reader-Session" in request.headers
                or "X-Library-Id" in request.headers
                or action.startswith(("reader/", "collect/", "gallery/thumb", "proof/"))
            )
            try:
                guard(
                    request.headers,
                    request.host,
                    request.scheme,
                    request.remote,
                    listen,
                    local,
                )
            except (PermissionError, ValueError) as exc:
                return web.json_response({"error": str(exc)}, status=403)
        return await handler(request)

    app.middlewares.insert(0, protect)
