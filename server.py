"""Inert migration endpoint for the retired browser terminal.

No HTTP framework, shell, model, event subscriber or configuration is initialized.
An externally launched ASGI host may serve this tombstone, but cannot execute work.
"""
import sys

MESSAGE = "The NeuroShell browser terminal is retired. Use the local terminal instead."
_BODY = b'{"error":"retired_capability","message":"The NeuroShell browser terminal is retired. Use the local terminal instead."}'


async def app(scope, receive, send):
    """Refuse every former HTTP/WebSocket route without consulting credentials."""
    kind = scope.get("type")
    if kind == "http":
        await send({"type": "http.response.start", "status": 410, "headers": [
            (b"content-type", b"application/json; charset=utf-8"),
            (b"content-length", str(len(_BODY)).encode("ascii")),
            (b"cache-control", b"no-store"),
            (b"x-content-type-options", b"nosniff"),
        ]})
        await send({"type": "http.response.body", "body": _BODY})
    elif kind == "websocket":
        await send({"type": "websocket.close", "code": 1008, "reason": MESSAGE})
    elif kind == "lifespan":
        while True:
            message = await receive()
            if message["type"] == "lifespan.startup":
                await send({"type": "lifespan.startup.complete"})
            elif message["type"] == "lifespan.shutdown":
                await send({"type": "lifespan.shutdown.complete"})
                return
            else:
                raise ValueError("Unsupported ASGI lifespan message")
    else:
        raise ValueError("Unsupported ASGI scope")


def main():
    print(MESSAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
