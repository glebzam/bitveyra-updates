#!/usr/bin/python3
"""BitVeyra verified release store and session starter.

Two roles, both started with /usr/bin/python3 -I -B on a root-owned copy:
  import   root, no network. Checks the signature of a release that the menu left
           in the inbox and stores its code where the player account cannot change it.
  system   root, started after an import and at boot. A signed release can carry a newer
           copy of this protection (bitveyra/system_files.py); it is installed here, so
           the owner never needs a terminal. Older copies are ignored.
  session  the player account. Starts the menu from the store, returns to the
           previous version if a new one does not come up. Refuses to run as root.
Which stored release to start is remembered in the player's folder. That is safe:
everything in the store is signed and not older than the floor.
"""
import argparse
import ast
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time

STORE = Path("/var/lib/bitveyra-secure")
KEYS = Path("/opt/bitveyra-secure")
INBOX = Path("/var/lib/bitveyra-inbox")
BASE = Path("/opt/bitveyra")
# The first release that knows how to update through this store. A signed release
# can raise the floor with "min_version" to withdraw older, vulnerable ones.
FIRST = "0.5.10"
KEEP = 5
RESTART = 42
LIMIT = 16 * 1024 * 1024
META = 65536
REQUIRED = {"bitveyra/"+n+".py" for n in ("__init__","__main__","model","launcher","updater")}
VERSION = re.compile(r"(?:0|[1-9][0-9]{0,4})\.(?:0|[1-9][0-9]{0,4})\.(?:0|[1-9][0-9]{0,4})")
SAFE_ENV = {"PATH":"/usr/bin:/bin", "LANG":"C.UTF-8", "LC_ALL":"C.UTF-8"}

class SecurityError(ValueError):
    pass

def check(ok, message):
    if not ok:
        raise SecurityError(message)

def version(value):
    check(isinstance(value,str) and VERSION.fullmatch(value), "Invalid version")
    return value

def number(value):
    return tuple(map(int,version(value).split(".")))

def unique_json(raw):
    def pairs(xs):
        result={}
        for k,v in xs:
            check(k not in result, "Duplicate JSON key")
            result[k]=v
        return result
    obj=json.loads(raw, object_pairs_hook=pairs, parse_constant=lambda v: check(False,"Invalid JSON constant"))
    check(isinstance(obj,dict),"Expected JSON object")
    return obj

