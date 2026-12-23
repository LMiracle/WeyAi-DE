"""Validate electron-builder 25 Windows x64 NSIS page order without executing setup."""
import hashlib,json,struct,sys,zlib
from pathlib import Path

def inspect(path):
    data=path.read_bytes();start=data.index(b'\xef\xbe\xad\xdeNullsoftInst')+16
    length,_,size=struct.unpack_from('<III',data,start)
    if not size>>31 or length>16*1024*1024:raise ValueError('unsupported installer format')
    header=zlib.decompress(data[start+12:start+12+(size&0x7fffffff)],-15)
    if len(header)!=length:raise ValueError('header length')
    offset,count,end=struct.unpack_from('<III',header,4)
    if not 2<=count<=30 or end-offset!=count*64:raise ValueError('page table')
    pages=[struct.unpack_from('<ii',header,offset+i*64) for i in range(count)]
    if pages.count((103,2))!=1 or pages.count((106,3))!=1 or pages.index((103,2))>=pages.index((106,3)):
        raise ValueError('missing installation directory page before progress')
    print(json.dumps(dict(installer=path.name,sha256=hashlib.sha256(data).hexdigest(),pages=pages)))

if __name__=='__main__':inspect(Path(sys.argv[1]))
