using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Net;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("BitVeyra Imager")]
[assembly: AssemblyProduct("BitVeyra Imager")]
[assembly: AssemblyVersion("1.0.1.0")]
[assembly: AssemblyFileVersion("1.0.1.0")]

namespace BitVeyra {
public static class Program {
    public const string Version = "1.0.1 beta", SystemVersion = "0.5.12";
    [STAThread]
    public static void Main() {
        ServicePointManager.SecurityProtocol |= (SecurityProtocolType)3072; // TLS 1.2 on older .NET 4.x
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        bool only;
        using (new Mutex(true, "BitVeyraImager", out only)) {
            if (!only) { MessageBox.Show("BitVeyra Imager уже открыт.", "BitVeyra Imager"); return; }
            Application.Run(new MainForm());
        }
    }
    public static byte[] Resource(string name) {
        using (var s = Assembly.GetExecutingAssembly().GetManifestResourceStream(name))
        using (var m = new MemoryStream()) { s.CopyTo(m); return m.ToArray(); }
    }
}

static class Look {
    public static readonly Color Navy = Color.FromArgb(19, 27, 42), Panel = Color.FromArgb(30, 42, 61), White = Color.FromArgb(235, 243, 250),
        Muted = Color.FromArgb(168, 185, 203), Teal = Color.FromArgb(46, 205, 172), Warn = Color.FromArgb(255, 185, 112), Grey = Color.FromArgb(50, 66, 85);
    public static Font Font(float size, bool bold) { return new Font("Segoe UI", size, bold ? FontStyle.Bold : FontStyle.Regular); }
    public static Label Label(Control parent, string text, int x, int y, int w, int h, float size, Color color, bool bold) {
        var l = new Label { Text = text, Location = new Point(x, y), Size = new Size(w, h), ForeColor = color, BackColor = Color.Transparent, Font = Font(size, bold), UseMnemonic = false };
        parent.Controls.Add(l);
        return l;
    }
    public static Button Button(Control parent, string text, int x, int y, int w, int h, bool primary) {
        var b = new Button { Text = text, Location = new Point(x, y), Size = new Size(w, h), FlatStyle = FlatStyle.Flat, Font = Font(primary ? 13 : 10.5f, true), Cursor = Cursors.Hand };
        b.FlatAppearance.BorderSize = 0;
        EventHandler paint = delegate { b.BackColor = b.Enabled && primary ? Teal : Grey; b.ForeColor = b.Enabled && primary ? Navy : White; };
        b.EnabledChanged += paint; paint(null, null);
        parent.Controls.Add(b);
        return b;
    }
    public static TextBox Box(Control parent, int x, int y, int w, bool secret) {
        var t = new TextBox { Location = new Point(x, y), Size = new Size(w, 27), Font = Font(11, false), UseSystemPasswordChar = secret, MaxLength = 128 };
        parent.Controls.Add(t);
        return t;
    }
    public static CheckBox Check(Control parent, string text, int x, int y, int w) {
        var c = new CheckBox { Text = text, Location = new Point(x, y), Size = new Size(w, 28), ForeColor = White, BackColor = Color.Transparent, Font = Font(11, false) };
        parent.Controls.Add(c);
        return c;
    }
}

sealed class ConfirmForm : Form {
    public ConfirmForm(DiskInfo card) {
        Text = "Стереть карту?"; ClientSize = new Size(600, 300);
        StartPosition = FormStartPosition.CenterParent; FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = MinimizeBox = ShowInTaskbar = false; BackColor = Look.Navy;
        Look.Label(this, "С этой карты будет удалено всё", 24, 18, 552, 34, 16, Look.Warn, true);
        Look.Label(this, card.SizeText + "  •  " + (card.Model == "" ? "карта памяти" : card.Model), 24, 64, 552, 28, 13, Look.White, true);
        Look.Label(this, card.Volumes.Count == 0 ? "Windows не видит на ней файлов." : "В Проводнике это: " + string.Join(", ", card.Volumes), 24, 96, 552, 46, 11, Look.Muted, false);
        Look.Label(this, "Если это флешка или карта с нужными файлами, нажмите «Отмена».", 24, 146, 552, 28, 11, Look.Muted, false);
        var sure = Look.Check(this, "Это нужная карта, данные на ней можно стереть", 24, 184, 552);
        var go = Look.Button(this, "Стереть и записать", 24, 236, 270, 42, true);
        var no = Look.Button(this, "Отмена", 310, 236, 266, 42, false);
        go.Enabled = false;
        sure.CheckedChanged += delegate { go.Enabled = sure.Checked; };
        go.Click += delegate { DialogResult = DialogResult.OK; };
        no.DialogResult = DialogResult.Cancel; CancelButton = no;
    }
}

public sealed class MainForm : Form {
    // Replaced only by the tests, which have no real card.
    public static Func<List<DiskInfo>> ListCards = Win.Cards;

