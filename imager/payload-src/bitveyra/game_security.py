"""Interim game launch hardening, NOT a filesystem or network sandbox."""
import os
from pathlib import Path
import stat

from .i18n import tr

SETPRIV = Path("/usr/bin/setpriv")

def check_game(game):
    # A ROM is not necessarily safe, but scripts and DOS configurations are
    # directly executable/control host paths. Do not start them in this pilot.
    if not game.builtin and (game.platform.id=="native" or game.path.suffix.lower() in {".conf",".m3u",".cue"}):
        raise RuntimeError(tr("Этот формат пока недоступен без изоляции игр"))

def trusted_system_file(path):
    try:
        p=Path(path).resolve(strict=True)
        if not p.is_relative_to(Path("/usr")): return False
        for parent in p.parents:
            s=parent.stat()
            if not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022:return False
        s=p.stat()
        return stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022
    except (OSError,ValueError,RuntimeError): return False

def restricted_command(cmd):
    if os.geteuid()==0:
        raise RuntimeError(tr("Запуск игр от root запрещён"))
    if not trusted_system_file(SETPRIV):
        raise RuntimeError(tr("Защита запуска недоступна"))
    if not cmd or not trusted_system_file(cmd[0]):
        raise RuntimeError(tr("Требуется системный эмулятор"))
    if "-L" in cmd:
        i=cmd.index("-L")
        if i+1>=len(cmd) or not trusted_system_file(cmd[i+1]):
            raise RuntimeError(tr("Требуется системное ядро эмулятора"))
    return [str(SETPRIV),"--no-new-privs","--",*cmd]

def child_environment(root):
    # No LD_PRELOAD, PYTHONPATH, shell startup hooks, or untrusted executable PATH.
    keep=("HOME","USER","LOGNAME","DISPLAY","XAUTHORITY","XDG_RUNTIME_DIR",
          "LANG","LC_ALL","SDL_AUDIODRIVER","SDL_VIDEODRIVER","PULSE_SERVER")
    env={k:os.environ[k] for k in keep if k in os.environ}
    env.update(PATH="/usr/bin:/bin",BITVEYRA_DATA=str(root))
    return env
