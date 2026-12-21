"""Fill attachment gaps during the existing history check."""
import json
from contextlib import closing, contextmanager

from .incremental_source import CHANGED
from .paths import is_link
from .streaming import write_payload

INVALID = '旧归档的消息分片或数据文件不完整，请使用原始归档。'
UNAVAILABLE = '待补的本地附件已变化，请重新核对后再更新。'
FAILURES = ('missing', 'encrypted', 'corrupt', 'unsupported')


def gap(message):
    return (message.get('kind') in ('image','emoji','voice','video','file')
            and message.get('resource_status') in FAILURES
            and not any(r.get('role')=='main' and r.get('status')=='available'
                        for r in message.get('resources', ())))


def read_chunk(path, chunk):
    """Read one bounded chunk as JSON. Never run the viewer's JavaScript."""
    file = path.parent/chunk['file']
    try:
        if (is_link(file) or is_link(file.parent) or file.resolve()!=file
                or file.stat().st_size > 64 * 1024**2):
            raise ValueError(INVALID)
        text = file.read_text(encoding='utf-8-sig').strip()
        if not text.startswith('window.__wxChunk=[') or not text.endswith('];'):
            raise ValueError(INVALID)
        rows = json.loads(text[len('window.__wxChunk='):-1])
        if not isinstance(rows, list) or not 0 < len(rows) == chunk['count'] <= 500:
            raise ValueError(INVALID)
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get('resources', []), list):
                raise ValueError(INVALID)
            for resource in row.get('resources', ()):
                if (not isinstance(resource, dict) or not isinstance(resource.get('path'), str)
                        or resource.get('status') not in ('available', *FAILURES)):
                    raise ValueError(INVALID)
        return rows
    except (OSError, ValueError, TypeError, RecursionError):
        raise ValueError(INVALID) from None


def may_have_gaps(view):
    if 'gaps' in view:
        return view['gaps']
    old = any(view['resource_summary'].get(k) for k in FAILURES)
    return any(chunk.get('gaps', old) for chunk in view['chunks'])


def _replace(row, found, prefix, summary):
    # Each old attachment was counted separately. A missing main is counted
    # once more, including when the old message already displayed a thumbnail.
    statuses = [r['status'] for r in row.get('resources', ())]
    if row.pop('resource_status') == 'missing':
        statuses.append('missing')
    for status in statuses:
        if not summary.get(status):
            raise ValueError(INVALID)
        summary[status] -= 1
    row.pop('resource_notice', None)
    if found.get('resource_notice'):
        row['resource_notice'] = found['resource_notice']
    row['resources'] = found['resources']
    for resource in row['resources']:
        resource['path'] = prefix + resource['path']


@contextmanager
def watch_history(source, path, view, store, *, expected=None, prefix='', progress=None, patches=None):
    """Join ordered gaps to source rows. Hold one chunk, never a full conversation."""
    planned = {}
    session = view['session']
    applying = expected is not None
    selected = {number for number, _ in expected} if applying else None

    def gaps():
        if path.suffix in ('.json', '.jsonl'):
            from .json_records import iter_records
            with closing(iter_records(path, view['count'], store.cancel)) as history:
                for offset, row in enumerate(history):
                    if gap(row) and (not applying or (0, offset) in expected):
                        yield (0, offset), row
                        if applying:
                            patches[offset] = {k:row[k] for k in ('resources', 'resource_notice') if k in row}
            return
        for number, chunk in enumerate(view['chunks']):
            if not chunk.get('gaps', True) or (applying and number not in selected):
                continue
            store.cancel()
            rows = read_chunk(path, chunk)
            for offset, row in enumerate(rows):
                if gap(row) and (not applying or (number, offset) in expected):
                    yield (number, offset), row
            if applying:
                # A distinct name range from the new six-digit chunks. Old files
                # remain intact until (and after) publication of the new viewer.
                filename = f'c{number:012d}.js'
                content = json.dumps(rows, ensure_ascii=False).encode()
                write_payload(store.out/filename, b'window.__wxChunk=' + content + b';')
                view['chunks'][number] = dict(chunk, file=prefix+filename, gaps=any(map(gap, rows)))

    def observe(item):
        nonlocal current
        key, raw, names = item
        position, saved = current
        if (key[1], raw['local_id']) != (saved.get('shard'), saved.get('local_id')):
            return
        message = store.data.message_fields(raw, names, session, key[1])
        if any(message[k] != saved.get(k) for k in ('session','server_id','create_time','kind','sender_wxid')):
            raise ValueError(CHANGED)
        found = store.enrich(message, repair=True)
        if found:
            main = found['resources'][0]
            planned[position] = (main['path'], main.get('size'), found.get('_media_stamp'))
        if applying:
            if not found or planned[position] != expected[position]:
                raise ValueError(UNAVAILABLE)
            _replace(saved, found, prefix, view['resource_summary'])
            if progress:
                progress(len(planned))
        current = next(pending, None)
        if current is None:
            source.observe = None

    with closing(gaps()) as pending:
        current = next(pending, None)
        source.observe = observe if current else None
        try:
            yield planned
            if current or (applying and len(planned)!=len(expected)):
                raise ValueError(CHANGED)
        finally:
            source.observe = None
