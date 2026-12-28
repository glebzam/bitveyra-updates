#!/bin/bash
# Linux tests: unpacking, disk rules, a full write to a card image, failures. Needs mono, xz, mtools, dosfstools.
set -euo pipefail
cd "$(dirname "$0")/.."; T=$(mktemp -d); trap 'rm -rf "$T"' EXIT; export MTOOLS_SKIP_CHECK=1
mcs -langversion:5 -out:$T/t.exe -r:System.Drawing.dll,System.Windows.Forms.dll,System.Web.Extensions.dll src/*.cs tests/Tests.cs -main:Tests
t() { mono $T/t.exe "$@"; }
t rules; t types; t texts
jobs=()
# unpacking
head -c 9000000 /dev/urandom >$T/r; cat /usr/bin/python3 /usr/bin/python3 $T/r <(head -c 60000000 /dev/zero) /usr/lib/x86_64-linux-gnu/libc.so.6 >$T/mix
for o in "-6 -T0 --block-size=3MiB" "-1 -C sha256" "-9e -C none" "--lzma2=dict=64KiB,lc=0,lp=2,pb=0" "--lzma2=dict=1MiB,lc=1,lp=3,pb=4"; do (
 k=$T/$(echo "$o" | md5sum | cut -c1-8); xz -k -c $o $T/mix >$k.xz; t xz $k.xz $k.out; cmp $T/mix $k.out; rm $k.*; echo "ok xz $o" ) & jobs+=($!); done
for j in ${jobs[@]}; do wait $j; done; jobs=()
: >$T/empty; xz -k $T/empty; t xz $T/empty.xz $T/out; cmp $T/empty $T/out; echo "ok xz empty"
# image: MBR, FAT32 at 8 MiB, second partition
I=$T/i.img; truncate -s 600M $I
printf 'label: dos\nstart=16384,size=1048576,type=c\nstart=1064960,type=83\n' | sfdisk -q $I
truncate -s 512M $T/fat; mkfs.fat -F32 -n bootfs $T/fat >/dev/null
for f in config.txt cmdline.txt meta-data bcm2710-rpi-3-b.dtb kernel8.img; do head -c 70000 /dev/urandom >$T/$f; mcopy -i $T/fat $T/$f ::; done
echo '#cloud-config' >$T/user-data; head -c 9999 /dev/urandom >$T/network-config
mcopy -i $T/fat $T/user-data $T/network-config ::
dd if=$T/fat of=$I bs=1M seek=8 conv=notrunc status=none; dd if=$T/r of=$I bs=1M seek=530 conv=notrunc status=none
xz -k -T0 -3 $I; SHA=$(sha256sum <$I | cut -d' ' -f1); SZ=$(stat -c%s $I)
head -c 700M /dev/zero | tr '\0' 'x' >$T/old
card() { cp $T/old $T/c$1; t card $T/c$1 ${2:-$I.xz} $SHA $SZ $1 $T/d$1; }
card ok
dd if=$T/cok of=$T/f2 bs=1M skip=8 count=512 status=none; fsck.fat -n $T/f2
mcopy -n -i $T/f2 ::user-data $T/u; mcopy -n -i $T/f2 ::network-config $T/n; cmp $T/u $T/dok.user; cmp $T/n $T/dok.net
for f in config.txt kernel8.img meta-data; do mcopy -n -i $T/f2 ::$f $T/x; cmp $T/x $T/$f; done
cmp -n $((8<<20)) $I $T/cok; cmp -n $((80<<20)) -i $((520<<20)) $I $T/cok; echo "ok card content"
/usr/bin/python3 -I tests/check_first_boot.py $T/u $T/n payload.tar.gz
for m in sha badcard cancel; do card $m & jobs+=($!); done; for j in ${jobs[@]}; do wait $j; done
head -c 3000000 $I.xz >$T/broken.xz; card broken $T/broken.xz
echo ALL PASSED
