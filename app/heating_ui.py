"""Touchscreen prototype. No relay, network or heating outputs."""
import time
import json
import os
import socket
import fcntl
import struct
from pathlib import Path
from datetime import datetime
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
    label(235,13,datetime.now().strftime("%H:%M"),15)
    bars = 0 if quality is None or address == "-" else max(1,min(4,int((quality+17.5)//17.5)))
    for i in range(4):
        h=4+i*4
        d.rectangle((280+i*7,22-h,284+i*7,22),fill="#7ce4a2" if i<bars else "#405261")
    d.line((12,28,308,28),fill="#405261")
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
        label(160,103,f"Zeitraum {slot+1}/{len(entries)}",13)
        button(4,115,40,34,"-")
        label(87,132,f"{m//60:02d}:{m%60:02d}",19)
        button(130,115,40,34,"+")
        button(180,115,34,34,"-")
        label(248,132,f"{t:.1f}°",17)
        button(282,115,34,34,"+")
        button(4,155,60,35,"Weiter")
        button(68,155,58,35,"Neu")
        button(130,155,58,35,"Loesch.")
        button(192,155,124,35,"Alle kopieren")
        button(4,198,150,37,"Auto: "+("AN" if weekly.enabled else "AUS"))
        button(160,198,156,37,"Zurueck")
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
        label(160,211,"Zurück",20)
        display.display(image)
        return
    label(80,51,"Ist (Demo)",15,"#aabaca")
    label(240,51,"Soll",15,"#aabaca")
    label(80,83,"21,4 °C",29)
    label(240,83,f"{target:.1f}".replace(".",",")+" °C",29,"#ffb45c")
    for x,s in [(20,"−"),(180,"+")]:
        d.rounded_rectangle((x,112,x+120,170),radius=10,fill="#294252")
        label(x+60,141,s,36)
    label(160,190,"Simulierter Heizbedarf: "+("JA" if target>21.4 else "NEIN"),13)
    label(110,219,"SIM / "+("AUTO" if weekly and weekly.enabled else "MANUELL"),13,"#7ce4a2")
    d.rounded_rectangle((220,201,313,236),radius=6,fill="#294252")
    label(266,219,"Menue",15)
    display.display(image)

def press(bus):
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
    print(f"Touch: {point}, samples={len(values)}",flush=True)
    return point

def main():
    GPIO.setmode(GPIO.BCM)
    display=None
    bus=spidev.SpiDev()
    target=load_target()
    settings=False
    weekly=Weekly()
    day=datetime.now().weekday()
    slot=0
    active_key=None
    timeout=load_timeout()
    asleep=False
    last_activity=time.monotonic()
    last_refresh=0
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
                    draw_screen(display,target,settings,timeout,weekly,day,slot)
                else:
                    time.sleep(0.03)
                continue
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
            point=press(bus)
            if point is None:
                continue
            x,y=point
            old=target
            old_timeout=timeout
            if settings == "weekly":
                entries=weekly.days[day]
                m,t=entries[slot]
                changed=False
                if 58<=y<=89 and 4<=x<=318:
                    day=min(6,(x-4)//45)
                    slot=0
                elif 115<=y<=149:
                    if x<=44 or 130<=x<=170:
                        step=-15 if x<=44 else 15
                        new=(m+step)%1440
                        if new not in [p[0] for j,p in enumerate(entries) if j!=slot]:
                            entries[slot]=[new,t]
                            entries.sort()
                            slot=entries.index([new,t])
                            changed=True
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
                        weekly.days=[[p.copy() for p in entries] for _ in range(7)]
                        changed=True
                elif 198<=y<=235:
                    if x<=154:
                        weekly.enabled=not weekly.enabled
                        changed=True
                    elif x>=160:
                        settings=True
                if changed:
                    try:
                        weekly.save()
                    except OSError as exc:
                        print(f"Cannot save schedule: {exc}",flush=True)
                    active_key=None
                draw_screen(display,target,settings,timeout,weekly,day,slot)
            elif settings:
                if 12<=x<=210 and 122<=y<=182:
                    settings="weekly"
                    draw_screen(display,target,settings,timeout,weekly,day,slot)
                elif 218<=x<=308 and 122<=y<=182:
                    timeout=TIMEOUTS[(TIMEOUTS.index(timeout)+1)%len(TIMEOUTS)]
                    draw_screen(display,target,settings,timeout,weekly,day,slot)
                elif 12<=x<=308 and 190<=y<=232:
                    settings=False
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
