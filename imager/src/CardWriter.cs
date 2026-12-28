using System;
using System.Collections.Concurrent;
using System.IO;
using System.Security.Cryptography;
using System.Threading;

namespace BitVeyra {
public sealed class DamagedImageException : IOException { public DamagedImageException(string m, Exception e) : base(m, e) { } }

// Writes the system image and the first-boot settings to an already chosen and locked card.
// The first chunk (partition table) goes last: an interrupted card is blank, never half-working.
public static class CardWriter {
    public const int Chunk = 4 << 20;

    static byte[] Finish(SHA256 h) { h.TransformFinalBlock(new byte[0], 0, 0); return h.Hash; }
    static bool Same(byte[] hash, string hex) { return BitConverter.ToString(hash).Replace("-", "").ToLowerInvariant() == hex; }

    public static void Write(IBlockDevice card, string xz, SystemImage image, byte[] userData, byte[] network, Progress progress, Func<bool> cancelled) {
        if (card.Length < image.Size) throw new IOException(T.R("Карта слишком мала."));
        var zero = new byte[Chunk];
        card.Write(0, zero, Chunk);
        long tail = card.Length / 4096 * 4096 - (1 << 20);
        if (tail >= image.Size) card.Write(tail, zero, 1 << 20); // stale backup partition table

        byte[] first = null;
        long done = 0;
        using (var hash = new SHA256CryptoServiceProvider())
        using (var queue = new BlockingCollection<byte[]>(8)) {
            Exception failure = null;
            var stop = new CancellationTokenSource();
            var unpack = new Thread(() => {
                try {
                    using (var f = new FileStream(xz, FileMode.Open, FileAccess.Read, FileShare.Read))
                        new XzReader(f, Chunk, (b, n) => {
                            var copy = new byte[n];
                            Buffer.BlockCopy(b, 0, copy, 0, n);
                            queue.Add(copy, stop.Token);
                        }).Run();
                } catch (OperationCanceledException) { }
                catch (Exception e) { failure = e; }
                finally { queue.CompleteAdding(); }
            });
            unpack.IsBackground = true;
            unpack.Start();
            try {
                foreach (var data in queue.GetConsumingEnumerable()) {
                    if (cancelled()) throw new OperationCanceledException();
                    if (done + data.Length > image.Size) throw new DamagedImageException(T.R("Файл системы повреждён."), null);
                    hash.TransformBlock(data, 0, data.Length, null, 0);
                    if (first == null) first = data; else WritePadded(card, done, data);
                    done += data.Length;
                    progress(T.R("Записываю карту"), done, image.Size);
                }
            } finally { stop.Cancel(); unpack.Join(); }
            if (failure != null) throw new DamagedImageException(T.R("Файл системы скачался с ошибкой. Нажмите кнопку ещё раз, он скачается заново."), failure);
            if (done != image.Size || !Same(Finish(hash), image.Sha256)) throw new DamagedImageException(T.R("Файл системы скачался с ошибкой. Нажмите кнопку ещё раз, он скачается заново."), null);
        }
        if (first.Length != Chunk) throw new DamagedImageException(T.R("Файл системы повреждён."), null);

        using (var hash = new SHA256CryptoServiceProvider()) {
            hash.TransformBlock(first, 0, first.Length, null, 0);
            var buf = new byte[Chunk];
            for (long at = Chunk; at < image.Size; ) {
                if (cancelled()) throw new OperationCanceledException();
                int n = (int)Math.Min(Chunk, image.Size - at);
                card.Read(at, buf, (n + 4095) / 4096 * 4096);
                hash.TransformBlock(buf, 0, n, null, 0);
                at += n;
                progress(T.R("Проверяю карту"), at, image.Size);
            }
            if (!Same(Finish(hash), image.Sha256)) throw new IOException(T.R("Карта сохранила данные с ошибкой. Попробуйте другую карту или другой картридер."));
        }

        progress(T.R("Настраиваю BitVeyra OS"), image.Size, image.Size);
        var boot = new Fat32(card, first);
        foreach (string name in new[] { "config.txt", "cmdline.txt", "meta-data", "network-config", "user-data", "bcm2710-rpi-3-b.dtb", "kernel8.img" })
            if (!boot.Exists(name)) throw new InvalidOperationException(T.R("Записанная система не распознана. Нужна новая версия BitVeyra Imager.") + " (no " + name + ")");
        if (network != null) boot.ReplaceFile("network-config", network);
        boot.ReplaceFile("user-data", userData);

        card.Write(0, first, Chunk);
        var back = new byte[Chunk];
        card.Read(0, back, Chunk);
        for (int i = 0; i < Chunk; i++) if (back[i] != first[i]) throw new IOException(T.R("Карта сохранила данные с ошибкой. Попробуйте другую карту."));
    }
    static void WritePadded(IBlockDevice card, long offset, byte[] data) {
        int n = (data.Length + 4095) / 4096 * 4096;
        if (n != data.Length) Array.Resize(ref data, n);
        card.Write(offset, data, n);
    }
}
}