def read_file(path, limit, uid=None):
    """Bounded, regular, non-symlink input. Nonblocking avoids FIFO/device hangs."""
    fd=os.open(path, os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    with os.fdopen(fd,"rb") as f:
        info=os.fstat(f.fileno())
        check(stat.S_ISREG(info.st_mode),"Not a regular file")
        if uid is not None:
            check(info.st_uid==uid and not info.st_mode&0o022 and info.st_nlink==1,
                  "Untrusted file permissions or hard link")
        check(info.st_size<=limit,"File exceeds size limit")
        data=f.read(limit+1)
        check(len(data)<=limit,"File exceeds size limit")
        return data

def trusted_dir(path, uid=0):
    info=path.lstat()
    check(stat.S_ISDIR(info.st_mode) and info.st_uid==uid and not info.st_mode&0o022,
          "Untrusted directory: "+str(path))

def trusted_chain(path):
    check(path.is_absolute(),"Expected absolute path")
    for p in [*reversed(path.parents),path]:
        trusted_dir(p)

def verify(envelope, field, key):
    check(len(envelope)<=META,"Envelope exceeds limit")
    obj=unique_json(envelope)
    check(set(obj)=={field,"signature"},"Unexpected envelope fields")
    raw=base64.b64decode(obj[field],validate=True)
    sig=base64.b64decode(obj["signature"],validate=True)
    check(len(raw)<=32768 and len(sig)==384,"Invalid signature format")
    # Use fixed binaries/environment; never consult untrusted PATH or OpenSSL config.
    with tempfile.TemporaryDirectory(dir="/tmp") as name:
        d=Path(name)
        (d/"message").write_bytes(raw)
        (d/"signature").write_bytes(sig)
        result=subprocess.run(["/usr/bin/openssl","dgst","-sha256","-verify",str(key),
                              "-signature",str(d/"signature"),str(d/"message")],
                              env=SAFE_ENV,stdin=subprocess.DEVNULL,capture_output=True,timeout=10)
        check(result.returncode==0,"Invalid signature")
    data=unique_json(raw)
    check(type(data.get("schema")) is int and data["schema"]==1 and data.get("product")=="BitVeyra OS",
          "Unknown signed metadata format")
    return data,raw

def release_metadata(envelope,key):
    m,_=verify(envelope,"manifest",key)
    v=version(m.get("version"))
    check(m.get("package")==f"bitveyra-{v}.tar.gz","Unexpected package name")
    check(isinstance(m.get("sha256"),str) and re.fullmatch("[0-9a-f]{64}",m["sha256"]),"Invalid digest")
    check(type(m.get("size")) is int and 0<m["size"]<=LIMIT,"Invalid package size")
    if "min_version" in m:
        check(number(m["min_version"])<=number(v),"Invalid minimum version")
    return m

def files_from_package(payload,m):
    check(len(payload)==m["size"] and hashlib.sha256(payload).hexdigest()==m["sha256"],"Package digest mismatch")
    result={}; total=0
    with tarfile.open(fileobj=io.BytesIO(payload),mode="r:gz") as t:
        for member in t:
            name=member.name
            check(member.isfile() and not member.issparse() and re.fullmatch(r"bitveyra/[a-zA-Z0-9_]+\.py",name)
                  and name not in result,"Unsafe archive member")
            check(len(result)<100 and 0<=member.size<=LIMIT-total,"Archive exceeds limit")
            raw=t.extractfile(member).read(member.size+1)
            check(len(raw)==member.size,"Truncated archive member")
            total+=len(raw); result[name]=raw
    check(REQUIRED<=result.keys(),"Missing release files")
    check(re.search(rb'^VERSION = "'+m["version"].encode()+rb'"$',result["bitveyra/model.py"],re.M),
          "Version mismatch")
    return result

def sync_dir(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try: os.fsync(fd)
    finally: os.close(fd)

def atomic(path,data,mode=0o644):
    fd,name=tempfile.mkstemp(prefix=".pending-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            os.fchmod(f.fileno(),mode)
            f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(name,path)
        sync_dir(path.parent)
    finally:
        if os.path.exists(name): os.unlink(name)

class Store:
    def __init__(self, path=STORE, keys=KEYS, *, uid=0):
        self.path=Path(path); self.uid=uid
        self.releases=self.path/"releases"
        self.key=Path(keys)/"release-public.pem"
        # Test uid is injectable in unit tests only; CLI always uses fixed uid/path.
        for directory in (self.path,Path(keys)):
            trusted_chain(directory) if uid==0 else trusted_dir(directory,uid)
        trusted_dir(self.releases,uid)

    def floor(self):
        # Setup creates the file, so a missing one is damage and not "no limit".
        value=read_file(self.path/"floor",64,self.uid).decode().strip()
        return max(value,FIRST,key=number)

    def folder(self,v):
        """An installed release that may be started, or None."""
        try:
            check(number(v)>=number(self.floor()),"Release withdrawn")
            folder=self.releases/v
            for p in (folder,folder/"bitveyra"):trusted_dir(p,self.uid)
            read_file(folder/"bitveyra/launcher.py",LIMIT,self.uid)
            return folder
        except (OSError,ValueError):return None

    def verify_release(self,v):
        dest=self.releases/version(v)
        trusted_dir(dest,self.uid); trusted_dir(dest/"bitveyra",self.uid)
        check({p.name for p in dest.iterdir()}=={"release.json","package.tar.gz","bitveyra"},"Unexpected release files")
        m=release_metadata(read_file(dest/"release.json",META,self.uid),self.key)
        check(m["version"]==v,"Release directory mismatch")
        expected=files_from_package(read_file(dest/"package.tar.gz",LIMIT,self.uid),m)
        actual={str(p.relative_to(dest)) for p in (dest/"bitveyra").iterdir()}
        check(actual==expected.keys(),"Unexpected or missing installed code")
        for name,raw in expected.items():
            check(read_file(dest/name,LIMIT,self.uid)==raw,"Installed release modified: "+name)
        return dest

    def import_release(self,envelope,payload):
        check(os.geteuid()==self.uid,"Administrator required")
        m=release_metadata(envelope,self.key); v=m["version"]
        check(number(v)>=number(self.floor()),"Release withdrawn")
        expected=files_from_package(payload,m)
        dest=self.releases/v
        for old in self.releases.glob(".incoming-*"):shutil.rmtree(old)
        # Never replace an installed version, even if a publisher reuses a number.
        if dest.exists():
            self.verify_release(v)
            check(read_file(dest/"package.tar.gz",LIMIT,self.uid)==payload,"Version already registered with different code")
        else:
            stage=Path(tempfile.mkdtemp(prefix=".incoming-",dir=self.releases))
            try:
                (stage/"bitveyra").mkdir(mode=0o755)
                for name,raw in expected.items():atomic(stage/name,raw)
                atomic(stage/"release.json",envelope)
                atomic(stage/"package.tar.gz",payload)
                os.chmod(stage/"bitveyra",0o755); os.chmod(stage,0o755); sync_dir(stage)
                stage.rename(dest); sync_dir(self.releases)
            finally:
                if stage.exists():shutil.rmtree(stage)
        floor=max(self.floor(),m.get("min_version",FIRST),key=number)
        atomic(self.path/"floor",(floor+"\n").encode())
        self.prune(v)
        return v

    def prune(self,fresh):
        """Drop withdrawn releases and all but the newest ones."""
        installed=sorted((p.name for p in self.releases.iterdir() if VERSION.fullmatch(p.name)),key=number,reverse=True)
        floor=number(self.floor())
        for i,v in enumerate(installed):
            if v!=fresh and (i>=KEEP or number(v)<floor):shutil.rmtree(self.releases/v)

ERRORS=(OSError,ValueError,TypeError,KeyError,AttributeError,EOFError,tarfile.TarError,subprocess.SubprocessError)

def system_files(raw):
    """Read LEVEL and FILES as plain data. The module itself is never executed."""
    values={}
    for node in ast.parse(raw).body:
        if isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0],ast.Name):
            values[node.targets[0].id]=ast.literal_eval(node.value)
    level,files=values.get("LEVEL"),values.get("FILES")
    check(type(level) is int and 0<level<100000 and isinstance(files,dict) and 0<len(files)<=50,"Invalid system files")
    for name,text in files.items():
        check(isinstance(name,str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}",name) and isinstance(text,str),
              "Invalid system file")
    check("protect.sh" in files and files.get("level","").strip()==str(level),"Incomplete system files")
    return level,files

def update_system(store,run=subprocess.run):
    """Install the protection from the newest stored release if it is newer than ours."""
    check(os.geteuid()==store.uid,"Administrator required")
    versions=[p.name for p in store.releases.iterdir() if VERSION.fullmatch(p.name) and store.folder(p.name)]
    if not versions:return None
    path=store.verify_release(max(versions,key=number))/"bitveyra/system_files.py"
    try:level,files=system_files(read_file(path,LIMIT,store.uid))
    except FileNotFoundError:return None
    try:installed=int(read_file(store.path/"system-level",64,store.uid))
    except FileNotFoundError:installed=0
    if level<=installed:return None
    for old in store.path.glob(".system-*"):shutil.rmtree(old)
    with tempfile.TemporaryDirectory(prefix=".system-",dir=store.path) as name:
        for file,text in files.items():atomic(Path(name)/file,text.encode())
        result=run(["/bin/bash",str(Path(name)/"protect.sh")],cwd="/",stdin=subprocess.DEVNULL,timeout=900,
                   env={"PATH":"/usr/sbin:/usr/bin:/sbin:/bin","LANG":"C.UTF-8","HOME":"/root"})
    check(result.returncode==0,"System update failed")
    return level

def discard(path):
    """The inbox belongs to the player, who may leave anything under this name."""
    try:path.unlink()
    except FileNotFoundError:pass
    except (IsADirectoryError,PermissionError):shutil.rmtree(path)

def import_inbox(store,inbox=INBOX):
    """Answer one request from the menu. The answer is readable, not writable, for it."""
    answer={"request":"","version":None,"error":None}
    try:
        raw=read_file(inbox/"request",64)
        ticket=raw.decode("ascii")
        check(re.fullmatch("[0-9a-f]{32}",ticket),"Invalid request")
        answer["request"]=ticket
        answer["version"]=store.import_release(read_file(inbox/"release.json",META),read_file(inbox/"package.tar.gz",LIMIT))
    except ERRORS as e:answer["error"]=str(e)[:300]
    finally:
        for name in ("request","release.json","package.tar.gz"):discard(inbox/name)
    atomic(store.path/"result.json",json.dumps(answer).encode())
    return answer

class Session:
    """Start the selected release; keep it only after its first healthy frame."""
    def __init__(self,store,home,base=BASE,python="/usr/bin/python3"):
        self.store=store; self.data=Path(home)/"BitVeyra"; self.system=self.data/"system"
        self.base=base; self.python=python; self.home=Path(home)

    def base_version(self):
        try:return re.search(r'^VERSION = "([0-9.]+)"$',(self.base/"bitveyra/model.py").read_text(),re.M).group(1)
        except (OSError,AttributeError):return None

    def folder(self,v):
        return self.store.folder(v) or (self.base if v==self.base_version() else None)

    def read(self,name):
        try:v=read_file(self.system/name,64).decode("ascii").strip()
        except (OSError,ValueError):return None
        return v if VERSION.fullmatch(v) and self.folder(v) else None

    def write(self,name,value):
        path=self.system/name
        if value:atomic(path,(value+"\n").encode())
        else:path.unlink(missing_ok=True)

    def environment(self,folder):
        # Nothing from the player's folder may add code: no PYTHONPATH or LD_* from
        # outside, no user site-packages.
        keep=("USER","LOGNAME","DISPLAY","XAUTHORITY","XDG_RUNTIME_DIR","XDG_SESSION_ID","XDG_SEAT","XDG_VTNR",
              "XDG_SESSION_TYPE","DBUS_SESSION_BUS_ADDRESS","LANG","LC_ALL","SDL_AUDIODRIVER","SDL_VIDEODRIVER")
        env={k:os.environ[k] for k in keep if k in os.environ}
        env.update(HOME=str(self.home),PATH="/usr/bin:/bin",PYTHONPATH=str(folder),PYTHONNOUSERSITE="1",
                   PYTHONDONTWRITEBYTECODE="1",BITVEYRA_GUARDED="1",BITVEYRA_SUPERVISED="1",BITVEYRA_DATA=str(self.data))
        return env

    def run(self,release,pending,active):
        folder=self.folder(release) if release else self.base
        marker=self.system/"boot-ok"
        marker.unlink(missing_ok=True)
        child=subprocess.Popen([self.python,"-m","bitveyra"],cwd=folder,env=self.environment(folder))
        promoted=False
        while child.poll() is None:
            if pending and not promoted:
                try:healthy=read_file(marker,64).decode("ascii").strip()==pending
                except (OSError,ValueError):healthy=False
                if healthy:
                    self.write("previous-release",active); self.write("active-release",pending)
                    # Remove only this request; a newer one may already exist.
                    if self.read("pending-release")==pending:self.write("pending-release",None)
                    promoted=True
            time.sleep(.25)
        return child.returncode,promoted

    def loop(self):
        self.system.mkdir(parents=True,exist_ok=True)
        while True:
            pending,active=self.read("pending-release"),self.read("active-release")
            release=pending or active
            status,promoted=self.run(release,pending,active)
            if pending and not promoted:
                if self.read("pending-release")==pending:self.write("pending-release",None)
                if status==0:return 0
                continue
            if status==RESTART:continue
            if status!=0 and release:
                previous=self.read("previous-release")
                self.write("active-release",None if previous==release else previous)
                self.write("previous-release",None)
                continue
            return status

def main():
    parser=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action",choices=("import","system","session","status"))
    action=parser.parse_args().action
    if action=="import":
        check(os.geteuid()==0,"Administrator required")
        os.umask(0o022)
        answer=import_inbox(Store())
        print(json.dumps(answer))
        return 0
    store=Store()
    if action=="system":
        os.umask(0o022)
        print("system level:",update_system(store) or "no change")
        return 0
    if action=="status":
        for p in sorted(store.releases.iterdir()):
            if VERSION.fullmatch(p.name):store.verify_release(p.name);print(p.name,"OK")
        print("floor",store.floor())
        return 0
    check(os.geteuid()!=0,"Never launch release code as root")
    return Session(store,Path.home()).loop()

if __name__=="__main__":
    try:sys.exit(main())
    except ERRORS as e:
        print("BitVeyra guard:",e,file=sys.stderr)
        sys.exit(1)
