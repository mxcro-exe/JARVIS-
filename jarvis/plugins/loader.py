"""Plugin loader: every .py file in the plugins folder is imported and its
`@tool`-decorated functions become available to the LLM and the UI."""
from __future__ import annotations

import importlib.util
import logging
import os
from typing import Any

from ..tools.registry import Registry


def load_plugins(registry: Registry, plugins_dir: str, logger: logging.Logger | None = None) -> list[str]:
    logger = logger or logging.getLogger("jarvis.plugins")
    loaded: list[str] = []
    if not os.path.isdir(plugins_dir):
        return loaded
    for file_name in sorted(os.listdir(plugins_dir)):
        if not file_name.endswith(".py") or file_name.startswith("_"):
            continue
        path = os.path.join(plugins_dir, file_name)
        module_name = f"jarvis_plugins.{file_name[:-3]}"
        try:
            spec = importlib.util.spec_from_file_location(module_name, path)
            if spec is None or spec.loader is None:
                logger.warning("Cannot load plugin %s", path)
                continue
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        except Exception:
            logger.exception("Failed to load plugin %s", file_name)
            continue
        added = registry.register_pending()
        setup = getattr(module, "setup", None)
        if callable(setup):
            try:
                setup(registry)
            except Exception:
                logger.exception("setup() failed in plugin %s", file_name)
        if added:
            loaded.append(f"{file_name} ({', '.join(added)})")
        else:
            loaded.append(file_name)
        logger.debug("Loaded plugin %s", file_name)
    return loaded
