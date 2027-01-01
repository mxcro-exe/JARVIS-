"""App wiring: builds the full JARVIS runtime from a config."""
from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass
from typing import Any

from .actionlog import ActionLog
from .config import Config
from .context import ToolContext
from .db import Database
from .events import EventBus
from .logger import close_logger, get_logger
from .permissions import AutoDenyConfirmer, CliConfirmer, Confirmer, PermissionManager


@dataclass
class App:
    config: Config
    db: Database
    logger: logging.Logger
    bus: EventBus
    actionlog: ActionLog
    permissions: PermissionManager
    registry: Any
    memory: Any
    llm: Any
    agent: Any
    context: ToolContext

    def close(self) -> None:
        self.stop_background_services()
        tracker = self.context.extras.get("processes")
        if tracker is not None:
            try:
                tracker.cleanup_all()
            except Exception:
                self.logger.debug("Process cleanup failed", exc_info=True)
        self.db.close()
        close_logger("jarvis")

    def check_permissions(self, *, request_os_prompts: bool = True, probe_camera: bool = False, emit_alert: bool = True) -> dict[str, Any]:
        from .os_permissions import run_startup_permission_check

        return run_startup_permission_check(
            self,
            request_os_prompts=request_os_prompts,
            probe_camera=probe_camera,
            emit_alert=emit_alert,
        )

    def start_background_services(self) -> None:
        import threading

        for key in ("connectivity", "scheduler", "monitor", "email_monitor"):
            svc = self.context.extras.get(key)
            if svc and hasattr(svc, "start"):
                svc.start()
        android_mgr = self.context.extras.get("android")
        if android_mgr and self.config.get("android.enabled", True):
            android_mgr.start_monitor()
        if self.config.get("comms.telegram.enabled", False):
            bridge = self.context.extras.get("telegram_bridge")
            if bridge:
                bridge.start()
        threading.Thread(
            target=lambda: self.check_permissions(request_os_prompts=True, probe_camera=False, emit_alert=True),
            name="jarvis-perm-check",
            daemon=True,
        ).start()

    def stop_background_services(self) -> None:
        for key in ("connectivity", "scheduler", "monitor", "email_monitor", "gesture", "telegram_bridge"):
            svc = self.context.extras.get(key)
            if svc and hasattr(svc, "stop"):
                try:
                    svc.stop()
                except Exception:
                    pass
        android_mgr = self.context.extras.get("android")
        if android_mgr:
            try:
                android_mgr.stop_monitor()
            except Exception:
                pass

    def status(self) -> dict:
        return {
            "data_dir": self.config.data_dir,
            "db": self.config.db_path,
            "tools": len(self.registry.names()),
            "model": self.llm.model,
            "mock_mode": self.config.get("brain.dry_run", False),
            "session_allowed": self.permissions.session_allowed(),
        }


def _default_confirmer() -> Confirmer:
    try:
        interactive = sys.stdin.isatty()
    except Exception:
        interactive = False
    return CliConfirmer() if interactive else AutoDenyConfirmer()


