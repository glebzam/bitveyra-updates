"""Builds BitVeyra-Imager.exe (.NET Framework 4.x, Windows 10/11) with Mono's C# compiler."""
import pathlib, struct, subprocess, sys
root = pathlib.Path(__file__).resolve().parent
out = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else root / "BitVeyra-Imager.exe")
def entry(kind, name, data):
    head = struct.pack("<HHHHIHHII", 0xFFFF, kind, 0xFFFF, name, 0, 0x1030, 0, 0, 0)
    blob = struct.pack("<II", len(data), len(head) + 8) + head + data
    return blob + b"\0" * (-len(blob) % 4)
res = out.with_suffix(".res")
res.write_bytes(entry(0, 0, b"") + entry(24, 1, (root / "app.manifest").read_bytes()))
subprocess.run(["mcs", "-langversion:5", "-target:winexe", "-platform:anycpu", "-optimize+", "-warnaserror", f"-out:{out}", f"-win32res:{res}",
    "-r:System.dll,System.Core.dll,System.Drawing.dll,System.Windows.Forms.dll,System.Web.Extensions.dll",
    f"-resource:{root/'payload.tar.gz'},payload.tar.gz", f"-resource:{root/'bootstrap.sh'},bootstrap.sh",
    *map(str, sorted((root / "src").glob("*.cs")))], check=True)
res.unlink()
print(out, out.stat().st_size)
