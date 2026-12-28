using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Windows.Forms;
using BitVeyra;

static class Tests {
    sealed class FileDevice : IBlockDevice, IDisposable {
        readonly FileStream f; public Func<long, bool> Corrupt;
        public FileDevice(string p) { f = new FileStream(p, FileMode.Open, FileAccess.ReadWrite); }
        public long Length { get { return f.Length; } }
        static void Check(long o, int n) { if (o % 4096 != 0 || n % 4096 != 0) throw new Exception("unaligned " + o + " " + n); }
        public void Read(long o, byte[] b, int n) { Check(o, n); f.Position = o; int d = 0; while (d < n) { int k = f.Read(b, d, n - d); if (k <= 0) throw new Exception("eof"); d += k; } }
        public void Write(long o, byte[] b, int n) { Check(o, n); f.Position = o; f.Write(b, 0, n); if (Corrupt != null && Corrupt(o)) { f.Position = o; f.WriteByte((byte)~b[0]); } }
        public void Dispose() { f.Dispose(); }
    }
    static void True(bool ok, string what) { if (!ok) throw new Exception("FAILED: " + what); Console.WriteLine("ok " + what); }
    static T Throws<T>(Action a, string what) where T : Exception { try { a(); } catch (T e) { Console.WriteLine("ok " + what + ": " + e.Message); return e; } throw new Exception("FAILED: " + what); }

