"""Only the frozen pilot service archive can supply worker code for this trial."""
from pathlib import Path
import hashlib,io,tarfile
ROOT=Path(__file__).resolve().parents[2];ARCHIVE=ROOT/'qa/verification/runs/tenant.group-package-build.v1/0767b1ae7228ef91dec4b6907ed6d0569c0f710433a5a69449f373b2b487fbdc/weyai-de-group-console_0.1.0~pilot1-2_amd64.deb';DIGEST='2bf1d7d03be22d6d8c21891308d035e2d4e000cb6b585d3612c8b168c8863f70';FILES={'tenant_worker.py': '4d5413a162535578fa00f0ac0549de7bbc4879f448bd4f30d3b242f700be5130', 'retained_turn.py': '4a2783bc4709556fed4e6bb70af0da8c19224ccf32002c36ed7996091207a116', 'tenant_profile_receiver.py': '51e6a232658581f9c8e076c2c23f79370ce45c177c4abfecb9c3d9a5522d1497', 'engine.py': '4ad9481f8b449bca482a8f2140cbf683828b369dcedad983206241149e79a818', 'employee.py': '7e494c8039442f8728e74ad9c50f6729f8f42ffae79eece28fa6fb981b45c353', 'tenant_activation.py': 'de0952a36a13f723a07ea8def732d762128206d6cff5420b58ec7fba3ce2d6b7', 'tenant_launch.py': '40b050316eb99f695a4ae413e8cd9fb36df459c73846b574fc1f190f63674850', 'tenant_retire.py': 'b3e799c9065d9b93ae0ee79aacb46f245d37ece27101434f2c193d1b9ced746e', 'tenant_im_departure.py': 'cc51e4cc2c53fdaab63f507d1b74ef6b41098ae0aab41379d101bbefdf4693f8'}
def require(value):
    if not value:raise ValueError('RC1_PACKAGE_MISMATCH')
def read(archive=ARCHIVE):
    require(archive.is_file() and not archive.is_symlink() and archive.stat().st_size<=1048576);raw=archive.read_bytes();require(hashlib.sha256(raw).hexdigest()==DIGEST and raw.startswith(b'!<arch>\n'));index=8;members=[]
    while index<len(raw):
        header=raw[index:index+60];require(len(header)==60 and header[58:]==b'`\n');size=int(header[48:58]);data=raw[index+60:index+60+size];require(len(data)==size)
        if header[:16].rstrip().rstrip(b'/')==b'data.tar.xz':members.append(data)
        index+=60+size+(size%2)
    require(len(members)==1 and index==len(raw));out={}
    with tarfile.open(fileobj=io.BytesIO(members[0]),mode='r:xz') as t:
        for ent in t:
            name=ent.name.removeprefix('./');p=Path(name);leaf=p.name
            if name!='usr/lib/weyai-de/tenant-service/'+leaf or leaf not in FILES:continue
            require(ent.isfile() and 0<ent.size<262144 and leaf not in out);buf=t.extractfile(ent).read();require(hashlib.sha256(buf).hexdigest()==FILES[leaf]);out[leaf]=buf
    require(set(out)==set(FILES));return out
