"""Content-free connection diagnostics for the Linux desktop app."""
import json
import platform
from datetime import datetime
from pathlib import Path

from .version import VERSION


class ConnectionProblem(ValueError):
    def __init__(self, message, code, details=None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def file_version(path):
    # Linux WeChat has no Windows version resource; the key scanner does not
    # depend on package metadata, so diagnostics stay content-free and short.
    return ''


def environment(processes):
    return {'moect_version': VERSION, 'linux': platform.release(),
            'wechat_processes': len(processes)}


def write_report(service, directory, job_id=None):
    with service.lock:
        jobs = [task for task in service.config['tasks'] if not job_id or task['id'] == job_id][-20:]
        # Deliberately select fields. Exception strings, usernames, paths,
        # keys and message text never enter this report.
        entries = [{key: task[key] for key in ('kind', 'status', 'progress', 'stage', 'error_code', 'diagnostic', 'created_at')
                    if key in task} for task in jobs]
        allowed = {'moect_version', 'linux', 'wechat_processes', 'missing', 'resolved_databases',
                   'failed_databases', 'skipped_databases', 'denied_processes', 'database_count', 'media_databases_missing'}
        for entry in entries:
            if 'diagnostic' in entry:
                entry['diagnostic'] = {key: value for key, value in entry['diagnostic'].items() if key in allowed}
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory/('Moect-diagnostics-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.json')
    payload = {'application': 'Moect', 'version': VERSION, 'linux': platform.release(), 'tasks': entries}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    return {'path': str(path), 'count': len(entries)}
