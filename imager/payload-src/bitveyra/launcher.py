"""Original 720p living-room frontend, keyboard and generic USB gamepad friendly."""
from __future__ import annotations

import argparse
import json
import time
import subprocess
import sys
import os
from .updater import UpdateController, RESTART, SANDBOXED_SINCE, guarded, version, write_atomic
from .sandbox import run_game
from .audio import OUTPUTS, VOLUMES, check_sound, load_sound, present_outputs, save_sound, sound_chosen
from .library_guard import recover_library, backup_library
from .downloader import CATALOG, DownloadJob, check_url
from .touch import viewport,logical_point,contains,Target,target_at,Gesture,keyboard_keys
from .i18n import LANGUAGES, current_language, load_language, save_language, tr
from functools import lru_cache
from pathlib import Path

import pygame as pg
from .model import PLATFORMS, VERSION, initialize, data_root, scan, engine, cover_for

W, H = 1280, 720
BG = (13, 19, 32)
PANEL = (22, 32, 49)
PANEL2 = (28, 41, 60)
FG = (232, 240, 249)
MUTED = (199, 215, 229)
TEAL = (50, 222, 189)
ORANGE = (255, 182, 100)


SETTINGS_COUNT = 10
SOUND_LABELS = {"auto":"Автоматически","hdmi":"HDMI: телевизор или монитор","headphones":"Наушники: гнездо 3,5 мм",
                "usb":"USB: колонки или наушники","off":"Выключен"}
VISIBLE_SETTINGS = 5

