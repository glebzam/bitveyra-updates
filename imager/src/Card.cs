using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using Microsoft.Win32.SafeHandles;

namespace BitVeyra {
// Facts about one physical disk, separated from Windows calls so that the rules can be tested.
public sealed class DiskInfo {
    public int Number, Bus;
    public bool Removable;
    public long Size;
    public string Model = "", Serial = "";
    public List<string> Volumes = new List<string>(); // "E: bootfs"

    // The automatic test sets this to try the finished app on a virtual disk. The app itself never does.
    public static int TestBus = -1;
    public const long MinSize = 7L * 1000 * 1000 * 1000, MaxSize = 2L * 1000 * 1000 * 1000 * 1000;

    // SCSI is how some built-in card readers appear; internal ATA, NVMe and RAID disks are never offered.
    public bool Allowed(ICollection<int> protectedDisks) {
        if (Bus == TestBus) return !protectedDisks.Contains(Number);
        return Removable && (Bus == 1 || Bus == 7 || Bus == 12 || Bus == 13)
            && Size >= MinSize && Size <= MaxSize && !protectedDisks.Contains(Number);
    }
    public bool SameAs(DiskInfo o) {
        return Number == o.Number && Bus == o.Bus && Removable == o.Removable && Size == o.Size && Model == o.Model && Serial == o.Serial;
    }
    public string SizeText { get { return Math.Round(Size / 1e9).ToString("0") + " ГБ"; } }
    public override string ToString() {
        return SizeText + "  •  " + (Model == "" ? "карта памяти" : Model) + (Volumes.Count == 0 ? "" : "  •  " + string.Join(", ", Volumes));
    }
}

public static class Win {
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern SafeFileHandle CreateFile(string name, uint access, uint share, IntPtr security, uint mode, uint flags, IntPtr template);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool DeviceIoControl(SafeFileHandle h, uint code, byte[] input, int inputSize, byte[] output, int outputSize, out int returned, IntPtr overlapped);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool SetFilePointerEx(SafeFileHandle h, long offset, IntPtr position, int method);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool ReadFile(SafeFileHandle h, byte[] buffer, int count, out int done, IntPtr overlapped);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool WriteFile(SafeFileHandle h, byte[] buffer, int count, out int done, IntPtr overlapped);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern IntPtr FindFirstVolume(StringBuilder name, int size);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern bool FindNextVolume(IntPtr find, StringBuilder name, int size);
    [DllImport("kernel32.dll")]
    static extern bool FindVolumeClose(IntPtr find);
    [DllImport("kernel32.dll")]
    public static extern uint SetThreadExecutionState(uint flags);

    const uint Read = 0x80000000, ReadWrite = 0xC0000000, WriteThrough = 0x80000000;
    static SafeFileHandle Open(string path, uint access, uint flags) { return CreateFile(path, access, 3, IntPtr.Zero, 3, flags, IntPtr.Zero); }
    static byte[] Query(SafeFileHandle h, uint code, byte[] input, int size) {
        var b = new byte[size]; int n;
        return DeviceIoControl(h, code, input, input == null ? 0 : input.Length, b, size, out n, IntPtr.Zero) ? b : null;
    }
    static bool Control(SafeFileHandle h, uint code, byte[] input) { int n; return DeviceIoControl(h, code, input, input == null ? 0 : input.Length, null, 0, out n, IntPtr.Zero); }
    static string Text(byte[] b, int at) {
        int o = BitConverter.ToInt32(b, at);
        if (o <= 0 || o >= b.Length) return "";
        int e = o;
        while (e < b.Length && b[e] != 0) e++;
        return Encoding.ASCII.GetString(b, o, e - o).Trim();
    }

    static DiskInfo Describe(SafeFileHandle h, int number) {
        byte[] d = Query(h, 0x2D1400, new byte[12], 1024), g = Query(h, 0x700A0, null, 256);
        if (d == null || g == null) return null;
        return new DiskInfo {
            Number = number, Removable = d[10] != 0, Bus = BitConverter.ToInt32(d, 28), Size = BitConverter.ToInt64(g, 24),
            Model = (Text(d, 12) + " " + Text(d, 16)).Trim(), Serial = Text(d, 24)
        };
    }

    // Disk numbers that a volume occupies; null when Windows does not say.
    static List<int> DisksOf(string volume) {
        using (var h = Open(volume, 0, 0)) {
            if (h.IsInvalid) return null;
            byte[] b = Query(h, 0x560000, null, 1024);
            if (b == null) return null;
            var r = new List<int>();
            int count = Math.Min(BitConverter.ToInt32(b, 0), (b.Length - 8) / 24);
            for (int i = 0; i < count; i++) r.Add(BitConverter.ToInt32(b, 8 + i * 24));
            return r;
        }
    }

