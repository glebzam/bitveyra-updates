using System;
using System.IO;

namespace BitVeyra {
// Minimal .xz reader (LZMA2 filter only). The caller verifies the SHA-256 and the
// size of the whole unpacked image, so per-block check fields are skipped here.
public sealed class XzReader {
    readonly Stream input;
    readonly byte[] inBuf = new byte[1 << 16];
    int inPos, inLen;
    readonly Action<byte[], int> sink;
    readonly byte[] outBuf;
    int outPos;

    public long BytesRead { get; private set; }

    public XzReader(Stream input, int chunkSize, Action<byte[], int> sink) {
        this.input = input; this.sink = sink; outBuf = new byte[chunkSize];
    }
    static Exception Bad() { return new InvalidDataException(T.R("Файл системы повреждён.")); }

    byte Next() {
        if (inPos == inLen) {
            inLen = input.Read(inBuf, 0, inBuf.Length); inPos = 0;
            if (inLen <= 0) { inLen = 0; throw Bad(); }
        }
        BytesRead++;
        return inBuf[inPos++];
    }
    void Skip(long n) { while (n-- > 0) Next(); }

    void Emit(byte[] data, int offset, int count) {
        while (count > 0) {
            int n = Math.Min(count, outBuf.Length - outPos);
            Buffer.BlockCopy(data, offset, outBuf, outPos, n);
            outPos += n; offset += n; count -= n;
            if (outPos == outBuf.Length) { sink(outBuf, outPos); outPos = 0; }
        }
    }

    public void Run() {
        byte[] magic = { 0xFD, 0x37, 0x7A, 0x58, 0x5A, 0x00 };
        foreach (byte m in magic) if (Next() != m) throw Bad();
        if (Next() != 0) throw Bad();
        int check = Next();
        if (check > 15) throw Bad();
        int[] sizes = { 0, 4, 4, 4, 8, 8, 8, 16, 16, 16, 32, 32, 32, 64, 64, 64 };
        Skip(4);
        while (true) {
            int first = Next();
            if (first == 0) break; // index: every block has been read
            Block((first + 1) * 4, sizes[check]);
        }
        if (outPos > 0) { sink(outBuf, outPos); outPos = 0; }
    }

    long HeaderInt(byte[] h, ref int p) {
        long v = 0;
        for (int shift = 0; shift < 63; shift += 7) {
            if (p >= h.Length) throw Bad();
            byte b = h[p++];
            v |= (long)(b & 127) << shift;
            if ((b & 128) == 0) return v;
        }
        throw Bad();
    }

    void Block(int headerSize, int checkSize) {
        var h = new byte[headerSize - 1 - 4];
        for (int i = 0; i < h.Length; i++) h[i] = Next();
        Skip(4);
        int p = 0;
        int flags = h[p++];
        if ((flags & 0x3F) != 0) throw new NotSupportedException(T.R("Неизвестный способ сжатия файла системы."));
        if ((flags & 0x40) != 0) HeaderInt(h, ref p);
        if ((flags & 0x80) != 0) HeaderInt(h, ref p);
        if (HeaderInt(h, ref p) != 0x21 || HeaderInt(h, ref p) != 1 || p >= h.Length)
            throw new NotSupportedException(T.R("Неизвестный способ сжатия файла системы."));
        int bits = h[p];
        if (bits > 40) throw Bad();
        long dict = bits == 40 ? 0xFFFFFFFFL : (long)(2 | (bits & 1)) << (bits / 2 + 11);
        if (dict > 256L << 20) throw new NotSupportedException(T.R("Для распаковки нужно слишком много памяти."));

        long before = BytesRead;
        Lzma2((int)Math.Max(dict, 4096));
        while (((BytesRead - before) & 3) != 0) if (Next() != 0) throw Bad();
        Skip(checkSize);
    }

