"""Interactive touch coordinate diagnostic; no heating outputs."""
import time
from statistics import median
import RPi.GPIO as GPIO
import spidev
from PIL import Image, ImageDraw
from luma.core.interface.serial import spi
from luma.lcd.device import ili9341
from app.display_test import GPIOAdapter


def read_adc(bus, command):
    data = bus.xfer2([command, 0, 0])
    return ((data[1] << 8) | data[2]) >> 3 & 0xFFF


def wait_release():
    while GPIO.input(27) == GPIO.LOW:
        time.sleep(0.03)
    time.sleep(0.15)


def main():
    GPIO.setmode(GPIO.BCM)
    display = None
    bus = spidev.SpiDev()
    try:
        serial = spi(gpio=GPIOAdapter(), port=0, device=0, gpio_DC=22, gpio_RST=17, bus_speed_hz=8000000)
        display = ili9341(serial, width=320, height=240, rotate=0, gpio_LIGHT=18, active_low=True, gpio=GPIOAdapter())
        GPIO.setup(27, GPIO.IN, pull_up_down=GPIO.PUD_UP)
        bus.open(0, 1)
        bus.max_speed_hz = 1_000_000
        bus.mode = 0
        points = [(24,24),(295,24),(160,120),(24,215),(295,215)]
        results = []
        print("Touch each visible target and release.", flush=True)
        for i, (x,y) in enumerate(points, 1):
            image = Image.new("RGB", display.size, "#101820")
            draw = ImageDraw.Draw(image)
            draw.text((160, 12 if y > 40 else 225), f"Punkt {i}/5 - antippen", fill="white", anchor="mm")
            draw.ellipse((x-10,y-10,x+10,y+10), outline="lime", width=2)
            draw.line((x-14,y,x+14,y), fill="white")
            draw.line((x,y-14,x,y+14), fill="white")
            display.display(image)
            wait_release()
            while True:
                while GPIO.input(27) != GPIO.LOW:
                    time.sleep(0.02)
                time.sleep(0.07)
                samples = []
                for _ in range(15):
                    if GPIO.input(27) != GPIO.LOW:
                        break
                    samples.append((read_adc(bus,0xD0),read_adc(bus,0x90)))
                    time.sleep(0.008)
                if len(samples) >= 7:
                    rx = int(median(p[0] for p in samples))
                    ry = int(median(p[1] for p in samples))
                    if 0 < rx < 4095 and 0 < ry < 4095:
                        break
                wait_release()
            results.append((x,y,rx,ry))
            print(f"Punkt {i}: DISPLAY X={x} Y={y} RAW X={rx} Y={ry}", flush=True)
            wait_release()
        image = Image.new("RGB", display.size, "#101820")
        ImageDraw.Draw(image).text((160,120),"5 Messpunkte erfasst", fill="lime", anchor="mm")
        display.display(image)
        print("Messung abgeschlossen:", results, flush=True)
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        bus.close()
        if display is not None:
            display.cleanup()
        GPIO.cleanup()


if __name__ == "__main__":
    main()
