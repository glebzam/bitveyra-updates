using System;
using System.IO;
using System.Text;
using System.Security.Cryptography;

// SHA-512 crypt ($6$), as accepted by Linux /etc/shadow and cloud-init.
// No plaintext administrator password is written to the card.
public static class BitVeyraPassword {
    const string Alphabet = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
    private static byte[] Concat(params byte[][] pieces) {
        using (var stream = new MemoryStream()) {
            foreach (var piece in pieces) stream.Write(piece, 0, piece.Length);
            return stream.ToArray();
        }
    }
    private static byte[] H(params byte[][] pieces) {
        using (var sha=SHA512.Create()) return sha.ComputeHash(Concat(pieces));
    }
    private static byte[] RepeatTo(byte[] value,int length) {
        var result=new byte[length];
        for(int i=0;i<length;i++) result[i]=value[i % value.Length];
        return result;
    }
    private static byte[] RepeatCount(byte[] value,int count) {
        return RepeatTo(value, value.Length*count);
    }
    private static void Encode(StringBuilder sb,int b2,int b1,int b0,int n) {
        int w=(b2<<16)|(b1<<8)|b0;
        for(int i=0;i<n;i++) { sb.Append(Alphabet[w&63]); w>>=6; }
    }
    public static string Crypt(string password,string salt) {
        var p=Encoding.UTF8.GetBytes(password);
        var s=Encoding.ASCII.GetBytes(salt);
        if(p.Length<1 || p.Length>128 || s.Length<1 || s.Length>16) throw new ArgumentException("Invalid password or salt length");
        foreach(char c in salt) if(Alphabet.IndexOf(c)<0) throw new ArgumentException("Invalid salt");
        var alt=H(p,s,p);
        byte[] a;
        using(var stream=new MemoryStream()) {
            stream.Write(p,0,p.Length); stream.Write(s,0,s.Length);
            var repeated=RepeatTo(alt,p.Length); stream.Write(repeated,0,repeated.Length);
            for(int n=p.Length;n>0;n>>=1) {
                var chunk=(n&1)!=0?alt:p; stream.Write(chunk,0,chunk.Length);
            }
            using(var sha=SHA512.Create()) a=sha.ComputeHash(stream.ToArray());
        }
        var pseq=RepeatTo(H(RepeatCount(p,p.Length)),p.Length);
        var sseq=RepeatTo(H(RepeatCount(s,16+a[0])),s.Length);
        for(int i=0;i<5000;i++) {
            a=H((i&1)!=0?pseq:a,
                i%3!=0?sseq:new byte[0],
                i%7!=0?pseq:new byte[0],
                (i&1)!=0?a:pseq);
        }
        var sb=new StringBuilder();
        int[,] order={{0,21,42},{22,43,1},{44,2,23},{3,24,45},{25,46,4},{47,5,26},
            {6,27,48},{28,49,7},{50,8,29},{9,30,51},{31,52,10},{53,11,32},
            {12,33,54},{34,55,13},{56,14,35},{15,36,57},{37,58,16},{59,17,38},
            {18,39,60},{40,61,19},{62,20,41}};
        for(int i=0;i<order.GetLength(0);i++) Encode(sb,a[order[i,0]],a[order[i,1]],a[order[i,2]],4);
        Encode(sb,0,0,a[63],2);
        return "$6$"+salt+"$"+sb.ToString();
    }
    public static string Create(string password) {
        // Cross-check against a known OpenSSL SHA-512 crypt vector on this actual runtime.
        string expected="$6$testsalt$Jh34fJGupu/4he5PtYPEWgFmBMUbvVzqnDxqUlDkb1oBD7TIiQhnVR/8PtgMZ8gzUuO/x5N5/RjFq6lwGeATL.";
        if(Crypt("TestPassword123!","testsalt")!=expected) throw new InvalidOperationException("Password hashing self-test failed");
        var raw=new byte[16];
        using(var rng=RandomNumberGenerator.Create()) rng.GetBytes(raw);
        var salt=new StringBuilder();
        foreach(byte b in raw) salt.Append(Alphabet[b&63]);
        return Crypt(password,salt.ToString());
    }
}
