import asyncio
import logging

from app.runner.main import main

logging.basicConfig(level=logging.INFO)
asyncio.run(main())
