"""Display-independent hit testing and single-pointer gestures."""
from dataclasses import dataclass
import math

def viewport(screen, logical=(1280,720)):
    sw,sh=screen; w,h=logical
    scale=min(sw/w,sh/h)
    dw,dh=max(1,int(w*scale)),max(1,int(h*scale))
    return (sw-dw)//2,(sh-dh)//2,dw,dh

def logical_point(pos,screen,logical=(1280,720),normalized=False):
    x,y=pos
    if normalized: x*=screen[0];y*=screen[1]
    left,top,w,h=viewport(screen,logical)
    if not(left<=x<left+w and top<=y<top+h):return None
    return ((x-left)*logical[0]/w,(y-top)*logical[1]/h)

def contains(rect,point):
    if point is None:return False
    x,y,w,h=rect
    return x<=point[0]<x+w and y<=point[1]<y+h

@dataclass(frozen=True)
class Target:
    rect: tuple
    kind: str
    value: object=None

def target_at(targets,point):
    return next((t for t in reversed(targets) if contains(t.rect,point)),None)

class Gesture:
    def __init__(self):self.reset()
    def reset(self):
        self.ident=self.start=self.scope=self.target=None
        self.max_motion=0
    def begin(self,ident,point,scope,target):
        if self.ident is not None or point is None:return
        self.ident,self.start,self.scope,self.target=ident,point,scope,target
        self.max_motion=0
    def move(self,ident,point):
        if self.ident==ident:
            if point is None:self.max_motion=max(self.max_motion,100)
            else:self.max_motion=max(self.max_motion,math.dist(self.start,point))
    def end(self,ident,point,scope,targets):
        if ident!=self.ident:return None
        start,original,target=self.start,self.scope,self.target
        self.move(ident,point);dist=self.max_motion
        self.reset()
        if original!=scope or point is None:return None
        dx,dy=point[0]-start[0],point[1]-start[1]
        if abs(dy)>=42 and abs(dy)>abs(dx)*1.25:
            return ("swipe",start,dy)
        if dist<=28 and target and target_at(targets,point)==target:
            return ("tap",target)
        return None

def keyboard_rows(symbols=False,shift=False):
    if symbols:
        return ["1234567890","-_.~:/?#@+","%&=;!,()[]","$*'"+chr(34)+"<>^|{}"]
    rows=["1234567890","qwertyuiop","asdfghjkl","zxcvbnm-_."]
    return [r.upper() if shift else r for r in rows]

def keyboard_keys(symbols=False,shift=False):
    for row,text in enumerate(keyboard_rows(symbols,shift)):
        # Center short rows; all targets remain large enough for a small screen.
        width=106;gap=10;x=640-(len(text)*width+(len(text)-1)*gap)//2
        for i,char in enumerate(text):
            yield (x+i*(width+gap),320+row*62,width,54),char
