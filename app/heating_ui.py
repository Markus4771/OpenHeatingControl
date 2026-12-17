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

def draw_screen(display, target, settings=False, timeout=60):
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
    if settings:
        label(160,45,"System / Display",19)
        label(160,69,datetime.now().strftime("%d.%m.%Y %H:%M"),14)
        label(160,88,f"WLAN IP: {address}",14)
        label(160,107,f"Laufzeit: {uptime}  |  Basis {__version__}",13)
        label(160,125,"Sensor: noch nicht eingebunden",13)
        d.rounded_rectangle((24,138,296,178),radius=8,fill="#294252")
        label(160,158,"Display: "+("Immer an" if timeout==0 else f"{timeout} Sek.")+"  >",17)
        d.rounded_rectangle((70,185,250,231),radius=8,fill="#294252")
        label(160,208,"Zurueck",20)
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
    label(110,219,"SIMULATION / AUS",13,"#7ce4a2")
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
        draw_screen(display,target)
        print("Simulation UI ready. Heating disabled. Ctrl+C to exit.",flush=True)
        while True:
            now=time.monotonic()
            if asleep:
                if GPIO.input(27)==GPIO.LOW:
                    GPIO.output(18,GPIO.LOW)
                    asleep=False
                    while GPIO.input(27)==GPIO.LOW:
                        time.sleep(0.02)
                    time.sleep(0.08)
                    last_activity=time.monotonic()
                    last_refresh=0
                    draw_screen(display,target,settings,timeout)
                else:
                    time.sleep(0.03)
                continue
            if timeout and now-last_activity>=timeout:
                GPIO.output(18,GPIO.HIGH)
                asleep=True
                continue
            if now-last_refresh>=10:
                draw_screen(display,target,settings,timeout)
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
            if settings:
                if 24<=x<=296 and 138<=y<=178:
                    timeout=TIMEOUTS[(TIMEOUTS.index(timeout)+1)%len(TIMEOUTS)]
                    draw_screen(display,target,settings,timeout)
                elif 70<=x<=250 and 185<=y<=231:
                    settings=False
                    draw_screen(display,target,settings,timeout)
            elif 220<=x<=313 and 201<=y<=236:
                settings=True
                draw_screen(display,target,settings,timeout)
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
                draw_screen(display,target,settings,timeout)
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
