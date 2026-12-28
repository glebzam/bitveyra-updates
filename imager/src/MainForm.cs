using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Threading;
using System.Windows.Forms;

namespace BitVeyra {
// One step per page: steps on the left, the page on the right, Back and Next at the bottom.
public sealed class MainForm : Form {
    // Replaced only by the tests, which have no real card.
    public static Func<List<DiskInfo>> ListCards = Win.Cards;
    public const int CardPage = 0, PasswordPage = 1, InternetPage = 2, ReviewPage = 3, WritePage = 4, DonePage = 5;
    static readonly string[] Steps = { "Карта", "Пароль", "Интернет", "Проверка", "Запись", "Готово" };
    const int W = 860, H = 560, Left0 = 32, Wide = 586;

    readonly Panel side = new Panel(), page = new Panel();
    readonly List<Label> steps = new List<Label>();
    readonly ComboBox language;
    readonly Label status;
    readonly Button back, next;
    // Kept while pages change, so that nothing typed is lost.
    readonly CardList cards;
    readonly TextBox pw = Look.Box(true), pw2 = Look.Box(true), ssid = Look.Box(false), wifiPass = Look.Box(true), country = Look.Box(false);
    bool cable;
    Label stage, left; ProgressBar bar;
    readonly System.Windows.Forms.Timer rescan = new System.Windows.Forms.Timer { Interval = 1200 };
    volatile bool busy, cancel;
    bool ejected;
    public int Page { get; private set; }
    static readonly string Cache = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "BitVeyra Imager"), LanguageFile = Path.Combine(Cache, "language.txt");

    public static void LoadLanguage() {
        T.Current = T.System();
        try { int i = T.Index(File.ReadAllText(LanguageFile).Trim()); if (i >= 0) T.Current = i; } catch (IOException) { } catch (UnauthorizedAccessException) { }
        using (var g = Graphics.FromHwnd(IntPtr.Zero)) Look.Fit(g.DpiX / 96.0, W, H);
    }

    public MainForm() {
        Text = "BitVeyra Imager " + Program.Version;
        AutoScaleMode = AutoScaleMode.None; ClientSize = new Size(Look.S(W), Look.S(H)); StartPosition = FormStartPosition.CenterScreen;
        FormBorderStyle = FormBorderStyle.FixedSingle; MaximizeBox = false; BackColor = Look.White;

        side.SetBounds(0, 0, Look.S(210), Look.S(H)); side.BackColor = Look.Side; Controls.Add(side);
        side.Paint += (o, e) => { using (var p = new Pen(Look.Line)) e.Graphics.DrawLine(p, side.Width - 1, 0, side.Width - 1, side.Height); };
        Look.Label(side, "BITVEYRA", 16, 18, 186, 36, 25, Look.Teal, true);
        Look.Label(side, "Imager", 18, 52, 180, 24, 16, Look.Muted, false);
        for (int i = 0; i < Steps.Length; i++) {
            int n = i;
            var l = Look.Label(side, "", 0, 96 + i * 46, 209, 42, 16, Look.Ink, false);
            l.TextAlign = ContentAlignment.MiddleLeft; l.Padding = new Padding(Look.S(18), 0, 0, 0);
            l.Click += delegate { if (n < Page && Page <= ReviewPage) Go(n); };
            steps.Add(l);
        }
        language = new ComboBox { Name = "language", DropDownStyle = ComboBoxStyle.DropDownList, Font = Look.Font(15, false) };
        language.Items.AddRange(T.Names); language.SelectedIndex = T.Current;
        Look.Place(language, side, 18, 510, 172);
        language.SelectedIndexChanged += delegate {
            T.Current = language.SelectedIndex;
            try { Directory.CreateDirectory(Cache); File.WriteAllText(LanguageFile, T.Codes[T.Current]); } catch (IOException) { } catch (UnauthorizedAccessException) { }
            Go(Page);
        };

        page.SetBounds(Look.S(210), 0, Look.S(W - 210), Look.S(430)); Controls.Add(page);
        status = Look.Label(this, "", 210 + Left0, 434, Wide, 62, 15, Look.Warn, false); status.Name = "status";
        back = Look.Button(this, "", 486, 504, 160, 40, false); back.Name = "back";
        next = Look.Button(this, "", 658, 504, 170, 40, true); next.Name = "next";
        AcceptButton = next;
        back.Click += delegate { if (Page == DonePage) { ejected = false; Go(CardPage); } else Go(Page - 1); };
        next.Click += delegate { Next(); };

        cards = new CardList { Name = "cards" };
        cards.DoubleClick += delegate { if (Page == CardPage && cards.SelectedItem != null) Next(); };
        cards.SelectedIndexChanged += delegate { if (Page == CardPage) next.Enabled = cards.SelectedItem != null; };
        pw.Name = "password"; pw2.Name = "repeat"; ssid.Name = "ssid"; wifiPass.Name = "wifi"; country.Name = "country";
        country.MaxLength = 2; country.CharacterCasing = CharacterCasing.Upper;
        string region = "PL";
        try { region = RegionInfo.CurrentRegion.TwoLetterISORegionName; } catch (ArgumentException) { }
        country.Text = region.Length == 2 && region != "IV" && char.IsLetter(region[0]) ? region : "PL";

        rescan.Tick += delegate {
            rescan.Stop();
            if (busy || Page > ReviewPage) return;
            var chosen = cards.SelectedItem;
            Rescan();
            if (Page != CardPage && chosen != null && cards.SelectedItem == null) { Go(CardPage); Say(T.R("Карту извлекли. Вставьте её или выберите другую.")); }
        };
        Go(CardPage);
        Shown += delegate { Rescan(); };
    }

