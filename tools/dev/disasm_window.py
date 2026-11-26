import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from xt import *
img=Image(os.environ.get('RADAR_APP', 'app441.bin'))
# disassemble window around target pc, synced from function start
fs=int(sys.argv[1],16); pc=int(sys.argv[2],16); before=int(sys.argv[3]); after=int(sys.argv[4])
ins=disasm(img,fs,end=pc+after*3+3)
idx=[i for i,x in enumerate(ins) if x[0]>=pc][0]
for x in ins[max(0,idx-before):idx+after]: print(fmt(img,x))