    // ---- LZMA2 ----
    byte[] window; int wPos, wFlushed; bool wFull;
    int lc, lp, pb, state, rep0, rep1, rep2, rep3;
    readonly ushort[] literal = new ushort[0x300 << 4];
    readonly ushort[] isMatch = new ushort[12 << 4], isRep = new ushort[12], isRepG0 = new ushort[12],
        isRepG1 = new ushort[12], isRepG2 = new ushort[12], isRep0Long = new ushort[12 << 4],
        posSlot = new ushort[4 << 6], posSpecial = new ushort[128], align = new ushort[16];
    sealed class LenCoder {
        public readonly ushort[] Choice = new ushort[2], Low = new ushort[16 << 3], Mid = new ushort[16 << 3], High = new ushort[256];
        public void Reset() { Fill(Choice); Fill(Low); Fill(Mid); Fill(High); }
    }
    readonly LenCoder matchLen = new LenCoder(), repLen = new LenCoder();
    static void Fill(ushort[] a) { for (int i = 0; i < a.Length; i++) a[i] = 1024; }

    readonly byte[] chunk = new byte[1 << 16];
    int cPos, cLen;
    uint range, code;

    void ResetState() {
        state = rep0 = rep1 = rep2 = rep3 = 0;
        Fill(literal); Fill(isMatch); Fill(isRep); Fill(isRepG0); Fill(isRepG1); Fill(isRepG2);
        Fill(isRep0Long); Fill(posSlot); Fill(posSpecial); Fill(align);
        matchLen.Reset(); repLen.Reset();
    }
    void FlushWindow() {
        if (wPos > wFlushed) Emit(window, wFlushed, wPos - wFlushed);
        if (wPos == window.Length) { wPos = 0; wFull = true; }
        wFlushed = wPos;
    }
    void Props(byte b) {
        if (b >= 225) throw Bad();
        pb = b / 45; b %= 45; lp = b / 9; lc = b % 9;
        if (lc + lp > 4) throw Bad();
    }
    int U16() { int hi = Next(); return hi << 8 | Next(); }

    long unitPos; // position used for literal/position contexts; reset with the dictionary

    void Lzma2(int dictSize) {
        if (window == null || window.Length != dictSize) { window = null; window = new byte[dictSize]; }
        wPos = wFlushed = 0; wFull = false; unitPos = 0;
        bool needDict = true, needProps = true, needState = true;
        while (true) {
            int c = Next();
            if (c == 0) break;
            if (c == 1 || c >= 0xE0) { FlushWindow(); wPos = wFlushed = 0; wFull = false; unitPos = 0; needDict = false; }
            else if (needDict) throw Bad();
            if (c >= 0x80) {
                int size = ((c & 31) << 16) + U16() + 1;
                cLen = U16() + 1;
                int reset = (c >> 5) & 3;
                if (reset >= 2) { Props(Next()); needProps = false; }
                else if (needProps) throw Bad();
                if (reset >= 1) { ResetState(); needState = false; }
                else if (needState) throw Bad();
                for (int i = 0; i < cLen; ) {
                    if (inPos == inLen) { chunk[i++] = Next(); continue; }
                    int n = Math.Min(cLen - i, inLen - inPos);
                    Buffer.BlockCopy(inBuf, inPos, chunk, i, n);
                    inPos += n; i += n; BytesRead += n;
                }
                Lzma(size);
            } else {
                if (c > 2) throw Bad();
                int size = U16() + 1;
                unitPos += size;
                while (size-- > 0) { window[wPos++] = Next(); if (wPos == window.Length) FlushWindow(); }
                // LZMA state has to be reset by the next compressed chunk after a dictionary reset.
                if (c == 1) needState = true;
            }
        }
        FlushWindow();
    }

