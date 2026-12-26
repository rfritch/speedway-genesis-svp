"""Milliseconds of chip time per place (limit 33, less the other cars)."""
import sys; sys.path.insert(0,'tools')
from model import *; from assets32x import load
p=load(); m=Model(); t=[max(m.picture(p,n,f,lat)[1] for f in (.1,.45,.7) for lat in (-44,60))/23e3 for n in range(128)]
for a in range(0,128,16): print('%3d'%a,' '.join('%4.0f'%x for x in t[a:a+16]))
print('mean %.1f, over 26: %d places'%(np.mean(t),sum(x>26 for x in t)))
