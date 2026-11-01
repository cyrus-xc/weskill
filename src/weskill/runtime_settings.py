"""Local, per-user native queue policy and request-journal retention."""
import json
import math
import os
from pathlib import Path
import tempfile
import time

DEFAULTS = {"cooldown_min_seconds": 1.0, "cooldown_max_seconds": 3.0,
            "requests_per_minute": 20, "log_retention_days": 7}


def budget_path():
    return Path(os.environ.get('XDG_STATE_HOME', Path.home()/'.local/state'))/'weskill/native-requests.sqlite3'


def validate(settings):
    settings={**DEFAULTS, **settings}
    for key in ('cooldown_min_seconds', 'cooldown_max_seconds'):
        value=settings[key]
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0:
            raise ValueError(f'{key} must be finite and nonnegative')
    if settings['cooldown_max_seconds']<settings['cooldown_min_seconds']:
        raise ValueError('Maximum cooldown must be at least the minimum')
    for key,minimum in (('requests_per_minute',0),('log_retention_days',1)):
        value=settings[key]
        if isinstance(value,bool) or not isinstance(value,int) or value<minimum:
            raise ValueError(f'{key} must be an integer >= {minimum}')
    return {key:settings[key] for key in DEFAULTS}


def read_settings(path=None):
    path=(Path(path) if path is not None else budget_path()).with_suffix('.settings.json')
    try:
        return validate(json.loads(path.read_text()))
    except FileNotFoundError:
        return dict(DEFAULTS)


def save_settings(settings, path=None):
    settings=validate(settings)
    path=(Path(path) if path is not None else budget_path()).with_suffix('.settings.json')
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    fd,name=tempfile.mkstemp(prefix=path.name+'.',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as stream:
            json.dump(settings,stream)
        os.replace(name,path)
    finally:
        Path(name).unlink(missing_ok=True)
    return settings


def cleanup_logs(state_dir, *, days=None, now=None):
    """Only per-request diagnostic JSON; action ledgers and all research are retained."""
    days=read_settings()['log_retention_days'] if days is None else days
    validate({'log_retention_days':days})
    cutoff=(time.time() if now is None else now)-days*86400
    removed=0
    for directory in (Path(state_dir),Path(state_dir)/'native'):
        for path in directory.glob('request-*.json'):
            try:
                if not path.is_symlink() and path.is_file() and path.stat().st_mtime<cutoff:
                    path.unlink()
                    removed+=1
            except FileNotFoundError:
                continue
    return {'request_logs':removed,'log_retention_days':days}
