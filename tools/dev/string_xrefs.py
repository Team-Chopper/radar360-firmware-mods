import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from xt import *
img=Image(os.environ.get('RADAR_APP', 'app441.bin'))
starts=sorted(func_starts(img))
print('segments:',[(hex(a),l) for a,l,f in img.segs]); print('func starts:',len(starts))
for s in ['active_screen','screen_cycle_seconds','weather_enabled','WEATHER','flight','display_lvgl_start()','app_settings_init()']:
    for va in find_string(img,s):
        refs=find_lit_refs(img,va)
        print(f'{s!r} @0x{va:x}:', [(hex(la),[ (hex(p), hex(containing_func(starts,p) or 0)) for p in pcs]) for la,pcs in refs])
