"""Run the API locally on Windows: psycopg's async mode needs the selector event loop, which
`uvicorn` on Windows doesn't use by default. Production (Linux, Docker) runs plain uvicorn.

    .venv/Scripts/python dev/serve.py            # http://127.0.0.1:8000
"""

import asyncio
import os
import sys

import uvicorn

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


async def main() -> None:
    config = uvicorn.Config("app.main:app", host="127.0.0.1", port=int(os.environ.get("PORT", "8000")), log_level="info", loop="none")
    await uvicorn.Server(config).serve()


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
