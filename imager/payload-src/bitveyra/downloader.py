"""Downloads explicit, permitted game ROMs with bounded, atomic writes."""
from __future__ import annotations
import hashlib
import os
import re
import shutil
import tempfile
import threading
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit,unquote
from urllib.request import Request,build_opener,HTTPRedirectHandler
from .model import BY_ID
from .library_guard import backup_library

MAX_BYTES=512*1024*1024
ROM_EXT={".nes":"nes",".fds":"nes",".unf":"nes",".unif":"nes",
 ".sfc":"snes",".smc":"snes",".md":"sega",".gen":"sega",".smd":"sega",
 ".gb":"gb",".gbc":"gb",".gba":"gba",".chd":"psx",".pbp":"psx"}
CATALOG=[
    {"title":"Gruniożerca","name":"Gruniozerca.nes","detail":"NES · Łukasz Kur / Ryszard Brzukała · Public domain / CC BY-SA 3.0","url":"https://raw.githubusercontent.com/arhneu/gruniozerca/master/grunio.nes","sha":"ae049634a943de140c238b5b4c416d9cf22054cb88d228d22aade1942cf478b0"},
    {"title":"2048","name":"2048.nes","detail":"NES · mmuszkow · Unlicense","url":"https://raw.githubusercontent.com/mmuszkow/2048-nes/master/2048.nes","sha":"2769543d0b5bb44ff38c2f3d259b01c3a93868a0607fb57f43fd8986f5f8fd0f"},
    {"title":"µCity","name":"MicroCity.gbc","detail":"Game Boy Color · AntonioND · GPL-3.0","url":"https://github.com/AntonioND/ucity/releases/download/v1.3/ucity.gbc","sha":"9422ee2ca7b7ea1d46b58b2a429fff3f354dfd3e732dee1e7ae6220f148ce6e0"},
]

class Cancelled(Exception): pass
class SecureRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        check_url(newurl)
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def check_url(url):
    try:
        p=urlsplit(url)
        if p.scheme.lower()!="https" or not p.hostname or p.username or p.password or len(url)>2500:
            raise ValueError()
    except (ValueError,TypeError):
        raise ValueError("Введите прямую HTTPS-ссылку на ROM")
    return p

def safe_name(name):
    name=unquote(str(name or "")).strip()
    if not name or name.startswith(".") or any(c in name for c in "/\\\0") or any(ord(c)<32 for c in name) or len(name)>160:
        raise ValueError("Недопустимое имя файла")
    ext=Path(name).suffix.lower()
    if ext not in ROM_EXT and ext!=".zip":
        raise ValueError("Этот формат нельзя загрузить")
    return name

def name_from_url(url):
    p=check_url(url)
    return safe_name(PurePosixPath(p.path).name)

def validate_rom(file,name):
    ext=Path(name).suffix.lower()
    size=file.stat().st_size
    with file.open("rb") as f: header=f.read(512)
    if size<512 or header.lstrip().lower().startswith((b"<!doctype",b"<html",b"<head",b"<?xml")):
        raise ValueError("Ссылка не ведёт на файл игры")
    if ext==".zip":
        try:
            with zipfile.ZipFile(file) as z:
                infos=z.infolist()
                if len(infos)>500 or sum(i.file_size for i in infos)>MAX_BYTES*2:
                    raise ValueError("Архив слишком большой")
                platforms=set()
                for member in infos:
                    p=PurePosixPath(member.filename)
                    if p.is_absolute() or ".." in p.parts or "\\" in member.filename or member.flag_bits&1:
                        raise ValueError("Небезопасный ZIP-архив")
                    if not member.is_dir():
                        if (member.external_attr >> 16) & 0o170000 == 0o120000:
                            raise ValueError("Небезопасный ZIP-архив")
                        if p.suffix.lower() not in {*ROM_EXT, ".txt", ".md", ".nfo", ".pdf", ".png", ".jpg"}:
                            raise ValueError("Небезопасный ZIP-архив")
                        platform=ROM_EXT.get(p.suffix.lower())
                        if platform: platforms.add(platform)
                if len(platforms)!=1: raise ValueError("Не удалось определить платформу ZIP")
                platform=platforms.pop()
                if ".zip" not in BY_ID[platform].extensions:
                    raise ValueError("Этот формат нельзя загрузить")
                return platform
        except zipfile.BadZipFile as exc: raise ValueError("Ссылка не ведёт на файл игры") from exc
    if ext==".nes" and not header.startswith(b"NES\x1a"): raise ValueError("Неверный ROM-файл")
    if ext==".fds" and not header.startswith(b"FDS\x1a") and size%65500!=0: raise ValueError("Неверный ROM-файл")
    if ext in (".gb",".gbc") and size<32768: raise ValueError("Неверный ROM-файл")
    if ext==".chd" and not header.startswith(b"MComprHD"): raise ValueError("Неверный ROM-файл")
    if ext==".pbp" and not header.startswith(b"\x00PBP"): raise ValueError("Неверный ROM-файл")
    return ROM_EXT[ext]