def scroll_window(index, total, visible):
    return max(0, min(index - visible // 2, total - visible))

class Launcher:
    def __init__(self, root: Path, windowed: bool = False):
        self.root, self.windowed = root, windowed
        self.builtin = Path(__file__).with_name("star_courier.py")
        initialize(root)
        load_language(root)
        self.games = scan(root, self.builtin)
        self.engines = {p.id: engine(root, p) for p in PLATFORMS}
        self.platform_idx = 0
        self.selected = 0
        self.page = "home"
        self.modal = ""
        self.import_process = None
        self.settings_idx = 0
        self.toast = ""
        self.toast_until = 0.0
        self.download_job = DownloadJob(root)
        self.store_idx = 0
        self.url_text = "https://"
        self.key_symbols = False
        self.key_shift = False
        self.touch_targets = []
        self.gesture = Gesture()
        self.last_finger = -100.0
        self.download_choice = None
        try:
            restored, errors = recover_library(root)
            if restored:
                self.games = scan(root, self.builtin)
                self.notify(tr("Восстановлено файлов: {count}", count=restored))
            elif errors:
                self.notify("Проверьте журнал восстановления")
        except OSError:
            self.notify("Проверьте журнал восстановления")
        self.running = True
        self.exit_code = 0
        self.updates = UpdateController(root)
        self.update_idx = 0
        self.language_idx = list(LANGUAGES).index(current_language())
        self.history_idx = 0
        self.sound_idx = 0
        self.sound_check = None
        self.sound_auto = None
        self.sound_found = []
        self.sound_step = 0
        self.sound_again = 0.0
        self.waiting_game = None
        self.rollback_choice = None
        self.axis_last = {}
        self.controller_cfg = {}
        self.cover_cache = {}
        self.open_display()
        self.reload_controls()

    def reload_controls(self):
        try:
            self.controller_cfg = json.loads((self.root / "config/launcher.json").read_text())
        except (ValueError, OSError):
            self.controller_cfg = {}

    def open_display(self):
        pg.init()
        # The menu is silent. An open sound card would be busy for games.
        if pg.mixer: pg.mixer.quit()
        pg.joystick.init()
        self.screen = pg.display.set_mode((W, H) if self.windowed else (0, 0), 0 if self.windowed else pg.FULLSCREEN)
        pg.display.set_caption(f"BitVeyra OS {VERSION}")
        pg.mouse.set_visible(self.windowed)
        pg.key.set_repeat(350, 110)
        self.canvas = pg.Surface((W, H))
        self.clock = pg.time.Clock()
        self.joysticks = {}
        for i in range(pg.joystick.get_count()):
            self.connect(i)
        self.font.cache_clear()
        self.cover_cache.clear()
        self.gesture.reset()
        self.touch_targets=[]

    def connect(self, index):
        try:
            js = pg.joystick.Joystick(index)
            js.init()
            self.joysticks[js.get_instance_id()] = js
        except pg.error:
            pass

    @lru_cache(maxsize=32)
    def font(self, size, bold=False):
        f = pg.font.SysFont("dejavusans", max(18, size), bold=bold or size <= 25)
        return f

    def text(self, value, xy, size=24, color=FG, bold=False, max_width=None):
        value = tr(value)
        f = self.font(size, bold)
        if max_width:
            while len(value) > 1 and f.size(value)[0] > max_width:
                value = value[:-2].rstrip() + "…"
                if len(value) <= 2:
                    break
        self.canvas.blit(f.render(value, True, color), xy)

    def rect(self, xywh, color=PANEL, radius=12, border=0):
        pg.draw.rect(self.canvas, color, xywh, border, border_radius=radius)

    def update_library(self):
        self.games = scan(self.root, self.builtin)
        self.engines = {p.id: engine(self.root, p) for p in PLATFORMS}
        self.selected = min(self.selected, max(0, len(self.games[self.platform.id]) - 1))
        self.cover_cache.clear()
        self.reload_controls()
        _, errors = backup_library(self.root)
        self.notify("Проверьте журнал восстановления" if errors else "Библиотека обновлена")

    @property
    def platform(self):
        return PLATFORMS[self.platform_idx]

    def notify(self, text):
        self.toast, self.toast_until = tr(text), time.monotonic() + 6

    def nav(self, action):
        if self.updates.state in ("installing", "ready"): return
        if self.modal:
            if self.modal == "downloading":
                if action == "back": self.download_job.cancel.set()
                return
            if self.modal == "importing" or self.updates.state in ("installing", "ready"): return
            if action == "ok":
                if self.modal == "power":
                    result = subprocess.run(["systemctl", "poweroff"], capture_output=True)
                    if result.returncode:
                        self.notify("Не удалось выключить. Используйте терминал.")
                elif self.modal == "exit":
                    self.running = False
                elif self.modal == "download_confirm":
                    choice=self.download_choice
                    if self.download_job.start(choice["url"],choice.get("name"),choice.get("sha")):
                        self.modal="downloading"
                    else:
                        self.notify("Загрузка игры…")
                    return
                elif self.modal == "update":
                    self.updates.apply()
                elif self.modal == "rollback":
                    if self.updates.rollback(self.rollback_choice): self.page="updates"
                    else: self.notify("Проверяем обновления…")
                self.modal = ""
            elif action == "back":
                self.modal = ""
            return
        if self.page == "url":
            if action == "back": self.page = "store"
            elif action == "ok": self.confirm_url()
            return
        if self.page == "soundtest":
            self.answer_sound(action)
            return
        if action == "refresh":
            if self.page=="history": self.updates.load_history()
            else: self.update_library()
        elif action == "settings":
            self.page = "settings"
            self.settings_idx = 0
        elif self.page == "home":
            x, y = self.platform_idx % 4, self.platform_idx // 4
            if action == "left": x = (x - 1) % 4
            elif action == "right": x = (x + 1) % 4
            elif action == "up" or action == "down": y = 1 - y
            elif action == "ok":
                self.page, self.selected = "games", 0
                return
            elif action == "back":
                self.page, self.settings_idx = "settings", 0
                return
            self.platform_idx = y * 4 + x
        elif self.page == "games":
            games = self.games[self.platform.id]
            if action == "up" and games: self.selected = (self.selected - 1) % len(games)
            elif action == "down" and games: self.selected = (self.selected + 1) % len(games)
            elif action in ("left", "right"):
                self.platform_idx = (self.platform_idx + (1 if action == "right" else -1)) % len(PLATFORMS)
                self.selected = 0
            elif action == "back": self.page = "home"
            elif action == "ok" and games:
                # Ask once where the sound is: the console cannot feel a plug in the jack.
                if not sound_chosen(self.root) and len(present_outputs())>1: self.find_sound(games[self.selected])
                else: self.launch(games[self.selected])
        elif self.page == "settings":
            if action == "up": self.settings_idx = (self.settings_idx - 1) % SETTINGS_COUNT
            elif action == "down": self.settings_idx = (self.settings_idx + 1) % SETTINGS_COUNT
            elif action == "back": self.page = "home"
            elif action == "ok":
                if self.settings_idx == 0: self.update_library()
                elif self.settings_idx == 1:
                    self.start_import()
                elif self.settings_idx == 2:
                    self.notify("Настройки RetroArch доступны внутри изолированной игры")
                elif self.settings_idx == 3:
                    self.page = "updates"
                    self.update_idx = 0
                    self.updates.check()
                elif self.settings_idx == 4:
                    self.page="language"
                    self.language_idx=list(LANGUAGES).index(current_language())
                elif self.settings_idx == 5:
                    self.open_sound()
                elif self.settings_idx == 6:
                    self.page="store"; self.store_idx=0
                elif self.settings_idx == 7:
                    restored, errors = recover_library(self.root)
                    self.update_library()
                    self.notify(tr("Восстановлено файлов: {count}",count=restored) if restored else
                                "Проверьте журнал восстановления" if errors else "Игры не найдены в прежних папках")
                elif self.settings_idx == 8: self.modal = "power"
                elif self.settings_idx == 9: self.modal = "exit"
        elif self.page == "store":
            if action == "back": self.page="settings"
            elif action in ("up","left"): self.store_idx=(self.store_idx-1)%(len(CATALOG)+1)
            elif action in ("down","right"): self.store_idx=(self.store_idx+1)%(len(CATALOG)+1)
            elif action == "ok":
                if self.store_idx==0: self.page="url"; self.url_text="https://"; self.key_symbols=False; self.key_shift=False
                else:
                    self.download_choice=CATALOG[self.store_idx-1]
                    self.modal="download_confirm"
        elif self.page == "updates":
            actions = self.update_actions()
            self.update_idx=min(self.update_idx,len(actions)-1)
            if action == "back": self.page = "settings"
            elif action in ("up","left"): self.update_idx=(self.update_idx-1)%len(actions)
            elif action in ("down","right"): self.update_idx=(self.update_idx+1)%len(actions)
            elif action == "ok":
                choice=actions[self.update_idx]
                if choice=="install": self.modal="update"
                elif choice=="history":
                    self.page="history"; self.history_idx=0; self.updates.load_history()
                else: self.updates.check(force=True, beta=choice=="beta")
        elif self.page=="language":
            if action=="back": self.page="settings"
            elif action in ("up","left"): self.language_idx=(self.language_idx-1)%len(LANGUAGES)
            elif action in ("down","right"): self.language_idx=(self.language_idx+1)%len(LANGUAGES)
            elif action=="ok":
                try:
                    save_language(self.root,list(LANGUAGES)[self.language_idx])
                    self.notify("Язык сохранён")
                except OSError: self.notify("Не удалось сохранить язык")
        elif self.page=="sound":
            if action=="back": self.page="settings"
            elif action in ("up","down"): self.sound_idx=(self.sound_idx+(1 if action=="down" else -1))%3
            elif action=="ok" and self.sound_idx==2: self.find_sound()
            elif action in ("left","right","ok") and self.sound_idx<2: self.change_sound(-1 if action=="left" else 1)
        elif self.page=="history":
            items=self.updates.history
            self.history_idx=min(self.history_idx,max(0,len(items)-1))
            if action=="back": self.page="updates"
            elif action in ("up","left") and items: self.history_idx=(self.history_idx-1)%len(items)
            elif action in ("down","right") and items: self.history_idx=(self.history_idx+1)%len(items)
            elif action=="ok" and items and self.updates.history_state!="checking":
                self.rollback_choice=items[self.history_idx]
                self.modal="rollback"

    def change_sound(self,step):
        output,volume=load_sound(self.root)
        if self.sound_idx==0: output=OUTPUTS[(OUTPUTS.index(output)+step)%len(OUTPUTS)]
        else: volume=VOLUMES[(VOLUMES.index(volume)+step)%len(VOLUMES)]
        if self.store_sound(output,volume): self.play_check(output)

    def open_sound(self):
        self.page="sound"; self.sound_idx=0
        self.sound_auto=next(iter(present_outputs()),None)

    def store_sound(self,output,volume):
        try: save_sound(self.root,output,volume)
        except OSError:
            self.notify("Не удалось сохранить настройки звука"); return False
        return True

    def stop_check(self):
        if self.sound_check is not None:
            if self.sound_check.poll() is None: self.sound_check.terminate()
            self.sound_check.wait()
            self.sound_check=None

    def play_check(self,output):
        # One melody at a time: a sound card serves one program.
        self.stop_check()
        self.sound_check=check_sound(output,load_sound(self.root)[1])

    def find_sound(self,game=None):
        """Play the melody on every output in turn until somebody hears it."""
        self.waiting_game=game
        self.sound_found=present_outputs()
        self.page="soundtest"; self.sound_step=0
        self.play_step()

    def play_step(self):
        self.sound_again=0.0
        if self.sound_step<len(self.sound_found): self.play_check(self.sound_found[self.sound_step])
        else: self.stop_check()

    def answer_sound(self,action):
        asking=self.sound_step<len(self.sound_found)
        if action=="ok" and asking:
            self.store_sound(self.sound_found[self.sound_step],load_sound(self.root)[1])
            self.leave_sound("Выход звука выбран")
        elif action=="ok": self.find_sound(self.waiting_game)
        elif action=="back" and asking:
            self.sound_step+=1; self.play_step()
        elif action=="back":
            # Do not ask again before every game.
            if not sound_chosen(self.root): self.store_sound(*load_sound(self.root))
            self.leave_sound()

    def leave_sound(self,message=None):
        self.stop_check()
        game,self.waiting_game=self.waiting_game,None
        if game is None: self.open_sound()
        else: self.page="games"
        if message: self.notify(message)
        if game is not None: self.launch(game)

    def poll_sound(self):
        if self.page=="soundtest":
            if self.sound_step>=len(self.sound_found): return
            if self.sound_check is None or self.sound_check.poll() is not None:
                if self.sound_check is not None and self.sound_check.returncode:
                    self.sound_check=None; self.sound_step+=1; self.play_step()    # this card does not play
                elif not self.sound_again: self.sound_again=time.monotonic()+1
                elif time.monotonic()>=self.sound_again: self.play_step()
            return
        if self.sound_check is not None and self.sound_check.poll() is not None:
            if self.sound_check.returncode==3 and self.page=="sound":
                self.notify("Этот выход звука не найден или занят")
            self.sound_check=None

    def confirm_url(self):
        try:
            url=self.url_text.strip()
            check_url(url)
        except ValueError as exc:
            self.notify(str(exc)); return
        self.download_choice={"url":url,"title":tr("Загрузка по ссылке")}
        self.modal="download_confirm"

    def check_download(self):
        if self.modal!="downloading": return
        j=self.download_job
        if j.state=="downloading": return
        self.modal=""
        if j.state=="done":
            self.update_library()
            self.notify("Загрузка завершена" if j.new else "Игра уже в библиотеке")
        elif j.state=="cancelled":
            self.notify("Загрузка отменена")
        elif j.state=="error":
            self.notify(tr("Ошибка загрузки: {error}",error=tr(j.error)))

    def update_actions(self):
        actions=["check"]
        if self.updates.state=="available": actions.append("install")
        actions.extend(("history","beta"))
        return actions

    def start_import(self):
        try:
            import os
            env=dict(os.environ, BITVEYRA_DATA=str(self.root))
            self.import_process=subprocess.Popen([sys.executable,"-m","bitveyra.usb_import"],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
            self.modal="importing"
        except OSError as exc:
            self.notify(tr("Ошибка USB: {error}",error=exc))

    def check_import(self):
        if self.import_process is not None and self.import_process.poll() is not None:
            output=self.import_process.communicate()[0].strip()
            self.import_process=None
            self.modal=""
            self.update_library()
            self.notify(output.splitlines()[-1] if output else "Импорт завершён")

    def launch(self, game):
        self.stop_check()
        self.draw()
        self.text("Запуск…", (535, 330), 34, TEAL, True)
        self.present()
        pg.quit()
        try:
            with (self.root / "logs/last-game.log").open("w", encoding="utf-8") as log:
                status=run_game(self.root,game,log,language=current_language())
            if status:
                self.notify(tr("Игра завершилась с кодом {code}. См. logs/last-game.log",code=status))
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            self.notify(tr("Ошибка запуска: {error}",error=exc))
        finally:
            self.axis_last.clear()
            self.open_display()
            pg.event.clear()

    def hit(self, rect, kind, value=None):
        self.touch_targets.append(Target(tuple(rect),kind,value))

    def button(self, rect, label, kind, value=None, accent=False):
        self.rect(rect,PANEL2,10)
        if accent: self.rect(rect,TEAL,10,2)
        x,y,w,h=rect
        self.text(label,(x+14,y+(h-26)//2),22,TEAL if accent else FG,True,w-28)
        self.hit(rect,kind,value)

    def touch_scope(self):
        return (self.page,self.modal,self.updates.state in ("installing","ready"))

    def tap(self, target):
        if self.updates.state in ("installing","ready"):return
        kind,value=target.kind,target.value
        if self.modal:
            if kind=="nav":self.nav(value)
            return
        if kind=="nav": self.nav(value)
        elif kind=="platform":
            self.platform_idx=value; self.nav("ok")
        elif kind=="game":
            self.selected=value
        elif kind=="setting":
            self.settings_idx=value;self.nav("ok")
        elif kind=="store":
            self.store_idx=value;self.nav("ok")
        elif kind=="update":
            actions=self.update_actions()
            if value in actions:
                self.update_idx=actions.index(value);self.nav("ok")
        elif kind=="language":
            self.language_idx=value;self.nav("ok")
        elif kind=="sound":
            self.sound_idx=value;self.nav("ok")
        elif kind=="history":
            if 0<=value<len(self.updates.history):
                self.history_idx=value;self.nav("ok")
        elif kind=="key" and self.page=="url":
            if len(self.url_text)<2000:
                self.url_text+=value
                self.key_shift=False
        elif kind=="keyboard" and self.page=="url":
            if value=="shift":
                self.key_shift=True if self.key_symbols else not self.key_shift
                self.key_symbols=False
            elif value=="symbols":self.key_symbols=not self.key_symbols
            elif value=="erase":self.url_text=self.url_text[:-1]
            elif value=="clear":self.url_text="https://"
            elif value=="confirm":self.confirm_url()

    def touch_scroll(self,start,dy):
        if self.modal or self.updates.state in ("installing","ready"):return
        if self.page=="settings" and contains((48,203,710,410),start):
            attr,total,step="settings_idx",SETTINGS_COUNT,82
        elif self.page=="games" and contains((48,243,700,374),start):
            attr,total,step="selected",len(self.games[self.platform.id]),57
        elif self.page=="history" and contains((48,238,1184,314),start):
            attr,total,step="history_idx",len(self.updates.history),77
        else:return
        if total:
            count=max(1,round(abs(dy)/step)); direction=1 if dy<0 else -1
            setattr(self,attr,min(total-1,max(0,getattr(self,attr)+count*direction)))

    def pointer(self,event,finger_frame=False):
        finger=event.type in (pg.FINGERDOWN,pg.FINGERMOTION,pg.FINGERUP)
        if finger:
            self.last_finger=time.monotonic()
            ident=("finger",event.touch_id,event.finger_id)
            point=logical_point((event.x,event.y),self.screen.get_size(),normalized=True)
            down=event.type==pg.FINGERDOWN;up=event.type==pg.FINGERUP
            if down and self.gesture.ident and self.gesture.ident[0]=="mouse":
                self.gesture.reset()
        else:
            if event.type in (pg.MOUSEBUTTONDOWN,pg.MOUSEBUTTONUP) and event.button!=1:return
            if finger_frame or (getattr(event,"touch",False) and time.monotonic()-self.last_finger<.5):return
            if self.gesture.ident and self.gesture.ident[0]=="finger":return
            ident=("mouse",)
            point=logical_point(event.pos,self.screen.get_size())
            down=event.type==pg.MOUSEBUTTONDOWN;up=event.type==pg.MOUSEBUTTONUP
        scope=self.touch_scope()
        if down:self.gesture.begin(ident,point,scope,target_at(self.touch_targets,point))
        elif up:
            action=self.gesture.end(ident,point,scope,self.touch_targets)
            if action and action[0]=="tap":
                before=self.touch_scope()
                self.tap(action[1])
                if before!=self.touch_scope():self.touch_targets=[]
            elif action and action[0]=="swipe":self.touch_scroll(action[1],action[2])
        else:self.gesture.move(ident,point)

    def handle(self, event, finger_frame=False):
        if event.type in (pg.FINGERDOWN,pg.FINGERMOTION,pg.FINGERUP,pg.MOUSEBUTTONDOWN,pg.MOUSEBUTTONUP,pg.MOUSEMOTION):
            self.pointer(event,finger_frame)
            return
        if event.type==getattr(pg,"WINDOWFOCUSLOST",None):
            self.gesture.reset()
            return
        if event.type == pg.QUIT:
            if self.modal not in ("importing","downloading") and self.updates.state not in ("installing","ready"): self.modal = "exit"
        elif event.type == pg.KEYDOWN:
            if self.page=="url" and not self.modal:
                if event.key==pg.K_ESCAPE: self.nav("back")
                elif event.key in (pg.K_RETURN,pg.K_KP_ENTER): self.confirm_url()
                elif event.key==pg.K_BACKSPACE: self.url_text=self.url_text[:-1]
                elif getattr(event,"unicode","").isprintable() and len(self.url_text)<2000:
                    self.url_text+=event.unicode
                return
            keys = {pg.K_UP:"up", pg.K_DOWN:"down", pg.K_LEFT:"left", pg.K_RIGHT:"right",
                    pg.K_RETURN:"ok", pg.K_SPACE:"ok", pg.K_ESCAPE:"back", pg.K_BACKSPACE:"back",
                    pg.K_F5:"refresh", pg.K_F1:"settings"}
            if event.key in keys: self.nav(keys[event.key])
        elif event.type == pg.MOUSEWHEEL and self.page in ("settings","games","store","history") and not self.modal:
            for _ in range(min(5,abs(event.y))): self.nav("up" if event.y>0 else "down")
        elif event.type == pg.JOYDEVICEADDED:
            self.connect(event.device_index)
        elif event.type == pg.JOYDEVICEREMOVED:
            self.joysticks.pop(event.instance_id, None)
        elif event.type == pg.JOYHATMOTION:
            x, y = event.value
            if x: self.nav("right" if x > 0 else "left")
            elif y: self.nav("up" if y > 0 else "down")
        elif event.type == pg.JOYBUTTONDOWN:
            if event.button == self.controller_cfg.get("confirm_button", 0): self.nav("ok")
            elif event.button == self.controller_cfg.get("back_button", 1): self.nav("back")
        elif event.type == pg.JOYAXISMOTION:
            axis = event.axis
            val = 1 if event.value > .65 else (-1 if event.value < -.65 else 0)
            key = (event.instance_id, axis)
            if val != self.axis_last.get(key, 0):
                self.axis_last[key] = val
                if val:
                    if axis == self.controller_cfg.get("horizontal_axis", 0):
                        self.nav("right" if val > 0 else "left")
                    if axis == self.controller_cfg.get("vertical_axis", 1):
                        self.nav("down" if val > 0 else "up")

    def header(self):
        self.text("BITVEYRA", (48, 34), 33, FG, True)
        self.text("OS", (225, 34), 33, TEAL, True)
        self.text("ИГРОВАЯ СИСТЕМА", (51, 79), 18, MUTED, True)
        if self.updates.state == "available":
            self.rect((773,40,310,40),PANEL2,9)
            self.text("Доступно обновление", (788,48), 20, TEAL, True, 285)
        self.text(time.strftime("%H:%M"), (1130, 45), 25, FG, True)
        pg.draw.line(self.canvas, (43, 61, 79), (48, 115), (1232, 115))

    def console_art(self, c, x, y, color):
        # Original symbolic console illustrations, not copies of hardware designs.
        dark = (22, 32, 49)
        if c in ("GB", "GBA"):
            self.rect((x+44, y+5, 80, 85), color, 12)
            self.rect((x+55, y+13, 58, 38), dark, 6)
            self.rect((x+59, y+62, 24, 8), dark, 2)
            self.rect((x+67, y+54, 8, 24), dark, 2)
            pg.draw.circle(self.canvas, dark, (x+101,y+65),6)
        elif c == "DOS" or c == "LINUX":
            self.rect((x+25,y+5,118,67), color, 9)
            self.rect((x+33,y+13,102,50), dark, 6)
            self.text(">_" if c=="DOS" else "✦", (x+48,y+20), 30, color, True)
            self.rect((x+69,y+72,31,9), color, 2)
            self.rect((x+43,y+83,81,7), color, 2)
        elif c == "PS1":
            self.rect((x+17,y+18,134,64), color, 13)
            pg.draw.circle(self.canvas, dark, (x+82,y+50),28,3)
            pg.draw.circle(self.canvas, dark, (x+82,y+50),8,3)
            pg.draw.circle(self.canvas, dark, (x+32,y+67),5)
        else:
            self.rect((x+17,y+20,134,64), color, 14)
            self.rect((x+39,y+40,30,10), dark, 3)
            self.rect((x+49,y+30,10,30), dark, 3)
            for dx, dy in ((105,41),(123,58)):
                pg.draw.circle(self.canvas, dark,(x+dx,y+dy),8)
            self.rect((x+77,y+66,20,5),dark,2)

    def draw_home(self):
        self.text("Выбери игровую платформу", (48, 143), 33, FG, True)
        total = sum(len(v) for v in self.games.values())
        self.text(tr("{count} игр в библиотеке",count=total), (50, 193), 18, MUTED)
        for i, p in enumerate(PLATFORMS):
            x, y = 48 + (i % 4) * 299, 237 + (i // 4) * 190
            chosen = i == self.platform_idx
            self.rect((x,y,283,174), PANEL2 if chosen else PANEL, 16)
            self.hit((x,y,283,174),"platform",i)
            if chosen:
                self.rect((x,y,283,174), p.color, 16, 3)
            self.console_art(p.short, x+5, y+4, p.color)
            self.text(p.short, (x+184,y+27), 25, p.color, True, 86)
            self.text(p.label, (x+15,y+101), 20, FG, True, 253)
            self.text(tr("{count} игр",count=len(self.games[p.id])), (x+15,y+139), 19, MUTED)
            color = TEAL if self.engines[p.id] else ORANGE
            pg.draw.circle(self.canvas,color,(x+263,y+150),5)

    def draw_games(self):
        p = self.platform
        games = self.games[p.id]
        self.text(p.label, (48,144), 38, p.color, True)
        self.text(tr("{count} игр",count=len(games))+"  ·  "+(self.engines[p.id] or tr("Эмулятор не установлен")), (50,195),20,MUTED)
        self.rect((48,243,700,374),PANEL,16)
        self.rect((767,243,465,374),PANEL,16)
        if not games:
            self.text("Здесь пока нет игр", (70,267),26,FG,True)
            self.text("Скопируй свои файлы в папку:", (70,314),19,MUTED)
            self.text(str(self.root / 'games' / p.id), (70,353),20,p.color,True,650)
            self.text("Затем нажми F5 для обновления.", (70,397),19,MUTED)
            self.console_art(p.short, 916, 341, p.color)
            return
        first = max(0, min(self.selected - 3, len(games) - 6))
        for row, game in enumerate(games[first:first+6]):
            y = 254 + row * 57
            i = first + row
            self.hit((59,y,678,51),"game",i)
            if i == self.selected:
                self.rect((59,y,678,51),PANEL2,9)
                self.rect((59,y,4,51),p.color,2)
            self.text(game.name, (78,y+11), 23, FG if i==self.selected else MUTED, i==self.selected, 620)
        game = games[self.selected]
        cover = cover_for(self.root, game)
        if cover:
            try:
                key = str(cover)
                if key not in self.cover_cache:
                    im = pg.image.load(key).convert_alpha()
                    ratio = min(419 / im.get_width(), 238 / im.get_height())
                    self.cover_cache[key] = pg.transform.smoothscale(im,(max(1,int(im.get_width()*ratio)),max(1,int(im.get_height()*ratio))))
                im = self.cover_cache[key]
                self.canvas.blit(im,(999-im.get_width()//2, 260+(238-im.get_height())//2))
            except (pg.error, OSError, ValueError):
                self.console_art(p.short, 916, 315, p.color)
        else:
            self.rect((789,261,421,232),PANEL2,12)
            self.console_art(p.short,916,304,p.color)
            self.text(p.short,(918,409),25,p.color,True)
        self.text(game.name,(791,516),24,FG,True,414)
        self.button((791,552,418,51),"Играть","nav","ok",True)

    def draw_settings(self):
        self.text("Настройки", (48,143),38,FG,True)
        options = [("Обновить библиотеку","Повторно просканировать игры и эмуляторы"),
                   ("Импорт игр с USB","Вставьте флешку с играми и нажмите ENTER"),
                   ("RetroArch","Настроить геймпад, видео и звук"),
                   ("Обновления системы","Проверить и установить новую версию"),
                   ("Язык интерфейса",LANGUAGES[current_language()]),
                   ("Звук","Выход звука и громкость игр"),
                   ("Скачать игры","Бесплатные игры и прямая ссылка"),
                   ("Восстановить библиотеку","Найти игры в прежних папках"),
                   ("Выключить консоль","Безопасно завершить работу системы"),
                   ("Выйти из BitVeyra","Вернуться к экрану входа / сессии")]
        first=scroll_window(self.settings_idx,len(options),VISIBLE_SETTINGS)
        for i, (name, detail) in enumerate(options[first:first+VISIBLE_SETTINGS],first):
            y=203+(i-first)*82
            self.rect((48,y,700,72),PANEL2 if i==self.settings_idx else PANEL,12)
            self.hit((48,y,700,72),"setting",i)
            if i==self.settings_idx: self.rect((48,y,700,72),TEAL,12,3)
            self.text(name,(72,y+8),24,FG,True,650)
            self.text(detail,(72,y+40),19,MUTED,max_width=655)
        self.rect((754,203,5,400),(43,61,79),3)
        thumb=round(400*VISIBLE_SETTINGS/len(options))
        offset=round((400-thumb)*first/(len(options)-VISIBLE_SETTINGS))
        self.rect((754,203+offset,5,thumb),TEAL,3)
        self.rect((770,219,462,324),PANEL,16)
        self.text("Эмуляторы", (793,240),25,FG,True)
        for i,p in enumerate(PLATFORMS[1:]):
            y=290+i*32
            ok=bool(self.engines[p.id])
            pg.draw.circle(self.canvas,TEAL if ok else ORANGE,(800,y+10),5)
            self.text(p.short,(818,y),18,MUTED)
            self.text(self.engines[p.id] or "нет",(916,y),18,FG,max_width=280)

    def draw_store(self):
        self.text("Скачать игры",(48,143),38,FG,True)
        self.text("Бесплатные игры и прямая ссылка",(50,194),21,MUTED,True)
        options=[("Загрузка по ссылке","Введите прямую HTTPS-ссылку на ROM")]+[(x["title"],x["detail"]) for x in CATALOG]
        for i,(name,detail) in enumerate(options):
            y=236+i*91
            self.rect((48,y,1184,77),PANEL2 if i==self.store_idx else PANEL,12)
            self.hit((48,y,1184,77),"store",i)
            if i==self.store_idx: self.rect((48,y,1184,77),TEAL,12,3)
            self.text(name,(72,y+8),25,FG,True,1130)
            self.text(detail,(72,y+42),19,MUTED,max_width=1130)
        self.text("Только игры, на загрузку которых есть разрешение.",(52,610),18,MUTED,True,1170)

    def draw_url(self):
        self.text("Загрузка по ссылке",(48,143),38,FG,True)
        self.text("Введите прямую HTTPS-ссылку на ROM",(50,194),21,MUTED,True,1170)
        self.rect((48,232,1184,65),PANEL2,12)
        self.rect((48,232,1184,65),TEAL,12,2)
        value=self.url_text
        while self.font(24,True).size(value+"|")[0]>1125: value=value[1:]
        self.text(value+"|",(72,250),24,FG,True,1130)
        for rect,char in keyboard_keys(self.key_symbols,self.key_shift):
            self.rect(rect,PANEL2,8)
            x,y,w,h=rect
            f=self.font(27,True);tw,th=f.size(char)
            self.canvas.blit(f.render(char,True,FG),(x+(w-tw)//2,y+(h-th)//2))
            self.hit(rect,"key",char)
        controls=[("ABC" if self.key_symbols else "123 #","symbols"),("⇧","shift"),("⌫","erase"),("Очистить","clear"),("Продолжить","confirm")]
        for i,(label,action) in enumerate(controls):
            self.button((48+i*239,572,228,55),label,"keyboard",action,action=="confirm")

    def draw_updates(self):
        u = self.updates
        self.text("Обновления системы", (48,143),38,FG,True)
        self.rect((48,211,1184,405),PANEL,16)
        self.text(tr("Установлена версия {version}",version=VERSION), (78,238),27,FG,True)
        messages = {
            "idle": "Готово к проверке",
            "checking": "Проверяем обновления…",
            "current": "Установлена актуальная версия",
            "available": tr("Новая версия {version}",version=(u.manifest or {}).get("version","")),
            "installing": "Загрузка и проверка подписи…",
            "ready": "Обновление готово. Перезапуск…",
            "error": "Не удалось проверить или установить обновление",
        }
        if getattr(u,"beta",False):
            messages[u.state] = "Бета · " + messages[u.state]
        self.text(messages[u.state], (78,295),28,ORANGE if u.state=="error" else TEAL,True,1100)
        if u.state == "error":
            self.text(u.error,(78,350),19,MUTED,True,1100)
        elif u.state == "available":
            for i,line in enumerate(str(u.manifest.get("notes_by_lang",{}).get(current_language(),u.manifest.get("notes",""))).splitlines()[:3]):
                self.text(line,(78,344+i*34),22,MUTED,True,1100)
        else:
            self.text("Автоматически проверяем при запуске и каждый час.",(78,350),20,MUTED,True)
        self.text("Защита: полная, система под защитой" if guarded() else "Защита: игры изолированы, система без защиты",
                  (78,440),20,TEAL if guarded() else ORANGE,True,1100)
        if u.state not in ("installing","ready"):
            options=self.update_actions()
            labels={"check":"Проверить сейчас","install":"Установить обновление","history":"Предыдущие версии","beta":"Проверить бета-версию"}
            self.update_idx=min(self.update_idx,len(options)-1)
            width=(1104-20*(len(options)-1))//len(options)
            for i,option in enumerate(options):
                x=78+i*(width+20)
                self.rect((x,505,width,72),PANEL2,12)
                self.hit((x,505,width,72),"update",option)
                if self.update_idx==i: self.rect((x,505,width,72),TEAL,12,3)
                self.text(labels[option],(x+16,528),21,FG,True,width-32)

    def draw_language(self):
        self.text("Язык интерфейса",(48,143),38,FG,True)
        self.text("Выберите язык меню",(50,192),22,MUTED,True)
        for i,(code,label) in enumerate(LANGUAGES.items()):
            y=243+i*86
            self.rect((48,y,1184,72),PANEL2 if i==self.language_idx else PANEL,12)
            self.hit((48,y,1184,72),"language",i)
            if i==self.language_idx: self.rect((48,y,1184,72),TEAL,12,3)
            self.text(label,(76,y+20),29,FG,True)
            if code==current_language():
                self.text("Текущий язык",(920,y+23),20,TEAL,True,288)

    def draw_sound(self):
        output,volume=load_sound(self.root)
        self.text("Звук",(48,143),38,FG,True)
        self.text("Влево и вправо меняют значение, после этого звучит проверка",(50,192),22,MUTED,True,1180)
        rows=(("Выход звука",tr(SOUND_LABELS[output])+(" · "+tr(SOUND_LABELS[self.sound_auto]).split(":")[0] if output=="auto" and self.sound_auto else "")),("Громкость игр",f"{volume}%"),("Не слышно звука?",tr("Найти, где он играет")))
        for i,(name,value) in enumerate(rows):
            y=243+i*86
            self.rect((48,y,1184,72),PANEL2 if i==self.sound_idx else PANEL,12)
            self.hit((48,y,1184,72),"sound",i)
            if i==self.sound_idx: self.rect((48,y,1184,72),TEAL,12,3)
            self.text(name,(76,y+20),29,FG,True)
            if value: self.text(value,(560,y+23),24,TEAL,True,650)
        self.text("Автоматически: HDMI, если у экрана есть динамики, иначе наушники.",(52,520),21,MUTED,True,1172)

    def draw_soundtest(self):
        self.text("Поиск звука",(48,143),38,FG,True)
        self.rect((48,211,1184,405),PANEL,16)
        if self.sound_step<len(self.sound_found):
            self.text(tr("Проверка {step} из {count}",step=self.sound_step+1,count=len(self.sound_found)),(78,238),22,MUTED,True)
            self.text("Сейчас мелодия играет здесь:",(78,290),27,FG,True,1100)
            self.text(SOUND_LABELS[self.sound_found[self.sound_step]],(78,338),36,TEAL,True,1100)
            self.text("Слышите её?",(78,420),29,FG,True,1100)
            self.button((78,500,540,72),"Да, слышу · A","nav","ok",True)
            self.button((662,500,540,72),"Нет, дальше · ESC","nav","back")
        else:
            self.text("Мелодию нигде не слышно" if self.sound_found else "Выход звука не найден",(78,238),30,ORANGE,True,1100)
            self.text("Проверьте, включены ли колонки и телевизор и не убавлена ли громкость.",(78,310),22,FG,True,1100)
            self.text("Колонкам с питанием от USB лучше дать отдельную зарядку.",(78,350),22,FG,True,1100)
            self.button((78,500,540,72),"Проверить ещё раз · A","nav","ok",True)
            self.button((662,500,540,72),"Играть без звука · ESC" if self.waiting_game else "Назад · ESC","nav","back")

    def draw_history(self):
        u=self.updates
        self.text("Предыдущие версии",(48,143),38,FG,True)
        self.text("Выберите версию для отката",(50,193),22,MUTED,True)
        if u.history_state=="checking":
            self.text("Загрузка списка релизов…",(64,260),27,TEAL,True,1140)
            return
        items=u.history
        if not items:
            self.text("Нет доступных предыдущих версий",(64,267),26,FG,True,1140)
            self.text("Список обновится через интернет",(64,316),21,MUTED,True,1140)
            return
        self.history_idx=min(self.history_idx,len(items)-1)
        first=max(0,min(self.history_idx-2,len(items)-4))
        for i,item in enumerate(items[first:first+4],first):
            y=238+(i-first)*77
            self.rect((48,y,1184,68),PANEL2 if i==self.history_idx else PANEL,12)
            self.hit((48,y,1184,68),"history",i)
            if i==self.history_idx: self.rect((48,y,1184,68),TEAL,12,3)
            self.text("v"+item["version"],(74,y+17),25,FG,True)
            label={"factory":"Локальная заводская версия","protected":"Уже на консоли — без интернета","cached":"В кеше — без интернета","remote":"Скачать из архива релизов"}[item["source"]]
            self.text(label,(330,y+20),22,TEAL if item["source"]!="remote" else MUTED,True,830)
        self.text("Игры и сохранения останутся на месте.",(52,563),21,TEAL,True,1172)
        if u.history_error:
            self.text("Список обновится через интернет",(52,598),18,ORANGE,True,1172)

    def draw(self):
        self.touch_targets=[]
        self.canvas.fill(BG)
        self.header()
        if self.page=="home": self.draw_home()
        elif self.page=="games": self.draw_games()
        elif self.page=="updates": self.draw_updates()
        elif self.page=="language": self.draw_language()
        elif self.page=="sound": self.draw_sound()
        elif self.page=="soundtest": self.draw_soundtest()
        elif self.page=="history": self.draw_history()
        elif self.page=="store": self.draw_store()
        elif self.page=="url": self.draw_url()
        else: self.draw_settings()
        pg.draw.line(self.canvas,(43,61,79),(48,641),(1232,641))
        if self.page=="home":
            self.button((48,653,382,52),"Настройки · F1","nav","settings")
            self.button((449,653,382,52),"Обновить · F5","nav","refresh")
            self.button((850,653,382,52),"Выбрать · A","nav","ok",True)
        elif self.page=="soundtest": pass
        elif self.page=="url":
            self.button((48,653,382,52),"Назад · ESC","nav","back")
        else:
            self.button((48,653,382,52),"Назад · ESC","nav","back")
            self.button((449,653,382,52),"Настройки · F1","nav","settings")
            self.button((850,653,382,52),"Обновить · F5","nav","refresh")
        if self.toast_until > time.monotonic():
            self.rect((270,94,920,37),(45,57,79),8)
            self.text(self.toast,(290,101),18,FG,True,880)
        if self.modal:
            self.touch_targets=[]
            shade=pg.Surface((W,H),pg.SRCALPHA)
            shade.fill((0,0,0,155))
            self.canvas.blit(shade,(0,0))
            self.rect((320,260,640,200),PANEL2,18)
            if self.modal=="importing":
                self.text("Импорт игровых файлов…",(360,300),28,FG,True)
                self.text("Не отключайте накопитель до завершения.",(360,381),19,TEAL,True,560)
            elif self.modal=="download_confirm":
                self.text(tr("Скачать {name}?",name=self.download_choice["title"]),(350,284),25,FG,True,580)
                self.text("Только игры, на загрузку которых есть разрешение.",(350,334),18,MUTED,True,580)
                self.modal_buttons()
            elif self.modal=="downloading":
                j=self.download_job
                self.text("Загрузка игры…",(350,284),27,FG,True,580)
                self.text(tr("Загружено: {count} МБ",count=f"{j.bytes/1048576:.1f}"),(350,333),20,MUTED,True,580)
                self.rect((350,370,580,15),PANEL,7)
                if j.total: self.rect((350,370,max(1,round(580*min(1,j.bytes/j.total))),15),TEAL,7)
                self.button((350,400,580,46),"Отменить загрузку · ESC","nav","back")
            elif self.modal=="update":
                self.text("Установить новую версию?",(360,300),25,FG,True,560)
                self.modal_buttons()
            elif self.modal=="rollback":
                self.text(tr("Откатиться на {version}?",version=self.rollback_choice["version"]),(350,281),26,FG,True,580)
                self.text("Игры и сохранения останутся на месте.",(350,325),18,TEAL,True,580)
                if version(self.rollback_choice["version"])<version(SANDBOXED_SINCE):
                    self.text("В этой версии игры запускаются без защиты!",(350,354),18,ORANGE,True,580)
                else:
                    self.text("Старое меню может не иметь функции отката.",(350,354),18,MUTED,True,580)
                self.modal_buttons()
            else:
                self.text("Выключить систему?" if self.modal=="power" else "Выйти из BitVeyra?",(360,300),28,FG,True)
                self.modal_buttons()

    def modal_buttons(self):
        self.button((350,400,278,46),"Отмена · ESC","nav","back")
        self.button((650,400,278,46),"Подтвердить · A","nav","ok",True)

    def present(self):
        if self.screen.get_size() == (W,H):
            self.screen.blit(self.canvas,(0,0))
        else:
            # Letterbox rather than stretching on different aspect ratios.
            x,y,w,h=viewport(self.screen.get_size(),(W,H))
            self.screen.fill((0,0,0))
            self.screen.blit(pg.transform.smoothscale(self.canvas,(w,h)),(x,y))
        pg.display.flip()

    def loop(self):
        self.updates.check(force=True)
        self.draw()
        self.present()
        if os.environ.get("BITVEYRA_SUPERVISED"):
            write_atomic(self.root/"system/boot-ok", (VERSION+"\n").encode())
        while self.running:
            events=pg.event.get()
            finger_frame=any(e.type in (pg.FINGERDOWN,pg.FINGERMOTION,pg.FINGERUP) for e in events)
            for event in events: self.handle(event,finger_frame)
            self.check_import()
            self.check_download()
            self.poll_sound()
            if self.updates.state not in ("installing","ready"):
                self.updates.check()
            if self.updates.state == "ready":
                self.page = "updates"
                self.draw()
                self.present()
                self.exit_code = RESTART
                break
            self.draw()
            self.present()
            self.clock.tick(15)
        pg.quit()
        return self.exit_code


def main():
    parser=argparse.ArgumentParser(description="BitVeyra game launcher")
    parser.add_argument("--windowed", action="store_true")
    parser.add_argument("--data-dir", type=Path, default=data_root())
    args=parser.parse_args()
    return Launcher(args.data_dir.expanduser().resolve(), args.windowed).loop()


if __name__ == "__main__":
    raise SystemExit(main())
