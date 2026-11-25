"""Separate maintained diagnostic code from immutable preparation evidence."""
import os
from pathlib import Path

CODE = Path(__file__).resolve().parent
REPO = CODE.parents[1]


def preparation():
    value = os.environ.get('HEAT_MINMAX_PREPARATION')
    if not value:
        raise RuntimeError('Use launch.sh with an explicitly sealed preparation')
    path = Path(value)
    if not path.is_absolute() or path.resolve() != path or not path.is_dir():
        raise RuntimeError('Preparation must be an existing physical absolute directory')
    return path
