using System;
using System.IO;
using System.Net;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("BitVeyra Imager")]
[assembly: AssemblyProduct("BitVeyra Imager")]
[assembly: AssemblyVersion("1.1.0.0")]
[assembly: AssemblyFileVersion("1.1.0.0")]

namespace BitVeyra {
public static class Program {
    public const string Version = "1.1 beta", SystemVersion = "0.5.12";
    [STAThread]
    public static void Main() {
        ServicePointManager.SecurityProtocol |= (SecurityProtocolType)3072; // TLS 1.2 on older .NET 4.x
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        MainForm.LoadLanguage();
        bool only;
        using (new Mutex(true, "BitVeyraImager", out only)) {
            if (!only) { MessageBox.Show(T.R("BitVeyra Imager уже открыт."), "BitVeyra Imager"); return; }
            Application.Run(new MainForm());
        }
    }
    public static byte[] Resource(string name) {
        using (var s = Assembly.GetExecutingAssembly().GetManifestResourceStream(name))
        using (var m = new MemoryStream()) { s.CopyTo(m); return m.ToArray(); }
    }
}
}
