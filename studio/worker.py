"""Single GPU worker, independent of browser and API request lifetimes."""
import argparse
import os
import signal
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from threading import Event, Thread

from dotenv import load_dotenv

from .store import Store


def start(root):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    with (root / 'worker.log').open('a', encoding='utf-8') as log:
        subprocess.Popen(
            [sys.executable, '-m', 'studio.worker', str(root)],
            cwd=Path(__file__).resolve().parents[1],
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )


def _touch_heartbeat(root: Path) -> None:
    try:
        (root / 'worker.heartbeat').write_text(datetime.now(timezone.utc).isoformat(), encoding='utf-8')
    except OSError:
        pass


def work(root, *, max_cycles: int | None = None, shutdown: Event | None = None):
    shutdown = shutdown or Event()
    store = Store(root)
    lock = (store.root / 'worker.lock').open('a+b')
    lock.seek(0)
    lock.write(b'0')
    lock.flush()
    lock.seek(0)
    try:
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        return
    # Holding the OS lock proves no other studio worker can own these jobs.
    # Recover interrupted jobs while preserving any persistent cancellation requests (SF-005, AUD-SF-002).
    store.recover_interrupted_jobs()
    from .pipeline import execute
    from .providers import JobCancelled, ResourceWait
    cycles = 0
    heartbeat_done = Event()

    def heartbeat():
        while not heartbeat_done.wait(5):
            _touch_heartbeat(store.root)

    _touch_heartbeat(store.root)
    monitor = Thread(target=heartbeat, daemon=True)
    monitor.start()
    try:
        while not shutdown.is_set() and (max_cycles is None or cycles < max_cycles):
            cycles += 1
            job = store.claim()
            if job is None:
                if max_cycles is not None:
                    break
                shutdown.wait(2)
                continue
            try:
                result = execute(store, job)
                effective = store.finish(job['id'], 'completed', result)
                if effective == 'cancelled':
                    store.event(job['id'], 'Üretim iptal edildi.')
                elif effective == 'completed':
                    store.event(job['id'], 'Tamamlandı.')
            except JobCancelled:
                effective = store.finish(
                    job['id'],
                    'cancelled',
                    error='Kullanıcı tarafından iptal edildi.',
                    error_code='CANCELLED',
                )
                if effective == 'cancelled':
                    store.event(job['id'], 'Üretim iptal edildi.')
            except ResourceWait as error:
                attempt = int(job.get('attempt') or 1)
                delay = min(180, 20 * (2 ** max(0, attempt - 1)))
                next_status = store.requeue_for_retry(
                    job['id'],
                    'waiting_resource',
                    str(error),
                    error.code,
                    delay_seconds=delay,
                )
                if next_status == 'cancelled':
                    store.event(job['id'], 'Üretim iptal edildi.')
                elif next_status == 'failed':
                    store.event(job['id'], f'Kaynak bekleme sınırı aşıldı: {error}')
                elif next_status in {'waiting_resource', 'retry_wait'}:
                    store.event(job['id'], f'{error} ({delay} sn sonra yeniden denenecek)')
            except Exception as error:
                effective = store.finish(
                    job['id'],
                    'failed',
                    error=str(error)[-4000:],
                    error_code=getattr(error, 'code', type(error).__name__),
                )
                if effective == 'cancelled':
                    store.event(job['id'], 'Üretim iptal edildi.')
                elif effective == 'failed':
                    store.event(job['id'], str(error)[-2000:])
    finally:
        heartbeat_done.set()
        monitor.join()
        lock.close()


if __name__ == '__main__':
    load_dotenv(Path(__file__).resolve().parents[1] / '.env')
    parser = argparse.ArgumentParser()
    parser.add_argument('root', type=Path)
    parser.add_argument('--once', action='store_true', help='Process at most one job then exit cleanly.')
    args = parser.parse_args()
    stop = Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    work(args.root, max_cycles=1 if args.once else None, shutdown=stop)
