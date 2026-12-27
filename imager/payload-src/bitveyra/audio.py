"""Sound of isolated games.

A game never sees the sound card: it could also record from a microphone or
attack the driver. Its ALSA library writes finished samples into a pipe, and
this file, started as a separate trusted process, plays them. Nothing can
travel back to the game.
"""
from __future__ import annotations

import array
from contextlib import contextmanager
import ctypes
import fcntl
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

OUTPUTS = ("auto","hdmi","headphones","usb","off")
VOLUMES = (20,40,60,80,100)
RATE, FRAME = 48000, 4             # 16-bit stereo
PIPE_SIZE = 4096                   # 21 ms: a bigger pipe delays the sound
LATENCY = 80000                    # microseconds, buffer of the sound card
STUCK = 1                          # seconds without progress: the TV is off or gone
RETRY = 3                          # seconds between attempts to open the card
PIPE = "/run/audio"                # inside the sandbox
PYTHON = "/usr/bin/python3"

def load_sound(root):
    try:value=json.loads((Path(root)/"config/sound.json").read_text())
    except (OSError,ValueError):value={}
    if not isinstance(value,dict):value={}
    output,volume=value.get("output"),value.get("volume")
    return (output if output in OUTPUTS else "auto",volume if volume in VOLUMES else 100)

def save_sound(root,output,volume):
    if output not in OUTPUTS or volume not in VOLUMES:raise ValueError("Invalid sound settings")
    path=Path(root)/"config/sound.json";path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(".sound.tmp")
    temporary.write_text(json.dumps({"output":output,"volume":volume}))
    os.replace(temporary,path)

def alsa_config(volume):
    """Inside the sandbox: convert any format, set the volume, write to the pipe."""
    gain=f"{(volume/100)**2:.4f}"  # squared, because hearing is not linear
    return f"""pcm.!default {{
    type plug
    slave {{
        pcm bitveyra
        format S16_LE
        channels 2
        rate {RATE}
    }}
}}
pcm.bitveyra {{
    type route
    slave {{
        pcm {{
            type file
            file "{PIPE}"
            format raw
            slave.pcm {{ type null }}
        }}
        format S16_LE
        channels 2
    }}
    ttable.0.0 {gain}
    ttable.1.1 {gain}
}}
ctl.!default {{ type null }}
"""

# --- Choice of the sound card -------------------------------------------------

def cards(proc=Path("/proc/asound")):
    """[(identifier, kind)] of the cards that can play."""
    try:text=(proc/"cards").read_text()
    except OSError:return []
    result=[]
    for number,name,driver in re.findall(r"^ *(\d+) \[(\S+) *\]: (.*)$",text,re.M):
        if not any((proc/f"card{number}").glob("pcm*p")):continue
        label=(name+" "+driver).lower()
        kind="hdmi" if "hdmi" in label else "usb" if "usb-audio" in label else "headphones"
        result.append((name,kind))
    return result

def screen_has_sound(card,drm=Path("/sys/class/drm")):
    """Ask the TV or monitor itself. vc4hdmi0 belongs to the first connector."""
    connector=2 if card.endswith("1") else 1
    for path in drm.glob(f"card*-HDMI-A-{connector}"):
        try:
            if (path/"status").read_text().strip()!="connected":continue
            edid=(path/"edid").read_bytes()
        except OSError:continue
        for start in range(128,len(edid),128):
            block=edid[start:start+128]
            if len(block)>3 and block[0]==2 and block[3]&0x40:return True
    return False

def choose(output,available,heard=screen_has_sound,strict=False):
    """The card for this setting, or None. If it was unplugged, the automatic
    choice replaces it, except in a sound check (strict)."""
    hdmi=[name for name,kind in available if kind=="hdmi"]
    speaking=[name for name in hdmi if heard(name)]
    headphones=[name for name,kind in available if kind=="headphones"]
    usb=[name for name,kind in available if kind=="usb"]
    # USB is last: many gamepads also contain a sound card.
    automatic=speaking+headphones+hdmi+usb
    order={"hdmi":speaking+hdmi,"headphones":headphones,"usb":usb,"auto":automatic}.get(output,[])
    if output in ("hdmi","headphones","usb") and not strict:order=order+automatic
    return order[0] if order else None

def present_outputs():
    """Settings that have a card now, the automatic choice first."""
    available=cards();kinds=dict(available);first=choose("auto",available)
    found=[kinds[first]] if first else []
    return found+[kind for kind in OUTPUTS if kind in kinds.values() and kind not in found]

def sound_chosen(root):return (Path(root)/"config/sound.json").is_file()

# --- Player process -------------------------------------------------------------

