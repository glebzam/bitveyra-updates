"use strict";
// Подпись релизов BitVeyra OS на телефоне. Страница ничего не отправляет в сеть: это запрещает её CSP.
// Ключ хранится в IndexedDB как неизвлекаемый CryptoKey: им можно подписывать, но прочитать его нельзя.

// Открытый ключ консолей, тот же, что в tools/update-public.pem.
const PUBLIC_KEY = "MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAufzrUHRW4hOshcWY54Le+5CrwINzMcxyRlSanjAb5Fqyglnx1adEdo8A3poUuorOrJlg6iskA06nHfBUWPGdGASOZu9VM6ihJPAMmiAk8K8Bu1FBFawqwla0AkbTUjzO6e7ZS6FW7epYQ+iVD7N1kHwIin9LwE3yW9ygII0p2SYCmMOvPtOohoUPHSU4aB394e4vxwg/HSfZfkDzcoq1P62eNf16Y58KW+pBXYb8kn8EriRNEvYiqc07uFhifNvYXnevlPaQihhsF8uWWt/f2Ae2ivjreofMllVax2Uu7HaqRRzMC96F0X8IN4cYqzj0RRTjQ5HAjYLSX9BbfUsTvGu/d4b6y3gXL9lP2cgBATQKNi7RXrNyza6f6puTZJ65M6KF+LUczz6Sp3nRkYmIcs9qcpJPyv37JAPxMJgvT6VCrA6gpTleO7M0MHu5Sjt7LGiXxVcol3w5caC64KxcDykVRz7L2rvcHjjSfF8MxY9++8dSsEDV4PCxE3TihMf5AgMBAAE=";
const ALGORITHM = {name: "RSASSA-PKCS1-v1_5", hash: "SHA-256"};
const CHANNELS = {stable: "Стабильный", beta: "Бета"};
const $ = id => document.getElementById(id);
let key = null, release = null;

const toBase64 = bytes => btoa(String.fromCharCode(...bytes));
const fromBase64 = text => Uint8Array.from(atob(text), c => c.charCodeAt(0));

function say(text, bad = false) {
  $("message").textContent = text;
  $("message").className = bad ? "bad" : "";
  $("message").hidden = !text;
}

function store(mode, action) {
  return new Promise((resolve, reject) => {
    const opening = indexedDB.open("bitveyra-sign", 1);
    opening.onupgradeneeded = () => opening.result.createObjectStore("keys");
    opening.onerror = () => reject(opening.error);
    opening.onsuccess = () => {
      const db = opening.result, transaction = db.transaction("keys", mode);
      const request = action(transaction.objectStore("keys"));
      transaction.oncomplete = () => { db.close(); resolve(request.result); };
      transaction.onabort = () => { db.close(); reject(transaction.error); };
    };
  });
}

function der(tag, body) {
  const n = body.length;
  const size = n < 128 ? [n] : n < 256 ? [0x81, n] : [0x82, n >> 8, n & 255];
  return Uint8Array.from([tag, ...size, ...body]);
}

function readPem(text) {
  if (text.includes("ENCRYPTED")) throw Error("Ключ защищён паролем. Такие ключи страница не поддерживает.");
  const found = text.match(/-----BEGIN ([A-Z ]+)-----([\s\S]+?)-----END \1-----/);
  if (!found) throw Error("Это не файл ключа в формате PEM.");
  const body = fromBase64(found[2].replace(/\s/g, ""));
  if (found[1] === "PRIVATE KEY") return body;
  if (found[1] !== "RSA PRIVATE KEY") throw Error("Нужен закрытый ключ, а в файле другой: " + found[1]);
  const rsa = [2, 1, 0, 0x30, 0x0d, 6, 9, 0x2a, 0x86, 0x48, 0x86, 0xf7, 0x0d, 1, 1, 1, 5, 0];
  return der(0x30, [...rsa, ...der(4, body)]);
}

// Подписать и сразу проверить открытым ключом консолей.
async function signBytes(privateKey, bytes) {
  const signature = new Uint8Array(await crypto.subtle.sign(ALGORITHM.name, privateKey, bytes));
  const publicKey = await crypto.subtle.importKey("spki", fromBase64(PUBLIC_KEY), ALGORITHM, false, ["verify"]);
  if (!await crypto.subtle.verify(ALGORITHM.name, publicKey, signature, bytes))
    throw Error("Это другой ключ: он не подходит к BitVeyra OS.");
  return signature;
}

