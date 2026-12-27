"""Veyra Courier — an original one-screen game shipped with BitVeyra."""
import array
import math
import random
import time
import pygame as pg
import os
from pathlib import Path
try:
    from .i18n import tr, load_language
    from .touch import viewport,logical_point,contains,Target,Gesture,target_at
except ImportError:
    from i18n import tr, load_language
    from touch import viewport,logical_point,contains,Target,Gesture,target_at
load_language(Path(os.environ.get("BITVEYRA_DATA",Path.home()/"BitVeyra")))

def effect(*notes):
    """A short sound from (start, end frequency, seconds). None without a sound card."""
    if not pg.mixer.get_init():return None
    samples=array.array("h");phase=0.0
    for start,end,seconds in notes:
        length=int(48000*seconds)
        for i in range(length):
            phase+=(start+(end-start)*i/length)/48000
            value=int(7000*min(1,i/200,(length-i)/1500)*math.sin(math.tau*phase))
            samples.append(value);samples.append(value)
    return pg.mixer.Sound(buffer=samples.tobytes())

def play(sound):
    if sound:sound.play()

def main():
    pg.mixer.pre_init(48000,-16,2,512,allowedchanges=0)
    pg.init()
    delivered,hit,ended=effect((660,660,.06),(990,990,.12)),effect((240,70,.3)),effect((440,440,.16),(330,330,.16),(220,220,.35))
    pg.joystick.init()
    screen=pg.display.set_mode((0,0),pg.FULLSCREEN)
    pg.display.set_caption("Veyra Courier")
    pg.mouse.set_visible(False)
    W,H=960,540
    canvas=pg.Surface((W,H))
    font=pg.font.SysFont("dejavusans",23,bold=True)
    big=pg.font.SysFont("dejavusans",48,bold=True)
    clock=pg.time.Clock()
    rng=random.Random(44)
    stars=[(rng.randrange(W),rng.randrange(H),rng.choice((1,1,2))) for _ in range(120)]
    joysticks={}
    def connect(i):
        try:
            j=pg.joystick.Joystick(i); j.init(); joysticks[j.get_instance_id()]=j
        except pg.error:
            pass
    for i in range(pg.joystick.get_count()): connect(i)
    def reset():
        return [W/2,H/2], [], [rng.uniform(45,W-45),rng.uniform(100,H-45)], 0, 3, 0, 0, False
    ship, rocks, parcel, score, lives, timer, invincible, finished=reset()
    running=True
    gesture=Gesture(); touch_pos=None; last_finger=-100.0
    exit_rect=(804,9,142,48);retry_rect=(330,313,300,50)
    while running:
        dt=min(clock.tick(60)/1000,.05)
        events=pg.event.get()
        finger_frame=any(e.type in (pg.FINGERDOWN,pg.FINGERMOTION,pg.FINGERUP) for e in events)
        for e in events:
            if e.type in (pg.FINGERDOWN,pg.FINGERMOTION,pg.FINGERUP,pg.MOUSEBUTTONDOWN,pg.MOUSEBUTTONUP,pg.MOUSEMOTION):
                finger=e.type in (pg.FINGERDOWN,pg.FINGERMOTION,pg.FINGERUP)
                if finger:
                    last_finger=time.monotonic()
                    ident=("finger",e.touch_id,e.finger_id)
                    point=logical_point((e.x,e.y),screen.get_size(),(W,H),True)
                    down=e.type==pg.FINGERDOWN;up=e.type==pg.FINGERUP
                    if down and gesture.ident and gesture.ident[0]=="mouse":gesture.reset();touch_pos=None
                else:
                    if e.type in (pg.MOUSEBUTTONDOWN,pg.MOUSEBUTTONUP) and e.button!=1:continue
                    if finger_frame or (getattr(e,"touch",False) and time.monotonic()-last_finger<.5):continue
                    if gesture.ident and gesture.ident[0]=="finger":continue
                    ident=("mouse",);point=logical_point(e.pos,screen.get_size(),(W,H))
                    down=e.type==pg.MOUSEBUTTONDOWN;up=e.type==pg.MOUSEBUTTONUP
                targets=[Target(exit_rect,"exit")]
                if finished:targets.append(Target(retry_rect,"retry"))
                if down:
                    gesture.begin(ident,point,finished,target_at(targets,point))
                    if gesture.ident==ident and not gesture.target and not finished and point and point[1]>=67:touch_pos=point
                elif up:
                    primary=gesture.ident==ident
                    action=gesture.end(ident,point,finished,targets)
                    if primary:touch_pos=None
                    if action and action[0]=="tap":
                        if action[1].kind=="exit":running=False
                        elif action[1].kind=="retry":ship,rocks,parcel,score,lives,timer,invincible,finished=reset()
                else:
                    gesture.move(ident,point)
                    if gesture.ident==ident and touch_pos is not None:touch_pos=point
                continue
            if e.type==getattr(pg,"WINDOWFOCUSLOST",None):
                gesture.reset();touch_pos=None
            if e.type==pg.QUIT or (e.type==pg.KEYDOWN and e.key==pg.K_ESCAPE): running=False
            elif e.type==pg.JOYDEVICEADDED: connect(e.device_index)
            elif e.type==pg.JOYDEVICEREMOVED: joysticks.pop(e.instance_id,None)
            elif e.type==pg.JOYBUTTONDOWN and e.button==1: running=False
            elif finished and ((e.type==pg.KEYDOWN and e.key in (pg.K_RETURN,pg.K_SPACE)) or (e.type==pg.JOYBUTTONDOWN and e.button==0)):
                ship,rocks,parcel,score,lives,timer,invincible,finished=reset()
        if not finished:
            k=pg.key.get_pressed()
            vx=int(k[pg.K_RIGHT] or k[pg.K_d])-int(k[pg.K_LEFT] or k[pg.K_a])
            vy=int(k[pg.K_DOWN] or k[pg.K_s])-int(k[pg.K_UP] or k[pg.K_w])
            for j in joysticks.values():
                if j.get_numaxes()>=2:
                    ax,ay=j.get_axis(0),j.get_axis(1)
                    if abs(ax)>.2: vx=ax
                    if abs(ay)>.2: vy=ay
                if j.get_numhats():
                    hx,hy=j.get_hat(0)
                    if hx: vx=hx
                    if hy: vy=-hy
            if touch_pos is not None:
                dx,dy=touch_pos[0]-ship[0],touch_pos[1]-ship[1]
                distance=math.hypot(dx,dy)
                if distance>5:vx,vy=dx/max(distance,12),dy/max(distance,12)
                else:vx=vy=0
            norm=max(1,math.hypot(vx,vy))
            ship[0]=min(W-22,max(22,ship[0]+vx/norm*290*dt))
            ship[1]=min(H-22,max(85,ship[1]+vy/norm*290*dt))
            timer+=dt; invincible=max(0,invincible-dt)
            if timer>max(.4,1.3-score*.035):
                timer=0
                rocks.append([W+25,rng.uniform(90,H-20),rng.uniform(100,190)+score*3,rng.randrange(10,24)])
            for r in rocks: r[0]-=r[2]*dt
            rocks=[r for r in rocks if r[0]>-30]
            if math.dist(ship,parcel)<30:
                score+=1;play(delivered)
                parcel=[rng.uniform(40,W-40),rng.uniform(100,H-40)]
            if not invincible:
                for r in rocks:
                    if math.dist(ship,r[:2])<r[3]+12:
                        lives-=1; invincible=1.5; play(hit if lives else ended); break
            if lives<=0: finished=True
        canvas.fill((10,20,36))
        for x,y,rad in stars: pg.draw.circle(canvas,(100,140,170),(x,y),rad)
        pg.draw.rect(canvas,(20,41,61),(0,0,W,67))
        canvas.blit(font.render("VEYRA COURIER",True,(55,226,194)),(20,19))
        canvas.blit(font.render(tr("Почта: {score}     Жизни: {lives}",score=score,lives=lives),True,(240,246,255)),(345,19))
        pg.draw.rect(canvas,(45,70,94),exit_rect,border_radius=9)
        canvas.blit(font.render(tr("Выйти"),True,(240,246,255)),(820,21))
        x,y=map(int,parcel)
        pg.draw.polygon(canvas,(255,208,92),[(x,y-14),(x+14,y),(x,y+14),(x-14,y)])
        pg.draw.circle(canvas,(255,233,165),(x,y),5)
        for rx,ry,_,rad in rocks:
            rx,ry=int(rx),int(ry)
            pg.draw.polygon(canvas,(188,101,132),[(rx+int(rad*math.cos(i*math.tau/7)),ry+int(rad*math.sin(i*math.tau/7))) for i in range(7)])
        x,y=map(int,ship)
        if not invincible or int(invincible*10)%2==0:
            pg.draw.polygon(canvas,(55,226,194),[(x+25,y),(x-17,y-15),(x-10,y),(x-17,y+15)])
            pg.draw.circle(canvas,(231,247,255),(x+1,y),6)
            pg.draw.polygon(canvas,(255,177,89),[(x-12,y-6),(x-26,y),(x-12,y+6)])
        if finished:
            pg.draw.rect(canvas,(25,44,66),(220,164,520,216),border_radius=18)
            canvas.blit(big.render(tr("Рейс завершён"),True,(238,246,255)),(274,186))
            canvas.blit(font.render(tr("Доставлено посылок: {score}",score=score),True,(55,226,194)),(295,257))
            pg.draw.rect(canvas,(38,100,95),retry_rect,border_radius=9)
            label=font.render(tr("Ещё раз"),True,(238,246,255))
            canvas.blit(label,(480-label.get_width()//2,326))
        x,y,w,h=viewport(screen.get_size(),(W,H))
        screen.fill((0,0,0)); screen.blit(pg.transform.scale(canvas,(w,h)),(x,y))
        pg.display.flip()
    pg.quit()

if __name__=="__main__":
    main()
