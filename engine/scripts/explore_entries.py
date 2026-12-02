# explore_entries.py — merge exploring misses into entries.txt, print how many new.
# Mirror of the inline heredoc in scripts/port.sh L243-257. Tokens are
# "name:hexaddr"; the address is re-normalized to %x so 0x-prefixed and bare
# forms compare equal. Appends only what is not already known.
import os, sys
sys.stdout.reconfigure(newline='\n')
entries, misses = sys.argv[1], sys.argv[2]
def token(t):
    name, _, at = t.rpartition(':')
    return (name + ':' if name else '') + '%x' % int(at, 16)
known = {token(t) for t in open(entries, encoding='utf-8', errors='replace').read().split()}
found = [token(t) for t in open(misses, encoding='utf-8', errors='replace').read().split()] if os.path.exists(misses) else []
new = sorted({t for t in found if t not in known})
with open(entries, 'a', encoding='utf-8', newline='\n') as out:
    for t in new:
        out.write(t + '\n')
print(len(new))