"""Start the local API and its workers, optionally supervising them in the foreground."""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import urllib.request

import portalocker

ROOT = Path(__file__).resolve().parents[1]


def ready(host):
    address = {'0.0.0.0': '127.0.0.1', '::': '::1'}.get(host, host)
    if ':' in address:
        address = f'[{address}]'
    try:
        local = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with local.open(f'http://{address}:8000/health', timeout=1) as response:
            return json.load(response).get('agent') in ('sql-only', 'sql+rag')
    except (OSError, ValueError):
        return False


def live_worker(path, module):
    try:
        pid = int(path.read_text().strip())
        if pid <= 0:
            return False
        if os.name == 'nt':
            command = ['powershell', '-NoProfile', '-Command',
                       f'(Get-CimInstance Win32_Process -Filter "ProcessId={pid}").CommandLine']
        else:
            command = ['ps', '-p', str(pid), '-o', 'command=']
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        return result.returncode == 0 and module in result.stdout
    except (OSError, ValueError):
        return False


def spawn(directory, name, args, owned):
    options = ({'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW} if os.name == 'nt'
               else {'start_new_session': True})
    with (directory / f'{name}.log').open('ab') as log:
        child = subprocess.Popen([sys.executable, *args], cwd=ROOT, stdin=subprocess.DEVNULL,
                                 stdout=log, stderr=subprocess.STDOUT, **options)
    owned[name] = child
    (directory / f'{name}.pid').write_text(str(child.pid))
    print(f'{name} PID {child.pid}，日志 {directory / (name + ".log")}', flush=True)
    return child


def ensure_services(directory, args, owned):
    if not ready(args.host):
        api = spawn(directory, 'server', ['-m', 'uvicorn', 'datamind.api:app', '--host',
                    args.host, '--port', '8000', '--no-proxy-headers'], owned)
        for _ in range(120):
            if api.poll() is not None:
                raise RuntimeError('API 启动失败，请查看 server.log')
            if ready(args.host):
                break
            time.sleep(.25)
        else:
            raise RuntimeError('API 就绪超时，请查看 server.log')

    workers = {}
    if not args.no_upload_worker:
        workers['upload_worker'] = ['-m', 'ingestion.upload_worker', '--watch', '--interval',
                                    os.getenv('DATAMIND_UPLOAD_WORKER_INTERVAL', '2')]
    if not args.no_wiki_worker:
        try:
            loopback = ipaddress.ip_address(args.host).is_loopback
        except ValueError:
            loopback = args.host == 'localhost'
        demo = loopback and not os.getenv('DATAMIND_WIKI_WORKER_SESSION')
        workers['wiki_build_worker'] = ['scripts/wiki_build_worker.py', '--watch',
                                        '--demo-identity' if demo else '--no-demo-identity',
                                        '--interval', os.getenv('DATAMIND_WIKI_WORKER_INTERVAL', '2')]
    for name, argv in workers.items():
        module = argv[1] if argv[0] == '-m' else argv[0]
        if not live_worker(directory / f'{name}.pid', module):
            spawn(directory, name, argv, owned)
    if owned:
        time.sleep(1)
    for name, child in owned.items():
        if child.poll() is not None:
            raise RuntimeError(f'{name} 退出，请查看 {name}.log')


def stop_owned(directory, owned):
    for name, child in owned.items():
        if child.poll() is None:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/PID', str(child.pid), '/T', '/F'], capture_output=True)
            else:
                child.terminate()
        try:
            child.wait(timeout=65)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        path = directory / f'{name}.pid'
        if path.exists() and path.read_text().strip() == str(child.pid):
            path.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--foreground', action='store_true')
    parser.add_argument('--no-upload-worker', action='store_true')
    parser.add_argument('--no-wiki-worker', action='store_true')
    parser.add_argument('--host', default='127.0.0.1')
    args = parser.parse_args()
    directory = ROOT / '.cache/api'
    directory.mkdir(parents=True, exist_ok=True)
    owned = {}

    def interrupted(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupted)
    try:
        with portalocker.Lock(str(directory/'startup.lock'), timeout=45):
            ensure_services(directory, args, owned)
        print('DataMind Agent 已就绪 http://127.0.0.1:8000/', flush=True)
        if args.foreground:
            while owned:
                for name, child in owned.items():
                    if child.poll() is not None:
                        raise RuntimeError(f'{name} 已退出，请查看 {name}.log')
                time.sleep(.5)
    except KeyboardInterrupt:
        stop_owned(directory, owned)
    except BaseException:
        stop_owned(directory, owned)
        raise


if __name__ == '__main__':
    main()
