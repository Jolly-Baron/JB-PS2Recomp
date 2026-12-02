# lowopt_decide.py — read a failed ninja log, step compiler-crashing units down.
# Mirror of the inline heredoc in scripts/build_units.sh L22-90.
# exit 0: something changed, build again. exit 1: nothing left to try.
# exit 2: no compiler crash in the log.
import os, re, sys
log_path, list_path = sys.argv[1], sys.argv[2]
crash = re.compile(r'frontend command failed|PLEASE submit a bug report|^Stack dump:|LLVM ERROR|error in backend|unable to execute command|Exception Code:')
lines = open(log_path, errors='replace').read().splitlines()
blocks, cur = [], None
for line in lines:
    if line.startswith('FAILED:'):
        cur = (line, [])
        blocks.append(cur)
    elif re.match(r'\[\d+/\d+\] ', line) or line.startswith('ninja:'):
        cur = None
    elif cur is not None:
        cur[1].append(line)
crashed = []   # (file name, did the failed command have -mavx2)
for head, body in blocks:
    if not any(crash.search(l) for l in body):
        continue
    m = re.search(r'(\S+\.(?:o|obj))(?:\s|$)', head)
    if not m or 'ps2game.dir' not in m.group(1):
        continue   # only generated sources: the cmake side knows no others
    name = re.sub(r'\.(?:o|obj)$', '', m.group(1).replace('\\', '/').rsplit('/', 1)[-1])
    avx2 = any('-mavx2' in l.split() for l in body[:4])
    if name not in [c[0] for c in crashed]:
        crashed.append((name, avx2))
if not crashed:
    sys.exit(2)
entries, retried, others = {}, set(), []
if os.path.exists(list_path):
    for line in open(list_path, errors='replace').read().splitlines():
        parts = line.split(None, 1)
        if line.startswith('# retried '):
            retried.add(line[len('# retried '):].strip())
        elif len(parts) == 2 and not line.startswith('#'):
            entries[parts[0]] = parts[1].strip()
        elif line.strip():
            others.append(line)
changed = False
for name, avx2 in crashed:
    flags = entries.get(name, '')
    if not flags and name not in retried:
        retried.add(name)
        print('[port] %s crashed the compiler; trying it once more' % name)
        changed = True
        continue
    if not flags:
        nxt = '-O1'
    elif '-mno-avx2' in flags:
        nxt = None
    elif '-O0' in flags:
        nxt = '-O0 -mno-avx2' if avx2 else None
    else:
        nxt = '-O0'
    if nxt is None:
        print('[port] %s crashes the compiler even at its lowest setting (%s)' % (name, flags or 'normal flags'))
        continue
    entries[name] = nxt
    print('[port] %s crashed the compiler; building it with %s (the rest of the game is built as before)' % (name, nxt))
    changed = True
if changed:
    with open(list_path, 'w', newline='\n') as out:
        for line in others:
            out.write(line + '\n')
        for name in sorted(retried):
            out.write('# retried %s\n' % name)
        for name in sorted(entries):
            out.write('%s %s\n' % (name, entries[name]))
sys.exit(0 if changed else 1)