    // Disks with Windows, the user's profile, temporary files or this program. Unknown means stop.
    static HashSet<int> Protected() {
        var r = new HashSet<int>();
        foreach (string p in new[] {
            Environment.GetFolderPath(Environment.SpecialFolder.System), Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), Path.GetTempPath(), AppDomain.CurrentDomain.BaseDirectory }) {
            string root = Path.GetPathRoot(p ?? "");
            if (root.Length != 3 || root[1] != ':') continue; // network folder
            var disks = DisksOf(@"\\.\" + root.Substring(0, 2));
            if (disks != null) r.UnionWith(disks);
            else if (p == Environment.GetFolderPath(Environment.SpecialFolder.System)) throw new IOException("Windows не сообщает, где находится системный диск. Запись отключена.");
        }
        if (r.Count == 0) throw new IOException("Windows не сообщает, где находится системный диск. Запись отключена.");
        return r;
    }

    public static List<DiskInfo> Cards() {
        var system = Protected();
        var found = new SortedDictionary<int, DiskInfo>();
        for (int i = 0; i < 64; i++)
            using (var h = Open(@"\\.\PhysicalDrive" + i, 0, 0)) {
                if (h.IsInvalid) continue;
                var d = Describe(h, i);
                if (d != null && d.Allowed(system)) found[i] = d;
            }
        foreach (var v in DriveInfo.GetDrives()) {
            if (v.DriveType != DriveType.Removable && v.DriveType != DriveType.Fixed) continue;
            string letter = v.Name.Substring(0, 2);
            var disks = DisksOf(@"\\.\" + letter);
            if (disks == null) continue;
            string label = "";
            try { if (v.IsReady) label = v.VolumeLabel; } catch (IOException) { } catch (UnauthorizedAccessException) { }
            foreach (int n in disks) if (found.ContainsKey(n)) found[n].Volumes.Add((letter + " " + label).Trim());
        }
        return new List<DiskInfo>(found.Values);
    }

    static List<string> VolumesOn(int disk) {
        var r = new List<string>();
        var name = new StringBuilder(260);
        IntPtr f = FindFirstVolume(name, name.Capacity);
        if (f == new IntPtr(-1)) throw new Win32Exception();
        try {
            do {
                string v = name.ToString().TrimEnd('\\');
                var disks = DisksOf(v);
                if (disks != null && disks.Contains(disk)) r.Add(v);
            } while (FindNextVolume(f, name, name.Capacity));
        } finally { FindVolumeClose(f); }
        return r;
    }

    // An opened card with all of its volumes locked, so that nothing else can write to it.
    public sealed class Device : IBlockDevice, IDisposable {
        SafeFileHandle disk;
        readonly List<SafeFileHandle> locks = new List<SafeFileHandle>();
        public long Length { get; private set; }

        public Device(DiskInfo chosen) {
            try {
                disk = Open(@"\\.\PhysicalDrive" + chosen.Number, ReadWrite, WriteThrough);
                if (disk.IsInvalid) throw new IOException("Windows не даёт открыть карту. Проверьте, не включена ли на адаптере защита от записи (Lock).", new Win32Exception());
                // Asked through the handle that will be written to: the card may have been swapped since it was chosen.
                var now = Describe(disk, chosen.Number);
                if (now == null || !now.SameAs(chosen) || !now.Allowed(Protected())) throw new IOException("Карта изменилась. Выберите её ещё раз.");
                if (!Control(disk, 0x70024, null)) throw new IOException("Карта защищена от записи. Сдвиньте переключатель Lock на адаптере.");
                Length = now.Size;
                foreach (string v in VolumesOn(chosen.Number)) {
                    var h = Open(v, ReadWrite, 0);
                    locks.Add(h);
                    if (h.IsInvalid) throw new IOException("Windows не даёт открыть карту. Закройте окна с её файлами и попробуйте снова.", new Win32Exception());
                    Control(h, 0x90083, null);
                    bool ok = false;
                    for (int i = 0; i < 40 && !(ok = Control(h, 0x90018, null)); i++) Thread.Sleep(250);
                    if (!ok) throw new IOException("Карта занята другой программой. Закройте окна с её файлами и попробуйте снова.");
                    if (!Control(h, 0x90020, null)) throw new IOException("Windows не отпускает карту. Извлеките её, вставьте снова и повторите.", new Win32Exception());
                }
            } catch { Dispose(); throw; }
        }
        void Seek(long offset) { if (!SetFilePointerEx(disk, offset, IntPtr.Zero, 0)) throw Lost(); }
        static Exception Lost() { return new IOException("Связь с картой прервалась. Вставьте её снова и повторите запись.", new Win32Exception()); }
        void IBlockDevice.Read(long offset, byte[] buffer, int count) {
            int n;
            Seek(offset);
            if (!ReadFile(disk, buffer, count, out n, IntPtr.Zero) || n != count) throw Lost();
        }
        void IBlockDevice.Write(long offset, byte[] buffer, int count) {
            int n;
            Seek(offset);
            if (!WriteFile(disk, buffer, count, out n, IntPtr.Zero) || n != count) throw Lost();
        }
        // Ejecting keeps Windows from offering to format the Linux partition.
        public bool Eject() { return Control(disk, 0x2D4808, null); }
        public void Dispose() {
            foreach (var h in locks) h.Dispose();
            locks.Clear();
            if (disk != null) disk.Dispose();
        }
    }
}
}
