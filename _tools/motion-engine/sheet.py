import sys,glob,os
from PIL import Image
fs=sorted(glob.glob('stills/*.png'));out=sys.argv[1];C=3;w,h=640,360
im=Image.new('RGB',(C*w,((len(fs)+C-1)//C)*h),'white')
for i,f in enumerate(fs):
    a=Image.open(f).convert('RGB').resize((w,h));im.paste(a,((i%C)*w,(i//C)*h))
im.save(out);print(out,len(fs))
