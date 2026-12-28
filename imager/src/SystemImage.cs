using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;

namespace BitVeyra {
public delegate void Progress(string stage, long done, long total);

public sealed class SystemImage {
    public string Url, Sha256;
    public long Size, DownloadSize;

    const string ListUrl = "https://downloads.raspberrypi.com/os_list_imagingutility_v4.json";
    static readonly Regex Name = new Regex(@"^https://downloads\.raspberrypi\.(com|org)/raspios_lite_arm64/images/[\w.-]+/(\d{4}-\d\d-\d\d)-raspios-trixie-arm64-lite\.img\.xz$");

    // Used when the list cannot be read or no longer offers a Trixie image.
    public static SystemImage Known() {
        return new SystemImage {
            Url = "https://downloads.raspberrypi.com/raspios_lite_arm64/images/raspios_lite_arm64-2026-12-24/2026-12-24-raspios-trixie-arm64-lite.img.xz",
            Sha256 = "69072357374f4df946173d78f7adfec745111879dabd5f0856137e4b2dc0c25b", Size = 3120562176, DownloadSize = 555581064
        };
    }

    // Newest Raspberry Pi OS Lite 64-bit (Trixie) from the list that the official Imager uses.
    public static SystemImage Pick(string json) {
        var parser = new JavaScriptSerializer { MaxJsonLength = 16 << 20 };
        SystemImage best = null; string bestDate = "";
        var todo = new Stack<object>();
        todo.Push(parser.DeserializeObject(json));
        while (todo.Count > 0) {
            object o = todo.Pop();
            var list = o as object[];
            if (list != null) { foreach (object x in list) todo.Push(x); continue; }
            var d = o as Dictionary<string, object>;
            if (d == null) continue;
            foreach (object x in d.Values) if (x is object[] || x is Dictionary<string, object>) todo.Push(x);
            object url, sha, size, packed, init;
            if (!d.TryGetValue("url", out url) || !d.TryGetValue("extract_sha256", out sha) || !d.TryGetValue("extract_size", out size)) continue;
            Match m = Name.Match(url as string ?? "");
            if (!m.Success || !Regex.IsMatch(sha as string ?? "", "^[0-9a-f]{64}$")) continue;
            if (!d.TryGetValue("init_format", out init) || !(init as string ?? "").StartsWith("cloudinit")) continue;
            long bytes = Convert.ToInt64(size);
            if (bytes < 1L << 30 || bytes > 6L << 30 || string.CompareOrdinal(m.Groups[2].Value, bestDate) <= 0) continue;
            d.TryGetValue("image_download_size", out packed);
            bestDate = m.Groups[2].Value;
            best = new SystemImage { Url = (string)url, Sha256 = (string)sha, Size = bytes, DownloadSize = packed == null ? 0 : Convert.ToInt64(packed) };
        }
        return best;
    }

    static HttpWebRequest Request(string url) {
        var r = (HttpWebRequest)WebRequest.Create(url);
        r.UserAgent = "BitVeyra-Imager"; r.Timeout = 30000; r.ReadWriteTimeout = 60000;
        return r;
    }
    public static SystemImage Latest() {
        try {
            using (var a = Request(ListUrl).GetResponse())
            using (var t = new StreamReader(a.GetResponseStream(), Encoding.UTF8)) return Pick(t.ReadToEnd()) ?? Known();
        } catch (WebException) { return Known(); }
        catch (IOException) { return Known(); }
        catch (ArgumentException) { return Known(); }
        catch (InvalidOperationException) { return Known(); }
    }

    // Downloads into folder, continuing an interrupted download. Returns the file path.
    public string Download(string folder, Progress progress, Func<bool> cancelled) {
        Directory.CreateDirectory(folder);
        string path = Path.Combine(folder, Path.GetFileName(new Uri(Url).LocalPath)), part = path + ".part";
        foreach (string old in Directory.GetFiles(folder, "*.img.xz*")) if (old != path && old != part) File.Delete(old);
        if (File.Exists(path)) return path;
        long free = new DriveInfo(Path.GetPathRoot(Path.GetFullPath(folder))).AvailableFreeSpace;
        if (free < 1L << 30) throw new IOException(T.R("На компьютере мало места: для загрузки системы нужен 1 ГБ."));
        for (int failures = 0; ; ) {
            long have = File.Exists(part) ? new FileInfo(part).Length : 0, before = have;
            try {
                var q = Request(Url);
                if (have > 0) q.AddRange(have);
                using (var a = (HttpWebResponse)q.GetResponse())
                using (var body = a.GetResponseStream()) {
                    bool resumed = a.StatusCode == HttpStatusCode.PartialContent;
                    if (!resumed) have = 0;
                    long total = a.ContentLength > 0 ? have + a.ContentLength : DownloadSize;
                    using (var f = new FileStream(part, resumed ? FileMode.Append : FileMode.Create, FileAccess.Write)) {
                        var buf = new byte[1 << 17]; int n;
                        while ((n = body.Read(buf, 0, buf.Length)) > 0) {
                            if (cancelled()) throw new OperationCanceledException();
                            f.Write(buf, 0, n); have += n;
                            progress(T.R("Скачиваю систему"), have, total);
                        }
                    }
                    if (total > 0 && have < total) throw new WebException(T.R("Соединение прервалось."));
                }
                File.Move(part, path);
                return path;
            } catch (WebException e) {
                var r = e.Response as HttpWebResponse;
                if (r != null && r.StatusCode == HttpStatusCode.RequestedRangeNotSatisfiable) File.Delete(part);
                Retry(ref failures, have > before, e, cancelled);
            } catch (IOException e) {
                if (new DriveInfo(Path.GetPathRoot(Path.GetFullPath(folder))).AvailableFreeSpace < 16 << 20) throw new IOException(T.R("На компьютере закончилось место."), e);
                Retry(ref failures, have > before, e, cancelled);
            }
        }
    }
    static void Retry(ref int failures, bool advanced, Exception e, Func<bool> cancelled) {
        failures = advanced ? 1 : failures + 1;
        if (failures > 5) throw new IOException(T.R("Не удалось скачать систему. Проверьте интернет и нажмите кнопку ещё раз: загрузка продолжится с того же места."), e);
        for (int i = 0; i < failures * 20; i++) { if (cancelled()) throw new OperationCanceledException(); Thread.Sleep(100); }
    }
}
}
