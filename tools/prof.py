"""Where the chip's time goes, by part of the program."""
import sys; sys.path.insert(0,'tools')
from model import *; from assets32x import load; import dsp
rom=sys.argv[1] if len(sys.argv)>1 else ROOT/'output/speedway_svp.md'
p=load(); m=Model(rom); _,S=dsp.build(); t=[]; pr=np.zeros(0x10000)
for n in range(0,128,4):
    ok,c=m.picture(p,n,.3); t.append(c/23e3); pr+=m.prof
print('ms mean %.1f max %.1f'%(np.mean(t),max(t)),'ms sum prof %.1f'%(pr.sum()/23e3/len(t)))
ks=sorted([(v,k) for k,v in S.items() if isinstance(v,int) and v>=0x400 and k[0]!='_']); out=[]
ins=sorted([(S[k],k) for k in ('vloop','nextpoly','spans','row0','row1','rowt','TBLOCK','rtone','FILLEND') if k in S])
for (a,k),(b,_) in zip([(0,'swapped')]+ins+ks,ins+ks+[(0x10000,'')]):
    x=pr[a:b].sum()/23e3/len(t)
    if x>.15: out.append('%s %.2f'%(k,x))
print(' | '.join(out))
