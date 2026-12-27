"""Discover USB partitions; import ROMs without changing or executing USB files."""
from __future__ import annotations
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from .i18n import tr, load_language
from .model import PLATFORMS, BY_ID, data_root, initialize

FILESYSTEMS = {"vfat","exfat","ntfs","ntfs3","ext4","ext3","ext2","msdos","fat","fat32"}
ALIASES = {p.id:p.id for p in PLATFORMS}
ALIASES.update({"dendy":"nes", "famicom":"nes", "super nintendo":"snes",
                "megadrive":"sega","mega drive":"sega","genesis":"sega",
                "game boy":"gb","gbc":"gb","gameboy":"gb",
                "game boy advance":"gba","ps1":"psx","playstation":"psx",
                "ms-dos":"dos","msdos":"dos","linux":"native"})
IGNORE = {"system volume information","$recycle.bin","lost+found","bitveyra-upgrade","__macosx", "saves","states","bios","cores","covers"}
# Ambiguous formats require a platform folder or identifiable ROMs within an archive.
UNIQUE = {s:p.id for p in PLATFORMS if p.id not in {"native","dos"}
          for s in p.extensions if s not in {".zip",".bin",".iso",".img",".m3u"}}
AMBIGUOUS = {".zip",".bin",".iso",".img",".m3u",".exe",".com",".bat",".conf"}
PSX_SIDE = {".sbi",".sub",".ccd",".wav",".ape",".flac"}
@dataclass
class Stats:
    copied: int = 0
    duplicates: int = 0
    ambiguous: int = 0
    errors: int = 0
    def merge(self, other):
        for key in ("copied","duplicates","ambiguous","errors"):
            setattr(self,key,getattr(self,key)+getattr(other,key))

def block_devices():
    # NAME plus --tree is important: TRAN often appears only on the parent disk.
    output = subprocess.check_output(["lsblk","--tree","--json","--output",
      "NAME,PATH,TRAN,TYPE,FSTYPE,MOUNTPOINTS"],text=True,timeout=10)
    return json.loads(output)["blockdevices"]

def usb_nodes(tree, inherited=False):
    for node in tree:
        usb = inherited or str(node.get("tran") or "").lower() == "usb"
        if usb and node.get("type") in ("part","disk"):
            yield node
        yield from usb_nodes(node.get("children") or [], usb)

def usb_partitions(tree, inherited=False):
    for node in usb_nodes(tree,inherited):
        if str(node.get("fstype") or "").lower() in FILESYSTEMS and node.get("path"):
            yield node

def mounted(path):
    for node in usb_partitions(block_devices()):
        if node["path"] == path:
            value = node.get("mountpoints") or []
            if isinstance(value,str): value = [value]
            return [Path(p) for p in value if p]
    return []

def game_sources(mount):
    # Compatibility with older tests and organized BitVeyra media.
    for p in (mount/"BitVeyra"/"games",mount/"BitVeyra",mount/"games",mount):
        if p.is_dir() and any((p/s.id).is_dir() for s in PLATFORMS):
            yield p
            return

def files_on(mount):
    """Prune hidden/system dirs and never follow symlinks."""
    if not mount.is_dir(): return
    for folder, dirs, names in os.walk(mount,followlinks=False):
        base = Path(folder)
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and
                          d.casefold() not in IGNORE and not (base/d).is_symlink())
        for name in sorted(names):
            p = base/name
            if not name.startswith(".") and not p.is_symlink() and p.is_file():
                yield p

def folder_hint(rel):
    for i, part in enumerate(rel.parts[:-1]):
        p = ALIASES.get(part.casefold())
        if p: return p,Path(*rel.parts[i+1:])
    return None,rel

def zip_platform(path):
    try:
        # Read only archive directory, never extract or execute contents.
        with zipfile.ZipFile(path) as archive:
            platforms = {UNIQUE.get(Path(info.filename).suffix.lower())
                         for info in archive.infolist() if not info.is_dir()}
        platforms.discard(None)
        if len(platforms)==1:
            p=platforms.pop()
            if ".zip" in BY_ID[p].extensions: return p
    except (OSError,ValueError,RuntimeError,zipfile.BadZipFile):
        pass
    return None

def cue_tracks(cue, mount):
    try:
        if cue.stat().st_size>1048576: return set()
        lines=cue.read_text(encoding="utf-8-sig",errors="replace").splitlines()
        tracks=set()
        for line in lines:
            m=re.match(r'^\s*FILE\s+(?:"([^"]+)"|(\S+))\s+',line,re.I)
            if m:
                name=(m.group(1) or m.group(2)).replace("\\","/")
                p=(cue.parent/name).resolve()
                if p.is_relative_to(mount.resolve()) and p.is_file():
                    tracks.add(p)
        return tracks
    except (OSError,ValueError):
        return set()

