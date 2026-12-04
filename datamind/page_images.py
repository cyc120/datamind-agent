"""Shared location for rendered document pages and their HTTP reader."""
import os
from pathlib import Path


def page_image_root():
    default = Path(__file__).resolve().parents[1] / 'data/object_store/page_images'
    return Path(os.environ.get('DATAMIND_PAGE_IMAGE_ROOT', default)).resolve()
