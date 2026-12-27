"""Non-destructive ROM recovery and independent, incremental safety copies."""
from __future__ import annotations
import json
import os
import shutil
import tempfile
from pathlib import Path
from .model import PLATFORMS, initialize, paths_in

def snapshot(root):
    root=Path(root)
    rows=[]
    for p in PLATFORMS:
        base=root/"games"/p.id
        for file in paths_in(base):
            try: rows.append({"path":str(file.relative_to(root)),"size":file.stat().st_size})
            except OSError: pass
    return rows

def write_inventory(root):
    state=root/"system"
    state.mkdir(parents=True,exist_ok=True)
    from .updater import write_atomic
    write_atomic(state/"library-inventory.json",json.dumps(snapshot(root),ensure_ascii=False).encode())

def copy_missing(source,dest,hardlink=False):
    if dest.exists() or dest.is_symlink(): return False
    dest.parent.mkdir(parents=True,exist_ok=True)
    if hardlink:
        try: os.link(source,dest); return True
        except FileExistsError: return False
        except OSError: pass
    with tempfile.NamedTemporaryFile(prefix=".protect-",dir=dest.parent,delete=False) as f:
        temp=Path(f.name)
    try:
        shutil.copy2(source,temp)
        with temp.open("rb") as f: os.fsync(f.fileno())
        try: os.link(temp,dest); return True
        except FileExistsError: return False
    finally: temp.unlink(missing_ok=True)

def backup_library(root, *, strict=False):
    """Keep immutable ROMs separately from executable releases. Save data is copied."""
    root=Path(root)
    backup=root/"library-backup"
    count=0; errors=[]
    if backup.is_symlink() or not backup.resolve().is_relative_to(root.resolve()):
        raise OSError("Unsafe backup directory")
    for group in ("games","saves","states","config","bios","covers"):
        source=root/group
        for file in paths_in(source):
            dest=backup/group/file.relative_to(source)
            try:
                if not dest.resolve().is_relative_to(backup.resolve()) or dest.is_symlink():
                    raise OSError("Unsafe backup path")
                if copy_missing(file,dest,hardlink=group=="games"): count+=1
                elif group!="games" and file.stat().st_mtime_ns>dest.stat().st_mtime_ns:
                    # Preserve the last saved copy without modifying the live data.
                    fd,n=tempfile.mkstemp(prefix=".save-",dir=dest.parent)
                    os.close(fd); tmp=Path(n)
                    try:
                        shutil.copy2(file,tmp); os.replace(tmp,dest)
                    finally: tmp.unlink(missing_ok=True)
            except OSError as exc: errors.append(str(exc))
    try: write_inventory(root)
    except OSError as exc: errors.append(str(exc))
    if errors:
        try:
            (root/"logs").mkdir(exist_ok=True)
            with (root/"logs/library-recovery.log").open("a",encoding="utf-8") as log:
                log.write("\n".join(errors)+"\n")
        except OSError: pass
    if strict and errors: raise OSError("Library backup failed: "+errors[0])
    return count,errors

def candidates(root, home=None):
    """Known data locations only, never scan the operating system or unrelated users."""
    root=Path(root)
    home=Path.home() if home is None else Path(home)
    yield root/"roms"
    yield root/"games" # Also recover unclassified ROMs in the games folder itself.
    for legacy in (home/"BitVeyra",home/"RetroOS",Path("/opt/bitveyra"),Path("/home/bitveyra-admin/BitVeyra"),Path("/home/bitveyra-player/BitVeyra")):
        if legacy.resolve()!=root.resolve():
            yield legacy/"games"
            yield legacy/"roms"
    releases=root/"system/releases"
    if releases.is_dir():
        for p in releases.iterdir():
            if p.is_dir() and not p.is_symlink() and not p.name.startswith("."):
                yield p/"games"
                yield p/"roms"

def recover_library(root, extra=()):
    """Copy missing ROMs from known folders; never move/delete or overwrite originals."""
    from .usb_import import import_mount
    root=Path(root); initialize(root)
    count=0;seen=set();errors=[]
    backup_games=root/"library-backup/games"
    for file in paths_in(backup_games):
        try:
            dest=root/"games"/file.relative_to(backup_games)
            if dest.resolve().is_relative_to((root/"games").resolve()):
                if copy_missing(file,dest,hardlink=True): count+=1
        except OSError as exc: errors.append(str(exc))
    for path in [*candidates(root),*map(Path,extra)]:
        try:
            if not path.is_dir() or path.is_symlink(): continue
            resolved=path.resolve()
            if resolved in seen: continue
            seen.add(resolved)
            result=import_mount(root,path)
            count+=result.copied
            if result.errors: errors.append(f"{path}: {result.errors}")
        except (OSError,ValueError) as exc: errors.append(str(exc))
    # Restore only absent save data; never replace the player’s current files.
    for group in ("saves","states","bios","covers"):
        source=root/"library-backup"/group
        for file in paths_in(source):
            try:
                dest=root/group/file.relative_to(source)
                if dest.resolve().is_relative_to((root/group).resolve()):
                    copy_missing(file,dest)
            except OSError as exc: errors.append(str(exc))
    backup_count,backup_errors=backup_library(root)
    errors+=backup_errors
    try:
        log=root/"logs/library-recovery.log"
        log.write_text(f"Restored files: {count}\nProtected files: {backup_count}\nData root: {root}\n"+ "\n".join(errors),encoding="utf-8")
    except OSError: pass
    return count,errors
