"""Platform-independent library, path and launch handling."""
from __future__ import annotations

import json
from .i18n import tr
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

TITLE = "BitVeyra OS"
VERSION = "0.5.12"


@dataclass(frozen=True)
class Platform:
    id: str
    label: str
    short: str
    subtitle: str
    extensions: tuple[str, ...]
    cores: tuple[str, ...] = ()
    color: tuple[int, int, int] = (90, 160, 255)


PLATFORMS = (
    Platform("native", "Свои игры", "LINUX", "Игры для Linux / ARM", (".py", ".sh"), color=(50, 222, 189)),
    Platform("nes", "NES / Dendy", "NES", "8-битная классика", (".nes", ".fds", ".unf", ".unif", ".zip"), ("nestopia", "fceumm"), (255, 104, 120)),
    Platform("snes", "Super Nintendo", "SNES", "16-битные игры", (".sfc", ".smc", ".zip"), ("snes9x", "snes9x2005_plus", "snes9x2005", "bsnes_mercury_performance"), (184, 141, 255)),
    Platform("sega", "Sega Mega Drive", "MD", "Genesis / Mega Drive", (".md", ".gen", ".smd", ".bin", ".zip"), ("genesis_plus_gx", "picodrive"), (71, 168, 255)),
    Platform("gb", "Game Boy / Color", "GB", "Портативная классика", (".gb", ".gbc", ".zip"), ("gambatte", "mgba"), (163, 211, 100)),
    Platform("gba", "Game Boy Advance", "GBA", "32-битные портативные игры", (".gba", ".zip"), ("mgba", "gpsp"), (255, 184, 95)),
    Platform("psx", "PlayStation 1", "PS1", "Игры на CD", (".cue", ".chd", ".pbp", ".m3u", ".iso", ".img", ".bin"), ("pcsx_rearmed",), (249, 146, 97)),
    Platform("dos", "MS-DOS", "DOS", "Классические PC-игры", (".exe", ".com", ".bat", ".conf", ".zip"), ("dosbox_pure",), (82, 205, 244)),
)

BY_ID = {s.id: s for s in PLATFORMS}


@dataclass(frozen=True)
class Game:
    platform: Platform
    path: Path
    name: str
    builtin: bool = False


def data_root() -> Path:
    return Path(os.environ.get("BITVEYRA_DATA", str(Path.home() / "BitVeyra"))).expanduser().resolve()