def plan(mount):
    files=list(files_on(mount))
    cue_refs=set()
    for item in files:
        if item.suffix.lower()==".cue":
            cue_refs.update(cue_tracks(item,mount))
    for item in files:
        rel=item.relative_to(mount)
        ext=item.suffix.lower()
        hint,dest=folder_hint(rel)
        if hint:
            # Explicit native/DOS folders may have asset dependencies.
            if hint in {"native","dos"} or ext in BY_ID[hint].extensions or (hint=="psx" and ext in PSX_SIDE):
                yield item,hint,dest
                continue
        if item.resolve() in cue_refs:
            yield item,"psx",rel
        elif ext in UNIQUE:
            yield item,UNIQUE[ext],rel
        elif ext==".zip":
            p=zip_platform(item)
            yield item,p,rel
        elif ext in AMBIGUOUS:
            yield item,None,rel

def copy_one(root,item,platform,relative):
    base=(root/"games"/platform).resolve()
    dest=base/relative
    if not dest.resolve().is_relative_to(base): raise ValueError("Unsafe destination")
    if dest.exists() or dest.is_symlink(): return False
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(prefix=".bitveyra-",dir=dest.parent,delete=False) as t:
        temp=Path(t.name)
    try:
        shutil.copyfile(item,temp)
        # Hard-link publishes the complete file without replacing an existing ROM.
        try:
            os.link(temp,dest); return True
        except FileExistsError: return False
    finally:
        temp.unlink(missing_ok=True)

def import_mount(root,mount):
    initialize(root)
    result=Stats()
    for item,platform,relative in plan(mount):
        if not platform:
            result.ambiguous+=1
            continue
        try:
            if copy_one(root,item,platform,relative): result.copied+=1
            else: result.duplicates+=1
        except (OSError,ValueError):
            result.errors+=1
    return result

def copy_source(root,source):
    return import_mount(root,source).copied

def main():
    root=data_root()
    load_language(root)
    tree=block_devices()
    nodes=list(usb_nodes(tree))
    if not nodes:
        print(tr("USB-накопитель не найден. Проверь подключение.")); return 1
    devices=list(usb_partitions(tree))
    if not devices:
        print(tr("USB найден, но нет читаемого раздела. Проверь файловую систему.")); return 1
    result=Stats(); opened=0; mount_errors=[]
    for device in devices:
        path=device["path"]
        did_mount=False
        try:
            points=mounted(path)
            if not points:
                m=subprocess.run(["udisksctl","mount","--block-device",path,
                                  "--options","ro","--no-user-interaction"],
                                 capture_output=True,text=True,timeout=30)
                if m.returncode:
                    mount_errors.append(f"{path}: {m.stderr.strip()[:500]}")
                    continue
                did_mount=True
                points=mounted(path)
            if not points:
                mount_errors.append(f"{path}: нет точки монтирования")
            for point in points:
                result.merge(import_mount(root,point)); opened+=1
        except (OSError,ValueError,subprocess.SubprocessError) as exc:
            mount_errors.append(f"{path}: {exc}")
        finally:
            if did_mount:
                try:
                    m=subprocess.run(["udisksctl","unmount","--block-device",path,"--no-user-interaction"],
                                     capture_output=True,text=True,timeout=30)
                    if m.returncode: mount_errors.append(f"{path}: {m.stderr.strip()[:500]}")
                except (OSError,subprocess.SubprocessError) as exc:
                    mount_errors.append(str(exc))
    # Detailed diagnostics kept outside the single-line UI summary.
    if mount_errors:
        try:
            (root/"logs").mkdir(parents=True,exist_ok=True)
            (root/"logs/usb-import.log").write_text("\n".join(mount_errors)+"\n",encoding="utf-8")
        except OSError: pass
    if not opened:
        print(tr("USB найден, но не удалось открыть. См. logs/usb-import.log")); return 1
    if not (result.copied or result.duplicates or result.ambiguous or result.errors):
        print(tr("USB открыт, но поддерживаемых игр нет.")); return 0
    summary=tr("USB: новых {copied}, уже есть {duplicates}",copied=result.copied,duplicates=result.duplicates)
    if result.ambiguous: summary+=tr(", неясных {count}",count=result.ambiguous)
    if result.errors or mount_errors: summary+=tr(", ошибок {count}",count=result.errors+len(mount_errors))
    print(summary)
    return int(bool(result.errors or mount_errors))

if __name__=="__main__":
    try: raise SystemExit(main())
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        print(tr("Ошибка USB: {error}",error=exc))
        raise SystemExit(1)