    void Say(string text) { status.Text = text; }
    void Title(string title, string text) {
        Look.Label(page, title, Left0 - 2, 24, Wide + 4, 36, 24, Look.Ink, true).Name = "title";
        Look.Label(page, text, Left0, 64, Wide, 46, 15, Look.Muted, false);
    }
    void Field(string text, Control box, int y, int width) {
        Look.Label(page, text, Left0, y, Wide, 22, 15, Look.Ink, false);
        Look.Place(box, page, Left0, y + 24, width);
    }

    public void Go(int to) {
        Page = to; Say("");
        page.SuspendLayout();
        var old = new List<Control>();
        foreach (Control c in page.Controls) old.Add(c);
        page.Controls.Clear();
        foreach (var c in old) if (c != cards && c != pw && c != pw2 && c != ssid && c != wifiPass && c != country) c.Dispose();
        for (int i = 0; i < steps.Count; i++) {
            bool on = i == to, reachable = i < to && to <= ReviewPage;
            steps[i].Text = (i + 1) + ".  " + T.R(Steps[i]);
            steps[i].BackColor = on ? Look.Teal : Color.Transparent; steps[i].ForeColor = on ? Look.White : i < to ? Look.Teal : Look.Off;
            steps[i].Font = Look.Font(16, on); steps[i].Cursor = reachable ? Cursors.Hand : Cursors.Default;
        }
        back.Text = T.R(to == DonePage ? "Ещё одна карта" : "Назад"); back.Visible = to != CardPage && to != WritePage;
        next.Text = T.R(to == ReviewPage ? "Записать" : to == WritePage ? "Остановить" : to == DonePage ? "Закрыть" : "Далее");
        next.Enabled = true; language.Enabled = to != WritePage;
        if (to == CardPage) CardStep(); else if (to == PasswordPage) PasswordStep(); else if (to == InternetPage) InternetStep();
        else if (to == ReviewPage) ReviewStep(); else if (to == WritePage) WriteStep(); else DoneStep();
        page.ResumeLayout();
        var first = to == PasswordPage ? pw : to == InternetPage && !cable ? ssid : null;
        if (first != null && first.CanSelect) first.Select(); else if (to != CardPage) next.Select();
    }

    void CardStep() {
        Title(T.R("Выберите карту памяти"), T.R("Карта microSD от 8 ГБ. Всё, что на ней есть, будет удалено."));
        cards.SetBounds(Look.S(Left0), Look.S(116), Look.S(Wide), Look.S(250)); page.Controls.Add(cards);
        Look.Label(page, T.R("Внутренние диски и диск с Windows здесь не показываются."), Left0, 382, 430, 42, 14, Look.Muted, false);
        Look.Button(page, T.R("Обновить"), 468, 378, 150, 34, false).Click += delegate { Rescan(); };
        cards.Invalidate();
        if (IsHandleCreated) Rescan(); else next.Enabled = false;
    }
    void Rescan() {
        var chosen = cards.SelectedItem as DiskInfo;
        cards.Items.Clear();
        string trouble = null;
        try { foreach (var d in ListCards()) cards.Items.Add(d); } catch (Exception e) { trouble = e.Message; cards.Items.Clear(); }
        for (int i = 0; chosen != null && i < cards.Items.Count; i++) if (((DiskInfo)cards.Items[i]).SameAs(chosen)) cards.SelectedIndex = i;
        if (Page != CardPage) return;
        // Never choose for the user when there is more than one card.
        if (cards.Items.Count == 1) cards.SelectedIndex = 0;
        next.Enabled = cards.SelectedItem != null;
        Say(trouble ?? (cards.Items.Count == 0 ? T.R("Вставьте карту microSD в компьютер") : cards.Items.Count > 1 ? T.R("Подключено несколько носителей. Проверьте, что выбрали карту, а не флешку с файлами.") : ""));
    }
    protected override void WndProc(ref Message m) {
        base.WndProc(ref m);
        if (m.Msg == 0x219 && !busy) { rescan.Stop(); rescan.Start(); } // WM_DEVICECHANGE
    }

