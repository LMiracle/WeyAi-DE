"""Credential-free public HTTPS reader. No redirects, proxy env, cookies or arbitrary upload."""
from html.parser import HTMLParser
import html,http.client,re,time,ipaddress,socket
from urllib.parse import urlsplit,quote_plus

PAGES={'https://top.baidu.com/board?tab=realtime','https://news.baidu.com/','https://www.python.org/','https://news.ycombinator.com/'}
class Text(HTMLParser):
    def __init__(self):
        super().__init__();self.hidden=0;self.parts=[];self.headings=[];self.heading=False
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style','noscript','svg'):self.hidden+=1
        if tag in ('h2','h3'):self.heading=True;self.headings.append([])
    def handle_endtag(self,tag):
        if tag in ('script','style','noscript','svg'):self.hidden=max(0,self.hidden-1)
        if tag in ('h2','h3'):self.heading=False
    def handle_data(self,data):
        s=data
        if not self.hidden and s.strip():
            self.parts.append(s.strip())
            if self.heading:self.headings[-1].append(s.strip())

def _read(url,search=False):
    parts=urlsplit(url);end=time.monotonic()+10
    with __import__('contextlib').closing(http.client.HTTPSConnection(parts.hostname,timeout=7)) as conn:
        if not search and url not in PAGES:
            addrs=[s[4][0] for s in socket.getaddrinfo(parts.hostname,443,type=socket.SOCK_STREAM)]
            if not addrs or not all(ipaddress.ip_address(ip).is_global and not ipaddress.ip_address(ip).is_multicast for ip in addrs):raise ValueError('WEB_SCOPE')
            conn._create_connection=lambda address,timeout,source_address:socket.create_connection((addrs[0],443),timeout)
        conn.request('GET',parts.path+('?'+parts.query if parts.query else ''),headers={'User-Agent':'Mozilla/5.0','Accept':'text/html','Accept-Encoding':'identity'})
        r=conn.getresponse()
        if r.status!=200 or r.headers.get_content_type()!='text/html':raise ValueError('WEB_HTTP')
        buf=bytearray()
        while len(buf)<1500000:
            if time.monotonic()>end:raise ValueError('WEB_TIMEOUT')
            chunk=r.read1(65536)
            if not chunk:break
            buf.extend(chunk)
        raw=buf.decode('utf8','replace')
        if url=='https://top.baidu.com/board?tab=realtime':
            ranked=re.findall(r'data-rank="(\d+)">\d+</span>.{0,700}?data-rank-title-text="1">([^<]+)',raw,re.S)
            if [int(k) for k,_ in ranked[:10]]!=list(range(1,11)):raise ValueError('RANK_FORMAT')
            return '百度热搜榜\n'+'\n'.join(f'{k}. {html.unescape(t)}' for k,t in ranked[:10])
        parser=Text();parser.feed(raw)
        text=' '.join(parser.parts)
        if search:
            titles=[''.join(t) for t in parser.headings if t]
            if not titles:raise ValueError('SEARCH_EMPTY')
            text='\n'.join(titles[:10])
        if not text or '安全验证码' in text[:200]:raise ValueError('WEB_CHALLENGE')
        return text[:2000]

def fetch(url):
    if url not in PAGES and not re.fullmatch(r'https://(?:[a-z0-9-]+\.)+[a-z]{2,30}(?:/[a-zA-Z0-9._~/-]*)?',url):raise ValueError('WEB_SCOPE')
    return _read(url)

def search(query,question):
    if query not in question or not re.fullmatch(r'[\u4e00-\u9fffA-Za-z0-9 .+-]{2,60}',query):raise ValueError('QUERY_SCOPE')
    url='https://www.bing.com/search?q='+quote_plus(query)
    return url,_read(url,True)
