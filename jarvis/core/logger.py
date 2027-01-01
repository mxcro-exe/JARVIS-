"""Logging setup: rotating file log plus optional console output."""
from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler

_CONFIGURED: set[str] = set()


def get_logger(
    name: str = "jarvis",
    log_dir: str | None = None,
    level: str = "INFO",
    console: bool = True,
) -> logging.Logger:
    logger = logging.getLogger(name)
    if name in _CONFIGURED:
        if log_dir:
            target = os.path.abspath(os.path.join(log_dir, "jarvis.log"))
            has_same = any(
                isinstance(h, logging.FileHandler) and os.path.abspath(getattr(h, "baseFilename", "")) == target
                for h in logger.handlers
            )
            if has_same:
                return logger
            close_logger(name)
        else:
            return logger
    logger.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    logger.propagate = False
    formatter = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s | %(message)s")

    if log_dir:
        os.makedirs(log_dir, exist_ok=True)
        file_handler = RotatingFileHandler(
            os.path.join(log_dir, "jarvis.log"), maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    if console:
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        logger.addHandler(stream_handler)

    _CONFIGURED.add(name)
    return logger


def close_logger(name: str = "jarvis") -> None:
    """Close and detach file handlers so logs can rotate/clean up without Windows file locks."""
    logger = logging.getLogger(name)
    for handler in list(logger.handlers):
        if isinstance(handler, logging.FileHandler):
            logger.removeHandler(handler)
            try:
                handler.flush()
                handler.close()
            except Exception:
                pass
    _CONFIGURED.discard(name)