    readonly ComboBox cards;
    readonly Button refresh, go;
    readonly TextBox pw, pw2, ssid, wifiPass, country;
    readonly CheckBox wifi;
    readonly Panel cardPanel, setupPanel;
    readonly Label status;
    readonly ProgressBar bar;
    readonly System.Windows.Forms.Timer rescan = new System.Windows.Forms.Timer { Interval = 1200 };
    volatile bool busy, cancel;
    bool result; // the outcome stays on screen when the card is ejected or put back
    static readonly string Cache = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "BitVeyra Imager");

    Panel Section(int y, int h) {
        var p = new Panel { Location = new Point(24, y), Size = new Size(752, h), BackColor = Look.Panel };
        Controls.Add(p);
        return p;
    }
    public MainForm() {
        Text = "BitVeyra Imager  •  " + Program.Version;
        ClientSize = new Size(800, 640); StartPosition = FormStartPosition.CenterScreen;
        FormBorderStyle = FormBorderStyle.FixedSingle; MaximizeBox = false; BackColor = Look.Navy;
        Look.Label(this, "BITVEYRA", 20, 14, 220, 50, 27, Look.Teal, true);
        Look.Label(this, "IMAGER", 240, 24, 180, 38, 20, Look.White, true);
        Look.Label(this, "BitVeyra OS " + Program.SystemVersion + "  •  Raspberry Pi 3", 440, 32, 336, 25, 11, Look.Muted, false).TextAlign = ContentAlignment.TopRight;

        cardPanel = Section(76, 112);
        Look.Label(cardPanel, "1. Карта microSD", 18, 10, 700, 30, 14, Look.White, true);
        cards = new ComboBox { Location = new Point(20, 48), Size = new Size(566, 30), DropDownStyle = ComboBoxStyle.DropDownList, Font = Look.Font(11, false) };
        cardPanel.Controls.Add(cards);
        refresh = Look.Button(cardPanel, "Обновить", 600, 47, 132, 31, false);
        Look.Label(cardPanel, "От 8 ГБ. Всё, что есть на карте, будет удалено.", 18, 83, 700, 24, 10, Look.Muted, false);

        setupPanel = Section(200, 262);
        Look.Label(setupPanel, "2. Настройки консоли", 18, 10, 700, 30, 14, Look.White, true);
        Look.Label(setupPanel, "Пароль администратора", 18, 51, 250, 26, 11, Look.White, false);
        pw = Look.Box(setupPanel, 280, 48, 452, true);
        Look.Label(setupPanel, "Повторите пароль", 18, 85, 250, 26, 11, Look.White, false);
        pw2 = Look.Box(setupPanel, 280, 82, 452, true);
        wifi = Look.Check(setupPanel, "Подключить к Wi-Fi (сеть 2,4 ГГц). Без галочки нужен сетевой кабель.", 20, 118, 712);
        Look.Label(setupPanel, "Название сети", 18, 157, 250, 26, 11, Look.White, false);
        ssid = Look.Box(setupPanel, 280, 154, 452, false);
        Look.Label(setupPanel, "Пароль Wi-Fi", 18, 191, 250, 26, 11, Look.White, false);
        wifiPass = Look.Box(setupPanel, 280, 188, 452, true);
        Look.Label(setupPanel, "Код страны", 18, 225, 250, 26, 11, Look.White, false);
        country = Look.Box(setupPanel, 280, 222, 60, false);
        country.MaxLength = 2; country.CharacterCasing = CharacterCasing.Upper;
        string region = "PL";
        try { region = RegionInfo.CurrentRegion.TwoLetterISORegionName; } catch (ArgumentException) { }
        country.Text = region.Length == 2 && region != "IV" && char.IsLetter(region[0]) ? region : "PL";
        EventHandler toggle = delegate { ssid.Enabled = wifiPass.Enabled = country.Enabled = wifi.Checked; };
        wifi.Checked = true;
        wifi.CheckedChanged += toggle;

        go = Look.Button(this, "Записать BitVeyra OS", 24, 476, 752, 46, true);
        bar = new ProgressBar { Location = new Point(24, 536), Size = new Size(752, 14), Maximum = 1000 };
        Controls.Add(bar);
        status = Look.Label(this, "", 22, 558, 754, 72, 11, Look.Muted, false);

        refresh.Click += delegate { result = false; Rescan(); };
        go.Click += delegate { if (busy) Stop(); else Start(); };
        rescan.Tick += delegate { rescan.Stop(); if (!busy) Rescan(); };
        Shown += delegate { Rescan(); };
    }

    void Say(string text, Color color) { status.Text = text; status.ForeColor = color; }

    void Rescan() {
        var chosen = cards.SelectedItem as DiskInfo;
        cards.Items.Clear();
        try { foreach (var d in ListCards()) cards.Items.Add(d); }
        catch (Exception e) { go.Enabled = false; Say(e.Message, Look.Warn); return; }
        // Never choose for the user when there is more than one card.
        if (cards.Items.Count == 1) cards.SelectedIndex = 0;
        else if (chosen != null) for (int i = 0; i < cards.Items.Count; i++) if (((DiskInfo)cards.Items[i]).SameAs(chosen)) cards.SelectedIndex = i;
        go.Enabled = cards.Items.Count > 0;
        if (result) return;
        if (cards.Items.Count == 0) Say("Вставьте карту microSD в компьютер. Внутренние диски и диск с Windows здесь не показываются.", Look.Warn);
        else if (cards.Items.Count > 1) Say("Подключено несколько карт или флешек. Выберите ту, на которую записать систему.", Look.Warn);
        else Say("Проверьте, что это нужная карта. Приложение само скачает систему (около 600 МБ), запишет и настроит её.", Look.Muted);
    }
    protected override void WndProc(ref Message m) {
        base.WndProc(ref m);
        if (m.Msg == 0x219 && !busy) { rescan.Stop(); rescan.Start(); } // WM_DEVICECHANGE
    }

