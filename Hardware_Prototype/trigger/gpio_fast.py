"""Board side: read the debug count as fast as possible for a moment and show how it moves."""
import mmap, os, struct, time
fd = os.open('/dev/mem', os.O_RDONLY | os.O_SYNC)
m = mmap.mmap(fd, 4096, mmap.MAP_SHARED, mmap.PROT_READ, offset=0xE000A000)
v = []; t0 = time.time()
for _ in range(4000): v.append(struct.unpack('<I', m[0x6C:0x70])[0])
dt = time.time() - t0
c = [(x >> 23) & 0x1FF for x in v]
d = [(b - a) % 512 for a, b in zip(c, c[1:])]
print('4000 reads in %.3f s; count first 40: %s' % (dt, c[:40]))
print('increments: total %d -> %.0f /s; max single step %d; distinct steps %s' % (sum(d), sum(d) / dt, max(d), sorted(set(d))[:12]))
print('dirs out: bank3 DIRM %08x OEN %08x  DATA_3 (out) %08x' % (struct.unpack('<I', m[0x2C4:0x2C8])[0], struct.unpack('<I', m[0x2C8:0x2CC])[0], struct.unpack('<I', m[0x4C:0x50])[0]))
