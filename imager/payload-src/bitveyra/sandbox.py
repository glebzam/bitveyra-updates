"""Experimental, fail-closed game isolation for Linux/X11.

Host trust: system binaries, kernel, launcher and nested X server. No host
session sockets, host HOME, /boot, /sys, GPIO or network inside the game.
No privileged helper or insecure fallback. Hardware validation is required.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import signal
import stat
import subprocess
import tempfile
import time

from .audio import PIPE, alsa_config, game_sound, load_sound
from .game_security import trusted_system_file
from .i18n import tr
from .model import find_core, BY_ID
from .limits import SaveQuota, filter_descriptor, limited, seccomp_filter

BWRAP = Path("/usr/bin/bwrap")
SETPRIV = Path("/usr/bin/setpriv")
XEPHYR = Path("/usr/bin/Xephyr")
XRANDR = Path("/usr/bin/xrandr")
PYTHON = Path("/usr/bin/python3")
RETROARCH = Path("/usr/bin/retroarch")
# Avoid automatic enumeration of arbitrary devices, capture, GPU, raw input.
BIOS = {"psx": ("scph5500.bin","scph5501.bin","scph5502.bin","scph1001.bin","scph7001.bin","psxonpsp660.bin"),
        "gba": ("gba_bios.bin",), "gb": ("gb_bios.bin","gbc_bios.bin"),
        "nes": ("disksys.rom",)}
MAX_DESCRIPTOR = 128 * 1024
MAX_FILES = 32
QUOTA_INTERVAL = 5

class SandboxError(RuntimeError):
    pass

def require(condition, message):
    if not condition:
        raise SandboxError(tr(message))

def validate_tool(path):
    if not trusted_system_file(path):
        packages = {BWRAP:"bubblewrap", SETPRIV:"util-linux", XEPHYR:"xserver-xephyr",
                    PYTHON:"python3", RETROARCH:"retroarch"}
        component = packages.get(path, path.name)
        raise SandboxError(tr("Не найден или не доверен системный компонент: {component}", component=component))
    return str(path.resolve())

def verified_backup_link(path, info, data_root):
    if data_root is None or info.st_nlink != 2 or info.st_uid != os.getuid():
        return False
    data_root=Path(data_root).absolute()
    games=data_root/"games"
    if not path.is_relative_to(games):
        return False
    backup=data_root/"library-backup"/"games"/path.relative_to(games)
    try:
        # Validate all backup ancestors before comparing the two directory entries.
        trusted_path(backup.parent,data_root,directory=True)
        other=backup.lstat()
    except (OSError,SandboxError):
        return False
    return (stat.S_ISREG(other.st_mode) and other.st_nlink==2 and
            (other.st_dev,other.st_ino)==(info.st_dev,info.st_ino))

def trusted_path(path, root, *, directory=False, backup_for=None):
    """No symlinks (including ancestors below root), regular files only.
    root is fixed by the trusted launcher, not supplied by an imported game.
    """
    path=Path(path).absolute(); root=Path(root).absolute()
    require(path.is_relative_to(root) and ".." not in path.relative_to(root).parts, "Небезопасный путь игры")
    current=root
    for part in (None,*path.relative_to(root).parts):
        if part is not None:current=current/part
        s=current.lstat()
        require(not stat.S_ISLNK(s.st_mode), "Небезопасный путь игры")
        if current!=path or directory:
            require(stat.S_ISDIR(s.st_mode), "Небезопасный путь игры")
        else:
            require(stat.S_ISREG(s.st_mode) and
                    (s.st_nlink==1 or verified_backup_link(current,s,backup_for)),
                    "Небезопасный путь игры")
    return path

def owned_dir(path, root):
    root=Path(root).absolute(); path=Path(path).absolute()
    require(path.is_relative_to(root) and ".." not in path.relative_to(root).parts, "Небезопасный путь сохранения")
    current=root
    for part in (None,*path.relative_to(root).parts):
        if part is not None:
            current=current/part
            try:current.mkdir(mode=0o700)
            except FileExistsError:pass
        s=current.lstat()
        require(stat.S_ISDIR(s.st_mode) and s.st_uid==os.getuid() and not s.st_mode&0o022,
                "Небезопасный путь сохранения")
    return path

def game_key(game, root):
    if game.builtin:
        name="builtin:veyra-courier"
    else:
        trusted_path(Path(root)/"games"/game.platform.id,root,directory=True)
        p=trusted_path(game.path,Path(root)/"games"/game.platform.id,backup_for=root)
        name=game.platform.id+":"+p.relative_to(Path(root)/"games"/game.platform.id).as_posix()
    return hashlib.sha256(name.encode("utf-8")).hexdigest()[:32]

def relative_reference(value):
    """Support plain portable CUE/M3U local references. Reject escapes/URLs."""
    p=PurePosixPath(value)
    require(bool(value) and not p.is_absolute() and not any(x in (".","..") for x in p.parts)
            and not any(c in value for c in ("\\",":","\0","\n","\r")) and not any(ord(c)<32 for c in value),
            "Небезопасная ссылка в образе диска")
    return p

def read_descriptor(path):
    with path.open("rb") as f:raw=f.read(MAX_DESCRIPTOR+1)
    require(len(raw)<=MAX_DESCRIPTOR,"Слишком большой список дисков")
    try:return raw.decode("utf-8-sig")
    except UnicodeDecodeError:raise SandboxError(tr("Неподдерживаемая кодировка списка дисков"))

def media_files(game,root):
    """Map only selected ROM and explicitly referenced CUE/M3U tracks."""
    platform_root=Path(root)/"games"/game.platform.id
    trusted_path(platform_root,root,directory=True)
    source=trusted_path(game.path,platform_root,backup_for=root)
    base=source.parent
    # Multi-file media gets a dedicated title directory. A descriptor directly
    # in the platform-wide directory could name another title's files.
    if source.suffix.lower() in (".cue",".m3u"):
        require(base!=platform_root.absolute(),"Поместите образ диска в отдельную папку игры")
    files={}
    def add(p,depth=0):
        p=trusted_path(p,base,backup_for=root)
        rel=p.relative_to(base).as_posix()
        if rel in files:return
        require(depth<=3 and len(files)<MAX_FILES,"Слишком много файлов игры")
        ext=p.suffix.lower()
        require(ext in set(game.platform.extensions)|{".wav",".ape",".flac",".mp3"},
                "Неподдерживаемый файл образа диска")
        files[rel]=p
        if ext==".cue":
            refs=[]
            for line in read_descriptor(p).splitlines():
                if re.match(r"^\s*FILE\b",line,re.I):
                    m=re.fullmatch(r'\s*FILE\s+(?:"([^"]+)"|(\S+))\s+[A-Za-z0-9_]+\s*',line,re.I)
                    require(m is not None,"Небезопасная ссылка в образе диска")
                    refs.append(m.group(1) or m.group(2))
            require(refs,"Пустой список дисков")
            for ref in refs:
                child=p.parent/str(relative_reference(ref))
                require(child.suffix.lower() not in (".cue",".m3u"),"Небезопасная ссылка в образе диска")
                add(child,depth+1)
        elif ext==".m3u":
            refs=[line.strip() for line in read_descriptor(p).splitlines() if line.strip() and not line.lstrip().startswith("#")]
            require(refs,"Пустой список дисков")
            for ref in refs:
                child=p.parent/str(relative_reference(ref))
                require(child.suffix.lower()!=".m3u","Небезопасная ссылка в образе диска")
                add(child,depth+1)
    add(source)
    return files,"/game/"+source.name

def native_files(game,root):
    if not game.builtin:return media_files(game,root)
    # The builtin's imports are explicit, not the whole release or library.
    parent=Path(__file__).resolve().parent
    require(game.path.resolve()==parent/"star_courier.py","Небезопасный путь игры")
    files={}
    for name in ("star_courier.py","i18n.py","touch.py"):
        files[name]=trusted_path(parent/name,parent)
    return files,"/game/star_courier.py"

def legacy_candidates(root,game,key):
    """Only unambiguous exact-stem legacy save files. Never overwrite/delete."""
    if game.builtin:return []
    stem=game.path.stem
    matches=[]
    for p in (Path(root)/"games").rglob("*"):
        if p.is_file() and not p.is_symlink() and p.stem.casefold()==stem.casefold() and p.parent.name!="":
            matches.append(p)
            if len(matches)>1:return []
    if len(matches)!=1:return []
    result=[]
    for group in ("saves","states"):
        directory=Path(root)/group
        pattern=re.compile(re.escape(stem)+r"\.(?:srm|sav|rtc|state\d*|state\.auto|mcr)$",re.I)
        for p in directory.iterdir():
            if pattern.fullmatch(p.name):
                try:
                    trusted_path(p,directory)
                    if p.stat().st_size<=64*1024*1024:result.append((group,p))
                except (OSError,SandboxError):continue
    return result

def copy_new(source,dest):
    """Bounded, atomic copy with no overwrite; do not follow source symlinks."""
    fd=os.open(source,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    tmp=None
    try:
        s=os.fstat(fd)
        require(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and s.st_size<=64*1024*1024,"Небезопасный путь сохранения")
        out,tmp=tempfile.mkstemp(prefix=".migrate-",dir=dest.parent)
        with os.fdopen(out,"wb") as f,os.fdopen(fd,"rb") as src:
            fd=-1
            remaining=64*1024*1024
            while chunk:=src.read(65536):
                remaining-=len(chunk)
                require(remaining>=0,"Слишком большой файл сохранения")
                f.write(chunk)
            f.flush();os.fsync(f.fileno())
        try:os.link(tmp,dest)
        except FileExistsError:pass
    finally:
        if fd!=-1:os.close(fd)
        if tmp:os.unlink(tmp)

def save_dirs(root,game):
    root=Path(root).absolute()
    key=game_key(game,root)
    saves=owned_dir(root/"saves"/"isolated"/key,root)
    states=owned_dir(root/"states"/"isolated"/key,root)
    owned_dir(saves/"home",root)
    markers=owned_dir(root/"config"/"sandbox-migrations",root)
    marker=markers/key
    if not marker.exists() and not marker.is_symlink():
        for group,source in legacy_candidates(root,game,key):
            copy_new(source,(saves if group=="saves" else states)/source.name)
        try:
            fd=os.open(marker,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            os.close(fd)
        except FileExistsError:pass
    return saves,states

def retroarch_config(sound=False):
    # Never carry user-controlled includes, shaders, command ports, or paths.
    values={"system_directory":"/bios","savefile_directory":"/data/saves",
            "savestate_directory":"/data/states","config_save_on_exit":"false",
            "video_fullscreen":"true","video_driver":"gl","video_vsync":"true",
            "menu_driver":"rgui","input_joypad_driver":"linuxraw",
            "input_autodetect_enable":"true","input_exit_emulator":"escape",
            "input_menu_toggle_gamepad_combo":"4","network_cmd_enable":"false",
            "stdin_cmd_enable":"false",
            # The nested display has no vblank, so nothing else limits the
            # speed evenly: run at the exact frame rate of the game.
            "vrr_runloop_enable":"true","netplay_enable":"false"}
    # The threaded driver has its own buffer, which RetroArch keeps half full by
    # changing the pitch by less than 0.5%. That hides the difference of clocks.
    values.update({"audio_enable":"true","audio_driver":"alsathread","audio_device":"","audio_sync":"true",
                   "audio_out_rate":"48000","audio_latency":"64","audio_rate_control":"true"}
                  if sound else {"audio_enable":"false"})
    return "".join(f'{k} = "{v}"\n' for k,v in values.items())

@dataclass(frozen=True)
class Display:
    number:int
    socket:Path
    authority:Path

def make_authority(path,number):
    # Direct Xauthority binary format. No cookie argument in process listing.
    # FamilyWild + display number works across the isolated UTS namespace.
    def field(value):return len(value).to_bytes(2,"big")+value
    data=(65535).to_bytes(2,"big")+field(b"")+field(str(number).encode())+field(b"MIT-MAGIC-COOKIE-1")+field(secrets.token_bytes(16))
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:f.write(data)

def stop(process):
    if process.poll() is None:
        try:os.killpg(process.pid,signal.SIGTERM)
        except ProcessLookupError:pass
        try:process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            try:os.killpg(process.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            process.wait()

# Use the system X11 library with the same cookie as the game. A short-lived
# child bounds the connection attempt even if the nested display stalls.
X11_PROBE = """
import ctypes
try:
    x11 = ctypes.CDLL('libX11.so.6')
