#!/usr/bin/env python3
"""Measure where the time and tokens of an implement-spec-tickets run went, per ticket and stage.

Usage: python3 measure_run.py <RUN> [ticket ...] [--json out.json] [--transcripts <dir> ...]

Reads, per ticket, RUN/<ticket>/ (logs*/ pid, exit and log files, implement.json, verify*.json, copy.json,
rounds/rN.json, gate*.json, user-fix.json) and RUN/state.json, plus the Workflow agent transcripts
(~/.claude/projects/*/<session>/subagents/workflows/<run_id>/agent-*.jsonl). Agents are found by their
meta.json description "<ticket> <stage>", so earlier launches with other run ids count too; --transcripts adds
directories to search (a workflow run directory or any parent of one).

Each background job (bg.sh) is assigned to the stage whose agent started it (bg.sh call in the transcript); without
a transcript, to the agent running at the job's start; otherwise by name prefix (v- verify, rN-/reviewer-rN
review round N, g- gate, anything else implement), marked as a guess. A full suite is a test run of the AllTests scheme, or of the app scheme without -only-testing; a module's own
scheme does not count. Snapshot renders are jobs whose command runs `playbook-snapshots test` (without a known
command, jobs named *snap* with compare, record or test), timed pid file mtime to exit file mtime; scenario sweeps
are counted apart, and jobs of no known kind are shown as "other background jobs". Sleep counts the number written
after `sleep`, except in a for/while/until loop, where it counts the time from the Bash call to its result. Agents
whose time window lies more than 30 min outside the ticket folder's file activity belong to another run and are
dropped. Numbers that cannot be measured are printed as "n/a" (and null in JSON), never estimated.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import os
import re
import sys
from collections import defaultdict

STAGE_ORDER = ['implement', 'verify', 'copy-check', 'verify-fix', 'review-r1', 'review-r2', 'review-r3', 'user-fix',
               'gate', 'gate-2', 'gate-fix', 'unattributed']
JSON_STAGE = {'implement.json': 'implement', 'verify.json': 'verify', 'verify-fix.json': 'verify-fix',
              'copy.json': 'copy-check', 'gate.json': 'gate', 'gate-fix.json': 'gate-fix', 'user-fix.json': 'user-fix'}
IMAGE_EXT = ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.heic', '.tiff', '.bmp')
SLEEP_RE = re.compile(r'(?<![\w.-])sleep\s+(\d+(?:\.\d+)?)')
BG_RE = re.compile(r'bg\.sh\s+["\']?(\S+?)["\']?\s+--\s+([^\n;&|]*)')
LANE_RE = re.compile(r'^Verification lane: (\S+) on (\S+)', re.M)
LOOP_SLEEP_RE = re.compile(r'\b(?:for|while|until)\b.*?\bdo\b.*?(?<![\w.-])sleep\s', re.S)
RUN_SLACK_S = 30 * 60


def ts(s):
    return dt.datetime.fromisoformat(s.replace('Z', '+00:00')).timestamp()


def birth(path):
    st = os.stat(path)
    return getattr(st, 'st_birthtime', st.st_mtime)


def mins(sec):
    return None if sec is None else round(sec / 60, 1)


def stage_key(s):
    return (STAGE_ORDER.index(s) if s in STAGE_ORDER else len(STAGE_ORDER) - 1, s)


# ---------- transcripts ----------

def find_agents(ticket, run_ids, extra_dirs):
    """Return {agent jsonl path: (stage, run_id)} for every Workflow agent of this ticket."""
    roots = set()
    for rid in run_ids:
        roots.update(glob.glob(os.path.expanduser(f'~/.claude/projects/*/*/subagents/workflows/{rid}')))
    roots.update(glob.glob(os.path.expanduser('~/.claude/projects/*/*/subagents/workflows/*')))
    for d in extra_dirs:
        d = os.path.expanduser(d)
        roots.add(d)
        roots.update(os.path.dirname(p) for p in glob.glob(os.path.join(d, '**', 'agent-*.meta.json'), recursive=True))
    found = {}
    for root in roots:
        for meta in glob.glob(os.path.join(root, 'agent-*.meta.json')):
            try:
                desc = json.load(open(meta)).get('description', '')
            except (OSError, ValueError):
                continue
            if not desc.startswith(ticket + ' '):
                continue
            jsonl = meta[:-len('.meta.json')] + '.jsonl'
            if os.path.exists(jsonl):
                found[os.path.realpath(jsonl)] = (desc[len(ticket) + 1:].strip(), os.path.basename(root))
    return found


def read_agent(path):
    msgs = {}  # message id -> usage
    first = last = None
    bash = images = 0
    sleep_s = 0.0
    waits = 0
    looped = {}  # tool_use id -> (call time, written sleep seconds) for Bash calls with sleep in a loop
    looped_done = 0
    launches = []  # (timestamp, log dir, log name, command)
    with open(path) as fh:
        for line in fh:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            t = d.get('timestamp')
            if t and d.get('type') in ('user', 'assistant'):
                t = ts(t)
                first = t if first is None else min(first, t)
                last = t if last is None else max(last, t)
            if d.get('type') == 'user':
                content = (d.get('message') or {}).get('content')
                for b in content if isinstance(content, list) else []:
                    if isinstance(b, dict) and b.get('type') == 'tool_result' and b.get('tool_use_id') in looped:
                        t0, written = looped.pop(b['tool_use_id'])
                        if isinstance(t, float) and t0 is not None:
                            sleep_s += max(t - t0, 0.0)
                            looped_done += 1
                        else:
                            looped[b['tool_use_id']] = (t0, written)
                continue
            if d.get('type') != 'assistant':
                continue
            m = d.get('message') or {}
            mid = m.get('id')
            if mid:
                u = m.get('usage') or {}
                prev = msgs.get(mid) or {}
                msgs[mid] = {k: max(prev.get(k) or 0, u.get(k) or 0) for k in
                             ('output_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens', 'input_tokens')}
            for b in m.get('content') or []:
                if b.get('type') != 'tool_use':
                    continue
                inp = b.get('input') or {}
                if b.get('name') == 'Bash':
                    bash += 1
                    cmd = inp.get('command', '')
                    written = sum(float(x) for x in SLEEP_RE.findall(cmd))
                    if written and LOOP_SLEEP_RE.search(cmd) and b.get('id'):
                        looped[b['id']] = (t if isinstance(t, float) else None, written)
                    else:
                        sleep_s += written
                    waits += cmd.count('wait.sh')
                    for mm in BG_RE.finditer(cmd):
                        prefix = mm.group(1)
                        parent = os.path.basename(os.path.dirname(prefix))
                        launches.append((t if isinstance(t, float) else None,
                                         parent if parent.startswith('logs') else None,
                                         os.path.basename(prefix), mm.group(2)))
                elif b.get('name') == 'Read' and str(inp.get('file_path', '')).lower().endswith(IMAGE_EXT):
                    images += 1
    sleep_s += sum(w for _, w in looped.values())  # loop without a result: fall back to the written number
    return {
        'start': first, 'end': last, 'wall_s': (last - first) if first and last else None,
        'bash_calls': bash, 'image_reads': images, 'assistant_turns': len(msgs),
        'output_tokens': sum(u['output_tokens'] for u in msgs.values()),
        'cache_read_tokens': sum(u['cache_read_input_tokens'] for u in msgs.values()),
        'cache_creation_tokens': sum(u['cache_creation_input_tokens'] for u in msgs.values()),
        'input_tokens': sum(u['input_tokens'] for u in msgs.values()),
        'sleep_s': sleep_s, 'looped_sleep_calls': looped_done + len(looped), 'wait_polls': waits,
        'launches': launches,
    }


# ---------- logs ----------

def guess_stage(name):
    if name.startswith('v-'):
        return 'verify'
    if name.startswith('g-'):
        return 'gate'
    m = re.match(r'(?:reviewer-)?r(\d+)(?:-|$)', name)
    if m:
        return f'review-r{m.group(1)}'
    return 'implement'


def scan_jobs(tdir):
    """Background jobs (have a .pid) and plain files, per logs* directory."""
    jobs, files = [], []
    for ldir in sorted(glob.glob(os.path.join(tdir, 'logs*'))):
        if not os.path.isdir(ldir):
            continue
        dname = os.path.basename(ldir)
        names = set()
        for p in os.listdir(ldir):
            full = os.path.join(ldir, p)
            if p.endswith('.pid'):
                names.add(p[:-4])
            elif os.path.isfile(full):
                files.append((dname, p, birth(full), os.path.getmtime(full)))
        for n in sorted(names):
            pre = os.path.join(ldir, n)
            start = os.path.getmtime(pre + '.pid')
            end = os.path.getmtime(pre + '.exit') if os.path.exists(pre + '.exit') else None
            code = None
            if end is not None:
                try:
                    code = int(open(pre + '.exit').read().strip() or -1)
                except ValueError:
                    code = None
            state = 'done'
            if end is None:
                try:
                    pid = int(open(pre + '.pid').read().strip())
                    os.kill(pid, 0)
                    state = 'running'
                except (ValueError, OSError):
                    state = 'no exit file'
            lane = None
            if os.path.exists(pre + '.log'):
                with open(pre + '.log', errors='replace') as fh:
                    mm = LANE_RE.search(fh.read(20000))
                    lane = (mm.group(1), mm.group(2)) if mm else None
            jobs.append({'dir': dname, 'name': n, 'start': start, 'end': end, 'exit': code, 'state': state,
                         'lane': lane, 'stage': None, 'stage_source': None, 'command': None})
    return jobs, files


def classify(job):
    n = job['name'].lower()
    cmd = (job['command'] or '').lower()
    lane = job['lane']
    if job['command'] is not None:
        if re.search(r'playbook-snapshots\s+test\b', cmd):
            return 'snapshot-render'
        if re.search(r'playbook-snapshots\s+build\b', cmd):
            return 'build'
        if re.search(r'playbook-snapshots\s+sweep\b', cmd):
            return 'snapshot-sweep'
    elif 'snap' in n and 'build' not in n and any(k in n for k in ('compare', 'record', 'test')):
        return 'snapshot-render'
    if job['command'] is None and 'sweep' in n:
        return 'snapshot-sweep'
    if 'build' in n or (lane and lane[1].startswith('generic/')) or ('verify build' in cmd):
        return 'build'
    if lane or 'test' in n:
        return 'test'
    if 'reviewer' in n:
        return 'reviewer'
    return 'other'


def is_full_suite(job):
    """True, False or None (cannot tell)."""
    if job['kind'] != 'test':
        return False
    scheme = job['lane'][0] if job['lane'] else None
    if job['command'] is not None and scheme is None:
        mm = re.search(r'--scheme\s+(\S+)', job['command'])
        scheme = mm.group(1) if mm else None
    if scheme == 'AllTests':
        return True
    if scheme == 'DoseWise':  # the app scheme runs every test target unless narrowed
        return None if job['command'] is None else 'only-testing' not in job['command']
    if scheme:
        return False  # one module's scheme, not the full suite
    if re.search(r'all-?tests|test-all|full-suite', job['name'].lower()):
        return True
    return None


# ---------- per ticket ----------

def measure(run, ticket, state, extra_dirs):
    tdir = os.path.join(run, ticket)
    tstate = (state.get('tickets') or {}).get(ticket) or {}
    run_ids = [tstate['run_id']] if tstate.get('run_id') else []
    agents_found = find_agents(ticket, run_ids, extra_dirs)
    jobs, files = scan_jobs(tdir) if os.path.isdir(tdir) else ([], [])
    # the ticket folder's own file activity bounds this run; agents far outside it belong to another run
    folder_times = [x for j in jobs for x in (j['start'], j['end']) if x] + [x for f in files for x in f[2:4]]
    folder_times += [os.path.getmtime(f) for f in [os.path.join(tdir, n) for n in JSON_STAGE]
                     + glob.glob(os.path.join(tdir, 'rounds', 'r*.json')) if os.path.exists(f)]
    agents, other_run = [], []
    for path, (stage, rid) in agents_found.items():
        a = read_agent(path)
        a.update(stage=stage, run_id=rid, path=path)
        if folder_times and a['start'] and a['end'] and (a['end'] < min(folder_times) - RUN_SLACK_S
                                                          or a['start'] > max(folder_times) + RUN_SLACK_S):
            other_run.append(f"{stage} ({rid})")
            continue
        agents.append(a)
    agents.sort(key=lambda a: a['start'] or 0)

    # attribute jobs: transcript bg.sh launch, then agent time window, then name prefix
    for j in jobs:
        best = None
        for a in agents:
            for (t, ldir, name, cmd) in a['launches']:
                if name == j['name'] and ldir in (None, j['dir'], 'logs') and (t is None or t <= j['start'] + 5):
                    if best is None or (t or 0) > (best[0] or 0):
                        best = (t, a['stage'], cmd)
        if best:
            j['stage'], j['stage_source'], j['command'] = best[1], 'transcript', best[2].strip()
            continue
        win = [a for a in agents if a['start'] and a['start'] - 5 <= j['start'] <= (a['end'] or 0) + 5]
        if win:
            j['stage'], j['stage_source'] = win[-1]['stage'], 'time window'
        else:
            j['stage'], j['stage_source'] = guess_stage(j['name']), 'name guess'
    for j in jobs:
        j['kind'] = classify(j)
        j['full_suite'] = is_full_suite(j)
        j['duration_s'] = (j['end'] - j['start']) if j['end'] else None

    # file activity per stage
    activity = defaultdict(list)
    for j in jobs:
        activity[j['stage']].append(j['start'])
        if j['end']:
            activity[j['stage']].append(j['end'])
    for (dname, p, b, m) in files:
        if p.endswith(('.pid', '.exit')):
            continue
        base = p[:-4] if p.endswith('.log') else p
        owner = next((j for j in jobs if j['dir'] == dname and j['name'] == base), None)
        if owner:
            activity[owner['stage']].append(m)
            continue
        st = None
        win = [a for a in agents if a['start'] and a['start'] - 5 <= b <= (a['end'] or 0) + 5]
        st = win[-1]['stage'] if win else guess_stage(base)
        activity[st].extend([b, m])
    for fname, st in JSON_STAGE.items():
        f = os.path.join(tdir, fname)
        if os.path.exists(f):
            activity[st].append(os.path.getmtime(f))
    for f in glob.glob(os.path.join(tdir, 'rounds', 'r*.json')):
        mm = re.match(r'r(\d+)\.json$', os.path.basename(f))
        if mm:
            activity[f'review-r{mm.group(1)}'].append(os.path.getmtime(f))

    stages = {}
    names = set(activity) | {a['stage'] for a in agents}
    for s in sorted(names, key=stage_key):
        ag = [a for a in agents if a['stage'] == s]
        sj = [j for j in jobs if j['stage'] == s]
        act = activity.get(s, [])
        snaps = [j for j in sj if j['kind'] == 'snapshot-render']
        sweeps = [j for j in sj if j['kind'] == 'snapshot-sweep']
        builds = [j for j in sj if j['kind'] == 'build']
        tests = [j for j in sj if j['kind'] == 'test']
        others = [j for j in sj if j['kind'] == 'other']
        full = [j for j in tests if j['full_suite'] is True]
        unknown_full = [j for j in tests if j['full_suite'] is None]

        def tsum(key):
            return sum(a[key] for a in ag) if ag else None

        def dsum(js):
            return sum(j['duration_s'] for j in js if j['duration_s'] is not None)

        stages[s] = {
            'agents': len(ag),
            'run_ids': sorted({a['run_id'] for a in ag}),
            'wall_transcript_s': sum(a['wall_s'] for a in ag if a['wall_s']) if ag else None,
            'wall_files_s': (max(act) - min(act)) if len(act) >= 2 else None,
            'files_first': min(act) if act else None, 'files_last': max(act) if act else None,
            'snapshot_renders': len(snaps), 'snapshot_render_s': dsum(snaps),
            'snapshot_renders_open': len([j for j in snaps if j['duration_s'] is None]),
            'snapshot_sweeps': len(sweeps), 'snapshot_sweep_s': dsum(sweeps),
            'builds': len(builds), 'build_s': dsum(builds),
            'snapshot_builds': len([j for j in builds if 'snap' in j['name']
                                    or 'playbook-snapshots' in (j['command'] or '')]),
            'tests': len(tests), 'test_s': dsum(tests),
            'other_jobs': len(others), 'other_s': dsum(others),
            'full_suites': len(full), 'full_suites_unknown': len(unknown_full),
            'sleep_s': tsum('sleep_s'), 'looped_sleep_calls': tsum('looped_sleep_calls'), 'wait_polls': tsum('wait_polls'), 'bash_calls': tsum('bash_calls'),
            'image_reads': tsum('image_reads'), 'assistant_turns': tsum('assistant_turns'),
            'output_tokens': tsum('output_tokens'), 'cache_read_tokens': tsum('cache_read_tokens'),
            'cache_creation_tokens': tsum('cache_creation_tokens'),
            'jobs_attributed_by': dict(sorted({src: len([j for j in sj if j['stage_source'] == src])
                                               for src in {j['stage_source'] for j in sj}}.items())),
        }
    file_act = [x for v in activity.values() for x in v]
    all_act = file_act + [a[k] for a in agents for k in ('start', 'end') if a[k]]
    caveats = []
    if other_run:
        caveats.append(f'{len(other_run)} agent(s) dropped as another run (more than {RUN_SLACK_S // 60} min outside '
                       'this folder\'s file activity): ' + ', '.join(other_run[:8]) + (' ...' if len(other_run) > 8 else ''))
    if not agents:
        caveats.append('transcript not found: agent columns are n/a and jobs are assigned to stages by name prefix')
    guessed = [j['name'] for j in jobs if j['stage_source'] == 'name guess']
    if agents and guessed:
        caveats.append(f'{len(guessed)} job(s) assigned by name prefix (no transcript launch or window): '
                       + ', '.join(guessed[:8]) + (' ...' if len(guessed) > 8 else ''))
    open_jobs = [f"{j['dir']}/{j['name']} ({j['state']})" for j in jobs if j['duration_s'] is None]
    if open_jobs:
        caveats.append('jobs without an exit time, left out of minutes: ' + ', '.join(open_jobs))
    if any(s['full_suites_unknown'] for s in stages.values()):
        caveats.append('some test runs could not be told apart as full suite or focused (no command, no lane)')
    if tstate.get('status') not in (None, 'committed'):
        caveats.append(f"ticket status is {tstate.get('status')!r}: numbers are partial")
    for s in stages:
        if stages[s]['agents'] > 1:
            caveats.append(f"stage {s}: {stages[s]['agents']} agent launches; agent wall is their sum, file wall "
                           "spans first to last activity including any pause between them")
        if s not in {a['stage'] for a in agents} and agents:
            caveats.append(f'stage {s}: file activity only, no agent transcript')
    return {
        'ticket': ticket, 'status': tstate.get('status'), 'run_id': tstate.get('run_id'),
        'wall_span_s': (max(all_act) - min(all_act)) if len(all_act) >= 2 else None,
        'wall_files_s': (max(file_act) - min(file_act)) if len(file_act) >= 2 else None,
        'agents': [{k: a[k] for k in a if k != 'launches'} | {'bg_launches': len(a['launches'])} for a in agents],
        'stages': stages,
        'jobs': [{k: j[k] for k in ('dir', 'name', 'stage', 'stage_source', 'kind', 'full_suite', 'start', 'end',
                                    'duration_s', 'exit', 'state', 'lane', 'command')} for j in jobs],
        'caveats': caveats,
    }


# ---------- output ----------

def fmt(v, kind='n'):
    if v is None:
        return 'n/a'
    if kind == 'min':
        return f'{v / 60:.1f}'
    if kind == 'k':
        return f'{v / 1000:.1f}k' if v < 1e6 else f'{v / 1e6:.2f}M'
    if isinstance(v, float):
        return f'{v:.0f}'
    return str(v)


COLS = ['stage', 'agents', 'wall min (agent)', 'wall min (files)', 'snap renders', 'snap min', 'builds', 'build min',
        'full suites', 'sleep s', 'bash', 'images', 'turns', 'out tok', 'cache read']


def row(label, s):
    full = fmt(s['full_suites']) + (f"+{s['full_suites_unknown']}?" if s.get('full_suites_unknown') else '')
    snaps = fmt(s['snapshot_renders']) + (f" ({s['snapshot_renders_open']} open)" if s.get('snapshot_renders_open') else '')
    return [label, fmt(s['agents']), fmt(s['wall_transcript_s'], 'min'), fmt(s['wall_files_s'], 'min'), snaps,
            fmt(s['snapshot_render_s'], 'min'), fmt(s['builds']), fmt(s['build_s'], 'min'), full, fmt(s['sleep_s']),
            fmt(s['bash_calls']), fmt(s['image_reads']), fmt(s['assistant_turns']), fmt(s['output_tokens'], 'k'),
            fmt(s['cache_read_tokens'], 'k')]


def total(stages, wall_files=None):
    keys = ['agents', 'wall_transcript_s', 'snapshot_renders', 'snapshot_render_s', 'snapshot_renders_open', 'builds',
            'build_s', 'full_suites', 'full_suites_unknown', 'sleep_s', 'bash_calls', 'image_reads',
            'assistant_turns', 'output_tokens', 'cache_read_tokens', 'tests', 'test_s', 'wait_polls',
            'cache_creation_tokens', 'snapshot_sweeps', 'snapshot_sweep_s', 'other_jobs', 'other_s',
            'looped_sleep_calls']
    out = {}
    for k in keys:
        vals = [s.get(k) for s in stages]
        known = [v for v in vals if v is not None]
        out[k] = sum(known) if known else None
    out['wall_files_s'] = wall_files
    return out


def table(rows):
    lines = ['| ' + ' | '.join(COLS) + ' |', '|' + '|'.join('---' for _ in COLS) + '|']
    lines += ['| ' + ' | '.join(r) + ' |' for r in rows]
    return '\n'.join(lines)


def full_suites_outside_gate(stages):
    return sum(s['full_suites'] for k, s in stages.items() if k not in ('gate', 'gate-2'))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('run')
    ap.add_argument('tickets', nargs='*')
    ap.add_argument('--json', dest='json_out')
    ap.add_argument('--transcripts', nargs='+', default=[])
    a = ap.parse_args()
    run = os.path.abspath(os.path.expanduser(a.run))
    try:
        state = json.load(open(os.path.join(run, 'state.json')))
    except (OSError, ValueError) as e:
        print(f'warning: cannot read state.json ({e}); run ids unknown', file=sys.stderr)
        state = {}
    tickets = a.tickets or [t for t in (state.get('order') or sorted((state.get('tickets') or {})))
                            if os.path.isdir(os.path.join(run, t))]
    results = [measure(run, t, state, a.transcripts) for t in tickets]

    summary_rows = []
    for r in results:
        st = r['stages']
        tot = total(list(st.values()), r['wall_files_s'])
        r['total'] = tot
        r['full_suites_outside_gate'] = full_suites_outside_gate(st)
        print(f"\n## {r['ticket']} ({r['status'] or 'status n/a'}, run {r['run_id'] or 'n/a'})\n")
        rows = [row(k, s) for k, s in st.items()]
        rows.append(row('**total**', tot))
        print(table(rows))
        print(f"\nFull-suite runs outside the gate: {r['full_suites_outside_gate']}. "
              f"Wait polls: {fmt(tot['wait_polls'])}. Focused test runs: {fmt(tot['tests'])} "
              f"({fmt(tot['test_s'], 'min')} min). Snapshot sweeps (partial, by scenario): "
              f"{fmt(tot['snapshot_sweeps'])} ({fmt(tot['snapshot_sweep_s'], 'min')} min). Other background jobs: "
              f"{fmt(tot['other_jobs'])} ({fmt(tot['other_s'], 'min')} min). Sleep calls timed as loops: "
              f"{fmt(tot['looped_sleep_calls'])}. Total wall min (files+agents, first to last): "
              f"{fmt(r['wall_span_s'], 'min')}.")
        for c in r['caveats']:
            print(f'- caveat: {c}')
        summary_rows.append(row(r['ticket'], tot))
    if len(results) > 1:
        print('\n## Summary\n')
        grand = total([r['total'] for r in results],
                      sum(r['wall_files_s'] for r in results if r['wall_files_s']) or None)
        summary_rows.append(row('**all**', grand))
        print(table(summary_rows).replace('| stage |', '| ticket |', 1))
        print(f"\nFull-suite runs outside gates: {sum(r['full_suites_outside_gate'] for r in results)}. "
              "'wall min (files)' for a ticket is first to last file activity (agent times left out); agent walls "
              "add up per stage.")
    print("\nLegend: 'snap renders' = full snapshot compare/record/test jobs (pid to exit); '+N?' = test runs "
          "not classifiable; 'n/a' = not measurable from the available files.")
    if a.json_out:
        with open(a.json_out, 'w') as fh:
            json.dump({'run': run, 'tickets': results}, fh, indent=1, default=str)
        print(f'\nJSON: {a.json_out}')


if __name__ == '__main__':
    main()
