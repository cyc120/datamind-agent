"""Keep full and filtered runs independent, including on concurrent publication."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import portalocker


def write_json(path, value):
    with NamedTemporaryFile('w', dir=path.parent, delete=False, encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    os.replace(stream.name, path)


def record_run(directory, summary):
    directory.mkdir(parents=True, exist_ok=True)
    full = summary['scope'] == 'full'
    names = ['latest_full' if full else 'latest_filtered']
    if full and summary['tests'] and summary['successful'] and summary['skipped'] == 0:
        names.append('last_passing_full')
    with portalocker.Lock(str(directory / '.regression.lock'), timeout=30):
        for name in names:
            path = directory / (name + '.json')
            if path.exists() and json.loads(path.read_text())['ran_at'] > summary['ran_at']:
                continue
            write_json(path, summary)
