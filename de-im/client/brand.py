"""Generate preview identity for an isolated Cumora source export (Pillow)."""
import sys
from pathlib import Path
from PIL import Image,ImageDraw
root=Path(sys.argv[1]).resolve()
if not (root/'electron/de-auth.cjs').exists():raise SystemExit('overlay missing')
icon=Image.new('RGBA',(512,512));d=ImageDraw.Draw(icon)
d.rounded_rectangle((12,12,500,500),radius=121,fill='#1369dd')
d.rounded_rectangle((76,100,436,376),radius=83,fill='white')
d.polygon([(137,341),(137,431),(241,353)],fill='white')
d.line([(132,185),(194,296),(255,199),(316,296),(380,185)],fill='#1369dd',width=39,joint='curve')
icon.save(root/'build/icon.png');icon.save(root/'build/icons/icon.ico',sizes=[(n,n) for n in (16,24,32,48,64,128,256)])
for n,path in [(32,'favicon-32.png'),(192,'icon-192.png')]:icon.resize((n,n),Image.Resampling.LANCZOS).save(root/'public'/path)
for png in (root/'build').glob('tray-template*.png'):
    with Image.open(png) as img:size=img.size
    tray=icon.resize(size,Image.Resampling.LANCZOS)
    if 'unread' in png.name:ImageDraw.Draw(tray).ellipse((size[0]*.62,0,size[0]-1,size[1]*.38),fill='#fa4357')
    tray.save(png)
