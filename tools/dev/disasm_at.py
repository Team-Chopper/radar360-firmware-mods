import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from xt import *
img=Image(os.environ.get('RADAR_APP', 'app441.bin'))
a=int(sys.argv[1],16); n=int(sys.argv[2]) if len(sys.argv)>2 else 60
for ins in disasm(img,a,count=n): print(fmt(img,ins))
