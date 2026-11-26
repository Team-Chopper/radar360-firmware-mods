import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from xt import *
img=Image(os.environ.get('RADAR_APP', 'app441.bin'))
starts=sorted(func_starts(img))
lo,hi=int(sys.argv[1],16),int(sys.argv[2],16)
import struct
for a,l,f in img.code_segs():
    for o in range(f + ((4-(a&3))&3), f+l-3, 4):
        v=struct.unpack('<I',img.d[o:o+4])[0]
        if lo<=v<hi:
            la=img.va(o)
            for la2,pcs in find_lit_refs(img,v):
                if la2!=la: continue
                print(f'lit 0x{la:x} = 0x{v:x}  used at', [f'{p:x}(f {containing_func(starts,p):x})' for p in pcs])
