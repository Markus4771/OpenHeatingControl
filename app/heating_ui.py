"""Touchscreen prototype. No relay, network or heating outputs."""
import time
import json
import os
from pathlib import Path
from datetime import datetime
from functools import lru_cache
from statistics import median
import RPi.GPIO as GPIO
import spidev
from PIL import Image, ImageDraw, ImageFont
from luma.core.interface.serial import spi
from luma.lcd.device import ili9341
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

def save_target(target):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    with tmp.open("w") as stream:
        json.dump({"target": target}, stream)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, STATE)
    fd = os.open(STATE.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)

def draw_screen(display, target, settings=False):
    image = Image.new("RGB", (320,240), "#101820")
    d = ImageDraw.Draw(image)
    def label(x,y,s,size=16,color="white"):
        d.text((x,y),s,font=font(size),fill=color,anchor="mm")
    label(99,13,"OpenHeatingControl",14)
    label(253,13,datetime.now().strftime("%H:%M"),16)
    d.line((12,28,308,28),fill="#405261")
    if settings:
        label(160,51,"Einstellungen",20)
        label(160,85,datetime.now().strftime("%d.%m.%Y %H:%M"),19)
        label(160,116,"Sollwert wird lokal gespeichert",13)
        label(160,140,"Sensor: noch nicht eingebunden",13)
        label(160,164,"Heizung: deaktiviert",14,"#7ce4a2")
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
    last_minute=None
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
            minute=datetime.now().strftime("%Y-%m-%d %H:%M")
            if minute!=last_minute:
                draw_screen(display,target,settings)
                last_minute=minute
            if GPIO.input(27)!=GPIO.LOW:
                time.sleep(0.03)
                continue
            point=press(bus)
            if point is None:
                continue
            x,y=point
            old=target
            if settings:
                if 70<=x<=250 and 185<=y<=231:
                    settings=False
                    draw_screen(display,target,settings)
            elif 220<=x<=313 and 201<=y<=236:
                settings=True
                draw_screen(display,target,settings)
            elif 112<=y<=170:
                if 20<=x<=140:
                    target=max(10.0,target-0.5)
                elif 180<=x<=300:
                    target=min(30.0,target+0.5)
            if target!=old:
                try:
                    save_target(target)
                except OSError as exc:
                    print(f"Cannot save setpoint: {exc}",flush=True)
                draw_screen(display,target,settings)
                print(f"Simulated setpoint: {target:.1f} C",flush=True)
            while GPIO.input(27)==GPIO.LOW:
                time.sleep(0.02)
            time.sleep(0.04)
    except KeyboardInterrupt:
        pass
    finally:
        bus.close()
        if display is not None:
            display.cleanup()
        GPIO.cleanup()

if __name__=="__main__":
    main()
