# ComfyUI discovers the install directory by its hyphenated name.
# ruff: noqa: N999
"""Single ComfyUI entry point. Optional features own their routes and nodes."""

import asyncio
from importlib import import_module

WEB_DIRECTORY = "./web"
_OPTIONAL_MODULES = (
    "gallery",
    "reader_bridge",
    "recipes_naiba",
    "atelier",
    "proof",
    "compare",
    "collect",
)


async def bind_file(request):
    import folder_paths
    from aiohttp import web

    from .loader import bind

    origin = request.headers.get("Origin")
    if request.headers.get("Sec-Fetch-Site") == "cross-site" or (
        origin and origin != f"{request.scheme}://{request.host}"
    ):
        raise web.HTTPForbidden()
    if request.content_type != "application/json":
        raise web.HTTPUnsupportedMediaType()
    try:
        data = await request.json()
        names = set(folder_paths.get_filename_list("loras"))
        sha = await asyncio.to_thread(
            bind, data["name"], names, data.get("force") is True
        )
        return web.json_response({"sha256": sha})
    except (ValueError, KeyError, TypeError, OSError):
        return web.json_response(
            {"error": "无法核对文件，请检查注册目录和文件名"}, status=400
        )


def register(package, routes):
    for name in _OPTIONAL_MODULES:
        try:
            module = import_module(f"{package}.{name}")
        except ModuleNotFoundError as error:
            if error.name != f"{package}.{name}":
                raise
            continue
        NODE_CLASS_MAPPINGS.update(getattr(module, "NODE_CLASS_MAPPINGS", {}))
        NODE_DISPLAY_NAME_MAPPINGS.update(
            getattr(module, "NODE_DISPLAY_NAME_MAPPINGS", {})
        )
        if routes is not None and hasattr(module, "register_routes"):
            module.register_routes(routes)


NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}
if __package__:
    from .loader import LoraReaderLoader

    NODE_CLASS_MAPPINGS["LoraReaderLoader"] = LoraReaderLoader
    NODE_DISPLAY_NAME_MAPPINGS["LoraReaderLoader"] = "LoraReader Loader"
    try:
        from server import PromptServer
    except ModuleNotFoundError as exc:
        if exc.name != "server":
            raise
        routes = None
    else:
        routes = getattr(getattr(PromptServer, "instance", None), "routes", None)
    if routes is not None:
        routes.post("/lorareader/v1/bind")(bind_file)
    register(__package__, routes)