def initialize(root: Path) -> None:
    for folder in ("games", "covers", "cores", "bios", "saves", "states", "logs", "config"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    for p in PLATFORMS:
        (root / "games" / p.id).mkdir(exist_ok=True)
        (root / "covers" / p.id).mkdir(exist_ok=True)
    cfg = root / "config" / "retroarch.cfg"
    if not cfg.exists():
        def q(path):
            return str(path).replace("\\", "\\\\").replace('"', '\\"')
        pairs = {
            "system_directory": q(root / "bios"),
            "savefile_directory": q(root / "saves"),
            "savestate_directory": q(root / "states"),
            "libretro_directory": q(root / "cores"),
            "video_fullscreen": "true",
            "video_windowed_fullscreen": "true",
            "video_vsync": "true",
            "video_driver": "gl",
            "menu_driver": "rgui",
            "input_autodetect_enable": "true",
            "input_menu_toggle_gamepad_combo": "4",
            "input_enable_hotkey": "nul",
            "input_exit_emulator": "escape",
            "config_save_on_exit": "true",
        }
        cfg.write_text("".join(f'{k} = "{v}"\n' for k, v in pairs.items()), encoding="utf-8")
    config = root / "config" / "launcher.json"
    if not config.exists():
        config.write_text(json.dumps({"confirm_button": 0, "back_button": 1, "horizontal_axis": 0,
                                         "vertical_axis": 1}, indent=2) + "\n", encoding="utf-8")


def paths_in(directory: Path) -> Iterable[Path]:
    if not directory.is_dir():
        return []
    return (p for p in directory.rglob("*")
            if p.is_file() and not p.is_symlink() and not any(x.startswith(".") for x in p.relative_to(directory).parts))


def scan(root: Path, builtin: Path | None = None) -> dict[str, list[Game]]:
    results: dict[str, list[Game]] = {}
    for platform in PLATFORMS:
        directory = root / "games" / platform.id
        files = [p for p in paths_in(directory) if p.suffix.lower() in platform.extensions]
        if platform.id == "psx":
            # Prefer cue sheets/playlists over their referenced image tracks.
            referenced: set[Path] = set()
            for listing in files:
                try:
                    if listing.suffix.lower() == ".cue":
                        import re
                        for line in listing.read_text(encoding="utf-8-sig", errors="replace").splitlines():
                            match = re.match(r'^\s*FILE\s+(?:"([^"]+)"|(\S+))\s+', line, re.I)
                            if match:
                                referenced.add((listing.parent / (match.group(1) or match.group(2))).resolve())
                    elif listing.suffix.lower() == ".m3u":
                        for line in listing.read_text(encoding="utf-8-sig", errors="replace").splitlines():
                            if line.strip() and not line.lstrip().startswith("#"):
                                referenced.add((listing.parent / line.strip()).resolve())
                except OSError:
                    pass
            files = [p for p in files if p.resolve() not in referenced]
        games = [Game(platform, p, p.stem.replace("_", " ")) for p in sorted(files, key=lambda x: str(x).casefold())]
        if platform.id == "native" and builtin is not None and builtin.is_file():
            games.insert(0, Game(platform, builtin, "Veyra Courier", True))
        results[platform.id] = games
    return results


def find_core(root: Path, names: tuple[str, ...], *, system_only=False) -> Path | None:
    guarded=system_only or os.environ.get("BITVEYRA_GUARDED")=="1"
    dirs = [] if guarded else [root / "cores", Path.home() / ".config/retroarch/cores"]
    dirs.extend([Path("/usr/lib/libretro"), Path("/usr/local/lib/libretro")])
    dirs.extend(Path("/usr/lib").glob("*-linux-gnu*/libretro"))
    for name in names:
        for directory in dirs:
            for filename in (f"{name}_libretro.so", f"libretro-{name}.so"):
                p = directory / filename
                if p.is_file():
                    return p
    return None


def engine(root: Path, platform: Platform) -> str:
    if platform.id == "native":
        return "Linux"
    if shutil.which("retroarch") and (core := find_core(root, platform.cores)):
        return core.name.removesuffix("_libretro.so").replace("_", " ")
    if platform.id == "dos" and shutil.which("dosbox"):
        return "DOSBox"
    return ""


def command_for(root: Path, game: Game) -> list[str]:
    path = game.path.resolve()
    if not path.is_file():
        raise FileNotFoundError(tr("Файл игры не найден: {name}",name=path.name))
    if game.platform.id == "native":
        if path.suffix.lower() == ".py":
            return [sys.executable, str(path)]
        if path.suffix.lower() == ".sh":
            return ["/bin/bash", str(path)]
    core = find_core(root, game.platform.cores)
    retroarch = shutil.which("retroarch")
    if game.platform.id == "dos":
        dosbox = shutil.which("dosbox")
        if path.suffix.lower() == ".conf":
            if dosbox:
                return [dosbox, "-conf", str(path), "-fullscreen"]
            raise RuntimeError(tr("Установите DOSBox для запуска файла .conf."))
        # DOSBox Pure accepts ZIP packages, traditional DOSBox handles loose executables.
        if path.suffix.lower() != ".zip" and dosbox:
            # The executable argument mounts its containing directory automatically.
            return [dosbox, str(path), "-fullscreen", "-exit"]
    if core and retroarch:
        return [retroarch, "--config", str(root / "config" / "retroarch.cfg"),
                "-f", "-L", str(core), str(path)]
    if game.platform.id == "dos" and path.suffix.lower() == ".zip":
        raise RuntimeError(tr("Нужен DOSBox Pure для ZIP или распакуйте игру в games/dos."))
    raise RuntimeError(tr("Нет эмулятора для {platform}. Запустите install-cores.py.",platform=tr(game.platform.label)))


def cover_for(root: Path, game: Game) -> Path | None:
    stems = (game.path.stem, game.path.name)
    for stem in stems:
        for ext in (".png", ".jpg", ".jpeg", ".webp"):
            p = root / "covers" / game.platform.id / (stem + ext)
            if p.is_file():
                return p
    return None
