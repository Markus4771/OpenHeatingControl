"""Touchscreen prototype. No relay, network or heating outputs."""
import time
import json
import os
import socket
import fcntl
import struct
from pathlib import Path
from datetime import datetime, timedelta
from functools import lru_cache
from statistics import median
import RPi.GPIO as GPIO
import spidev
from PIL import Image, ImageDraw, ImageFont
from luma.core.interface.serial import spi
from luma.lcd.device import ili9341
from app import __version__
from app.weekly import Weekly, DAYS
from app.display_test import GPIOAdapter
from app.touch_test import read_adc
from app.touch_verify import map_touch

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
@lru_cache(maxsize=16)
def font(size):
    try:
        return ImageFont.truetype(FONT, size)
    except OSError:
        return ImageFont.load_default(size=size)

MODULES = (
    ("Wetter", "Keine Wetterdaten"),
    ("Müllabfuhr", "Keine Termine"),
    ("Hausmodus", "Nicht verbunden"),
    ("Fußbodenheizung", "Simulation"),
    ("Energie", "Keine Daten"),
    ("Fenster / Alarm", "Keine Daten"),
)
MODULE_SECONDS = 10
DETAIL_SECONDS = 30
module_index = 0

STATE = Path.home() / ".config" / "openheatingcontrol" / "state.json"

def load_target():
    try:
        value = float(json.loads(STATE.read_text())["target"])
        if 10 <= value <= 30:
            return round(value * 2) / 2
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return 23.0

TIMEOUTS = (15, 30, 60, 120, 300, 0)

def load_timeout():
    try:
        value = json.loads(STATE.read_text()).get("display_timeout", 60)
        if type(value) is int and value in TIMEOUTS:
            return value
    except (OSError, ValueError, AttributeError):
        pass
    return 60

def system_info():
    quality = None
    address = "-"
    try:
        for line in Path("/proc/net/wireless").read_text().splitlines()[2:]:
            name, sep, values = line.partition(":")
            if sep and name.strip() == "wlan0":
                quality = float(values.split()[1])
                break
    except (OSError, ValueError, IndexError):
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            address = socket.inet_ntoa(fcntl.ioctl(sock.fileno(), 0x8915, struct.pack("256s", b"wlan0"))[20:24])
    except OSError:
        pass
    try:
        seconds = int(float(Path("/proc/uptime").read_text().split()[0]))
        uptime = f"{seconds//86400}d {(seconds//3600)%24:02d}h {(seconds//60)%60:02d}m"
    except (OSError, ValueError, IndexError):
        uptime = "-"
    return quality, address, uptime

def save_target(target, timeout):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    with tmp.open("w") as stream:
        json.dump({"target": target, "display_timeout": timeout}, stream)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, STATE)
    fd = os.open(STATE.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)