except OSError:
    raise SystemExit(2)
x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
x11.XOpenDisplay.restype = ctypes.c_void_p
x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
display = x11.XOpenDisplay(None)
if not display:
    raise SystemExit(1)
x11.XCloseDisplay(display)
"""

def display_ready(command, number, authority):
    try:
        result = subprocess.run(
            command, env={"PATH":"/usr/bin:/bin", "XAUTHORITY":str(authority), "DISPLAY":f":{number}"},
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1,
        )
    except subprocess.TimeoutExpired:
        return False
    if result.returncode == 2:
        raise SandboxError(tr("Не найден или не доверен системный компонент: {component}", component="libx11-6"))
    return result.returncode == 0

# Emulated systems draw few lines, so the CPU renders a small picture and the
# video hardware enlarges it. PS1 and DOS can output 480 lines.
RENDER_HEIGHT = {"nes":240,"snes":240,"sega":240,"gb":240,"gba":240,"psx":480,"dos":480}

@dataclass(frozen=True)
class Output:
    name:str
    mode:str
    rate:str
    width:int
    height:int
    low_mode:tuple[int,int]|None=None

def run_xrandr(arguments):
    """Best effort: None means that scaling is unavailable, never fatal."""
    if not trusted_system_file(XRANDR):return None
    env={k:os.environ[k] for k in ("HOME","DISPLAY","XAUTHORITY") if k in os.environ}
    env.update(PATH="/usr/bin:/bin",LC_ALL="C")
    try:
        result=subprocess.run([str(XRANDR),*arguments],env=env,stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5)
    except (OSError,subprocess.SubprocessError):return None
    return result.stdout.decode("utf-8","replace") if result.returncode==0 else None

def parse_output(text):
    """The only active output at its native size, or None (several, rotated, scaled)."""
    active=[];name=None
    for line in (text or "").splitlines():
        head=re.match(r"(\S+) (?:dis)?connected\b(.*)",line)
        if head:
            name=None
            geometry=re.match(r"(?: primary)? (\d+)x(\d+)\+\d+\+\d+ (.*)",head.group(2))
            if geometry:
                name=head.group(1)
                rotated=geometry.group(3).split(" ")[0] in ("left","right","inverted","X","Y")
                active.append([name,int(geometry.group(1)),int(geometry.group(2)),rotated,None,None]);sizes=set()
        elif name:
            size=re.match(r"\s+(\d+)x(\d+)\s",line)
            if size and 480<=int(size.group(2))<=600 and int(size.group(1))>=640:
                sizes.add((int(size.group(1)),int(size.group(2))))
            mode=re.match(r"\s+(\S+)\s+.*?(\d+(?:\.\d+)?)\*",line)
            if mode:active[-1][4:]=mode.groups()
    if len(active)!=1:return None
    name,width,height,rotated,mode,rate=active[0]
    if rotated or mode is None or not re.match(rf"{width}x{height}(?:i|$|_)",mode):return None
    low=min((s for s in sizes if s[1]<height),key=lambda s:s[0]*s[1],default=None)
    return Output(name,mode,rate,width,height,low)

def render_size(output,lines):
    """Keep the shape of the screen, so that the picture is not stretched."""
    return max(320,round(output.width*lines/output.height/2)*2),lines

@contextmanager
def host_scaling(platform):
    """Yield Xephyr geometry. The host screen is always restored afterwards."""
    lines=RENDER_HEIGHT.get(platform)
    if lines is None:
        yield ["-fullscreen"];return
    output=parse_output(run_xrandr(["--query"]))
    if output is None:
        yield ["-screen","640x480"];return
    if output.height<=lines:
        yield ["-fullscreen"];return
    try:
        # Preferred: keep the monitor mode and shrink only the scanned-out area.
        size=render_size(output,lines)
        if set_size(["--output",output.name,"--mode",output.mode,"--rate",output.rate,
                     "--scale-from","{}x{}".format(*size)],size):
            yield ["-fullscreen"];return
        restore_output(output)
        # The driver cannot scale: let the monitor enlarge a real low mode.
        if output.low_mode:
            if set_size(["--output",output.name,"--mode","{}x{}".format(*output.low_mode)],output.low_mode):
                yield ["-fullscreen"];return
            restore_output(output)
        yield ["-screen","640x480"]
    finally:
        restore_output(output)

def set_size(arguments,size):
    done=run_xrandr(arguments)
    current=re.search(r"current (\d+) x (\d+)",run_xrandr(["--query"]) or "")
    return done is not None and bool(current) and current.groups()==tuple(map(str,size))

def restore_output(output):
    size=f"{output.width}x{output.height}"
    if run_xrandr(["--fb",size,"--output",output.name,"--mode",output.mode,"--rate",output.rate,
                   "--scale","1x1","--pos","0x0"]) is None:
        run_xrandr(["--output",output.name,"--auto","--scale","1x1"])

@contextmanager
def nested_display(scratch,log,*,geometry=("-fullscreen",)):
    """Xephyr alone sees host X. The game receives only nested socket/cookie."""
    exe=validate_tool(XEPHYR)
    xprobe=[validate_tool(PYTHON),"-I","-B","-c",X11_PROBE]
    host_display=os.environ.get("DISPLAY","")
    require(bool(re.fullmatch(r":[0-9]+(?:\.[0-9]+)?",host_display)), "Изоляция требует локальный экран X11")
    for _ in range(20):
        n=100+secrets.randbelow(900)
        sock=Path(f"/tmp/.X11-unix/X{n}")
        if not sock.exists() and not Path(f"/tmp/.X{n}-lock").exists():break
    else:raise SandboxError(tr("Нет свободного вложенного экрана"))
    auth=scratch/"xauthority"
    make_authority(auth,n)
    env={k:os.environ[k] for k in ("HOME","DISPLAY","XAUTHORITY","LANG","LC_ALL") if k in os.environ}
    env["PATH"]="/usr/bin:/bin"
    # No -ac. No TCP, reset or host Xauthority inside sandbox.
    p=subprocess.Popen([exe,f":{n}","-auth",str(auth),"-nolisten","tcp","-noreset","-extension","MIT-SHM",*geometry],
                       cwd="/",env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True,close_fds=True)
    try:
        for _ in range(100):
            require(p.poll() is None,"Не удалось открыть вложенный экран")
            try:
                s=sock.lstat()
                if stat.S_ISSOCK(s.st_mode) and s.st_uid==os.getuid() and display_ready(xprobe,n,auth):
                    break
            except FileNotFoundError:pass
            time.sleep(.05)
        else:raise SandboxError(tr("Не удалось открыть вложенный экран"))
        yield Display(n,sock,auth),p
    finally:stop(p)

def base_args():
    # Explicit required namespaces: never use --unshare-user-try or --share-net.
    args=[str(BWRAP),"--unshare-user","--unshare-ipc","--unshare-pid","--unshare-net","--unshare-uts",
          "--disable-userns","--assert-userns-disabled","--new-session","--die-with-parent","--cap-drop","ALL",
          "--clearenv","--ro-bind","/usr","/usr","--symlink","usr/bin","/bin","--symlink","usr/lib","/lib",
          "--symlink","usr/sbin","/sbin","--proc","/proc","--dev","/dev","--size","67108864","--tmpfs","/dev/shm",
          "--size","67108864","--tmpfs","/tmp","--size","8388608","--tmpfs","/run","--dir","/etc","--dir","/home","--dir","/game","--dir","/data","--dir","/bios"]
    if Path("/usr/lib64").is_dir():
        args+=["--symlink","usr/lib64","/lib64"]
    for path in ("/etc/fonts","/etc/ld.so.cache","/etc/localtime"):
        if Path(path).exists():args+=["--ro-bind",path,path]
    return args

def add_bind(args,src,dest,write=False):
    args.extend(["--bind" if write else "--ro-bind",str(src),dest])

def add_controllers(args):
    # joydev only; no event*, keyboard, mouse, touchscreen, or USB bus.
    directory=Path("/dev/input")
    for p in sorted(directory.glob("js[0-9]*")):
        try:
            s=p.lstat()
            if re.fullmatch(r"js[0-9]+",p.name) and stat.S_ISCHR(s.st_mode) and os.major(s.st_rdev)==13 and os.minor(s.st_rdev)<32:
                args+=["--dev-bind",str(p),str(p)]
        except OSError:pass

def game_command(root,game,rom):
    if game.platform.id=="native":
        if game.path.suffix.lower()==".py":return [validate_tool(PYTHON),"-B",rom]
        if game.path.suffix.lower()==".sh":return [validate_tool(Path("/usr/bin/bash")),"--noprofile","--norc",rom]
    require(game.path.suffix.lower()!=".conf","Этот формат пока недоступен без изоляции игр")
    core=find_core(root,game.platform.cores,system_only=True)
    require(core is not None,"Требуется системное ядро эмулятора")
    return [validate_tool(RETROARCH),"--config","/run/retroarch.cfg","-f","-L",validate_tool(core),rom]

def prepare(root,game,display,scratch,*,filter_fd,language="ru",sound=None,volume=100):
    """Build complete allowlist, never accept game-supplied command/flags."""
    root=Path(root).absolute()
    validate_tool(BWRAP);validate_tool(SETPRIV)
    require(os.geteuid()!=0,"Запуск игр от root запрещён")
    require(game.platform.id in BY_ID,"Неподдерживаемая платформа")
    files,rom=native_files(game,root) if game.platform.id=="native" else media_files(game,root)
    command=game_command(root,game,rom)
    saves,states=save_dirs(root,game)
    args=[*base_args(),"--seccomp",str(filter_fd)]
    for rel,source in files.items():add_bind(args,source,"/game/"+rel)
    add_bind(args,saves,"/data/saves",True);add_bind(args,states,"/data/states",True)
    for name in BIOS.get(game.platform.id,()):
        try:
            trusted_path(root/"bios",root,directory=True)
            p=trusted_path(root/"bios"/name,root/"bios")
            add_bind(args,p,"/bios/"+name)
        except FileNotFoundError:pass
    cfg=scratch/"retroarch.cfg";cfg.write_text(retroarch_config(sound is not None))
    add_bind(args,cfg,"/run/retroarch.cfg")
    lang=scratch/"language.json"
    lang.write_text('{"language":"'+(language if language in ("ru","en","pl","de") else "ru")+'"}')
    add_bind(args,lang,"/data/config/language.json")
    if sound is not None:
        # One way out: a pipe with finished samples. No /dev/snd, no microphone.
        alsa=scratch/"asound.conf";alsa.write_text(alsa_config(volume))
        add_bind(args,alsa,"/etc/asound.conf");add_bind(args,sound,PIPE)
    add_bind(args,display.authority,"/run/game.xauthority")
    # Bind this socket only; the host X directory and D-Bus sockets stay invisible.
    add_bind(args,display.socket,f"/tmp/.X11-unix/X{display.number}")
    add_controllers(args)
    env={"PATH":"/usr/bin:/bin","HOME":"/data/saves/home","DISPLAY":f":{display.number}",
         "XAUTHORITY":"/run/game.xauthority","XDG_RUNTIME_DIR":"/run","LANG":"C.UTF-8",
         "BITVEYRA_DATA":"/data","SDL_VIDEODRIVER":"x11","SDL_AUDIODRIVER":"dummy" if sound is None else "alsa",
         "LIBGL_ALWAYS_SOFTWARE":"1",
         # Games have no D-Bus. Without this, libgamemode aborts RetroArch.
         "DBUS_FATAL_WARNINGS":"0",
         "PYTHONDONTWRITEBYTECODE":"1"}
    for k,v in env.items():args+=["--setenv",k,v]
    args+=["--remount-ro","/","--remount-ro","/proc","--remount-ro","/dev","--chdir","/game","--",*command]
    return limited(validate_tool(PYTHON),[validate_tool(SETPRIV),"--no-new-privs","--",*args])

def host_environment():
    return {"PATH":"/usr/bin:/bin","LANG":"C.UTF-8"}

def run_game(root,game,log,*,language="ru"):
    require(os.geteuid()!=0,"Запуск игр от root запрещён")
    validate_tool(BWRAP);validate_tool(SETPRIV);validate_tool(XEPHYR)
    program=seccomp_filter()
    require(program is not None,"Защита запуска недоступна")
    output,volume=load_sound(root)
    with tempfile.TemporaryDirectory(prefix="bitveyra-game-",dir="/tmp") as name:
        scratch=Path(name)
        with host_scaling(game.platform.id) as geometry, nested_display(scratch,log,geometry=geometry) as (display,server), \
             game_sound(scratch,output) as player:
            filter_fd=filter_descriptor(program)
            try:
                cmd=prepare(root,game,display,scratch,filter_fd=filter_fd,language=language,
                            sound=player and player.path,volume=volume)
                quota=SaveQuota(save_dirs(root,game))
                p=subprocess.Popen(cmd,cwd="/",env=host_environment(),stdin=subprocess.DEVNULL,pass_fds=(filter_fd,),
                                   stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True)
            finally:os.close(filter_fd)
            check_at=time.monotonic()+QUOTA_INTERVAL
            written=0
            limit=1024*1024
            os.set_blocking(p.stdout.fileno(),False)
            def drain():
                nonlocal written
                try:data=os.read(p.stdout.fileno(),65536)
                except BlockingIOError:return
                if data and written<limit:
                    data=data[:limit-written]
                    log.write(data.decode("utf-8","replace"));log.flush();written+=len(data)
            try:
                while p.poll() is None:
                    if server.poll() is not None:
                        raise SandboxError(tr("Вложенный экран остановился"))
                    if time.monotonic()>=check_at:
                        require(not quota.exceeded(),"Игра остановлена: она записала слишком много данных")
                        check_at=time.monotonic()+QUOTA_INTERVAL
                    if player is not None:player.keep()
                    drain();time.sleep(.02)
                for _ in range(16):drain()
                return p.returncode
            finally:
                stop(p);p.stdout.close()
