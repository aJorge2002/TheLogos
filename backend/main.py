"""Server entry point: ``uv run python -m backend.main``."""

from __future__ import annotations

import logging

import uvicorn

from backend.app import create_app
from backend.config import AppConfig, load_dotenv
from backend.nous.base import LOCAL_HOSTS


def main() -> None:
    load_dotenv()
    config = AppConfig.from_env()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if config.host not in LOCAL_HOSTS:
        logging.getLogger("logos").warning(
            "LOGOS_HOST=%s exposes The Logos beyond this computer. It has no authentication.",
            config.host,
        )
    uvicorn.run(create_app(config), host=config.host, port=config.port, log_level="info")


if __name__ == "__main__":
    main()