    void PasswordStep() {
        Title(T.R("Придумайте пароль администратора"), T.R("Он нужен для настройки системы, для игр он не понадобится. Запишите его: восстановить пароль нельзя."));
        Field(T.R("Пароль, не короче 8 символов"), pw, 126, 400);
        Field(T.R("Повторите пароль"), pw2, 196, 400);
        var show = Look.Check(page, T.R("Показать пароль"), Left0 + 2, 264, 400);
        show.Checked = !pw.UseSystemPasswordChar;
        show.CheckedChanged += delegate { pw.UseSystemPasswordChar = pw2.UseSystemPasswordChar = !show.Checked; };
    }
    void InternetStep() {
        Title(T.R("Подключите консоль к интернету"), T.R("При первом включении консоль скачает эмуляторы и другие части системы."));
        var air = Look.Radio(page, T.R("Wi-Fi, сеть 2,4 ГГц"), Left0 + 2, 116, 290);
        var wire = Look.Radio(page, T.R("Сетевой кабель"), 330, 116, 288);
        wire.Name = "cable"; air.Checked = !cable; wire.Checked = cable;
        Field(T.R("Название сети"), ssid, 162, 400);
        Field(T.R("Пароль Wi-Fi"), wifiPass, 230, 400);
        var show = Look.Check(page, T.R("Показать пароль"), Left0 + 2, 292, 400);
        show.Checked = !wifiPass.UseSystemPasswordChar;
        show.CheckedChanged += delegate { wifiPass.UseSystemPasswordChar = !show.Checked; };
        Field(T.R("Код страны"), country, 330, 70);
        Action set = () => { ssid.Enabled = wifiPass.Enabled = country.Enabled = show.Enabled = !cable; };
        wire.CheckedChanged += delegate { cable = wire.Checked; Say(""); set(); };
        set();
    }
    void ReviewStep() {
        Title(T.R("Проверьте перед записью"), T.R("Приложение скачает систему (около 600 МБ), запишет и проверит карту."));
        var card = cards.SelectedItem as DiskInfo;
        string[,] rows = {
            { T.R("Консоль"), "Raspberry Pi 3" }, { T.R("Система"), "BitVeyra OS " + Program.SystemVersion },
            { T.R("Карта"), card == null ? "" : card.SizeText + "  •  " + card.Title + (card.Volumes.Count == 0 ? "" : "  •  " + string.Join(", ", card.Volumes)) },
            { T.R("Интернет"), cable ? T.R("Сетевой кабель") : "Wi-Fi  •  " + ssid.Text } };
        for (int i = 0; i < 4; i++) {
            Look.Label(page, rows[i, 0], Left0, 130 + i * 58, 150, 24, 15, Look.Muted, false);
            var v = Look.Label(page, rows[i, 1], Left0 + 160, 128 + i * 58, Wide - 160, 26, 16, Look.Ink, true);
            v.AutoEllipsis = true; v.Name = "data";
            page.Controls.Add(new Label { BackColor = Look.Line, Bounds = new Rectangle(Look.S(Left0), Look.S(168 + i * 58), Look.S(Wide), 1) });
        }
    }
    void WriteStep() {
        Title(T.R("Записываю BitVeyra OS"), T.R("Не вынимайте карту и не выключайте компьютер."));
        stage = Look.Label(page, "", Left0, 170, Wide, 28, 18, Look.Ink, true); stage.Name = "stage";
        bar = new ProgressBar { Maximum = 1000, Name = "bar" };
        bar.SetBounds(Look.S(Left0), Look.S(206), Look.S(Wide), Look.S(16)); page.Controls.Add(bar);
        left = Look.Label(page, "", Left0, 232, Wide, 26, 15, Look.Muted, false);
    }
    void DoneStep() {
        Title(T.R("Карта готова!"), "");
        string[] todo = { T.R(ejected ? "Выньте карту из компьютера." : "Извлеките карту через значок в трее."), T.R("Вставьте её в Raspberry Pi и включите питание."), T.R("Дождитесь меню. Первая установка идёт сама и занимает несколько десятков минут. Не выключайте консоль.") };
        for (int i = 0; i < 3; i++) {
            var n = Look.Label(page, (i + 1).ToString(), Left0, 94 + i * 66, 34, 34, 17, Look.White, true);
            n.BackColor = Look.Teal; n.TextAlign = ContentAlignment.MiddleCenter;
            Look.Label(page, todo[i], Left0 + 50, 100 + i * 66, Wide - 50, i == 2 ? 72 : 48, 16, Look.Ink, false);
        }
    }