class Card:
    """Playback through the system ALSA library, which SDL and RetroArch already need."""
    def __init__(self,device):
        self.alsa=ctypes.CDLL("libasound.so.2")
        self.alsa.snd_pcm_writei.restype=ctypes.c_long
        self.alsa.snd_pcm_writei.argtypes=(ctypes.c_void_p,ctypes.c_char_p,ctypes.c_ulong)
        self.pcm=ctypes.c_void_p()
        # Playback, not blocking: a switched-off TV must never freeze a game.
        self.check(self.alsa.snd_pcm_open(ctypes.byref(self.pcm),device.encode(),0,1))
        try:self.check(self.alsa.snd_pcm_set_params(self.pcm,2,3,2,RATE,1,LATENCY))
        except OSError:
            self.close();raise

    @staticmethod
    def check(code):
        if code<0:raise OSError(-code,"ALSA")
        return code

    def write(self,data):
        deadline=time.monotonic()+STUCK
        while data:
            done=self.alsa.snd_pcm_writei(self.pcm,data,len(data)//FRAME)
            if done>0:
                data=data[done*FRAME:];deadline=time.monotonic()+STUCK
            elif time.monotonic()>deadline:raise OSError("The sound card does not play")
            # EAGAIN: the buffer is full. Short waits, because some ALSA plugins
            # report free space only when asked again.
            elif done in (0,-11):self.check(self.alsa.snd_pcm_wait(self.pcm,10))
            else:self.check(self.alsa.snd_pcm_recover(self.pcm,int(done),1))

    def finish(self):
        self.alsa.snd_pcm_nonblock(self.pcm,0);self.alsa.snd_pcm_drain(self.pcm)

    def close(self):self.alsa.snd_pcm_close(self.pcm)

def open_card(output,strict=False):
    name=choose(output,cards(),strict=strict)
    return Card("default:CARD="+name) if name else None

def play(source,output,opener=open_card):
    """Play until the end of the pipe. Without a card, discard at normal speed,
    because the speed of the sound also limits the speed of the game."""
    card=None;retry=clock=0.0;pause=RETRY;rest=b""
    while data:=os.read(source,PIPE_SIZE):
        data=rest+data;cut=len(data)-len(data)%FRAME
        data,rest=data[:cut],data[cut:]
        now=time.monotonic()
        if card is None and now>=retry:
            try:card=opener(output)
            except OSError:card=None
            retry=now+RETRY
        if card is not None:
            try:card.write(data);continue
            except OSError:
                # A stuck card also holds the game, so try it less and less often.
                card.close();card=None;retry=time.monotonic()+pause;pause*=2
        clock=max(clock,time.monotonic()-.05)+len(data)/FRAME/RATE
        time.sleep(max(0,clock-time.monotonic()))
    if card is not None:card.finish();card.close()

def command(output):
    # The settings of the player's folder (~/.asoundrc) could load code: no HOME.
    return [PYTHON,"-I","-B",str(Path(__file__).resolve()),output]

ENVIRONMENT = {"PATH":"/usr/bin:/bin","LANG":"C.UTF-8","HOME":"/nonexistent"}

class Player:
    """Launcher side: owns the pipe and keeps the player process running."""
    def __init__(self,path,output):
        self.path=path;self.output=output;self.process=None;self.started=0.0
        os.mkfifo(path,0o600)
        # Holding both ends means that a lost player cannot kill the game.
        self.fd=os.open(path,os.O_RDWR|os.O_CLOEXEC)
        try:
            fcntl.fcntl(self.fd,fcntl.F_SETPIPE_SZ,PIPE_SIZE)
            self.start()
        except BaseException:
            os.close(self.fd);raise

    def start(self):
        self.started=time.monotonic()
        # Its own read-only end, so that it also stops if the launcher dies.
        source=os.open(self.path,os.O_RDONLY|os.O_CLOEXEC)
        try:self.process=subprocess.Popen(command(self.output),cwd="/",env=ENVIRONMENT,stdin=source,
                                          stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
        finally:os.close(source)

    def keep(self):
        if self.process.poll() is not None and time.monotonic()-self.started>1:
            try:self.start()
            except OSError:pass

    def close(self):
        os.close(self.fd)
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGTERM)
            try:self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:self.process.kill();self.process.wait()

@contextmanager
def game_sound(scratch,output):
    """Yield a running player or None. A game without sound is better than no game."""
    player=None
    if output!="off":
        try:player=Player(Path(scratch)/"audio",output)
        except OSError:pass
    try:yield player
    finally:
        if player is not None:player.close()

def melody(volume=100):
    """Short check for the settings page. TVs swallow the first moment of sound."""
    samples=array.array("h",bytes(int(RATE*.4)*FRAME))
    level=9000*(volume/100)**2
    for tone in (523.25,659.25,783.99):
        length=int(RATE*.25)
        for i in range(length):
            fade=min(1,i/480,(length-i)/4800)
            value=int(level*fade*math.sin(math.tau*tone*i/RATE))
            samples.append(value);samples.append(value)
    return samples.tobytes()

def check_sound(output,volume):
    """Start a melody in the background and return its process."""
    if output=="off":return None
    try:return subprocess.Popen([*command(output),str(volume)],cwd="/",env=ENVIRONMENT,stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
    except OSError:return None

def main(arguments):
    output=arguments[0]
    if len(arguments)==1:play(0,output);return 0
    card=open_card(output,strict=True)
    if card is None:return 3
    card.write(melody(int(arguments[1])));card.finish();card.close()
    return 0

if __name__=="__main__":
    try:sys.exit(main(sys.argv[1:]))
    except OSError:sys.exit(3)
