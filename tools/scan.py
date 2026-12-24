"""scan.py k (0..3)   Draws a quarter of the track on the strict model: faults, worst time per picture (limit 33 ms). Run from the project folder."""
import sys; sys.path.insert(0,'tools')
from model import *; from assets32x import load; from PIL import Image
k=int(sys.argv[1]); p=load(); m=Model(); pal=np.load('build/pal.npy'); hit=[]; worst=0; nd=0
for n in range(k,128,4):
    for f in np.arange(0,1,.08):
        for lat in (-44,60):
            ok,c=m.picture(p,n,float(f),lat); worst=max(worst,c)
            w=m.dram[:11264].reshape(11,32,16,2).transpose(0,2,1,3).reshape(176,64); r=w[100:176,20:44]
            g=int(((r>>12==6)|(r>>8&15==6)|(r>>4&15==6)|(r&15==6)).sum())
            if g>3 or not ok: hit.append((g,n,round(float(f),2),lat)); 
            if g>3 and nd<4: nd+=1; Image.fromarray(m.image(pal)).save(f'build/hit{k}_{nd}.png')
print(k,'hits',len(hit),sorted(hit,reverse=True)[:8],'worst ms %.1f'%(worst/23e3),'bad',m.v('bad',C.c_uint32).value)