    void Start() {
        var card = cards.SelectedItem as DiskInfo;
        if (card == null) { Say("Выберите карту в списке.", Look.Warn); return; }
        var s = new Settings { AdminPassword = pw.Text, Wifi = wifi.Checked, Ssid = ssid.Text, WifiPassword = wifiPass.Text, Country = country.Text };
        string problem = s.Problem() ?? (pw.Text != pw2.Text ? "Пароли администратора не совпадают." : null);
        if (problem != null) { Say(problem, Look.Warn); return; }
        using (var f = new ConfirmForm(card)) if (f.ShowDialog(this) != DialogResult.OK) return;
        result = false;
        Busy(true);
        var t = new Thread(() => Work(card, s)) { IsBackground = true };
        t.Start();
    }
    void Stop() {
        if (MessageBox.Show(this, "Остановить? Если запись уже началась, карта останется пустой.", "BitVeyra Imager", MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
        if (busy) { cancel = true; go.Enabled = false; }
    }
    void Busy(bool on) {
        busy = on; cancel = false;
        cardPanel.Enabled = setupPanel.Enabled = !on;
        go.Enabled = true; go.Text = on ? "Остановить" : "Записать BitVeyra OS";
        Win.SetThreadExecutionState(on ? 0x80000001u : 0x80000000u); // no sleep while writing
    }
    void Ui(Action a) { try { BeginInvoke(a); } catch (InvalidOperationException) { } }

    void Work(DiskInfo card, Settings s) {
        string error = null, file = null; bool ejected = false;
        try {
            var clock = Stopwatch.StartNew(); var began = Stopwatch.StartNew(); string stage = null;
            Progress show = (name, done, total) => {
                if (name != stage) { stage = name; began.Restart(); } else if (clock.ElapsedMilliseconds < 250 && done < total) return;
                clock.Restart();
                string left = "";
                double sec = began.Elapsed.TotalSeconds;
                if (sec > 5 && done > 0 && total > done) {
                    double min = sec * (total - done) / done / 60;
                    left = min < 1 ? ", осталось меньше минуты" : ", осталось примерно " + Math.Ceiling(min).ToString("0") + " мин";
                }
                string text = name + (total > 0 ? ": " + (done * 100 / total) + "%" : "") + left + ". Не вынимайте карту.";
                int v = total > 0 ? (int)Math.Min(1000, done * 1000 / total) : 0;
                Ui(() => { if (busy) { bar.Value = v; Say(text, Look.Muted); } });
            };
            byte[] user = CloudInit.UserData(s, System.Text.Encoding.UTF8.GetString(Program.Resource("bootstrap.sh")), Program.Resource("payload.tar.gz")), network = CloudInit.Network(s);
            show("Ищу свежую систему", 0, 0);
            var image = SystemImage.Latest();
            file = image.Download(Cache, show, () => cancel);
            using (var device = new Win.Device(card)) {
                CardWriter.Write(device, file, image, user, network, show, () => cancel);
                ejected = device.Eject();
            }
            try { File.Delete(file); } catch (IOException) { } catch (UnauthorizedAccessException) { }
        } catch (OperationCanceledException) { error = "Остановлено."; }
        catch (DamagedImageException e) { try { File.Delete(file); } catch (IOException) { } error = e.Message; }
        catch (Exception e) {
            error = e.Message;
            try { Directory.CreateDirectory(Cache); File.WriteAllText(Path.Combine(Cache, "error.txt"), Program.Version + "\r\n" + Environment.OSVersion + "\r\n" + e); } catch (IOException) { } catch (UnauthorizedAccessException) { }
        }
        Ui(() => {
            Busy(false);
            result = true;
            bar.Value = error == null ? 1000 : 0;
            if (error != null) { Say(error, Look.Warn); return; }
            pw.Clear(); pw2.Clear(); wifiPass.Clear();
            cards.Items.Clear(); go.Enabled = false;
            Say("Готово! " + (ejected ? "Выньте карту" : "Извлеките карту через значок в трее") + ", вставьте её в Raspberry Pi и включите питание. Первая установка идёт сама и занимает несколько десятков минут, нужен интернет. Не выключайте консоль до появления меню.", Look.Teal);
        });
    }
    protected override void OnFormClosing(FormClosingEventArgs e) {
        if (busy && e.CloseReason == CloseReason.UserClosing) { e.Cancel = true; if (!cancel) Stop(); }
        base.OnFormClosing(e);
    }
}
}