def commit_download(root,file,name,platform):
    directory=(root/"games"/platform)
    directory.mkdir(parents=True,exist_ok=True)
    if not directory.resolve().is_relative_to((root/"games").resolve()):
        raise ValueError("Недопустимое имя файла")
    dest=directory/name
    # Never overwrite: an existing identical file is a success; a different file gets a new name.
    if dest.exists() and not dest.is_symlink() and dest.is_file():
        if dest.stat().st_size==file.stat().st_size:
            with dest.open("rb") as f: previous=hashlib.file_digest(f,"sha256").digest()
            with file.open("rb") as f: incoming=hashlib.file_digest(f,"sha256").digest()
            if previous==incoming: return dest,False
    stem,suffix=Path(name).stem,Path(name).suffix
    for i in range(1,1000):
        dest=directory/(name if i==1 else f"{stem} ({i}){suffix}")
        try: os.link(file,dest); return dest,True
        except FileExistsError: continue
    raise OSError("Too many duplicate filenames")

def download(root,url,*,name=None,expected_sha=None,progress=lambda n,t:None,cancel=None,opener=None):
    root=Path(root);check_url(url)
    if name: name=safe_name(name)
    else:
        try: name=name_from_url(url)
        except ValueError: name=None
    scratch=root/"system/downloads";scratch.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix=".rom-",dir=scratch);os.close(fd);file=Path(tmp)
    try:
        h=hashlib.sha256();count=0
        check_cancel=lambda: cancel and cancel.is_set()
        if check_cancel(): raise Cancelled()
        request=Request(url,headers={"User-Agent":"BitVeyra-OS ROM downloader","Accept":"application/octet-stream,*/*"})
        opener=opener or build_opener(SecureRedirect())
        with opener.open(request,timeout=18) as res, file.open("wb") as out:
            check_url(res.geturl())
            if not name:
                name=safe_name(res.headers.get_filename() or PurePosixPath(urlsplit(res.geturl()).path).name)
            value=res.headers.get("Content-Length")
            total=int(value) if value and value.isdigit() else 0
            free=shutil.disk_usage(scratch).free
            if total>MAX_BYTES or (total and free<total+16*1024*1024):
                raise ValueError("Недостаточно места или файл слишком большой")
            while True:
                if check_cancel(): raise Cancelled()
                chunk=res.read(64*1024)
                if not chunk:break
                count+=len(chunk)
                if count>MAX_BYTES or count>free-16*1024*1024:
                    raise ValueError("Недостаточно места или файл слишком большой")
                out.write(chunk);h.update(chunk);progress(count,total)
            out.flush();os.fsync(out.fileno())
        if total and total!=count: raise ValueError("Загрузка прервана")
        if expected_sha and h.hexdigest()!=expected_sha: raise ValueError("Контрольная сумма пакета не совпадает")
        if check_cancel(): raise Cancelled()
        platform=validate_rom(file,name)
        dest,new=commit_download(root,file,name,platform)
        backup_library(root)
        return dest,new
    finally:
        file.unlink(missing_ok=True)

class DownloadJob:
    def __init__(self,root):
        self.root=root; self.state="idle"; self.bytes=0;self.total=0;self.error="";self.name=""
        self.path=None;self.new=False;self.cancel=threading.Event();self.thread=None
    def start(self,url,name=None,sha=None):
        if self.thread and self.thread.is_alive():return False
        self.bytes=self.total=0;self.error="";self.name=name or "";self.path=None
        self.cancel.clear();self.state="downloading"
        def progress(n,t):self.bytes=n;self.total=t
        def run():
            try:
                self.path,self.new=download(self.root,url,name=name,expected_sha=sha,progress=progress,cancel=self.cancel)
                self.state="done"
            except Cancelled:self.state="cancelled"
            except Exception as exc:self.error=str(exc);self.state="error"
        self.thread=threading.Thread(target=run,daemon=True);self.thread.start()
        return True
