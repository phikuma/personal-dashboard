import asyncio
import logging
from contextlib import suppress

from app.runner.main import main

logging.basicConfig(level=logging.INFO)
# systemd stops the runner with SIGINT; main() cleans up, so exit without a traceback.
with suppress(KeyboardInterrupt):
    asyncio.run(main())
