"""Content-free Linux export diagnostics."""
import json
import platform
from datetime import datetime
from pathlib import Path

from .version import VERSION


def write_report(service, directory, job_id=None):
    with service.lock:
        jobs = [task for task in service.config['tasks'] if not job_id or task['id'] == job_id][-20:]
        # Deliberately select fields. Exception strings, usernames, paths,
        # keys and message text never enter this report.
        entries = [{key: task[key] for key in ('kind', 'status', 'progress', 'stage', 'error_code', 'created_at')
                    if key in task} for task in jobs]
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory/('Moect-diagnostics-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.json')
    system = {'linux': platform.release()}
    payload = {'application': 'Moect', 'version': VERSION, **system, 'tasks': entries}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    return {'path': str(path), 'count': len(entries)}
