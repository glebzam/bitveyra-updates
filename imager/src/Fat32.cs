using System;
using System.Collections.Generic;
using System.Text;

namespace BitVeyra {
// Raw storage. Offsets and lengths are always multiples of the sector size.
public interface IBlockDevice {
    long Length { get; }
    void Read(long offset, byte[] buffer, int count);
    void Write(long offset, byte[] buffer, int count);
}

// Replaces the content of existing root-directory files of the boot partition.
// Working on the card directly avoids depending on Windows giving it a drive letter.
public sealed class Fat32 {
    const int Align = 4096;
    readonly IBlockDevice dev;
    readonly long start, dataStart, partEnd;
    readonly int sector, clusterSize, fatCount, rootCluster, infoSector;
    readonly long reserved, fatBytes;
    readonly byte[] fat;
    readonly int clusters;

    static Exception Bad(string s) { return new InvalidOperationException("Загрузочный раздел записанной системы не распознан: " + s); }
    static int U16(byte[] b, int o) { return b[o] | b[o + 1] << 8; }
    static uint U32(byte[] b, int o) { return BitConverter.ToUInt32(b, o); }

    // mbr: first sectors of the image. They are written to the card last, so take them from memory.
    public Fat32(IBlockDevice device, byte[] mbr) {
        dev = device;
        if (mbr[510] != 0x55 || mbr[511] != 0xAA) throw Bad("нет таблицы разделов");
        int type = mbr[446 + 4];
        if (type != 0x0C && type != 0x0B) throw Bad("тип раздела " + type);
        start = (long)U32(mbr, 446 + 8) * 512;
        partEnd = start + (long)U32(mbr, 446 + 12) * 512;
        if (start < mbr.Length || partEnd > dev.Length) throw Bad("границы раздела");
        var b = ReadRange(start, 512);
        sector = U16(b, 11);
        if (sector != 512 || b[510] != 0x55 || b[511] != 0xAA || U16(b, 22) != 0 || U16(b, 17) != 0) throw Bad("не FAT32");
        clusterSize = b[13] * sector;
        reserved = U16(b, 14); fatCount = b[16];
        fatBytes = (long)U32(b, 36) * sector;
        rootCluster = (int)U32(b, 44); infoSector = U16(b, 48);
        if (clusterSize == 0 || fatCount < 1 || fatCount > 2 || fatBytes <= 0 || fatBytes > 64 << 20 || (U16(b, 40) & 0x80) != 0) throw Bad("параметры FAT32");
        dataStart = start + reserved * sector + fatCount * fatBytes;
        long total = (long)U32(b, 32) * sector;
        if (start + total > partEnd) throw Bad("размер FAT32");
        clusters = (int)Math.Min((start + total - dataStart) / clusterSize, fatBytes / 4 - 2);
        fat = ReadRange(start + reserved * sector, (int)fatBytes);
    }

    byte[] ReadRange(long offset, int count) {
        long a = offset / Align * Align, e = (offset + count + Align - 1) / Align * Align;
        var buf = new byte[e - a];
        dev.Read(a, buf, buf.Length);
        var r = new byte[count];
        Buffer.BlockCopy(buf, (int)(offset - a), r, 0, count);
        return r;
    }
    void WriteRange(long offset, byte[] data, int from, int count) {
        long a = offset / Align * Align, e = (offset + count + Align - 1) / Align * Align;
        var buf = new byte[e - a];
        dev.Read(a, buf, buf.Length);
        Buffer.BlockCopy(data, from, buf, (int)(offset - a), count);
        dev.Write(a, buf, buf.Length);
        var back = new byte[buf.Length];
        dev.Read(a, back, back.Length);
        for (int i = 0; i < buf.Length; i++) if (buf[i] != back[i]) throw new InvalidOperationException("Карта сохранила настройки с ошибкой. Попробуйте другую карту.");
    }
    long At(int cluster) {
        if (cluster < 2 || cluster >= clusters + 2) throw Bad("цепочка файла");
        return dataStart + (long)(cluster - 2) * clusterSize;
    }
    int Get(int c) { return (int)(U32(fat, c * 4) & 0x0FFFFFFF); }
    void Set(int c, int v) {
        uint keep = U32(fat, c * 4) & 0xF0000000;
        Buffer.BlockCopy(BitConverter.GetBytes(keep | (uint)v), 0, fat, c * 4, 4);
    }
    List<int> Chain(int c) {
        var r = new List<int>();
        while (c < 0x0FFFFFF8) {
            At(c);
            r.Add(c);
            if (r.Count > clusters) throw Bad("цикл в цепочке");
            c = Get(c);
        }
        return r;
    }

