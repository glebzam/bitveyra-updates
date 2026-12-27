"""Non-privileged, signed BitVeyra release updates. No system package changes."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
import stat
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import build_opener, HTTPRedirectHandler, Request
from .model import VERSION

SITE = "https://glebzam.github.io/bitveyra-updates/"
FEED = SITE + "updates/"
BETA_FEED = SITE + "beta-updates/"
KEY = Path("/opt/bitveyra/update-public.pem")
LIMIT = 16 * 1024 * 1024
RESTART = 42
FACTORY = Path("/opt/bitveyra/bitveyra")
# Protected installation: root checks the signature again and owns the code.
# The menu can only leave a signed release in the inbox. See security/guard.py.
STORE = Path("/var/lib/bitveyra-secure")
INBOX = Path("/var/lib/bitveyra-inbox")
IMPORT_TIMEOUT = 120
SANDBOXED_SINCE = "0.5.4"

def guarded():
    return os.environ.get("BITVEYRA_GUARDED")=="1"

def version(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}", value):
        raise ValueError("Неверная версия")
    return tuple(map(int, value.split(".")))

class HTTPSRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        parsed=urlparse(newurl)
        if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Небезопасный адрес")
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def get(url, limit):
    parsed=urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Требуется HTTPS")
    with build_opener(HTTPSRedirect()).open(Request(url, headers={"User-Agent": "BitVeyra-OS/" + VERSION, "Cache-Control":"no-cache"}), timeout=12) as res:
        if urlparse(res.geturl()).scheme != "https":
            raise ValueError("Небезопасный адрес")
        data = res.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Файл слишком большой")
    return data

def verify_envelope(data, key=KEY):
    envelope = json.loads(data)
    raw = base64.b64decode(envelope["manifest"], validate=True)
    sig = base64.b64decode(envelope["signature"], validate=True)
    if len(raw) > 32768 or len(sig) != 384:
        raise ValueError("Неверный формат подписи")
    with tempfile.TemporaryDirectory() as td:
        p = Path(td)
        (p/"manifest").write_bytes(raw)
        (p/"signature").write_bytes(sig)
        result = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(key),
                                  "-signature", str(p/"signature"), str(p/"manifest")],
                                 capture_output=True, timeout=10)
        if result.returncode:
            raise ValueError("Подпись не прошла проверку")
    manifest = json.loads(raw)
    v = manifest["version"]
    version(v)
    if manifest.get("schema") != 1 or manifest.get("product") != "BitVeyra OS":
        raise ValueError("Неизвестный формат обновления")
    if manifest["package"] != f"bitveyra-{v}.tar.gz":
        raise ValueError("Неверное имя пакета")
    if not re.fullmatch(r"[a-f0-9]{64}", manifest["sha256"]):
        raise ValueError("Неверная контрольная сумма")
    if type(manifest["size"]) is not int or not 0 < manifest["size"] <= LIMIT:
        raise ValueError("Неверный размер")
    return manifest

def fetch_manifest(key=KEY, *, beta=False):
    feed = BETA_FEED if beta else FEED
    envelope = get(feed + "latest.json", 65536)
    manifest = verify_envelope(envelope, key)
    if beta and manifest.get("channel") != "beta":
        raise ValueError("Отсутствует метка бета-канала")
    manifest["envelope"] = envelope
    return manifest

def write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        fd = os.open(path.parent, os.O_RDONLY)
        try: os.fsync(fd)
        finally: os.close(fd)
    finally:
        if os.path.exists(name): os.unlink(name)

def extract_package(data, manifest, directory):
    if len(data) != manifest["size"] or hashlib.sha256(data).hexdigest() != manifest["sha256"]:
        raise ValueError("Контрольная сумма пакета не совпадает")
    import io
    found = set()
    total = 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for member in archive:
            name = member.name
            if (not member.isfile() or not re.fullmatch(r"bitveyra/[a-zA-Z0-9_]+\.py", name)
                    or name in found):
                raise ValueError("Запрещённый файл в пакете")
            found.add(name)
            total += member.size
            if len(found)>100 or total>LIMIT:
                raise ValueError("Пакет слишком большой")
            dest = directory/name
            dest.parent.mkdir(parents=True, exist_ok=True)
            content = archive.extractfile(member).read()
            compile(content, str(dest), "exec")
            dest.write_bytes(content)
    if not {"bitveyra/__init__.py", "bitveyra/__main__.py", "bitveyra/model.py", "bitveyra/launcher.py", "bitveyra/updater.py"} <= found:
        raise ValueError("Не хватает файлов")
    expected = f'VERSION = "{manifest["version"]}"'
    if expected not in (directory/"bitveyra/model.py").read_text():
        raise ValueError("Версия не совпадает")

def protected_floor():
    """The oldest version that the protected store still accepts."""
    return (STORE/"floor").read_text().strip()

def protected_versions():
    """Verified releases that are already on the console, root-owned."""
    floor=version(protected_floor()); result=[]
    for p in (STORE/"releases").iterdir():
        try:
            if version(p.name)>=floor: result.append(p.name)
        except ValueError: continue
    return result

def protected_import(envelope, payload, target):
    """Hand a signed release to the root-owned importer and wait for its answer."""
    if target in protected_versions(): return
    ticket=secrets.token_hex(16)
    write_atomic(INBOX/"release.json",envelope)
    write_atomic(INBOX/"package.tar.gz",payload)
    write_atomic(INBOX/"request",ticket.encode())
    deadline=time.monotonic()+IMPORT_TIMEOUT
    while time.monotonic()<deadline:
        try: answer=json.loads((STORE/"result.json").read_text())
        except (OSError,ValueError): answer={}
        if answer.get("request")==ticket:
            if answer.get("version")==target: return
            raise ValueError("Защищённое хранилище отклонило обновление")
        time.sleep(.25)
    raise ValueError("Защищённое хранилище не отвечает")

def install(root, manifest, current=VERSION, payload=None, *, rollback=False, envelope=None):
    target = version(manifest["version"])
    if (rollback and target >= version(current)) or (not rollback and target <= version(current)):
        raise ValueError("Уже установлена эта или более новая версия")
    cache = root/"system"/"release-cache"/manifest["package"]
    if payload is None:
        try:
            candidate=cache.read_bytes()
            if len(candidate)==manifest["size"] and hashlib.sha256(candidate).hexdigest()==manifest["sha256"]:
                payload=candidate
        except OSError: pass
    if payload is None: payload = get(FEED + manifest["package"], manifest["size"])
    from .library_guard import backup_library
    backup_library(root,strict=True)
    system = root/"system"
    if guarded():
        protected_import(envelope,payload,manifest["version"])
        try: write_atomic(cache,payload)
        except OSError: pass
        write_atomic(system/"pending-release", (manifest["version"]+"\n").encode())
        return
    releases = system/"releases"
    releases.mkdir(parents=True, exist_ok=True)
    dest = releases/manifest["version"]
    # Reinstallation of a previously downloaded version uses a fresh directory.
    stage = Path(tempfile.mkdtemp(prefix=".incoming-",dir=releases))
    try:
        extract_package(payload, manifest, stage)
        if dest.exists():
            shutil.rmtree(dest)
        stage.rename(dest)
        # Cache verified payload, so future explicit rollbacks can work offline.
        try: write_atomic(cache,payload)
        except OSError: pass
        write_atomic(system/"pending-release", (manifest["version"]+"\n").encode())
    finally:
        if stage.exists(): shutil.rmtree(stage)

def trusted_factory(current=VERSION, path=None):
    """The root-owned base install is a trusted offline rollback candidate."""
    path = FACTORY if path is None else Path(path)
    try:
        # Never trust player-writable factory paths or symlinks.
        for p in (path.parent,path):
            info=p.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode & 0o022:
                return None
        files=list(path.glob("*.py"))
        if not files: return None
        for p in files:
            info=p.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_mode & 0o022:
                return None
        match=re.search(r'^VERSION = "([0-9.]+)"$',(path/"model.py").read_text(),re.M)
        if not match: return None
        v=match.group(1)
        if version("0.4.0")<=version(v)<version(current): return v
    except (OSError,ValueError): pass
    return None

def switch_protected(root, target):
    """Root-owned code needs no copy: select it for the next start."""
    from .library_guard import backup_library
    backup_library(root,strict=True)
    write_atomic(root/"system"/"pending-release",(target+"\n").encode())

def install_factory(root, target, current=VERSION):
    if trusted_factory(current)!=target:
        raise ValueError("Недоступная версия")
    if guarded(): return switch_protected(root,target)
    from .library_guard import backup_library
    backup_library(root,strict=True)
    releases=root/"system"/"releases"
    releases.mkdir(parents=True,exist_ok=True)
    stage=Path(tempfile.mkdtemp(prefix=".factory-",dir=releases))
    try:
        pkg=stage/"bitveyra"; pkg.mkdir()
        for source in FACTORY.glob("*.py"):
            content=source.read_bytes()
            compile(content,str(source),"exec")
            (pkg/source.name).write_bytes(content)
        dest=releases/target
        if dest.exists(): shutil.rmtree(dest)
        stage.rename(dest)
        write_atomic(root/"system"/"pending-release",(target+"\n").encode())
    finally:
        if stage.exists(): shutil.rmtree(stage)

def decode_history(data, key=KEY, current=VERSION):
    """Every release envelope is independently verified with the pinned key."""
    records=json.loads(data)
    if not isinstance(records,list) or len(records)>40:
        raise ValueError("Неизвестный формат обновления")
    choices={}
    for envelope in records:
        raw=json.dumps(envelope,separators=(",",":")).encode()
        manifest=verify_envelope(raw,key)
        v=manifest["version"]
        if version(v)<version(current):
            choices[v]={"version":v,"manifest":manifest,"envelope":raw,"source":"remote"}
    return choices

def available_history(root,current=VERSION,key=KEY,online=True):
    """Merge online signed history, previously verified local cache and factory."""
    choices={}; error=""
    cached=root/"system"/"history.json"
    if online:
        try:
            data=get(FEED+"history.json",1024*1024)
            choices=decode_history(data,key,current)
            try: write_atomic(cached,data)
            except OSError: pass
        except Exception as exc:
            error=str(exc)
    if not choices:
        try: choices=decode_history(cached.read_bytes(),key,current)
        except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError): pass
    for v,item in choices.items():
        m=item["manifest"]
        file=root/"system"/"release-cache"/m["package"]
        try:
            raw=file.read_bytes()
            if len(raw)==m["size"] and hashlib.sha256(raw).hexdigest()==m["sha256"]:
                item["source"]="cached"
        except OSError: pass
    if guarded():
        floor=version(protected_floor())
        choices={v:item for v,item in choices.items() if version(v)>=floor}
        for v in protected_versions():
            if version(v)<version(current): choices[v]={"version":v,"source":"protected"}
    factory=trusted_factory(current)
    if factory and choices.get(factory,{}).get("source")!="protected":
        choices[factory]={"version":factory,"source":"factory"}
    return sorted(choices.values(),key=lambda x:version(x["version"]),reverse=True),error

class UpdateController:
    def __init__(self, root):
        self.root = root
        self.state = "idle"
        self.manifest = None
        self.beta = False
        self.error = ""
        self.last = 0
        self.job = None
        self.history_job = None
        self.history_state = "idle"
        self.history = []
        self.history_error = ""

    def check(self, force=False, *, beta=False):
        if self.job and self.job.is_alive(): return
        if not force and (self.beta or (self.last and time.monotonic() - self.last < 3600)): return
        self.beta = beta
        self.manifest = None
        self.state = "checking"
        self.error = ""
        def run():
            try:
                self.manifest = fetch_manifest(beta=True) if beta else fetch_manifest()
                self.state = "available" if version(self.manifest["version"]) > version(VERSION) else "current"
            except Exception as exc:
                self.error = str(exc)
                self.state = "error"
            finally:
                self.last = time.monotonic()
        self.job = threading.Thread(target=run, daemon=True)
        self.job.start()

    def apply(self):
        if self.state != "available" or not self.manifest: return
        if self.job and self.job.is_alive(): return
        self.state = "installing"
        def run():
            try:
                payload = None
                if self.beta:
                    payload = get(BETA_FEED + self.manifest["package"], self.manifest["size"])
                install(self.root, self.manifest, payload=payload, envelope=self.manifest.get("envelope"))
                self.state = "ready"
            except Exception as exc:
                self.error = str(exc)
                self.state = "error"
        self.job = threading.Thread(target=run, daemon=True)
        self.job.start()

    def load_history(self):
        if self.history_job and self.history_job.is_alive(): return
        self.history_state="checking"
        self.history_error=""
        def run():
            try:
                self.history,self.history_error=available_history(self.root)
                self.history_state="ready"
            except Exception as exc:
                self.history_error=str(exc)
                self.history_state="error"
        self.history_job=threading.Thread(target=run,daemon=True)
        self.history_job.start()

    def rollback(self, choice):
        if (self.job and self.job.is_alive()) or self.state in ("installing","ready"):
            return False
        if not choice or version(choice["version"])>=version(VERSION): return False
        self.state="installing"
        def run():
            try:
                if choice["source"]=="factory":
                    install_factory(self.root,choice["version"])
                elif choice["source"]=="protected":
                    if choice["version"] not in protected_versions(): raise ValueError("Недоступная версия")
                    switch_protected(self.root,choice["version"])
                else:
                    # Revalidate the individual envelope immediately before installation.
                    manifest=verify_envelope(choice["envelope"])
                    if manifest["version"]!=choice["version"]:
                        raise ValueError("Версия не совпадает")
                    install(self.root,manifest,rollback=True,envelope=choice["envelope"])
                self.state="ready"
            except Exception as exc:
                self.error=str(exc)
                self.state="error"
                self.last=time.monotonic()
        self.job=threading.Thread(target=run,daemon=True)
        self.job.start()
        return True