    int Bit(ushort[] probs, int i) {
        uint p = probs[i], bound = (range >> 11) * p;
        int bit;
        if (code < bound) { range = bound; probs[i] = (ushort)(p + ((2048 - p) >> 5)); bit = 0; }
        else { range -= bound; code -= bound; probs[i] = (ushort)(p - (p >> 5)); bit = 1; }
        if (range < 1u << 24) { if (cPos >= cLen) throw Bad(); range <<= 8; code = code << 8 | chunk[cPos++]; }
        return bit;
    }
    int Tree(ushort[] probs, int offset, int bits) {
        int m = 1;
        for (int i = 0; i < bits; i++) m = m << 1 | Bit(probs, offset + m);
        return m - (1 << bits);
    }
    int ReverseTree(ushort[] probs, int offset, int bits) {
        int m = 1, sym = 0;
        for (int i = 0; i < bits; i++) { int b = Bit(probs, offset + m); m = m << 1 | b; sym |= b << i; }
        return sym;
    }
    int Direct(int bits) {
        int r = 0;
        while (bits-- > 0) {
            range >>= 1;
            if (code >= range) { code -= range; r = r << 1 | 1; } else r <<= 1;
            if (range < 1u << 24) { if (cPos >= cLen) throw Bad(); range <<= 8; code = code << 8 | chunk[cPos++]; }
        }
        return r;
    }
    int Length(LenCoder l, int posState) {
        if (Bit(l.Choice, 0) == 0) return 2 + Tree(l.Low, posState << 3, 3);
        if (Bit(l.Choice, 1) == 0) return 10 + Tree(l.Mid, posState << 3, 3);
        return 18 + Tree(l.High, 0, 8);
    }
    int Back(int distance) { int i = wPos - distance - 1; return i < 0 ? i + window.Length : i; }

    void Lzma(int size) {
        if (cLen < 5 || chunk[0] != 0) throw Bad();
        range = 0xFFFFFFFF; code = 0; cPos = 5;
        for (int i = 1; i < 5; i++) code = code << 8 | chunk[i];
        int posMask = (1 << pb) - 1, lpMask = (1 << lp) - 1;
        while (size > 0) {
            int posState = (int)unitPos & posMask;
            if (Bit(isMatch, (state << 4) + posState) == 0) {
                int prev = wPos > 0 ? window[wPos - 1] : wFull ? window[window.Length - 1] : 0;
                int offset = 0x300 * ((((int)unitPos & lpMask) << lc) + (prev >> (8 - lc)));
                int sym = 1;
                if (state >= 7) {
                    int match = window[Back(rep0)];
                    while (sym < 0x100) {
                        int mb = (match >> 7) & 1; match <<= 1;
                        int b = Bit(literal, offset + ((1 + mb) << 8) + sym);
                        sym = sym << 1 | b;
                        if (b != mb) break;
                    }
                }
                while (sym < 0x100) sym = sym << 1 | Bit(literal, offset + sym);
                window[wPos++] = (byte)sym;
                if (wPos == window.Length) FlushWindow();
                state = state < 4 ? 0 : state < 10 ? state - 3 : state - 6;
                size--; unitPos++;
                continue;
            }
            int len;
            if (Bit(isRep, state) == 0) {
                rep3 = rep2; rep2 = rep1; rep1 = rep0;
                len = Length(matchLen, posState);
                state = state < 7 ? 7 : 10;
                int slot = Tree(posSlot, Math.Min(len - 2, 3) << 6, 6);
                if (slot < 4) rep0 = slot;
                else {
                    int direct = (slot >> 1) - 1;
                    uint d = (uint)(2 | (slot & 1)) << direct;
                    if (slot < 14) d += (uint)ReverseTree(posSpecial, (int)d - slot, direct);
                    else { d += (uint)Direct(direct - 4) << 4; d += (uint)ReverseTree(align, 0, 4); }
                    if (d > int.MaxValue) throw Bad();
                    rep0 = (int)d;
                }
            } else {
                bool single = false;
                if (Bit(isRepG0, state) == 0) {
                    single = Bit(isRep0Long, (state << 4) + posState) == 0;
                } else {
                    int d;
                    if (Bit(isRepG1, state) == 0) d = rep1;
                    else {
                        if (Bit(isRepG2, state) == 0) d = rep2;
                        else { d = rep3; rep3 = rep2; }
                        rep2 = rep1;
                    }
                    rep1 = rep0; rep0 = d;
                }
                if (single) { len = 1; state = state < 7 ? 9 : 11; }
                else { len = Length(repLen, posState); state = state < 7 ? 8 : 11; }
            }
            if (len > size || rep0 >= window.Length || (!wFull && rep0 >= wPos)) throw Bad();
            size -= len; unitPos += len;
            int src = Back(rep0);
            while (len-- > 0) {
                window[wPos++] = window[src++];
                if (src == window.Length) src = 0;
                if (wPos == window.Length) FlushWindow();
            }
        }
    }
}
}