    // Byte offset of the short directory entry, or -1.
    long Find(string name, out byte[] entry) {
        var lfn = new SortedDictionary<int, string>();
        foreach (int c in Chain(rootCluster)) {
            var d = ReadRange(At(c), clusterSize);
            for (int o = 0; o < d.Length; o += 32) {
                if (d[o] == 0) { entry = null; return -1; }
                if (d[o] == 0xE5) { lfn.Clear(); continue; }
                if (d[o + 11] == 0x0F) {
                    if ((d[o] & 0x40) != 0) lfn.Clear();
                    string s = Encoding.Unicode.GetString(d, o + 1, 10) + Encoding.Unicode.GetString(d, o + 14, 12) + Encoding.Unicode.GetString(d, o + 28, 4);
                    int z = s.IndexOf('\0');
                    lfn[d[o] & 0x1F] = z < 0 ? s : s.Substring(0, z);
                    continue;
                }
                string full = string.Concat(lfn.Values);
                lfn.Clear();
                if (full == "") {
                    string ext = Encoding.ASCII.GetString(d, o + 8, 3).Trim();
                    full = Encoding.ASCII.GetString(d, o, 8).Trim() + (ext == "" ? "" : "." + ext);
                }
                if ((d[o + 11] & 0x18) == 0 && string.Equals(full, name, StringComparison.OrdinalIgnoreCase)) {
                    entry = new byte[32];
                    Buffer.BlockCopy(d, o, entry, 0, 32);
                    return At(c) + o;
                }
            }
        }
        entry = null;
        return -1;
    }
    public bool Exists(string name) { byte[] e; return Find(name, out e) >= 0; }

    public byte[] ReadFile(string name) {
        byte[] e;
        if (Find(name, out e) < 0) throw Bad("нет файла " + name);
        int size = (int)U32(e, 28), first = U16(e, 26) | U16(e, 20) << 16, done = 0;
        var r = new byte[size];
        if (size == 0) return r;
        foreach (int c in Chain(first)) {
            int n = Math.Min(clusterSize, size - done);
            if (n <= 0) break;
            Buffer.BlockCopy(ReadRange(At(c), n), 0, r, done, n);
            done += n;
        }
        if (done != size) throw Bad("размер файла " + name);
        return r;
    }

    public void ReplaceFile(string name, byte[] data) {
        byte[] e;
        long entryAt = Find(name, out e);
        if (entryAt < 0) throw Bad("нет файла " + name);
        if (data.Length == 0) throw new ArgumentException("data");
        int old = U16(e, 26) | U16(e, 20) << 16;
        int need = (data.Length + clusterSize - 1) / clusterSize;
        var fresh = new List<int>();
        for (int c = 2; c < clusters + 2 && fresh.Count < need; c++) if (Get(c) == 0) fresh.Add(c);
        if (fresh.Count < need) throw Bad("нет места");
        var padded = new byte[need * clusterSize];
        Buffer.BlockCopy(data, 0, padded, 0, data.Length);
        for (int i = 0; i < need; i++) WriteRange(At(fresh[i]), padded, i * clusterSize, clusterSize);
        var freed = old == 0 ? new List<int>() : Chain(old);
        for (int i = 0; i < need; i++) Set(fresh[i], i + 1 < need ? fresh[i + 1] : 0x0FFFFFFF);
        foreach (int c in freed) Set(c, 0);
        for (int i = 0; i < fatCount; i++) WriteRange(start + reserved * sector + i * fatBytes, fat, 0, fat.Length);
        var size = BitConverter.GetBytes((uint)data.Length);
        e[26] = (byte)fresh[0]; e[27] = (byte)(fresh[0] >> 8); e[20] = (byte)(fresh[0] >> 16); e[21] = (byte)(fresh[0] >> 24);
        Buffer.BlockCopy(size, 0, e, 28, 4);
        WriteRange(entryAt, e, 0, 32);
        if (infoSector > 0 && infoSector < reserved) {
            var info = ReadRange(start + (long)infoSector * sector, 512);
            uint free = U32(info, 488);
            if (U32(info, 0) == 0x41615252 && U32(info, 484) == 0x61417272 && free != 0xFFFFFFFF) {
                Buffer.BlockCopy(BitConverter.GetBytes((uint)(free + freed.Count - need)), 0, info, 488, 4);
                WriteRange(start + (long)infoSector * sector, info, 0, 512);
            }
        }
    }
}
}
