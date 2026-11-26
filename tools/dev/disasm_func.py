import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from xt import *
img=Image(os.environ.get('RADAR_APP', 'app441.bin')); starts=sorted(func_starts(img))
import bisect
a=int(sys.argv[1],16)
end=int(sys.argv[2],16) if len(sys.argv)>2 else starts[bisect.bisect_right(starts,a)]
for ins in disasm(img,a,end=end): print(fmt(img,ins))
