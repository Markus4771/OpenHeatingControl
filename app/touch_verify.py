"""Verify local five-point affine calibration. Heating remains disabled."""
import time
from statistics import median
import RPi.GPIO as GPIO
import spidev
from PIL import Image, ImageDraw
from luma.core.interface.serial import spi
from luma.lcd.device import ili9341
from app.display_test import GPIOAdapter
from app.touch_test import read_adc


def map_touch(rx, ry):
    x = round(0.00471605076 * rx - 0.0921927294 * ry + 341.557185)
    y = round(-0.0741633797 * rx + 0.00377417618 * ry + 269.101269)
    return max(0, min(319, x)), max(0, min(239, y))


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
        base = Image.new("RGB", display.size, "#101820")
        draw = ImageDraw.Draw(base)
        for x,y in [(24,24),(295,24),(160,120),(24,215),(295,215)]:
            draw.ellipse((x-8,y-8,x+8,y+8), outline="white", width=2)
        draw.text((160,60),"Touch verification",fill="white",anchor="mm")
        display.display(base)
        print("Touch targets; green crosshair shows calibrated position.",flush=True)
        while True:
            if GPIO.input(27) != GPIO.LOW:
                time.sleep(0.03)
                continue
            samples = []
            for _ in range(9):
                if GPIO.input(27) != GPIO.LOW:
                    break
                samples.append((read_adc(bus,0xD0),read_adc(bus,0x90)))
                time.sleep(0.008)
            if len(samples) < 5:
                continue
            rx,ry = (int(median(p[i] for p in samples)) for i in (0,1))
            if not (0 < rx < 4095 and 0 < ry < 4095):
                continue
            x,y = map_touch(rx,ry)
            image = base.copy()
            draw = ImageDraw.Draw(image)
            draw.line((x-12,y,x+12,y), fill="lime", width=2)
            draw.line((x,y-12,x,y+12), fill="lime", width=2)
            draw.text((160,175),f"X={x} Y={y}",fill="lime",anchor="mm")
            display.display(image)
            print(f"RAW {rx},{ry} -> DISPLAY {x},{y}",flush=True)
            time.sleep(0.1)
    except KeyboardInterrupt:
        pass
    finally:
        bus.close()
        if display is not None:
            display.cleanup()
        GPIO.cleanup()


if __name__ == "__main__":
    main()
