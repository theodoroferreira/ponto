"""Run the engine: python -m ponto"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
from pathlib import Path

from .app import Engine, LoadedConfig
from .audio import AudioSource, parec_argv
from .camera import open_camera
from .config import Config, ConfigError, load_config, load_resume, resume_file
from .face import FaceEstimator, resolve_model_path
from .llm import LLM, LLM_CLASSES, RouterLLM
from .server import SocketServer
from .store import active_keys, load_assistants
from .tracker import Tracker
from .transcribe import GeminiTranscriber

log = logging.getLogger("ponto")


def runtime_dir() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")


def config_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "ponto" / "config.toml"


def gaze_path() -> Path:
    return config_path().parent / "gaze.json"


async def serve(engine_factory) -> None:
    run_dir = runtime_dir()
    (run_dir / "ponto").mkdir(mode=0o700, exist_ok=True)
    server: SocketServer | None = None

    async def send(msg: dict) -> None:
        if server is not None:
            await server.broadcast(msg)

    engine: Engine = engine_factory(send)

    async def on_connect(reply) -> None:
        await reply(engine.state())

    server = SocketServer(
        run_dir / "ponto.sock",
        engine.handle,
        on_connect=on_connect,
        on_clients=engine.clients_changed,
    )
    await server.start()
    log.info("listening on %s", run_dir / "ponto.sock")

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    worker = asyncio.create_task(engine.run())
    try:
        await stop.wait()
    finally:
        await engine.close()
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        await server.close()
        log.info("stopped")


def _make_loader(cfg_path: Path):
    conf_dir = cfg_path.parent
    clients: dict[str, tuple[str, LLM]] = {}  # provider -> (key, client)
    last_key: str | None = None
    last_t_sig: tuple | None = None
    last_transcriber: GeminiTranscriber | None = None

    def load() -> LoadedConfig:
        nonlocal last_key, last_t_sig, last_transcriber
        assistants = load_assistants(conf_dir)
        cfg = load_config(cfg_path, assistants={a.id for a in assistants})
        rpath = resume_file(cfg, conf_dir)
        resume = load_resume(rpath)
        keys = active_keys(conf_dir)

        for provider in list(clients):
            if keys.get(provider) != clients[provider][0]:
                del clients[provider]
        for provider, secret in keys.items():
            if provider not in clients:
                clients[provider] = (secret, LLM_CLASSES[provider](secret))
        llm = RouterLLM({p: client for p, (_, client) in clients.items()}) if clients else None

        key = keys.get("gemini")
        t_sig = (cfg.transcribe_model, cfg.transcribe_path, cfg.silence_ms)
        if not key:
            transcriber = None
        elif key == last_key and t_sig == last_t_sig and last_transcriber is not None:
            transcriber = last_transcriber
        else:
            transcriber = GeminiTranscriber(key, cfg)

        last_key = key
        last_t_sig = t_sig
        last_transcriber = transcriber
        cam_name = cfg.camera
        return LoadedConfig(
            cfg=cfg,
            key=key,
            resume=resume,
            assistants=assistants,
            llm=llm,
            transcriber=transcriber,
            open_camera=lambda name=cam_name: open_camera(name),
        )

    return load


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    cfg_path = config_path()
    loader = _make_loader(cfg_path)
    try:
        initial = loader()
    except ConfigError as exc:
        log.error("%s", exc)
        return 2
    if initial.resume:
        rpath = resume_file(initial.cfg, cfg_path.parent)
        log.info("résumé loaded from %s (%d chars)", rpath, len(initial.resume))
    if initial.llm is None:
        log.warning("starting without API key; configure one in Ponto Settings")
    elif not initial.key:
        log.warning("no Gemini key: answers work, listening does not")

    def factory(send):
        def tracker(on_change):
            return Tracker(
                initial.open_camera or (lambda: open_camera(initial.cfg.camera)),
                lambda: FaceEstimator(resolve_model_path()),
                gaze_path(),
                send,
                on_change,
            )

        return Engine(
            initial.cfg,
            initial.llm,
            initial.transcriber,
            lambda device: AudioSource(parec_argv(device)),
            send,
            resume=initial.resume,
            tracker_factory=tracker,
            assistants=initial.assistants,
            loader=loader,
            key=initial.key,
            screenshot_dir=runtime_dir() / "ponto",
        )

    asyncio.run(serve(factory))
    return 0


if __name__ == "__main__":
    sys.exit(main())
