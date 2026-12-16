"""Recount a completed orthogonal tag test directly against the synthesized RTL."""
import re, json, sys, binascii
from collections import Counter
from pathlib import Path
rtl=(Path(__file__).resolve().parent.parent/'tag'/('xlwords' if '--words' in sys.argv else 'xlbank')/'portscan.v').read_text()
rom={int(k):int(w,16) for k,w in re.findall(r"5'd(\d+): msg=48'h([0-9a-f]{12})",rtl)}
assert len(rom)==28
msgs=Counter()
source=Counter()
index=Counter()
errors=bits=frames=valid=complete=0
for line in Path(sys.argv[1]).read_text().splitlines():
    r=json.loads(line)
    if not (r['ok'] and r['rho']>=.9 and r['fit']>=10 and max(r['excess'])<25):continue
    j=r['tag_bank']
    assert min(range(4),key=r['pilot_cost'].__getitem__)==j
    data=[bytes.fromhex(w) for w in r['raw']]
    assert len(data)==7
    e=sum((rom[8*j+b]^int.from_bytes(w,'big')).bit_count() for b,w in enumerate(data))
    check=[binascii.crc_hqx(w[:4],65535)==int.from_bytes(w[4:],'big') for w in data]
    assert check==r["crc"] and e==r['errors']
    errors+=e
    bits+=336
    valid+=sum(check)
    complete+=int(all(check))
    frames+=1
    msgs[b''.join(w[:4] for w in data).decode('ascii','replace')]+=1
    source[r["variant"]]+=1
    index[j]+=1
print('Wi-Fi',source,'tag',index)
print('actual messages',msgs.most_common(5))
print('frames',frames,'complete',complete,'bits',bits,'errors',errors,'valid blocks',valid,'of',7*frames)
if frames:print('verified coded kb/s',valid*48/(frames*7*0.256))
assert len(index)==4 and len(source)==4
