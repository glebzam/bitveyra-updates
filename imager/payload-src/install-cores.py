#!/usr/bin/env python3
"""Download explicitly requested missing cores from the official Libretro buildbot.
Run as the gaming user, never root. Prefer the distribution's packages.
The launcher accepts only root-owned cores: setup.sh installs the output directory.
"""
import argparse
import io
import os
import platform
import sys
import urllib.request
import zipfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from bitveyra.model import PLATFORMS, find_core

MAX_BYTES=80*1024*1024
PRIMARY={"nes":"nestopia","snes":"snes9x2005_plus","sega":"genesis_plus_gx",
         "gb":"gambatte","gba":"mgba","psx":"pcsx_rearmed","dos":"dosbox_pure"}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("platforms",nargs="*",choices=None,help="System IDs; empty = all missing cores")
    parser.add_argument("--output",type=Path,required=True,help="Existing directory for downloaded cores")
    args=parser.parse_args()
    if os.geteuid()==0:
        parser.error("Run as your game user, without sudo.")
    # dpkg reports actual userland architecture, unlike uname on 64-bit kernels.
    import subprocess
    arch=subprocess.check_output(["dpkg","--print-architecture"],text=True).strip()
    if arch!="arm64":
        parser.error("This downloader targets 64-bit Raspberry Pi OS (arm64). Install matching cores manually on other architectures.")
    targets=args.platforms or list(PRIMARY)
    if any(p not in PRIMARY for p in targets):
        parser.error("Use: "+", ".join(PRIMARY))
    failed=[]
    for p in PLATFORMS:
        if p.id not in targets: continue
        if core:=find_core(args.output,p.cores,system_only=True):
            print(f"{p.id}: already installed ({core.name})"); continue
        name=PRIMARY[p.id]+"_libretro.so"
        url=f"https://buildbot.libretro.com/nightly/linux/aarch64/latest/{name}.zip"
        print(f"{p.id}: {url}",flush=True)
        try:
            req=urllib.request.Request(url,headers={"User-Agent":"BitVeyra/0.5.12"})
            with urllib.request.urlopen(req,timeout=40) as response:
                payload=response.read(MAX_BYTES+1)
            if len(payload)>MAX_BYTES: raise ValueError("archive too large")
            with zipfile.ZipFile(io.BytesIO(payload)) as z:
                entries=[x for x in z.infolist() if Path(x.filename).name==name and not x.is_dir()]
                if len(entries)!=1 or entries[0].file_size>MAX_BYTES: raise ValueError("unexpected archive")
                binary=z.read(entries[0])
            # ELF64, little-endian, AArch64 machine ID 183.
            if len(binary)<20 or binary[:6]!=b"\x7fELF\x02\x01" or int.from_bytes(binary[18:20],"little")!=183:
                raise ValueError("not an AArch64 ELF library")
            out=args.output/name
            temporary=out.with_suffix(".tmp")
            temporary.write_bytes(binary)
            temporary.replace(out)
            print(f"  installed {out}")
        except Exception as exc:
            failed.append(p.id); print(f"  failed: {exc}",file=sys.stderr)
    if failed:
        print("Unavailable: "+", ".join(failed)+"; install matching cores manually.",file=sys.stderr)
        return 1
    return 0
if __name__=="__main__":
    raise SystemExit(main())