def draw_screen(display, target, settings=False, timeout=60, weekly=None, day=0, slot=0):
    image = Image.new("RGB", (320,240), "#101820")
    d = ImageDraw.Draw(image)
    def label(x,y,s,size=16,color="white"):
        d.text((x,y),s,font=font(size),fill=color,anchor="mm")
    quality, address, uptime = system_info()
    label(90,13,"OpenHeatingControl",13)
    label(235,13,"HA: offline" if settings == "home" else datetime.now().strftime("%H:%M"),12)
    bars = 0 if quality is None or address == "-" else max(1,min(4,int((quality+17.5)//17.5)))
    for i in range(4):
        h=4+i*4
        d.rectangle((280+i*7,22-h,284+i*7,22),fill="#7ce4a2" if i<bars else "#405261")
    d.line((12,28,308,28),fill="#405261")
    if settings == "home":
        label(160,55,datetime.now().strftime("%H:%M"),36)
        label(160,85,datetime.now().strftime("%d.%m.%Y"),15,"#aabaca")
        title,value=MODULES[module_index]
        if module_index==3:
            value=f"Soll: {target:.1f} °C (Demo)"
        d.rounded_rectangle((8,101,312,190),radius=8,fill="#294252")
        label(160,122,title,20)
        label(160,154,value,21)
        label(160,178,"Antippen für Details",12,"#aabaca")
        for i in range(len(MODULES)):
            x=125+i*14
            d.ellipse((x,196,x+7,203),fill="#7ce4a2" if i==module_index else "#405261")
        for x,w,txt in [(8,66,"<"),(82,156,"System"),(246,66,">")]:
            d.rounded_rectangle((x,208,x+w,236),radius=5,fill="#294252")
            label(x+w//2,222,txt,15)
        display.display(image)
        return
    if settings == "module":
        title,value=MODULES[module_index]
        label(160,52,title,22)
        label(160,105,value,19)
        label(160,142,"Home Assistant noch nicht verbunden",13,"#aabaca")
        d.rounded_rectangle((8,195,312,236),radius=6,fill="#294252")
        label(160,215,"Zurück",18)
        display.display(image)
        return
    if settings == "overview":
        label(160,43,"Tagesübersicht",18)
        for i,name in enumerate(DAYS):
            x=4+i*45
            d.rounded_rectangle((x,58,x+41,89),radius=4,fill="#486b80" if i==day else "#294252")
            label(x+20,73,name,14)
        for i,(m,t) in enumerate(weekly.days[day]):
            y=94+(i//2)*32
            x=5+(i%2)*157
            d.rounded_rectangle((x,y,x+151,y+29),radius=4,fill="#294252")
            label(x+75,y+14,f"{m//60:02d}:{m%60:02d}  {t:.1f}°",15)
        d.rounded_rectangle((5,198,155,235),radius=6,fill="#294252")
        label(80,216,"Bearbeiten",16)
        d.rounded_rectangle((165,198,315,235),radius=6,fill="#294252")
        label(240,216,"Zurück",16)
        display.display(image)
        return
    if settings == "copy":
        label(160,45,"Kopieren nach",19)
        label(160,69,"Quelle: "+DAYS[day],15)
        for i,name in enumerate(DAYS):
            x=5+(i%4)*79
            y=85+(i//4)*49
            d.rounded_rectangle((x,y,x+72,y+43),radius=6,fill="#405261" if i==day else "#294252")
            label(x+36,y+21,name,19)
        label(160,184,"Tag antippen = kopieren",14)
        d.rounded_rectangle((5,198,315,235),radius=6,fill="#294252")
        label(160,216,"Fertig",18)
        display.display(image)
        return
    if settings == "weekly":
        label(160,43,"7-Tage-Programm",18)
        def button(x,y,w,h,txt):
            d.rounded_rectangle((x,y,x+w,y+h),radius=5,fill="#294252")
            label(x+w//2,y+h//2,txt,14)
        for i,name in enumerate(DAYS):
            x=4+i*45
            d.rounded_rectangle((x,58,x+41,89),radius=4,fill="#486b80" if i==day else "#294252")
            label(x+20,73,name,14)
        entries=weekly.days[day]
        m,t=entries[slot]
        label(160,103,f"Zeitraum {slot+1}/{len(entries)} | Zeit antippen: {'Std' if getattr(weekly,'hour_step',False) else 'Min'}",12)
        button(4,115,40,34,"-")
        label(87,132,f"{m//60:02d}:{m%60:02d}",19)
        button(130,115,40,34,"+")
        button(180,115,34,34,"-")
        label(248,132,f"{t:.1f}°",17)
        button(282,115,34,34,"+")
        button(4,155,60,35,"Weiter")
        button(68,155,58,35,"Neu")
        button(130,155,58,35,"Loesch.")
        button(192,155,124,35,"Kopieren")
        button(4,198,150,37,"Auto: "+("AN" if weekly.enabled else "AUS"))
        button(160,198,156,37,"Übersicht")
        display.display(image)
        return
    if settings:
        label(160,45,"System / Display",19)
        label(160,69,datetime.now().strftime("%d.%m.%Y %H:%M"),14)
        label(160,88,f"WLAN IP: {address}",14)
        label(160,107,f"Laufzeit: {uptime}  |  Basis {__version__}",13)
        d.rounded_rectangle((12,122,210,182),radius=8,fill="#294252")
        label(111,145,"7-Tage-",20)
        label(111,166,"Programm",20)
        d.rounded_rectangle((218,122,308,182),radius=8,fill="#294252")
        label(263,140,"Display",14)
        label(263,163,"Immer an" if timeout==0 else f"{timeout} Sek.",15)
        d.rounded_rectangle((12,190,308,232),radius=8,fill="#294252")
        label(160,211,"Startseite",20)
        display.display(image)
        return
    label(80,51,"Ist (Demo)",15,"#aabaca")
    label(240,51,"Soll",15,"#aabaca")
    label(80,83,"21,4 °C",29)
    label(240,83,f"{target:.1f}".replace(".",",")+" °C",29,"#ffb45c")
    for x,s in [(20,"−"),(180,"+")]:
        d.rounded_rectangle((x,112,x+120,170),radius=10,fill="#294252")
        label(x+60,141,s,36)
    if weekly and weekly.enabled:
        now=datetime.now()
        upcoming=None
        for offset in range(8):
            date=now.date()+timedelta(days=offset)
            for m,t in weekly.days[date.weekday()]:
                if offset or m>now.hour*60+now.minute:
                    upcoming=f"Nächster: {DAYS[date.weekday()]} {m//60:02d}:{m%60:02d} / {t:.1f}°"
                    break
            if upcoming:
                break
        label(160,190,upcoming or "SIMULATION",13)
    else:
        label(160,190,"Simulierter Heizbedarf: "+("JA" if target>21.4 else "NEIN"),13)
    d.rounded_rectangle((7,201,211,236),radius=6,fill="#294252")
    label(110,219,"SIM / "+("AUTO" if weekly and weekly.enabled else "MANUELL"),14,"#7ce4a2")
    d.rounded_rectangle((220,201,313,236),radius=6,fill="#294252")
    label(266,219,"Menü",15)
    display.display(image)

def press(bus, gesture=False):
    # Collect short bursts immediately; accept ordinary short taps.
    values=[]
    start=time.monotonic()
    released=None
    while time.monotonic()-start<0.25:
        if GPIO.input(27)==GPIO.LOW:
            released=None
            rx,ry=read_adc(bus,0xD0),read_adc(bus,0x90)
            if 0<rx<4095 and 0<ry<4095:
                values.append(map_touch(rx,ry))
        else:
            if released is None:
                released=time.monotonic()
            elif time.monotonic()-released>=0.025:
                break
        time.sleep(0.005)
    point=None
    if len(values)>=3:
        tail=values[-9:]
        point=tuple(int(median(p[i] for p in tail)) for i in (0,1))
        if gesture and len(values)>=6:
            dx=median(p[0] for p in values[-3:])-median(p[0] for p in values[:3])
            dy=median(p[1] for p in values[-3:])-median(p[1] for p in values[:3])
            if abs(dx)>=55 and abs(dx)>abs(dy)*1.5:
                return (-1 if dx<0 else -2, -1)
    print(f"Touch: {point}, samples={len(values)}",flush=True)
    return point

def main():
    global module_index
    GPIO.setmode(GPIO.BCM)
    display=None
    bus=spidev.SpiDev()
    target=load_target()
    settings="home"
    weekly=Weekly()
    day=datetime.now().weekday()
    slot=0
    active_key=None
    timeout=load_timeout()
    asleep=False
    last_activity=time.monotonic()
    last_refresh=0
    next_module=time.monotonic()+MODULE_SECONDS
    try:
        serial=spi(gpio=GPIOAdapter(),port=0,device=0,gpio_DC=22,gpio_RST=17,bus_speed_hz=8000000)
        display=ili9341(serial,width=320,height=240,rotate=0,gpio_LIGHT=18,active_low=True,gpio=GPIOAdapter())
        GPIO.setup(27,GPIO.IN,pull_up_down=GPIO.PUD_UP)
        bus.open(0,1)
        bus.max_speed_hz=1_000_000
        bus.mode=0
        draw_screen(display,target,settings,timeout,weekly,day,slot)
        print("Simulation UI ready. Heating disabled. Ctrl+C to exit.",flush=True)
        while True:
            now=time.monotonic()
            if weekly.enabled:
                key, scheduled=weekly.active(datetime.now())
                if key!=active_key:
                    active_key=key
                    target=scheduled
                    last_refresh=0
                    print(f'Scheduled simulation setpoint: {target}',flush=True)
            if asleep:
                if GPIO.input(27)==GPIO.LOW:
                    GPIO.output(18,GPIO.LOW)
                    asleep=False
                    while GPIO.input(27)==GPIO.LOW:
                        time.sleep(0.02)
                    time.sleep(0.08)
                    last_activity=time.monotonic()
                    last_refresh=0
                    next_module=time.monotonic()+MODULE_SECONDS
                    draw_screen(display,target,settings,timeout,weekly,day,slot)
                else:
                    time.sleep(0.03)
                continue
            if settings == "home" and now>=next_module:
                module_index=(module_index+1)%len(MODULES)
                next_module=now+MODULE_SECONDS
                last_refresh=0
            elif (settings == "module" or settings is False) and now-last_activity>=DETAIL_SECONDS:
                settings="home"
                next_module=now+MODULE_SECONDS
                last_refresh=0
            if timeout and now-last_activity>=timeout:
                GPIO.output(18,GPIO.HIGH)
                asleep=True
                continue
            if now-last_refresh>=10:
                draw_screen(display,target,settings,timeout,weekly,day,slot)
                last_refresh=now
            if GPIO.input(27)!=GPIO.LOW:
                time.sleep(0.03)
                continue
            last_activity=now
            point=press(bus, gesture=settings == "home")
            if point is None:
                continue
            x,y=point
            old=target
            old_timeout=timeout
            if settings == "home":
                if y==-1 and x in (-1,-2):
                    module_index=(module_index+(1 if x==-1 else -1))%len(MODULES)
                elif 208<=y<=236:
                    if 8<=x<=74:
                        module_index=(module_index-1)%len(MODULES)
                    elif 246<=x<=312:
                        module_index=(module_index+1)%len(MODULES)
                    elif 82<=x<=238:
                        settings=True
                elif 8<=x<=312 and 101<=y<=190:
                    settings=False if module_index==3 else "module"
                next_module=time.monotonic()+MODULE_SECONDS
                draw_screen(display,target,settings,timeout,weekly,day,slot)
            elif settings == "module":
                if 8<=x<=312 and 195<=y<=236:
                    settings="home"
                    next_module=time.monotonic()+MODULE_SECONDS
                    draw_screen(display,target,settings,timeout,weekly,day,slot)
            elif settings == "overview":
                if 58<=y<=89 and 4<=x<=318:
                    day=min(6,(x-4)//45)
                    slot=0
                elif 94<=y<=187:
                    selected=((y-94)//32)*2+int(x>=162)
                    if selected<len(weekly.days[day]):
                        slot=selected
                        settings="weekly"
                elif 198<=y<=235:
                    settings="weekly" if x<=155 else True
                draw_screen(display,target,settings,timeout,weekly,day,slot)
            elif settings == "copy":
                if 85<=y<=177:
                    row=(y-85)//49
                    col=(x-5)//79
                    dest=row*4+col
                    if 0<=col<4 and 0<=dest<7 and dest!=day:
                        weekly.days[dest]=[p.copy() for p in weekly.days[day]]
                        try:
                            weekly.save()
                            print(f"Copied {DAYS[day]} to {DAYS[dest]}",flush=True)
                        except OSError as exc:
                            print(f"Cannot save schedule: {exc}",flush=True)
                        active_key=None
                elif 198<=y<=235:
                    settings="weekly"
                draw_screen(display,target,settings,timeout,weekly,day,slot)
            elif settings == "weekly":
                entries=weekly.days[day]
                m,t=entries[slot]
                changed=False
                if 58<=y<=89 and 4<=x<=318:
                    day=min(6,(x-4)//45)
                    slot=0
                elif 115<=y<=149:
                    if x<=44 or 130<=x<=170:
                        step=(60 if getattr(weekly,"hour_step",False) else 15)*(-1 if x<=44 else 1)
                        new=(m+step)%1440
                        if new not in [p[0] for j,p in enumerate(entries) if j!=slot]:
                            entries[slot]=[new,t]
                            entries.sort()
                            slot=entries.index([new,t])
                            changed=True
                    elif 45<=x<=129:
                        weekly.hour_step=not getattr(weekly,"hour_step",False)
                    elif 180<=x<=214 or 282<=x<=316:
                        entries[slot][1]=max(10,min(30,t+(-0.5 if x<=214 else 0.5)))
                        changed=True
                elif 155<=y<=190:
                    if x<=64:
                        slot=(slot+1)%len(entries)
                    elif 68<=x<=126 and len(entries)<6:
                        new=next((v for v in range(0,1440,15) if v not in [p[0] for p in entries]),None)
                        if new is not None:
                            entries.append([new,t])
                            entries.sort()
                            slot=entries.index([new,t])
                            changed=True
                    elif 130<=x<=188 and len(entries)>1:
                        entries.pop(slot)
                        slot=min(slot,len(entries)-1)
                        changed=True
                    elif 192<=x<=316:
                        settings="copy"
                elif 198<=y<=235:
                    if x<=154:
                        weekly.enabled=not weekly.enabled
                        changed=True
                    elif x>=160:
                        settings="overview"
                if changed:
                    try:
                        weekly.save()
                    except OSError as exc:
                        print(f"Cannot save schedule: {exc}",flush=True)
                    active_key=None
                draw_screen(display,target,settings,timeout,weekly,day,slot)
            elif settings:
                if 12<=x<=210 and 122<=y<=182:
                    settings="overview"
                    draw_screen(display,target,settings,timeout,weekly,day,slot)
                elif 218<=x<=308 and 122<=y<=182:
                    timeout=TIMEOUTS[(TIMEOUTS.index(timeout)+1)%len(TIMEOUTS)]
                    draw_screen(display,target,settings,timeout,weekly,day,slot)
                elif 12<=x<=308 and 190<=y<=232:
                    settings="home"
                    next_module=time.monotonic()+MODULE_SECONDS
                    draw_screen(display,target,settings,timeout,weekly,day,slot)
            elif 7<=x<=211 and 201<=y<=236:
                weekly.enabled=not weekly.enabled
                active_key=None
                try:
                    weekly.save()
                    if not weekly.enabled:
                        save_target(target,timeout)
                except OSError as exc:
                    print(f"Cannot save mode: {exc}",flush=True)
                draw_screen(display,target,settings,timeout,weekly,day,slot)
            elif 220<=x<=313 and 201<=y<=236:
                settings=True
                draw_screen(display,target,settings,timeout,weekly,day,slot)
            elif 112<=y<=170:
                if 20<=x<=140:
                    target=max(10.0,target-0.5)
                elif 180<=x<=300:
                    target=min(30.0,target+0.5)
            if target!=old or timeout!=old_timeout:
                try:
                    save_target(target, timeout)
                except OSError as exc:
                    print(f"Cannot save setpoint: {exc}",flush=True)
                draw_screen(display,target,settings,timeout,weekly,day,slot)
                print(f"Simulated setpoint: {target:.1f} C",flush=True)
            while GPIO.input(27)==GPIO.LOW:
                time.sleep(0.02)
            time.sleep(0.04)
            last_activity=time.monotonic()
    except KeyboardInterrupt:
        pass
    finally:
        bus.close()
        if display is not None:
            display.cleanup()
        GPIO.cleanup()

if __name__=="__main__":
    main()
