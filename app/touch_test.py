"""Raw touch diagnostic; does not control heating."""
import time
from statistics import median
import RPi.GPIO as GPIO
import spidev


def read_adc(bus, command):
    data = bus.xfer2([command, 0, 0])
    return ((data[1] << 8) | data[2]) >> 3 & 0xFFF


def main():
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(27, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    bus = spidev.SpiDev()
    try:
        bus.open(0, 1)
        bus.max_speed_hz = 1_000_000
        bus.mode = 0
        print("Touch test: press screen; Ctrl+C to exit.", flush=True)
        while True:
            if GPIO.input(27) == GPIO.LOW:
                samples = [(read_adc(bus, 0xD0), read_adc(bus, 0x90)) for _ in range(7)]
                x = int(median(p[0] for p in samples))
                y = int(median(p[1] for p in samples))
                print(f"RAW X={x:4d} Y={y:4d}", flush=True)
                time.sleep(0.25)
            else:
                time.sleep(0.03)
    except KeyboardInterrupt:
        pass
    finally:
        bus.close()
        GPIO.cleanup(27)


if __name__ == "__main__":
    main()