    Settings Typed() { return new Settings { AdminPassword = pw.Text, Wifi = !cable, Ssid = ssid.Text, WifiPassword = wifiPass.Text, Country = country.Text }; }
    void Next() {
        if (Page == WritePage) { Stop(); return; }
        if (Page == DonePage) { Close(); return; }
        string problem = Page == CardPage ? (cards.SelectedItem == null ? T.R("Выберите карту в списке.") : null)
            : Page == PasswordPage ? Typed().PasswordProblem() ?? (pw.Text != pw2.Text ? T.R("Пароли не совпадают.") : null)
            : Page == InternetPage ? Typed().WifiProblem() : null;
        if (problem != null) { Say(problem); return; }
        if (Page < ReviewPage) { Go(Page + 1); return; }
        var card = cards.SelectedItem as DiskInfo; var s = Typed();
        if (card == null || s.Problem() != null) { Go(card == null ? CardPage : PasswordPage); return; }
        using (var f = new ConfirmForm(card)) if (f.ShowDialog(this) != DialogResult.OK) return;
        if (cards.SelectedItem != card && (cards.SelectedItem == null || !((DiskInfo)cards.SelectedItem).SameAs(card))) return; // removed while asking
        Go(WritePage); Busy(true);
        new Thread(() => Work(card, s)) { IsBackground = true }.Start();
    }
    void Stop() {
        if (MessageBox.Show(this, T.R("Остановить? Если запись уже началась, карта останется пустой."), "BitVeyra Imager", MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
        if (busy) { cancel = true; next.Enabled = false; Say(T.R("Останавливаю…")); }
    }
    void Busy(bool on) {
        busy = on; cancel = false;
        Win.SetThreadExecutionState(on ? 0x80000001u : 0x80000000u); // no sleep while writing
    }
    void Ui(Action a) { try { BeginInvoke(a); } catch (InvalidOperationException) { } }

    void Work(DiskInfo card, Settings s) {
        string error = null, file = null; bool out1 = false;
        try {
            var clock = Stopwatch.StartNew(); var began = Stopwatch.StartNew(); string last = null;
            Progress show = (name, done, total) => {
                if (name != last) { last = name; began.Restart(); } else if (clock.ElapsedMilliseconds < 250 && done < total) return;
                clock.Restart();
                string time = "";
                double sec = began.Elapsed.TotalSeconds;
                if (sec > 5 && done > 0 && total > done) {
                    double min = sec * (total - done) / done / 60;
                    time = min < 1 ? T.R("Осталось меньше минуты") : string.Format(T.R("Осталось примерно {0} мин"), Math.Ceiling(min).ToString("0"));
                }
                string text = name + (total > 0 ? ": " + (done * 100 / total) + "%" : "");
                int v = total > 0 ? (int)Math.Min(1000, done * 1000 / total) : 0;
                Ui(() => { if (busy && Page == WritePage) { bar.Value = v; stage.Text = text; left.Text = time; } });
            };
            byte[] user = CloudInit.UserData(s, System.Text.Encoding.UTF8.GetString(Program.Resource("bootstrap.sh")), Program.Resource("payload.tar.gz")), network = CloudInit.Network(s);
            show(T.R("Ищу свежую систему"), 0, 0);
            var image = SystemImage.Latest();
            file = image.Download(Cache, show, () => cancel);
            using (var device = new Win.Device(card)) {
                CardWriter.Write(device, file, image, user, network, show, () => cancel);
                out1 = device.Eject();
            }
            try { File.Delete(file); } catch (IOException) { } catch (UnauthorizedAccessException) { }
        } catch (OperationCanceledException) { error = T.R("Остановлено."); }
        catch (DamagedImageException e) { try { File.Delete(file); } catch (IOException) { } error = e.Message; }
        catch (Exception e) {
            error = e.Message;
            try { Directory.CreateDirectory(Cache); File.WriteAllText(Path.Combine(Cache, "error.txt"), Program.Version + "\r\n" + Environment.OSVersion + "\r\n" + e); } catch (IOException) { } catch (UnauthorizedAccessException) { }
        }
        Ui(() => {
            Busy(false);
            if (error != null) { Go(ReviewPage); Say(error); return; }
            pw.Clear(); pw2.Clear(); cards.Items.Clear(); ejected = out1;
            Go(DonePage);
        });
    }
    protected override void OnFormClosing(FormClosingEventArgs e) {
        if (busy && e.CloseReason == CloseReason.UserClosing) { e.Cancel = true; if (!cancel) Stop(); }
        base.OnFormClosing(e);
    }
}
}
