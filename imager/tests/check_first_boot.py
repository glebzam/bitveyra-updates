"""The written files are what cloud-init expects."""
import base64, subprocess, sys, yaml, tempfile
from email import message_from_bytes
u, n, payload = (open(p, "rb").read() for p in sys.argv[1:4])
parts = message_from_bytes(u).get_payload()
cfg = yaml.safe_load(parts[0].get_payload(decode=True)); script = parts[1].get_payload(decode=True).decode()
user = cfg["users"][0]
salt = user["passwd"].split("$")[2]
assert subprocess.check_output(["openssl", "passwd", "-6", "-salt", salt, "Пароль-123"], text=True).strip() == user["passwd"] and user["name"] == "bitveyra-admin"
assert "Пароль" not in u.decode() and base64.b64decode(script.split("<<'BITVEYRA_PAYLOAD'")[1].split("\n", 1)[1].split("\nBITVEYRA_PAYLOAD")[0]) == payload
subprocess.run(["bash", "-n"], input=script.encode(), check=True)
ap = yaml.safe_load(n)["network"]["wifis"]["wlan0"]["access-points"]
assert ap == {'Дом "5" \\ & <x>': {"password": 'pass: #word"1'}}, ap
for data, kind in ((parts[0].get_payload(decode=True), "cloud-config"), (n, "network-config")):
    with tempfile.NamedTemporaryFile() as f:
        f.write(data); f.flush()
        r = subprocess.run(["cloud-init", "schema", "-c", f.name, "-t", kind], capture_output=True, text=True); print(kind, r.returncode, (r.stdout + r.stderr).strip()[-300:])
print("ok first boot files")
