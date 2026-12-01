"""Server entry point: ``uv run python -m backend.main``."""

from __future__ import annotations

import logging

import uvicorn

from backend.app import create_app
from backend.config import AppConfig, load_dotenv
from backend.nous.base import LOCAL_HOSTS
from backend.phone import lan_addresses


def main() -> None:
    load_dotenv()
    config = AppConfig.from_env()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log = logging.getLogger("logos")
    host = config.host
    if config.phone_access:
        host = "0.0.0.0"  # also the home network; other devices need the passcode (backend/phone.py)
        for address in lan_addresses():
            log.info("Phone access on: open http://%s:%d on a phone on the same Wi-Fi", address, config.port)
    elif config.host not in LOCAL_HOSTS:
        log.warning("LOGOS_HOST=%s exposes The Logos beyond this computer. It has no authentication.", config.host)
    uvicorn.run(create_app(config), host=host, port=config.port, log_level="info")


if __name__ == "__main__":
    main()
