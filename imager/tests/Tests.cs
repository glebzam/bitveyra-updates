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
        else if (a[0] == "ui") Ui();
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
            foreach (var m in methods) if (!m.IsAbstract && m.GetMethodBody() != null) { System.Runtime.CompilerServices.RuntimeHelpers.PrepareMethod(m.MethodHandle); n++; }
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
    static List<T> All<T>(Control c) where T : Control {
        var r = new List<T>();
        foreach (Control x in c.Controls) { if (x is T) r.Add((T)x); r.AddRange(All<T>(x)); }
        return r;
    }
    // Windows only: the finished app from the first click to the finished card, as a user does it.
    static void App(string folder) {
        Virtual();
        System.Net.ServicePointManager.SecurityProtocol |= (System.Net.SecurityProtocolType)3072;
        Application.EnableVisualStyles();
        var f = new MainForm(); var s = S(); string last = "", stage = ""; bool started = false, confirmed = false; int code = 2;
        var w = System.Diagnostics.Stopwatch.StartNew();
        var t = new Timer { Interval = 300 };
        t.Tick += delegate {
            var go = All<Button>(f).Find(b => b.Text == "Записать BitVeyra OS" || b.Text == "Остановить");
            string status = All<Label>(f).FindLast(l => l.Parent == f).Text;
            string name = status.Split(':', ',')[0];
            if (name != stage) { stage = name; Console.WriteLine(w.Elapsed.TotalSeconds.ToString("0") + "s " + status); }
            last = status;
            if (!started) {
                if (All<ComboBox>(f)[0].SelectedItem == null) return;
                var boxes = All<TextBox>(f);
                boxes[0].Text = boxes[1].Text = s.AdminPassword; boxes[2].Text = s.Ssid; boxes[3].Text = s.WifiPassword; boxes[4].Text = s.Country;
                started = true; f.BeginInvoke((Action)go.PerformClick);
            } else if (!confirmed) {
                foreach (Form d in Application.OpenForms) if (d.Text == "Стереть карту?") {
                    var yes = All<Button>(d).Find(b => b.Text == "Стереть и записать");
                    True(!yes.Enabled, "erasing needs the check mark");
                    All<CheckBox>(d)[0].Checked = true; confirmed = true; yes.PerformClick(); return;
                }
            } else if (go.Text != "Остановить") { code = last.StartsWith("Готово!") ? 0 : 1; Application.Exit(); }
            if (w.Elapsed.TotalMinutes > 15) Application.Exit();
        };
        t.Start(); Application.Run(f);
        True(code == 0, "the app wrote the card: " + last);
        File.WriteAllBytes(Path.Combine(folder, "net"), CloudInit.Network(s));
    }
    static void Ui() {
        Application.EnableVisualStyles();
        MainForm.ListCards = () => { var d = D(2, 7, true, 31.9); d.Volumes.Add("E: bootfs"); return new List<DiskInfo> { d }; };
        var f = new MainForm(); f.Show();
        var t = new Timer { Interval = 15000 }; t.Tick += delegate { Environment.Exit(0); }; t.Start();
        Application.Run(f);
    }
}
