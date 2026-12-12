"""Control the Ponto GNOME Shell extension and systemd user engine.

Stdlib only so the GTK4 settings app can call it safely from worker threads
without extra dependencies or GLib main-loop thread-affinity issues.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

EXTENSION_UUID = "ponto@local"
SERVICE_NAME = "ponto.service"

_C_ENV_KEYS = ("LC_ALL", "LANG")


@dataclass(frozen=True)
class CmdResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""


Runner = Callable[[Sequence[str]], CmdResult]


def _default_run(argv: Sequence[str], *, timeout: float = 10.0) -> CmdResult:
    env = os.environ.copy()
    env["LC_ALL"] = "C.UTF-8"
    env["LANG"] = "C.UTF-8"
    try:
        proc = subprocess.run(
            list(argv),
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
        return CmdResult(proc.returncode, proc.stdout, proc.stderr)
    except (OSError, subprocess.SubprocessError) as exc:
        return CmdResult(127, "", str(exc))


def default_extension_dirs() -> tuple[Path, ...]:
    data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return (
        data_home / "gnome-shell/extensions" / EXTENSION_UUID,
        Path("/usr/local/share/gnome-shell/extensions") / EXTENSION_UUID,
        Path("/usr/share/gnome-shell/extensions") / EXTENSION_UUID,
    )


def find_installed_extension(dirs: Sequence[Path] | None = None) -> Path | None:
    for d in dirs if dirs is not None else default_extension_dirs():
        if (Path(d) / "metadata.json").is_file():
            return Path(d)
    return None


def parse_extension_info(output: str) -> tuple[bool, str]:
    """Parse `LC_ALL=C.UTF-8 gnome-extensions info ponto@local` output."""
    enabled: bool | None = None
    state = ""
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("Enabled:"):
            val = stripped.split(":", 1)[1].strip().lower()
            enabled = val in ("yes", "true", "1")
        elif stripped.startswith("State:"):
            state = stripped.split(":", 1)[1].strip().upper()
    if enabled is None:
        enabled = state in ("ACTIVE", "ENABLED")
    return enabled, state


def _parse_gsettings_strv(raw: str) -> list[str]:
    return re.findall(r"'([^']+)'", raw)


def _format_gsettings_strv(items: Sequence[str]) -> str:
    if not items:
        return "@as []"
    escaped = ", ".join(f"'{item}'" for item in items)
    return f"[{escaped}]"


def read_shell_extension_prefs(run: Runner = _default_run) -> tuple[bool, bool]:
    """Return (uuid_in_enabled_list, disable_user_extensions)."""
    en_res = run(["gsettings", "get", "org.gnome.shell", "enabled-extensions"])
    in_enabled = en_res.returncode == 0 and EXTENSION_UUID in _parse_gsettings_strv(en_res.stdout)
    dis_res = run(["gsettings", "get", "org.gnome.shell", "disable-user-extensions"])
    user_disabled = dis_res.returncode == 0 and dis_res.stdout.strip().lower() == "true"
    return in_enabled, user_disabled


def set_shell_enabled_extension(enable: bool, run: Runner = _default_run) -> bool:
    """Queue or unqueue ponto@local in GNOME Shell GSettings (for pre-relogin activation)."""
    en_res = run(["gsettings", "get", "org.gnome.shell", "enabled-extensions"])
    if en_res.returncode != 0:
        return False
    enabled_list = _parse_gsettings_strv(en_res.stdout)
    changed = False
    if enable and EXTENSION_UUID not in enabled_list:
        enabled_list.append(EXTENSION_UUID)
        changed = True
    elif not enable and EXTENSION_UUID in enabled_list:
        enabled_list = [x for x in enabled_list if x != EXTENSION_UUID]
        changed = True
    if changed:
        set_res = run(
            [
                "gsettings",
                "set",
                "org.gnome.shell",
                "enabled-extensions",
                _format_gsettings_strv(enabled_list),
            ]
        )
        if set_res.returncode != 0:
            return False

    if enable:
        dis_res = run(["gsettings", "get", "org.gnome.shell", "disabled-extensions"])
        if dis_res.returncode == 0:
            disabled_list = _parse_gsettings_strv(dis_res.stdout)
            if EXTENSION_UUID in disabled_list:
                disabled_list = [x for x in disabled_list if x != EXTENSION_UUID]
                run(
                    [
                        "gsettings",
                        "set",
                        "org.gnome.shell",
                        "disabled-extensions",
                        _format_gsettings_strv(disabled_list),
                    ]
                )
    return True


@dataclass(frozen=True)
class PontoStatus:
    ext_installed: bool
    ext_known: bool
    ext_enabled: bool
    ext_state: str
    service_active: bool
    service_enabled: bool
    user_extensions_disabled: bool = False

    @property
    def needs_relogin(self) -> bool:
        return self.ext_installed and not self.ext_known

    @property
    def ext_error(self) -> bool:
        return self.ext_state in ("ERROR", "OUT_OF_DATE")

    @property
    def is_on(self) -> bool:
        return self.ext_enabled


def query_status(
    *,
    run: Runner = _default_run,
    extension_dirs: Sequence[Path] | None = None,
) -> PontoStatus:
    ext_installed = find_installed_extension(extension_dirs) is not None
    info = run(["gnome-extensions", "info", EXTENSION_UUID])
    in_enabled, user_disabled = read_shell_extension_prefs(run)

    if info.returncode == 0:
        ext_known = True
        ext_enabled, ext_state = parse_extension_info(info.stdout)
    else:
        ext_known = False
        ext_enabled = in_enabled
        ext_state = ""

    act = run(["systemctl", "--user", "is-active", SERVICE_NAME])
    service_active = act.returncode == 0 and act.stdout.strip() == "active"

    ena = run(["systemctl", "--user", "is-enabled", SERVICE_NAME])
    service_enabled = ena.stdout.strip() in (
        "enabled",
        "enabled-runtime",
        "static",
        "linked",
        "linked-runtime",
    )

    return PontoStatus(
        ext_installed=ext_installed,
        ext_known=ext_known,
        ext_enabled=ext_enabled,
        ext_state=ext_state,
        service_active=service_active,
        service_enabled=service_enabled,
        user_extensions_disabled=user_disabled,
    )


def _start_service(run: Runner) -> bool:
    res = run(["systemctl", "--user", "enable", "--now", SERVICE_NAME])
    if res.returncode == 0:
        return True
    return run(["systemctl", "--user", "start", SERVICE_NAME]).returncode == 0


def _stop_service(run: Runner) -> bool:
    res = run(["systemctl", "--user", "disable", "--now", SERVICE_NAME])
    if res.returncode == 0:
        return True
    return run(["systemctl", "--user", "stop", SERVICE_NAME]).returncode == 0


def set_ponto_enabled(
    enabled: bool,
    *,
    run: Runner = _default_run,
    extension_dirs: Sequence[Path] | None = None,
) -> tuple[bool, str]:
    """Turn the Ponto GNOME extension and user engine service on or off."""
    status = query_status(run=run, extension_dirs=extension_dirs)

    if enabled:
        if not status.ext_installed and not status.ext_known:
            _start_service(run)
            return False, "Extensão ponto@local não instalada"

        svc_ok = _start_service(run)

        if status.ext_known:
            ext_res = run(["gnome-extensions", "enable", EXTENSION_UUID])
            if ext_res.returncode != 0:
                return False, "Não foi possível ativar a extensão no GNOME"
            if status.user_extensions_disabled:
                return True, "Ligado — ative extensões de usuário no GNOME"
            if not svc_ok:
                return False, "Painel ligado, mas o motor não iniciou"
            return True, "Ponto ligado"

        # Installed on disk, waiting for the user's GNOME Shell session to reload.
        queued = set_shell_enabled_extension(True, run=run)
        if not queued:
            return False, "Não foi possível agendar a ativação da extensão"
        return True, "Ativação agendada — faça logout e login uma vez"

    # Turning off
    ext_ok = True
    if status.ext_known:
        ext_ok = run(["gnome-extensions", "disable", EXTENSION_UUID]).returncode == 0
    elif status.ext_installed:
        ext_ok = set_shell_enabled_extension(False, run=run)

    svc_ok = _stop_service(run)
    if not ext_ok and not svc_ok:
        return False, "Não foi possível desligar o Ponto"
    if not ext_ok:
        return False, "Motor parado, mas não foi possível desligar a extensão"
    return True, "Ponto desligado"


def restart_engine(*, run: Runner = _default_run) -> tuple[bool, str]:
    res = run(["systemctl", "--user", "restart", SERVICE_NAME])
    if res.returncode == 0:
        return True, "Motor reiniciado"
    return False, "Não foi possível reiniciar o serviço"
