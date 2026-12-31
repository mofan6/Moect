"""Read-only annual summaries for the conversations authorized by the MCP server."""
from collections import Counter
from contextlib import closing
from time import monotonic
from types import SimpleNamespace

from . import annual, annual_group, annual_stats


def _public(value):
    """Drop internal identifiers used for desktop navigation and cap display labels."""
    if isinstance(value, dict):
        return {k: _public(v) for k, v in value.items() if k not in ('username', 'user', 'ua', 'ub')}
    if isinstance(value, list):
        return [_public(v) for v in value]
    return value[:80] if isinstance(value, str) else value


def _group(data, year, mode, phrases):
    events = Counter()
    for counts in data['timeline'].values():
        events.update(counts)
    result = dict(mode=mode, year=year, total=data['overview']['total'], display=data['group']['name'],
                  range=data['range'], eventTotals=dict(events), hasEvents=bool(events))
    if mode == 'timeline':
        # Daily totals cover the full year. Limit only the free-form rename log.
        result.update(timeline=data['timeline'], renames=data['renames'][-20:],
                      renamesTruncated=len(data['renames']) > 20)
    else:
        fields = ('group', 'overview', 'talkers', 'me', 'mix', 'hours', 'weekdays', 'months', 'words',
                  'bracketEmoji', 'awards', 'mentions', 'quotes', 'pairs', 'redPackets', 'topDays', 'newcomers')
        result.update((k, data[k]) for k in fields)
        if phrases:
            result.update(commonPhrases=data['commonPhrases'], repeats=data['repeats'])
    return result


def report(archive, sessions, mode, year, session_id=None, phrases=False):
    """Use the same UTC+8 stream and classifiers as the app, without rendering or saving."""
    kind, year = annual._selection(dict(mode='group' if mode == 'timeline' else mode, year=year))
    if type(phrases) is not bool:
        raise ValueError('短语选项必须为布尔值。')
    if kind != 'personal' and not session_id:
        raise ValueError('请指定一个群聊或私聊会话。')
    deadline = monotonic() + annual.READ_TIMEOUT

    def check():
        if monotonic() >= deadline:
            raise ValueError('年度报告读取超时，请缩小会话范围。')

    # Always pass a snapshot, including for an empty allowlist result:
    # a missing snapshot would make _sessions enumerate all conversations.
    names = {s['username']: annual_group._display(s.get('display'), s['username']) or '未命名会话'
             for s in sessions if session_id is None or s['username'] == session_id}
    eligible = annual._sessions(archive, SimpleNamespace(names=names), (), check)
    selected = [s for s in eligible if kind == 'personal' or
                (s['is_group'] if kind == 'group' else annual._private(s))]
    if session_id is not None and not selected:
        raise ValueError('当前会话不可用或与年报类型不符。')
    if kind == 'group':
        enabled = mode == 'group' and phrases
        data = annual_group.group_stats(archive, selected[0], year, annual._bounds(year), check, enabled)
        result = _group(data, year, mode, enabled)
    else:
        with closing(annual._streams(archive, selected, year, check)) as streams:
            result = annual_stats.build_report(year, streams, mode)
        if kind == 'pair':
            result.update(display=selected[0]['display'], partyOrder=['我', '对方'])
    result['timeZone'] = 'UTC+08:00'
    return _public(result)
