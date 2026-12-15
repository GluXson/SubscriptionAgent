"""Starting the interface (NiceGUI): a native window (pywebview) or a browser."""

from __future__ import annotations

import asyncio
import importlib.util
import platform
import socket
import traceback
from typing import Awaitable, Callable

from nicegui import app, background_tasks, ui

from core.paths import paths
from core.settings import UISettings
from core.storage import wipe_cache, wipe_user_data
from core.tracing import log_event
from tools.hooks import progress
from ui.chat import Chat

Pipeline = Callable[[Chat], Awaitable[None]]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def use_native_window(mode: str) -> bool:
    if mode == "browser":
        return False
    available = importlib.util.find_spec("webview") is not None
    return available or mode == "native"


def _menu() -> dict[str, Callable]:
    def clear_cache():
        wipe_cache()
        ui.notify("Cache cleared.")

    async def delete_data():
        with ui.dialog() as dialog, ui.card():
            ui.label("Delete all stored data (subscriptions, invoices, sessions) and the cache?")
            with ui.row():
                ui.button("Delete", color="red", on_click=lambda: dialog.submit(True))
                ui.button("Cancel", on_click=lambda: dialog.submit(False)).props("flat")
        if await dialog:
            wipe_user_data()
            ui.navigate.reload()

    return {
        "Start from scratch": ui.navigate.reload,
        "Clear cache": clear_cache,
        "Delete my data": delete_data,
    }


def run_app(pipeline: Pipeline, *, title: str, settings: UISettings, browser: bool = False,
            open_browser: bool = True, port: int | None = None,
            on_ready: Callable[[Chat], None] | None = None, on_shutdown: Callable[[], None] | None = None) -> None:
    native = False if browser else use_native_window(settings.window)

    async def run_pipeline(chat: Chat) -> None:
        progress.set_listener(chat.on_progress)
        try:
            with chat.stream:
                await pipeline(chat)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log_event("pipeline_error", error=repr(error), traceback=traceback.format_exc())
            chat.error(f"An error occurred: {error}. Details were saved in the logs/ directory.")
            with chat.stream:
                ui.button("Start from scratch", icon="restart_alt", on_click=ui.navigate.reload) \
                    .props("outline no-caps color=green")

    def root() -> None:
        chat = Chat(title, _menu())
        if on_ready:
            on_ready(chat)
        task = background_tasks.create(run_pipeline(chat), name="pipeline")
        ui.context.client.on_delete(task.cancel)

    static = paths.root / "ui" / "static"
    app.add_static_files("/static", static)

    if not native and settings.idle_shutdown_s > 0:
        async def shutdown_when_idle() -> None:
            await asyncio.sleep(settings.idle_shutdown_s)
            from nicegui import Client

            if not any(c.has_socket_connection for c in Client.instances.values()):
                app.shutdown()

        app.on_disconnect(lambda: background_tasks.create(shutdown_when_idle(), name="idle-shutdown"))

    def mark_ready() -> None:
        """The launcher waits for this file to close the "Starting…" window."""
        try:
            (paths.runtime / "ready.flag").write_text("ok")
        except OSError:
            pass

    app.on_connect(mark_ready)
    if on_shutdown:
        app.on_shutdown(on_shutdown)

    ui.run(
        root,
        title=title,
        native=native,
        window_size=(settings.width, settings.height) if native else None,
        host="127.0.0.1",
        port=port or _free_port(),
        reload=False,
        show=open_browser and not native,
        language="pl",
        favicon=static / ("favicon.ico" if platform.system() == "Windows" else "favicon.png"),
        show_welcome_message=False,
        dark=True,
    )