def build_app(
    config_path: str | None = None,
    data_dir: str | None = None,
    mock: bool = False,
    confirmer: Confirmer | None = None,
    overrides: dict[str, Any] | None = None,
    with_plugins: bool = True,
) -> App:
    config = Config(path=config_path, data_dir=data_dir, overrides=overrides)
    if mock:
        config.set("brain.dry_run", True)

    logger = get_logger(
        "jarvis",
        log_dir=config.log_dir,
        level=str(config.get("logging.level", "INFO")),
        console=bool(config.get("logging.console", True)),
    )
    db = Database(config.db_path)
    bus = EventBus()
    actionlog = ActionLog(db, bus=bus, logger=logging.getLogger("jarvis.actionlog"))
    permissions = PermissionManager(config, confirmer or _default_confirmer(), logger=logging.getLogger("jarvis.permissions"))
    memory = None  # assigned after brain import

    from ..brain.connectivity import ConnectivityMonitor
    from ..brain.llm import build_llm
    from ..brain.memory import MemoryStore
    from ..brain.agent import Agent
    from ..core.macros import MacroManager
    from ..core.process import get_global_process_tracker
    from ..core.scheduler import SchedulerService
    from ..core.secrets import SecretsVault
    from ..tools import registry as tool_registry
    from ..tools.android.adb_client import AdbConnectionManager
    from ..tools.gesture_controller import GestureController
    from ..tools.monitor_tools import MonitorService

    memory = MemoryStore(db)
    connectivity = ConnectivityMonitor(bus=bus)
    secrets = SecretsVault()
    scheduler = SchedulerService(db, bus, config)
    monitor = MonitorService(db, bus, config)
    gesture = GestureController(config, bus=bus)
    android_mgr = AdbConnectionManager(config, db, bus=bus)

    registry = tool_registry.Registry()

    from ..tools import (  # noqa: F401  (imports register the tools)
        app_tools,
        comms_tools,
        daily_tools,
        desktop_tools,
        file_tools,
        gesture_tools,
        info_tools,
        macro_tools,
        media_tools,
        memory_tools,
        monitor_tools,
        planner_tools,
        system_tools,
        web_tools,
    )
    from ..tools.android import android_tools  # noqa: F401

    registry.register_pending()
    logger.info("Registered %d built-in tools", len(registry.names()))

    context = ToolContext(
        config=config,
        db=db,
        actionlog=actionlog,
        permissions=permissions,
        memory=memory,
        bus=bus,
    )
    macros = MacroManager(db, registry=registry, context=context)
    context.extras.update({
        "registry": registry,
        "connectivity": connectivity,
        "secrets": secrets,
        "scheduler": scheduler,
        "monitor": monitor,
        "macros": macros,
        "gesture": gesture,
        "android": android_mgr,
        "processes": get_global_process_tracker(),
    })

    llm = build_llm(config, mock=mock, secrets=secrets, connectivity=connectivity)
    if not mock and hasattr(llm, "is_available"):
        kind = getattr(llm, "backend_kind", "ollama")
        if kind == "cloud":
            logger.info("Active AI brain: Cloud (%s)", getattr(llm, "badge_text", llm.model))
        elif not llm.is_available():
            logger.warning(
                "No Cloud API key configured and Ollama is not reachable at localhost:11434. "
                "Add a free Gemini/Groq API key in Log & Settings or start 'ollama serve'."
            )
        elif hasattr(llm, "list_models"):
            models = llm.list_models()
            want = str(config.get("brain.model", "qwen2.5:1.5b"))
            if models and not any(want in m or m == want for m in models):
                logger.warning(
                    "Ollama is running, but configured model '%s' is not pulled (available: %s). "
                    "Run 'ollama pull %s' or add a free Gemini/Groq key in Log & Settings.",
                    want,
                    ", ".join(models) if models else "none",
                    want,
                )

    agent = Agent(llm=llm, registry=registry, memory=memory, config=config, context=context)
    app = App(
        config=config,
        db=db,
        logger=logger,
        bus=bus,
        actionlog=actionlog,
        permissions=permissions,
        registry=registry,
        memory=memory,
        llm=llm,
        agent=agent,
        context=context,
    )
    context.extras["telegram_bridge"] = comms_tools.TelegramRemoteBridge(app)
    context.extras["email_monitor"] = comms_tools.EmailMonitor(app)

    if with_plugins and config.get("plugins.enabled", True):
        from ..plugins.loader import load_plugins

        plugins_dir = config.expand(config.get("plugins.dir", "plugins"))
        if not os.path.isdir(plugins_dir) and getattr(sys, "_MEIPASS", None):
            bundled = os.path.join(sys._MEIPASS, "plugins")
            if os.path.isdir(bundled):
                plugins_dir = bundled
        if os.path.isdir(plugins_dir):
            loaded = load_plugins(registry, plugins_dir, logger=logging.getLogger("jarvis.plugins"))
            if loaded:
                logger.info("Loaded plugins: %s", ", ".join(loaded))
        else:
            logger.debug("No plugins directory at %s", plugins_dir)

    return app
