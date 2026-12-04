"""Shared offline asset and parser cache paths (also used by the isolated formula runtime)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL_ENV = {'fastembed': 'DATAMIND_EMBED_CACHE', 'ocr_models': 'DATAMIND_OCR_MODEL_DIR',
             'formula_models': 'DATAMIND_FORMULA_MODEL_DIR'}


def cache_root():
    return Path(os.environ.get('DATAMIND_CACHE_ROOT') or ROOT / '.cache').absolute()


def model_dir(name):
    explicit = os.environ.get(MODEL_ENV[name])
    if explicit:
        return Path(explicit).absolute()
    root = cache_root()
    current, legacy = root / 'models' / name, root / name
    return legacy if not current.is_dir() and legacy.is_dir() else current


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('model', choices=MODEL_ENV)
    print(model_dir(parser.parse_args().model))