    [STAThread]
    static int Main(string[] a) {
        if (a[0] == "xz") {
            using (var f = File.OpenRead(a[1])) using (var o = File.Create(a[2])) new XzReader(f, 1 << 20, (b, n) => o.Write(b, 0, n)).Run();
        } else if (a[0] == "rules") Rules();
        else if (a[0] == "pick") { var i = SystemImage.Pick(File.ReadAllText(a[1])); Console.WriteLine(i.Url + " " + i.Sha256 + " " + i.Size + " " + i.DownloadSize); }
        else if (a[0] == "card") Card(a[1], a[2], a[3], long.Parse(a[4]), a[5], a[6]);
        else if (a[0] == "texts") Texts();
        else if (a[0] == "pages") Pages(a[1], double.Parse(a[2], System.Globalization.CultureInfo.InvariantCulture));
        else if (a[0] == "types") Types();
        else if (a[0] == "vhd") Vhd(a[1]);
        else if (a[0] == "app") App(a[1]);
        return 0;
    }
    static Settings S() { return new Settings { AdminPassword = "Пароль-123", Wifi = true, Ssid = "Дом \"5\" \\ & <x>", WifiPassword = "pass: #word\"1", Country = "PL" }; }
    static byte[] User() { return CloudInit.UserData(S(), File.ReadAllText("bootstrap.sh"), File.ReadAllBytes("payload.tar.gz")); }
    static void Card(string card, string xz, string sha, long size, string mode, string dump) {
        var image = new SystemImage { Sha256 = sha, Size = size };
        int stage = 0; string last = "";
        Progress p = (n, d, t) => { if (n != last) { last = n; stage++; Console.WriteLine(n); } };
        var user = User(); var net = CloudInit.Network(S());
        using (var d = new FileDevice(card)) {
            Action run = () => CardWriter.Write(d, xz, image, user, net, p, () => mode == "cancel" && stage == 2);
            if (mode == "ok") { run(); File.WriteAllBytes(dump + ".user", user); File.WriteAllBytes(dump + ".net", net); return; }
            if (mode == "sha") { image.Sha256 = new string('0', 64); Throws<DamagedImageException>(run, "wrong checksum refused"); }
            if (mode == "broken") Throws<DamagedImageException>(run, "damaged download refused");
            if (mode == "badcard") { d.Corrupt = o => o == 40 << 20; Throws<IOException>(run, "bad card detected"); }
            if (mode == "cancel") Throws<OperationCanceledException>(run, "cancel during verification");
            var head = new byte[4096]; d.Read(0, head, 4096);
            foreach (byte b in head) if (b != 0) throw new Exception("FAILED: card must stay blank");
            Console.WriteLine("ok card is blank after " + mode);
        }
    }
    static DiskInfo D(int n, int bus, bool rem, double gb) { return new DiskInfo { Number = n, Bus = bus, Removable = rem, Size = (long)(gb * 1e9), Model = "Generic SD/MMC", Serial = "1" }; }
    static void Rules() {
        var sys = new HashSet<int> { 0 };
        True(D(1, 7, true, 32).Allowed(sys), "USB card reader offered");
        True(D(1, 12, true, 32).Allowed(sys), "built-in SD reader offered");
        True(!D(0, 7, true, 32).Allowed(sys), "Windows disk on USB refused");
        True(!D(1, 7, false, 1000).Allowed(sys), "external USB hard disk refused");
        foreach (int bus in new[] { 0, 2, 3, 8, 10, 11, 14, 15, 16, 17 })
            True(!D(1, bus, true, 500).Allowed(sys), "internal bus " + bus + " refused");
        True(!D(1, 13, false, 64).Allowed(sys), "built-in eMMC refused");
        True(!D(1, 7, true, 4).Allowed(sys), "4 GB card refused");
        True(!D(1, 7, true, 32).SameAs(D(1, 7, true, 64)), "swapped card noticed");
        var s = S(); True(s.Problem() == null, "valid settings");
        s.WifiPassword = "short"; True(s.Problem() != null, "short Wi-Fi password");
        s.WifiPassword = new string('a', 64); True(s.Problem() == null, "64 hex digits");
        s.WifiPassword = new string('z', 64); True(s.Problem() != null, "64 other characters");
        s.Wifi = false; True(s.Problem() == null && CloudInit.Network(s) == null, "cable keeps the network file");
        s.AdminPassword = "1234567"; True(s.Problem() != null, "short administrator password");
    }
    // Everything the app refers to must exist on this system: compiles every method in advance.
    static void Types() {
        int n = 0;
        var all = System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static | System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.DeclaredOnly;
        foreach (var t in typeof(MainForm).Assembly.GetTypes()) {
            var methods = new List<System.Reflection.MethodBase>(t.GetMethods(all)); methods.AddRange(t.GetConstructors(all));
            foreach (var m in methods) if (!m.IsAbstract && !m.ContainsGenericParameters && m.GetMethodBody() != null) { System.Runtime.CompilerServices.RuntimeHelpers.PrepareMethod(m.MethodHandle); n++; }
        }
        True(n > 80, "all " + n + " methods of the finished app load on this system");
    }
    static DiskInfo Virtual() {
        DiskInfo.TestBus = 15;
        var all = Win.Cards();
        foreach (var d in all) Console.WriteLine("disk " + d.Number + " bus " + d.Bus + " removable " + d.Removable + " | " + d);
        True(all.Count == 1 && all[0].Bus == 15, "only the virtual disk is offered");
        return all[0];
    }
    // Windows only: disk calls on a virtual disk.
    static void Vhd(string letter) {
        var card = Virtual();
        True(card.Volumes.Count == 1 && card.Volumes[0].StartsWith(letter), "its letter is shown");
        using (File.Create(letter + "\\busy.txt")) Throws<IOException>(() => new Win.Device(card).Dispose(), "open file on the card stops the write");
        True(File.Exists(letter + "\\busy.txt"), "and the card is untouched");
        card.Size++; Throws<IOException>(() => new Win.Device(card).Dispose(), "changed card refused");
        System.Net.ServicePointManager.SecurityProtocol |= (System.Net.SecurityProtocolType)3072;
        var image = SystemImage.Latest();
        Console.WriteLine(image.Url + " " + image.Sha256 + " " + image.Size + " " + image.DownloadSize);
    }
    static List<C> All<C>(Control c) where C : Control {
        var r = new List<C>();
        foreach (Control x in c.Controls) { if (x is C) r.Add((C)x); r.AddRange(All<C>(x)); }
        return r;
    }
    static C Named<C>(Control c, string name) where C : Control { return All<C>(c).Find(x => x.Name == name); }
    static void Wait(Func<bool> done, int seconds, string what) {
        var w = System.Diagnostics.Stopwatch.StartNew();
        while (!done()) { if (w.Elapsed.TotalSeconds > seconds) throw new Exception("FAILED: timeout: " + what); Application.DoEvents(); System.Threading.Thread.Sleep(20); }
    }
    static void Fill(MainForm f, Settings s) {
        Named<TextBox>(f, "password").Text = Named<TextBox>(f, "repeat").Text = s.AdminPassword;
        Named<Button>(f, "next").PerformClick(); True(f.Page == MainForm.InternetPage, "password accepted");
        Named<TextBox>(f, "ssid").Text = s.Ssid; Named<TextBox>(f, "wifi").Text = s.WifiPassword; Named<TextBox>(f, "country").Text = s.Country;
        Named<Button>(f, "next").PerformClick(); True(f.Page == MainForm.ReviewPage, "Wi-Fi accepted");
    }
    // Clicks the confirmation, which is a modal window.
    static void Confirm() {
        var t = new Timer { Interval = 200 };
        t.Tick += delegate {
            foreach (Form d in Application.OpenForms) if (d.Name == "confirm") {
                t.Stop(); True(!Named<Button>(d, "erase").Enabled, "erasing needs the check mark");
                Named<CheckBox>(d, "sure").Checked = true; Named<Button>(d, "erase").PerformClick(); return;
            }
        };
        t.Start();
    }
    // Windows only: the finished app from the first click to the finished card, as a user does it.
    static void App(string folder) {
        Virtual();
        System.Net.ServicePointManager.SecurityProtocol |= (System.Net.SecurityProtocolType)3072;
        Application.EnableVisualStyles();
        T.Current = 1;
        var f = new MainForm(); var s = S(); f.Show();
        var next = Named<Button>(f, "next");
        Wait(() => next.Enabled, 10, "card found"); next.PerformClick(); True(f.Page == MainForm.PasswordPage, "card accepted");
        Fill(f, s); Confirm(); next.PerformClick(); True(f.Page == MainForm.WritePage, "writing started");
        var w = System.Diagnostics.Stopwatch.StartNew(); string last = "";
        Wait(() => {
            var l = Named<Label>(f, "stage");
            if (l != null && l.Text.Split(':')[0] != last) { last = l.Text.Split(':')[0]; Console.WriteLine(w.Elapsed.TotalSeconds.ToString("0") + "s " + l.Text); }
            return f.Page != MainForm.WritePage;
        }, 900, "writing");
        True(f.Page == MainForm.DonePage, "the app wrote the card " + Named<Label>(f, "status").Text);
        File.WriteAllBytes(Path.Combine(folder, "net"), CloudInit.Network(s));
    }
    // Every page in every language: a picture of each and a check that all text fits.
    static void Fits(Control root, string where) {
        foreach (var c in All<Control>(root)) {
            if (c.Text == "" || c.Name == "data" || !(c is Label || c is ButtonBase)) continue;
            int extra = c is CheckBox || c is RadioButton ? Look.S(22) : c is Button ? Look.S(14) : c.Padding.Left;
            var room = new Size(c.Width - extra, c is Label ? c.Height : c.Height - 2);
            var need = TextRenderer.MeasureText(c.Text, c.Font, new Size(room.Width, 9999), TextFormatFlags.NoPrefix | (c is Label ? TextFormatFlags.WordBreak : 0));
            if (need.Width > room.Width || need.Height > room.Height + 1) { bad++; Console.WriteLine("DOES NOT FIT " + where + ": " + c.Text + " needs " + need + " has " + room); }
        }
    }
    static int bad;
    static void Pages(string folder, double scale) {
        Application.EnableVisualStyles();
        MainForm.ListCards = () => { var d = D(2, 7, true, 31.9); d.Volumes.Add("E: bootfs"); return new List<DiskInfo> { d }; };
        Look.Scale = scale;
        for (int lang = 0; lang < T.Codes.Length; lang++) {
            T.Current = lang;
            var f = new MainForm(); f.Show(); Application.DoEvents();
            Action<string> shot = name => {
                Application.DoEvents(); string id = T.Codes[lang] + "-" + name;
                Fits(f, id);
                using (var b = new Bitmap(f.Width, f.Height)) { f.DrawToBitmap(b, new Rectangle(0, 0, b.Width, b.Height)); b.Save(Path.Combine(folder, id + ".png")); }
            };
            shot("1"); Named<Button>(f, "next").PerformClick();
            Named<Button>(f, "next").PerformClick(); True(f.Page == MainForm.PasswordPage && Named<Label>(f, "status").Text != "", "empty password refused"); shot("2");
            var s = S(); s.Ssid = "Home"; Fill(f, s); shot("4");
            f.Go(MainForm.InternetPage); shot("3"); f.Go(MainForm.WritePage); Named<Label>(f, "stage").Text = T.R("Скачиваю систему") + ": 42%"; Named<ProgressBar>(f, "bar").Value = 420; shot("5");
            f.Go(MainForm.DonePage); shot("6");
            var c = new ConfirmForm(MainForm.ListCards()[0]); c.Show(); Application.DoEvents(); Fits(c, T.Codes[lang] + "-confirm");
            using (var b = new Bitmap(c.Width, c.Height)) { c.DrawToBitmap(b, new Rectangle(0, 0, b.Width, b.Height)); b.Save(Path.Combine(folder, T.Codes[lang] + "-confirm.png")); }
            c.Close();
            // Any message may appear in the status line.
            var status = Named<Label>(f, "status");
            foreach (string key in T.Table.Keys) if (key.Length > 25 && key.EndsWith(".")) { status.Text = T.R(key); Fits(status.Parent, T.Codes[lang] + "-status"); }
            f.Dispose();
        }
        True(bad == 0, "all texts fit at scale " + scale);
    }
    static void Texts() {
        foreach (var p in T.Table) {
            if (p.Value.Length != 3) throw new Exception("FAILED: " + p.Key);
            foreach (string v in p.Value) {
                if (v.Trim() == "" || p.Key.Contains("{0}") != v.Contains("{0}") || (!v.Contains("{0}") && p.Key.EndsWith(".") != v.EndsWith("."))) throw new Exception("FAILED: " + p.Key + " / " + v);
                foreach (char c in v) if (c >= 'А' && c <= 'я') throw new Exception("FAILED: Cyrillic in " + v);
            }
        }
        Console.WriteLine("ok " + T.Table.Count + " texts in " + T.Codes.Length + " languages");
        // Every Russian text in the source has a translation.
        int used = 0;
        foreach (string file in Directory.GetFiles("src", "*.cs")) {
            if (Path.GetFileName(file) == "Texts.cs") continue;
            foreach (System.Text.RegularExpressions.Match m in System.Text.RegularExpressions.Regex.Matches(File.ReadAllText(file), "\"([^\"\\\\\n]*[А-Яа-я][^\"\\\\\n]*)\"")) {
                used++;
                if (!T.Table.ContainsKey(m.Groups[1].Value)) throw new Exception("FAILED: no translation in " + file + ": " + m.Groups[1].Value);
            }
        }
        True(used > 60, "all " + used + " texts in the source are translated");
    }
}
