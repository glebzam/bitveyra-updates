using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;

namespace BitVeyra {
// Sizes are given for a normal screen and enlarged here, so that text stays sharp on dense screens.
public static class Look {
    public static double Scale = 1;
    public static readonly Color White = Color.White, Ink = Color.FromArgb(19, 27, 42), Muted = Color.FromArgb(84, 96, 114), Teal = Color.FromArgb(10, 116, 100),
        TealDark = Color.FromArgb(7, 88, 76), Pale = Color.FromArgb(225, 244, 240), Side = Color.FromArgb(246, 248, 250), Line = Color.FromArgb(208, 215, 223),
        Off = Color.FromArgb(150, 160, 174), Warn = Color.FromArgb(176, 42, 28);

    public static int S(double v) { return (int)Math.Round(v * Scale); }
    public static void Fit(double wanted, int width, int height) {
        var area = Screen.PrimaryScreen.WorkingArea;
        Scale = Math.Max(0.75, Math.Min(wanted, Math.Min(area.Width / (width + 20.0), area.Height / (height + 45.0))));
    }
    public static Font Font(double pixels, bool bold) { return new Font("Segoe UI", (float)(pixels * Scale), bold ? FontStyle.Bold : FontStyle.Regular, GraphicsUnit.Pixel); }
    static C Put<C>(C c, Control parent, int x, int y, int w, int h) where C : Control {
        c.SetBounds(S(x), S(y), S(w), S(h));
        parent.Controls.Add(c);
        return c;
    }
    public static Label Label(Control parent, string text, int x, int y, int w, int h, double size, Color color, bool bold) {
        return Put(new Label { Text = text, ForeColor = color, BackColor = Color.Transparent, Font = Font(size, bold), UseMnemonic = false }, parent, x, y, w, h);
    }
    public static Button Button(Control parent, string text, int x, int y, int w, int h, bool primary) {
        var b = Put(new Button { Text = text, FlatStyle = FlatStyle.Flat, Font = Font(15, true), Cursor = Cursors.Hand, UseMnemonic = false }, parent, x, y, w, h);
        EventHandler paint = delegate {
            bool full = primary && b.Enabled;
            b.BackColor = full ? Teal : White; b.ForeColor = full ? White : b.Enabled ? Teal : Off;
            b.FlatAppearance.BorderColor = b.Enabled ? Teal : Line;
            b.FlatAppearance.MouseOverBackColor = full ? TealDark : Pale;
        };
        b.EnabledChanged += paint; paint(null, null);
        return b;
    }
    public static TextBox Box(bool secret) { return new TextBox { Font = Font(16, false), UseSystemPasswordChar = secret, MaxLength = 128, BorderStyle = BorderStyle.FixedSingle }; }
    public static void Place(Control c, Control parent, int x, int y, int w) { Put(c, parent, x, y, w, 30); }
    public static CheckBox Check(Control parent, string text, int x, int y, int w) {
        return Put(new CheckBox { Text = text, ForeColor = Ink, BackColor = Color.Transparent, Font = Font(15, false), UseMnemonic = false, Cursor = Cursors.Hand }, parent, x, y, w, 28);
    }
    public static RadioButton Radio(Control parent, string text, int x, int y, int w) {
        return Put(new RadioButton { Text = text, ForeColor = Ink, BackColor = Color.Transparent, Font = Font(16, true), UseMnemonic = false, Cursor = Cursors.Hand }, parent, x, y, w, 30);
    }
}

// List of cards: a picture, the size and name, then the drive letters.
public sealed class CardList : ListBox {
    public CardList() {
        DrawMode = DrawMode.OwnerDrawFixed; ItemHeight = Look.S(68); BorderStyle = BorderStyle.FixedSingle; IntegralHeight = false;
        BackColor = Look.White; Font = Look.Font(16, true);
    }
    protected override void OnDrawItem(DrawItemEventArgs e) {
        if (e.Index < 0 || e.Index >= Items.Count) return;
        var d = (DiskInfo)Items[e.Index];
        bool on = (e.State & DrawItemState.Selected) != 0;
        var g = e.Graphics; var r = e.Bounds;
        using (var b = new SolidBrush(on ? Look.Pale : Look.White)) g.FillRectangle(b, r);
        if (on) using (var b = new SolidBrush(Look.Teal)) g.FillRectangle(b, r.X, r.Y, Look.S(5), r.Height);
        using (var p = new Pen(Look.Line)) g.DrawLine(p, r.X, r.Bottom - 1, r.Right, r.Bottom - 1);
        g.SmoothingMode = SmoothingMode.AntiAlias;
        int x = r.X + Look.S(24), y = r.Y + Look.S(14), w = Look.S(30), h = Look.S(40), c = Look.S(9);
        using (var b = new SolidBrush(on ? Look.Teal : Look.Muted))
            g.FillPolygon(b, new[] { new Point(x, y), new Point(x + w - c, y), new Point(x + w, y + c), new Point(x + w, y + h), new Point(x, y + h) });
        using (var b = new SolidBrush(Look.White)) for (int i = 0; i < 3; i++) g.FillRectangle(b, x + Look.S(4 + i * 6), y + Look.S(5), Look.S(3), Look.S(9));
        g.SmoothingMode = SmoothingMode.Default;
        int left = r.X + Look.S(72), width = r.Width - Look.S(84);
        var flags = TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine;
        TextRenderer.DrawText(g, d.SizeText + "  •  " + d.Title, Font, new Rectangle(left, r.Y + Look.S(11), width, Look.S(24)), Look.Ink, flags);
        using (var f = Look.Font(14, false))
            TextRenderer.DrawText(g, d.Volumes.Count == 0 ? T.R("Windows не видит на ней файлов") : string.Join(", ", d.Volumes), f, new Rectangle(left, r.Y + Look.S(36), width, Look.S(22)), Look.Muted, flags);
    }
}

public sealed class ConfirmForm : Form {
    public ConfirmForm(DiskInfo card) {
        Name = "confirm"; Text = T.R("Стереть карту?"); ClientSize = new Size(Look.S(600), Look.S(310));
        StartPosition = FormStartPosition.CenterParent; FormBorderStyle = FormBorderStyle.FixedDialog; AutoScaleMode = AutoScaleMode.None;
        MaximizeBox = MinimizeBox = ShowInTaskbar = false; BackColor = Look.White;
        Look.Label(this, T.R("С этой карты будет удалено всё"), 24, 18, 552, 32, 21, Look.Warn, true);
        Look.Label(this, card.SizeText + "  •  " + card.Title, 24, 62, 552, 26, 17, Look.Ink, true);
        Look.Label(this, card.Volumes.Count == 0 ? T.R("Windows не видит на ней файлов") : string.Join(", ", card.Volumes), 24, 90, 552, 44, 15, Look.Muted, false);
        Look.Label(this, T.R("Если это флешка или карта с нужными файлами, нажмите «Отмена»."), 24, 138, 552, 44, 15, Look.Ink, false);
        var sure = Look.Check(this, T.R("Это нужная карта, данные на ней можно стереть"), 26, 192, 550);
        var no = Look.Button(this, T.R("Отмена"), 180, 246, 160, 42, false);
        var go = Look.Button(this, T.R("Стереть и записать"), 352, 246, 224, 42, true);
        go.Enabled = false; go.Name = "erase"; sure.Name = "sure";
        sure.CheckedChanged += delegate { go.Enabled = sure.Checked; };
        go.Click += delegate { DialogResult = DialogResult.OK; };
        no.DialogResult = DialogResult.Cancel; CancelButton = no;
    }
}
}
