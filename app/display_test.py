"""Display-only diagnostic; no heating outputs are used."""
import argparse
import time
import RPi.GPIO as GPIO
from PIL import Image, ImageDraw
from luma.core.interface.serial import spi
from luma.lcd.device import ili9341


class GPIOAdapter:
    """Supply explicit initial levels for the lgpio-backed GPIO implementation."""
    def __getattr__(self, name):
        return getattr(GPIO, name)

    def setup(self, channel, direction, *args, **kwargs):
        if direction == GPIO.OUT and kwargs.get('initial') is None and not args:
            kwargs['initial'] = GPIO.HIGH if channel in (17, 18) else GPIO.LOW
        return GPIO.setup(channel, direction, *args, **kwargs)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--rotate', type=int, choices=(0, 2), default=0)
    args = parser.parse_args()
    GPIO.setmode(GPIO.BCM)
    serial = spi(gpio=GPIOAdapter(), port=0, device=0, gpio_DC=22, gpio_RST=17, bus_speed_hz=8000000)
    display = ili9341(serial, width=320, height=240, rotate=args.rotate, gpio_LIGHT=18, active_low=True, gpio=GPIOAdapter())
    try:
        print('Display size:', display.size, flush=True)
        for color in ('red', 'green', 'blue', 'white', 'black'):
            print('Color:', color, flush=True)
            display.display(Image.new('RGB', display.size, color))
            time.sleep(2)
        image = Image.new('RGB', display.size, '#101820')
        draw = ImageDraw.Draw(image)
        draw.text((20, 45), 'OpenHeatingControl', fill='white')
        draw.text((20, 80), 'DISPLAY TEST', fill='lime')
        draw.text((20, 115), '320 x 240', fill='white')
        draw.text((20, 150), 'Heating disabled', fill='white')
        display.display(image)
        print('Test image sent. Press Ctrl+C to exit.', flush=True)
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        display.cleanup()


if __name__ == '__main__':
    main()
