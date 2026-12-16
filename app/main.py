from pathlib import Path
import json
from app import __version__


def diagnostics():
    return {'version': __version__, 'mode': 'simulation', 'heating_output_enabled': False, 'spi': [str(p) for p in Path('/dev').glob('spidev*')], 'i2c': [str(p) for p in Path('/dev').glob('i2c-*')]}


if __name__ == '__main__':
    print(json.dumps(diagnostics(), indent=2))
