"""Publish the most recent full result and passing full baseline together."""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.regression_records import write_json

ARCHIVE = ROOT / 'data/evaluation/regression_status.json'


def status_line(run):
    dirty = {True: '有改动', False: '干净', None: '未记录'}[run['dirty']]
    skipped = run['skipped'] if run['skipped'] is not None else '未记录'
    return (f"执行 {run['tests']}，失败 {run['failures']}，错误 {run['errors']}，跳过 {skipped}"
            f"；提交 `{run['commit']}`，工作树{dirty}")


def synchronise(check):
    from datamind.api import app
    archived = json.loads(ARCHIVE.read_text())
    selected = dict(archived)
    for name in archived:
        path = ROOT / 'reports' / (name + '.json')
        if path.exists():
            run = json.loads(path.read_text())
            if (run['scope'] != 'full' or not run['metadata_isolated'] or run['source_database_modified']
                    or (name == 'last_passing_full' and (not run['successful'] or run['skipped']))):
                raise ValueError(f'Invalid full run in {path}')
            if run['ran_at'] >= archived[name]['ran_at']:
                selected[name] = run
    rows = {'代码 API': f'**{app.version}**',
            '最近全量回归': status_line(selected['latest_full']),
            '最近通过的全量基线': status_line(selected['last_passing_full'])}
    changes = {}
    for path in (ROOT/'README.md', ROOT/'PROGRESS.md'):
        original = text = path.read_text()
        for title, value in rows.items():
            text, count = re.subn(r'^\| ' + title + r' \|.*$', f'| {title} | {value} |', text, flags=re.M)
            if count != 1:
                raise ValueError(f'{path}: expected one {title} row')
        if original != text:
            changes[path] = text
    if check:
        return int(bool(changes or selected != archived))
    if selected != archived:
        write_json(ARCHIVE, selected)
    for path, text in changes.items():
        path.write_text(text)
    return 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    raise SystemExit(synchronise(parser.parse_args().check))
