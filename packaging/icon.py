"""Generate the original invoice & approval app icon at Windows display scales."""
from pathlib import Path
import struct
from PySide6.QtCore import QByteArray,QBuffer,QIODevice
from PySide6.QtGui import QImage,QPainter
from PySide6.QtSvg import QSvgRenderer

svg=QSvgRenderer(b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
<defs><linearGradient id="a" x2="0.8" y2="1"><stop stop-color="#258af2"/><stop offset="1" stop-color="#102f76"/></linearGradient></defs>
<rect x="2" y="2" width="60" height="60" rx="14" fill="url(#a)"/>
<path fill="white" d="M15 12H38L48 22V52H15Z"/>
<path fill="#9ad6ff" d="M37 12V23H48Z"/>
<path stroke="#235992" stroke-width="4" d="M21 25H32M21 34H38M21 43H30"/>
<circle cx="47" cy="46" r="15" fill="#008870"/>
<path stroke="white" fill="none" stroke-width="4" stroke-linejoin="round" stroke-linecap="round" d="M40 46L45 51L54 41"/>
</svg>""")
sizes=[16,24,32,48,64,128,256]
head=struct.pack("<HHH",0,1,len(sizes))
images=b""
for n in sizes:
    im=QImage(n,n,QImage.Format_ARGB32)
    im.fill(0)
    painter=QPainter(im)
    svg.render(painter)
    painter.end()
    buf=QBuffer()
    buf.open(QIODevice.WriteOnly)
    assert im.save(buf,"PNG")
    data=bytes(buf.data())
    head+=struct.pack("<BBBBHHII",n%256,n%256,0,0,1,32,len(data),6+16*len(sizes)+len(images))
    images+=data
Path("src/invoice_import/invoice.ico").write_bytes(head+images)
