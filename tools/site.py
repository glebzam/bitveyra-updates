#!/usr/bin/env python3
"""Сайт обновлений BitVeyra OS.

  python3 tools/site.py check            проверить подписи и пакеты всех версий
  python3 tools/site.py build            проверить и пересобрать docs/index.html
  python3 tools/site.py link МАНИФЕСТ    ссылка для подписи версии с телефона (docs/sign/)
  python3 tools/site.py publish ПАПКА    выложить подписанную версию (папка из набора для подписи)

Нужны только Python 3 и openssl. Закрытый ключ не нужен и здесь не хранится.
"""
import base64, hashlib, html, json, re, subprocess, sys, tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
SITE = TOOLS.parent/"docs"
KEY = TOOLS/"update-public.pem"
CHANNELS = {"stable": "updates", "beta": "beta-updates"}
LANGS = {"ru": "Русский", "en": "English", "pl": "Polski", "de": "Deutsch"}
ADDRESS = "https://glebzam.github.io/bitveyra-updates/"
HISTORY_LIMIT = 40  # больше записей консоль не примет


def number(version):
    if not re.fullmatch(r"\d{1,5}\.\d{1,5}\.\d{1,5}", version):
        raise SystemExit(f"Неверная версия: {version}")
    return tuple(map(int, version.split(".")))


def verify(raw, where):
    """Проверить подпись так же, как это делает консоль, и вернуть манифест."""
    envelope = json.loads(raw)
    body = base64.b64decode(envelope["manifest"], validate=True)
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp)/"m").write_bytes(body)
        (Path(tmp)/"s").write_bytes(base64.b64decode(envelope["signature"], validate=True))
        ok = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(KEY), "-signature", f"{tmp}/s", f"{tmp}/m"],
                            capture_output=True).returncode == 0
    if not ok:
        raise SystemExit(f"Подпись не подходит: {where}")
    manifest = json.loads(body)
    number(manifest["version"])
    if manifest.get("schema") != 1 or manifest.get("product") != "BitVeyra OS" \
            or manifest["package"] != f"bitveyra-{manifest['version']}.tar.gz":
        raise SystemExit(f"Неизвестный манифест: {where}")
    return manifest


def check_package(manifest, folder):
    data = (folder/manifest["package"]).read_bytes()
    if len(data) != manifest["size"] or hashlib.sha256(data).hexdigest() != manifest["sha256"]:
        raise SystemExit(f"Пакет повреждён: {folder/manifest['package']}")


def load(channel):
    """Все версии канала от новой к старой: [(манифест, конверт)]."""
    folder = SITE/CHANNELS[channel]
    found = []
    for path in folder.glob("release-*.json"):
        raw = path.read_bytes()
        manifest = verify(raw, path)
        if path.name != f"release-{manifest['version']}.json":
            raise SystemExit(f"Имя файла не совпадает с версией: {path}")
        if (manifest.get("channel") == "beta") != (channel == "beta"):
            raise SystemExit(f"Версия лежит не в своём канале: {path}")
        check_package(manifest, folder)
        found.append((manifest, raw))
    return sorted(found, key=lambda item: number(item[0]["version"]), reverse=True)


def check():
    releases = {channel: load(channel) for channel in CHANNELS}
    for channel, items in releases.items():
        folder = SITE/CHANNELS[channel]
        if verify((folder/"latest.json").read_bytes(), folder/"latest.json") != items[0][0]:
            raise SystemExit(f"latest.json не указывает на последнюю версию: {folder}")
    history = [verify(json.dumps(e).encode(), "history.json")
               for e in json.loads((SITE/"updates/history.json").read_bytes())]
    if history != [m for m, _ in releases["stable"]][:HISTORY_LIMIT]:
        raise SystemExit("history.json не совпадает со списком стабильных версий")
    return releases


def publish(source):
    source = Path(source)
    raw = (source/"latest.json").read_bytes()
    manifest = verify(raw, source/"latest.json")
    check_package(manifest, source)
    channel = manifest.get("channel")
    if channel not in CHANNELS:
        raise SystemExit(f"Неизвестный канал: {channel}")
    current = load(channel)
    if current and number(manifest["version"]) <= number(current[0][0]["version"]):
        raise SystemExit(f"В канале уже есть версия {current[0][0]['version']}")
    folder = SITE/CHANNELS[channel]
    (folder/manifest["package"]).write_bytes((source/manifest["package"]).read_bytes())
    (folder/f"release-{manifest['version']}.json").write_bytes(raw)
    if channel == "stable":
        records = [json.loads(e) for _, e in load(channel)][:HISTORY_LIMIT]
        (folder/"history.json").write_text(json.dumps(records), encoding="utf-8")
    (folder/"latest.json").write_bytes(raw)
    print(f"Добавлена версия {manifest['version']} ({channel})")


