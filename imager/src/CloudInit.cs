using System;
using System.IO;
using System.Text;

namespace BitVeyra {
// What the user typed. Passwords never leave the computer: the administrator password
// is stored on the card as a hash, the Wi-Fi password only in the card's network file.
public sealed class Settings {
    public string AdminPassword, Ssid, WifiPassword, Country;
    public bool Wifi;

    // Returns null when everything is fine, otherwise what to correct.
    public string Problem() { return PasswordProblem() ?? WifiProblem(); }
    public string PasswordProblem() {
        return AdminPassword.Length < 8 || Encoding.UTF8.GetByteCount(AdminPassword) > 128 ? T.R("Пароль администратора: не короче 8 символов.") : null;
    }
    public string WifiProblem() {
        if (!Wifi) return null;
        int n = Encoding.UTF8.GetByteCount(Ssid);
        if (n < 1 || n > 32) return T.R("Введите название сети Wi-Fi (до 32 байт).");
        bool plain = WifiPassword.Length >= 8 && WifiPassword.Length <= 63, hex = WifiPassword.Length == 64;
        foreach (char c in WifiPassword) { if (c < 32 || c > 126) plain = false; if (!Uri.IsHexDigit(c)) hex = false; }
        if (!plain && !hex) return T.R("Пароль Wi-Fi: от 8 до 63 латинских букв, цифр и знаков.");
        if (Country.Length != 2 || Country[0] < 'A' || Country[0] > 'Z' || Country[1] < 'A' || Country[1] > 'Z') return T.R("Код страны: две латинские буквы, например PL.");
        return null;
    }
}

public static class CloudInit {
    public const string Marker = "X-BitVeyra-Prepared: 1";
    static readonly UTF8Encoding Utf8 = new UTF8Encoding(false);

    // A JSON string is also a valid YAML double-quoted scalar.
    public static string Quote(string s) {
        var b = new StringBuilder("\"");
        foreach (char c in s) {
            if (c == '"' || c == '\\') b.Append('\\').Append(c);
            else if (c < 32 || (c >= 127 && c < 160) || c == '\u2028' || c == '\u2029' || c == '\ufeff') b.Append("\\u").Append(((int)c).ToString("x4"));
            else b.Append(c);
        }
        return b.Append('"').ToString();
    }
    static string Base64(byte[] data, string newline) {
        return Convert.ToBase64String(data, Base64FormattingOptions.InsertLineBreaks).Replace("\r\n", newline);
    }

    public static byte[] UserData(Settings s, string bootstrap, byte[] payload) {
        string config = string.Join("\n", new[] {
            "#cloud-config", "hostname: bitveyra", "manage_etc_hosts: true", "timezone: Europe/Warsaw",
            "users:", "  - name: bitveyra-admin", "    groups: [adm, sudo]", "    shell: /bin/bash", "    lock_passwd: false",
            "    passwd: '" + BitVeyraPassword.Create(s.AdminPassword) + "'", "    sudo: 'ALL=(ALL) ALL'",
            "enable_ssh: false", "ssh_pwauth: false", "" });
        bootstrap = bootstrap.Replace("\r\n", "\n");
        if (!bootstrap.Contains("__PAYLOAD__")) throw new InvalidDataException(T.R("Повреждён встроенный загрузчик."));
        string script = bootstrap.Replace("__PAYLOAD__", Base64(payload, "\n"));
        string boundary = "bitveyra_" + Guid.NewGuid().ToString("N");
        return Utf8.GetBytes(string.Join("\r\n", new[] {
            "MIME-Version: 1.0", Marker, "Content-Type: multipart/mixed; boundary=\"" + boundary + "\"", "",
            "--" + boundary, "Content-Type: text/cloud-config; charset=utf-8", "Content-Transfer-Encoding: base64",
            "Content-Disposition: attachment; filename=\"bitveyra-config.yaml\"", "", Base64(Utf8.GetBytes(config), "\r\n"),
            "--" + boundary, "Content-Type: text/x-shellscript; charset=utf-8", "Content-Transfer-Encoding: base64",
            "Content-Disposition: attachment; filename=\"bitveyra-bootstrap.sh\"", "", Base64(Utf8.GetBytes(script), "\r\n"),
            "--" + boundary + "--", "" }));
    }

    // Null keeps the network file of the system image (cable).
    public static byte[] Network(Settings s) {
        if (!s.Wifi) return null;
        return Utf8.GetBytes(string.Join("\n", new[] {
            "network:", "  version: 2", "  ethernets:", "    eth0:", "      renderer: NetworkManager", "      dhcp4: true", "      optional: true",
            "  wifis:", "    renderer: NetworkManager", "    wlan0:", "      dhcp4: true", "      optional: true",
            "      regulatory-domain: \"" + s.Country + "\"", "      access-points:", "        " + Quote(s.Ssid) + ":",
            "          password: " + Quote(s.WifiPassword), "" }));
    }
}
}