async function addKey(file) {
  if (file.size > 20000) throw Error("Это не файл ключа.");
  const body = readPem(await file.text());
  let added;
  try {
    added = await crypto.subtle.importKey("pkcs8", body, ALGORITHM, false, ["sign"]);
  } catch {
    throw Error("Не удалось прочитать ключ: файл повреждён или это не ключ RSA.");
  } finally {
    body.fill(0);
  }
  await signBytes(added, new TextEncoder().encode("BitVeyra key check"));
  await store("readwrite", keys => keys.put(added, "release"));
  try { await navigator.storage.persist(); } catch { /* браузер решит сам */ }
  key = added;
  say("Ключ добавлен. Теперь удалите файл ключа с телефона, а копию на компьютере оставьте.");
}

// Подписываются ровно те байты, что пришли в ссылке, поэтому манифест не пересобирается.
function readRelease(text) {
  const code = text.trim().split("#").pop();
  let bytes, manifest;
  try {
    bytes = fromBase64(code.replace(/-/g, "+").replace(/_/g, "/"));
    manifest = JSON.parse(new TextDecoder("utf-8", {fatal: true}).decode(bytes));
  } catch {
    throw Error("Ссылка повреждена. Скопируйте её из чата целиком.");
  }
  const version = /^\d{1,5}\.\d{1,5}\.\d{1,5}$/;
  const m = manifest;
  if (!m || m.schema !== 1 || m.product !== "BitVeyra OS" || !version.test(m.version)
      || m.package !== `bitveyra-${m.version}.tar.gz` || !Number.isInteger(m.size) || m.size <= 0
      || !/^[0-9a-f]{64}$/.test(m.sha256) || typeof m.notes !== "string" || !Object.hasOwn(CHANNELS, m.channel)
      || (m.min_version !== undefined && !version.test(m.min_version)))
    throw Error("Это не релиз BitVeyra OS.");
  const known = ["schema", "product", "version", "package", "size", "sha256", "notes", "channel", "min_version"];
  const extra = Object.keys(m).filter(name => !known.includes(name));
  if (extra.length) throw Error("В релизе есть незнакомые поля: " + extra.join(", "));
  return {bytes, manifest};
}

function show() {
  $("setup").hidden = !!key;
  $("keyRow").hidden = !key;
  $("ask").hidden = !key || !!release;
  $("release").hidden = !release;
  $("sign").disabled = !key;
  if (!release) return;
  const m = release.manifest;
  $("version").textContent = "BitVeyra OS " + m.version;
  $("notes").textContent = m.notes;
  $("channel").textContent = CHANNELS[m.channel];
  $("size").textContent = Math.round(m.size / 1024) + " КБ";
  $("floorName").hidden = $("floor").hidden = !m.min_version;
  $("floor").textContent = m.min_version || "";
  $("hash").textContent = m.sha256;
}

function openRelease(text) {
  $("done").hidden = true;
  release = null;
  try { release = readRelease(text); say(""); } catch (error) { say(error.message, true); }
  show();
}

async function run(action) {
  try { await action(); } catch (error) { say(error.message || String(error), true); }
  show();
}

$("file").addEventListener("change", () => run(async () => {
  const file = $("file").files[0];
  if (file) await addKey(file);
  $("file").value = "";
}));
$("open").addEventListener("click", () => openRelease($("link").value));
$("other").addEventListener("click", () => { release = null; $("link").value = ""; $("done").hidden = true; say(""); show(); });
$("sign").addEventListener("click", () => run(async () => {
  const {bytes} = release;
  const signature = await signBytes(key, bytes);
  $("result").value = `{"manifest": "${toBase64(bytes)}", "signature": "${toBase64(signature)}"}`;
  $("done").hidden = false;
  say("");
  $("done").scrollIntoView();
}));
$("copy").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText($("result").value);
    $("copy").textContent = "Скопировано";
    setTimeout(() => { $("copy").textContent = "Скопировать подпись"; }, 2000);
  } catch {
    $("result").select();
    say("Скопируйте выделенный текст вручную.", true);
  }
});
let armed = 0;
$("forget").addEventListener("click", () => run(async () => {
  if (Date.now() - armed > 5000) {
    armed = Date.now();
    $("forget").textContent = "Точно удалить?";
    setTimeout(() => { $("forget").textContent = "Удалить ключ"; }, 5000);
    return;
  }
  armed = 0;
  await store("readwrite", keys => keys.delete("release"));
  key = null;
  say("Ключ удалён с этого телефона.");
}));
addEventListener("hashchange", () => openRelease(location.hash));

run(async () => {
  if (!window.isSecureContext || !crypto.subtle) throw Error("Откройте страницу по адресу https.");
  key = await store("readonly", keys => keys.get("release")) || null;
  if (location.hash.length > 1) openRelease(location.hash);
});