def link(path):
    """Манифест целиком лежит в ссылке, поэтому до подписи ничего выкладывать не нужно."""
    raw = Path(path).read_bytes()
    check_package(json.loads(raw), Path(path).resolve().parent)
    print(f"{ADDRESS}sign/#{base64.urlsafe_b64encode(raw).decode().rstrip('=')}")


def build():
    releases = check()
    texts = json.loads((TOOLS/"texts.json").read_text(encoding="utf-8"))
    words = {lang: {key: value[lang] for key, value in texts["ui"].items()} for lang in LANGS}

    def tag(name, key, attrs=""):
        return f'<{name}{attrs} data-i="{key}">{html.escape(words["ru"][key])}</{name}>'

    def article(manifest, channel, latest):
        version = manifest["version"]
        info = texts["releases"].get(version, {})
        notes = info.get("notes") or {lang: manifest["notes"].splitlines() for lang in LANGS}
        rows = []
        for i, _ in enumerate(notes["ru"]):
            key = f"n{version}_{i}"
            for lang in LANGS:
                words[lang][key] = notes[lang][i]
            rows.append(tag("li", key))
        badge = tag("span", "betaBadge", ' class="badge"') if channel == "beta" else \
            tag("span", "latest", ' class="badge"') if latest else ""
        date = info.get("date")
        shown = f'<time class="date" datetime="{date}">{".".join(reversed(date.split("-")))}</time>' if date else ""
        folder = CHANNELS[channel]
        extra = ""
        if version == "0.5.4":
            extra = (f'<p>{tag("span", "sandbox")} <code>python3 security/probe-isolation.py</code></p>'
                     f'<p>{tag("a", "sandboxDownload", " href=" + chr(34) + "testing/BitVeyra-OS-0.5.4-Sandbox-Dev.zip" + chr(34) + " download")}</p>')
        return (f'<article class="release{" latest" if latest else ""}" id="v{version}"><div class="heading">'
                f'<h2>v{version}</h2>{badge}{shown}</div><ul>{"".join(rows)}</ul>{extra}<div class="assets">'
                f'<a class="download" href="{folder}/{manifest["package"]}" download>{manifest["package"]}</a>'
                f'<span class="meta">{round(manifest["size"]/1024)} KB</span>'
                f'{tag("a", "manifest", f" href={chr(34)}{folder}/release-{version}.json{chr(34)}")}</div></article>')

    items = [(m, channel, i == 0) for channel, found in releases.items() for i, (m, _) in enumerate(found)]
    items.sort(key=lambda item: number(item[0]["version"]), reverse=True)
    articles = "\n".join(article(*item) for item in items)
    tracks = "".join(f'<div class="track"><span class="dot"></span><span>{tag("span", channel)} · '
                     f'{found[0][0]["version"]}</span></div>' for channel, found in releases.items())
    options = "".join(f'<option value="{k}">{v}</option>' for k, v in LANGS.items())
    data = json.dumps(words, ensure_ascii=False).replace("<", "\\u003c")
    page = f'''<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#0d1320"><link rel="icon" href="data:,"><title>BitVeyra OS — Releases</title>
<style>
{(TOOLS/"style.css").read_text(encoding="utf-8").strip()}
</style></head>
<body><header><nav><a class="brand" href="./">BITVEYRA <span>OS</span></a><select id="lang" aria-label="Language">{options}</select></nav></header>
<main class="wrap"><div class="intro">{tag("h1", "title")}{tag("p", "intro")}{tracks}</div>
{articles}
<footer>{tag("p", "note")}{tag("a", "feed", ' href="updates/latest.json"')} · {tag("a", "betaFeed", ' href="beta-updates/latest.json"')} · {tag("a", "history", ' href="updates/history.json"')}</footer></main>
<script>
const texts={data};
const nodes=[...document.querySelectorAll("[data-i]")],select=document.getElementById("lang");
function show(v){{if(!texts[v])v="ru";document.documentElement.lang=v;select.value=v;for(const e of nodes)e.textContent=texts[v][e.dataset.i];try{{localStorage.setItem("bitveyra-lang",v)}}catch{{}}}}
let preferred="ru";try{{preferred=localStorage.getItem("bitveyra-lang")||"ru"}}catch{{}}show(preferred);select.addEventListener("change",()=>show(select.value));
</script></body></html>
'''
    (SITE/"index.html").write_text(page, encoding="utf-8")
    print("Готово: " + ", ".join(f"{c} {f[0][0]['version']}" for c, f in releases.items()))


if __name__ == "__main__":
    command = sys.argv[1:]
    if command == ["check"]:
        check()
        print("Все подписи и пакеты в порядке")
    elif command == ["build"]:
        build()
    elif len(command) == 2 and command[0] == "link":
        link(command[1])
    elif len(command) == 2 and command[0] == "publish":
        publish(command[1])
        build()
    else:
        raise SystemExit(__doc__)
