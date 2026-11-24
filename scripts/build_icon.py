from PIL import Image, ImageDraw, ImageFont
from pathlib import Path
Path('assets/icons').mkdir(parents=True, exist_ok=True)
size=512
img=Image.new('RGBA',(size,size),(0,0,0,0))
d=ImageDraw.Draw(img)
# rounded square with subtle gradient
for y in range(size):
    t=y/(size-1)
    r=int(10+18*t); g=int(85+45*t); b=int(220+25*t)
    d.line([(0,y),(size,y)], fill=(r,g,b,255))
mask=Image.new('L',(size,size),0); md=ImageDraw.Draw(mask); md.rounded_rectangle([0,0,size-1,size-1],radius=112,fill=255)
base=Image.new('RGBA',(size,size),(0,0,0,0)); base.paste(img,(0,0),mask)
d=ImageDraw.Draw(base)
try:
    font=ImageFont.truetype('C:/Windows/Fonts/segoeuib.ttf', 300)
except Exception:
    font=ImageFont.load_default()
# Cyrillic Р
text='Р'
bbox=d.textbbox((0,0),text,font=font)
w=bbox[2]-bbox[0]; h=bbox[3]-bbox[1]
d.text(((size-w)/2 - bbox[0] + 10, (size-h)/2 - bbox[1] - 20), text, font=font, fill=(255,255,255,245))
# checkmark in a circle
cx,cy=365,385
d.ellipse([cx-72,cy-72,cx+72,cy+72], fill=(255,255,255,255))
d.line([(cx-36,cy+2),(cx-8,cy+30),(cx+42,cy-28)], fill=(8,90,220,255), width=24, joint='curve')
base.save('assets/app.png')
base.save('assets/app.ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
print('icon saved', Path('assets/app.ico').stat().st_size)
