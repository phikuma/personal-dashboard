"""Bridge stdio to the shared Codex app-server: `python -m app.runner.codex_bridge SOCKET`.

The SDK only talks newline-delimited JSON over a child's stdio; the app-server daemon serves
JSON-RPC as WebSocket text frames on a unix socket. One line is one frame, both ways.
"""

import asyncio
import sys

from websockets.asyncio.client import unix_connect


async def bridge(path, stdin=None, stdout=None):
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader(limit=2**26)
    await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), stdin)
    async with unix_connect(path, "ws://localhost/", max_size=None) as ws:

        async def upstream():
            while line := await reader.readline():
                if line.strip():
                    await ws.send(line.decode().rstrip("\n"))
            await ws.close()

        sending = asyncio.create_task(upstream())
        try:
            async for message in ws:
                text = message if isinstance(message, str) else message.decode()
                stdout.write(text + "\n")
                stdout.flush()
        finally:
            sending.cancel()


if __name__ == "__main__":
    asyncio.run(bridge(sys.argv[1]))
