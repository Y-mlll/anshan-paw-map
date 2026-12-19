"""Refresh Anshan listings from public sources. No browser secrets or paid APIs."""
from pathlib import Path
from urllib.parse import urlencode
from datetime import datetime, timezone
import json, sys, re, html, time, subprocess, os

SITE='https://y-mlll.github.io/anshan-paw-map/'
LIST='https://www.trip.com/hotels/pet-friendly/city/cn/anshan.html'
OVERPASS='https://overpass.openstreetmap.fr/api/interpreter'
QUERY='[out:json][timeout:25];(nwr["dog"](41.02,122.94,41.18,123.17);nwr["pets"](41.02,122.94,41.18,123.17);nwr["leisure"="dog_park"](41.02,122.94,41.18,123.17););out center;'
FIXTURES=Path(os.environ['LOCAL_PAGES']) if os.getenv('LOCAL_PAGES') else None
NOW=int(time.time()*1000)
def get(url,fixture):
    if FIXTURES:
        p=FIXTURES/fixture
        return p.read_text('utf-8') if p.exists() else ''
    try:
        resp=subprocess.run(['curl','--compressed','-fsSL','--proto','=https','--max-redirs','3',
            '--max-filesize','5000000','--max-time','18','-A','AnshanPawMap/1.1 (+%s)'%SITE,
            '-H','Accept-Language: zh-CN,zh;q=0.9,en;q=0.6',url],capture_output=True,timeout=24)
        if not resp.returncode:return resp.stdout.decode('utf-8','replace')
        print('Source unavailable:',fixture,resp.returncode)
    except (OSError,subprocess.TimeoutExpired):print('Timeout:',fixture)
    return ''
def text(s):
    s=re.sub(r'<(script|style)\b[^>]*>.*?</\1>',' ',s,flags=re.I|re.S)
    return ' '.join(html.unescape(re.sub(r'<[^>]*>',' ',s)).split())
def clean(s,n=72):
    return re.sub(r'[<>&"''\x00-\x1f\x7f]','',s).strip()[:n]
def group(p,s):
    m=re.search(p,s,re.I|re.S)
    return m.group(1) if m else ''
def inside(lat,lon):
    return 41.02<lat<41.18 and 122.94<lon<123.17
def policy(page):
    s=text(page)
    m=re.search(r'(?:^| )宠物 ((?:不允许|不可|禁止|不接受|允许|可以)携带宠物.{0,150}?)(?= 服务型动物| 早餐| 收费说明| 儿童| 酒店简介| 前台|$)',s)
    if not m:return None
    part=m[1]
    if part.startswith(('不','禁')):return ('暂停携宠','平台已标明不接待普通宠物。出发前请向前台确认。',False)
    fee='免费' if '免费' in part and '收费' not in part else '收费' if '收费' in part else ''
    pets=group(r'可携带[:：] *([^ ]+)',part)
    both='狗' in pets and '猫' in pets
    kind='猫狗' if both else '携宠'
    lines=['猫和狗均可入住' if both else ('允许携带'+clean(pets,24) if pets else '平台标注可携宠入住')]
    if '其他宠物' in part:lines.append('其他宠物请咨询酒店')
    if '提前' in part:lines.append('须提前联系')
    charge=re.search(r'(每只宠物|每间住宿|每次入住)?(每天|每晚|每次)?[¥￥] *(\d+(?:\.\d+)?)',part)
    if charge:
        lines.append((charge[1] or '').replace('每间住宿','每间')+(charge[2] or '')+charge[3]+' 元')
        fee='收费'
    elif fee=='免费':lines.append('免收宠物费')
    elif fee=='收费':lines.append('需另付宠物费，金额请询问酒店')
    else:lines.append('费用请咨询酒店')
    return (kind+fee if fee else '可携宠','，'.join(lines)+'。',True)
def hotel(key,prev=None):
    assert re.fullmatch(r'\d{4,11}',key)
    page=get('https://hotels.ctrip.com/hotels/'+key+'.html',key+'.html')
    name=clean(group(r'<title>([^<]+?)预订价格',page))
    raw=page.replace('\\','')
    m=re.search(r'"hotelPositionInfo":\{"lng":"([\d.]+)","lat":"([\d.]+)","mapType":"bd","address":"([^"]+)"',raw)
    info=policy(page) if name and m else None
    phone=''
    if info:
        lon,lat=float(m[1]),float(m[2])
        addr=clean(m[3])
        if not addr.startswith('辽宁鞍山') or not inside(lat,lon):return None
        addr=addr.replace('辽宁鞍山','',1)
        phone=group(r'电话[：: ]+(0412-\d{7})(?!\d)',text(page))
        datum='bd'
    else:
        page=get('https://m.ctrip.com/html5/hotel/hoteldetail/'+key+'.html','m'+key+'.html')
        name=clean(group(r'<title>携程酒店-([^<]+?)预订-',page))
        addr=clean(group(r'<span class="address">([^<]+)',page))
        m=re.search(r'province=辽宁;city=鞍山;coord=([\d.]+),([\d.]+)',page)
        if not (name and addr and m):return None
        lon,lat=float(m[1]),float(m[2])
        if not inside(lat,lon):return None
        datum='gcj'
        tags=re.findall(r'<span class="li fac-tag">(?:<span[^>]*>[^<]*</span>)?([^<]+)</span>',page)
        status=next((t for t in tags if t in ('禁止携带宠物','不可携带宠物','不允许携带宠物')),None)
        status=status or next((t for t in tags if t in ('可携带宠物','免费携带宠物','收费携带宠物','宠物友好')),None)
        if not status:return None
        info=(status,'携程移动端标注“'+status+'”。具体费用、可带种类和提前联系要求请向酒店确认。',not status.startswith(('不','禁')))
    if not re.match('^(铁西区|立山区|铁东区|千山区)',addr):return None
    if prev and prev.get('name','')[:3]!=name[:3]:return None
    result=dict(id=key,type=3,name=name,address=addr,tag=info[0],note=info[1],allowed=info[2],point=[lat,lon],datum=datum,phone=phone or (prev or {}).get('phone',''),stamp=NOW)
    if datum=='bd':
        result.update(detail=info[1],detailAt=NOW)
    elif prev and prev.get('detail') and info[2] and prev.get('allowed') and not ('收费' in info[0] and '免费' in prev['detail']) and not ('免费' in info[0] and '元' in prev['detail']):
        result.update(detail=prev['detail'],detailAt=prev['detailAt'])
    return result
def parse_osm(data):
    rows={}
    if data.get('remark') or not isinstance(data.get('elements'),list):raise ValueError()
    for e in data['elements']:
        t=e.get('tags',{}); name=clean(t.get('name:zh') or t.get('name',''),44)
        if not name or t.get('access') in ('no','private') or any('conditional' in k or k.startswith(('disused','abandoned')) for k in t):continue
        if t.get('leisure') in ('park','dog_park','garden'):kind=0
        elif t.get('shop') in ('mall','department_store','supermarket'):kind=1
        elif t.get('amenity') in ('cafe','restaurant','fast_food','bar','pub'):kind=2
        elif t.get('tourism') in ('hotel','guest_house','hostel','camp_site'):kind=3
        else:continue
        dog=t.get('dog',''); pets=t.get('pets','')
        if 'no' in [dog,pets] or (dog not in ('yes','leashed','designated') and pets!='yes' and t.get('leisure')!='dog_park'):continue
        pos=e.get('center',e);lat=pos.get('lat',0);lon=pos.get('lon',0)
        if not inside(lat,lon):continue
        key=e['type']+str(e['id'])
        if not re.fullmatch('(node|way|relation)[0-9]+',key):continue
        rows[key]=dict(id=key,type=kind,name=name,address=clean(''.join(t.get('addr:'+s,'') for s in ('district','street','housenumber'))) or '鞍山城区 · 社区标注',tag='携犬须牵绳' if dog=='leashed' else '社区标注',note='地图贡献者标注为'+('宠物友好' if pets=='yes' else '可携犬')+'。请向场所确认可进入区域，遵守当地规定和现场标识。',point=[lat,lon],datum='wgs',stamp=NOW,allowed=True)
    return rows
def main():
    old=json.loads(Path('live.json').read_text('utf-8')) if Path('live.json').exists() else {'rows':{},'time':0}
    try:
        prev=json.loads(get(SITE+'live.json?run='+str(NOW),'prev.json'))
        if old['time']<prev['time']<=NOW and isinstance(prev['rows'],dict):old=prev
    except (ValueError,KeyError,TypeError):pass
    prior=old['rows']
    listing=get(LIST,'trip.html')
    candidates=list(dict.fromkeys(re.findall(r'/anshan-hotel-detail-(\d{4,11})/',listing)))[:10]
    base=['1611353','68487183','1580429','134858638','112201116','113841906','15164071']
    targets=list(dict.fromkeys(base+candidates+[k for k in prior if k.isdigit()]))[:36]
    rows={};ok=0;failure=0
    for key in targets:
        if not FIXTURES:time.sleep(1)
        past=prior.get(key)
        try:r=hotel(key,past)
        except (ValueError,TypeError,KeyError):r=None
        if r:
            if not r['allowed'] and not past and key not in base:continue
            if past and past.get('allowed')!=r['allowed']:r['changedAt']=NOW
            ok+=1;rows[key]=r
        elif past:
            failure+=1
            if NOW-past['stamp']<30*86400000 or key in base:rows[key]={**past,'unconfirmed':True}
    osm_ok=False
    try:
        osm=parse_osm(json.loads(get(OVERPASS+'?'+urlencode({'data':QUERY}),'osm.json')))
        rows.update(osm);osm_ok=True
    except (ValueError,KeyError,TypeError,AttributeError):
        for k,v in prior.items():
            if not k.isdigit() and NOW-v['stamp']<7*86400000:rows[k]={**v,'unconfirmed':True}
    if not rows or (not ok and not osm_ok):raise RuntimeError('No usable refresh; keep previous deployment')
    result=dict(time=NOW,hotels=ok,missing=failure,listing=bool(candidates),osm=osm_ok,rows=rows)
    out=Path('public');out.mkdir(exist_ok=True)
    payload=json.dumps(result,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    (out/'live.json').write_text(payload,'utf-8')
    source=Path('index.html').read_text('utf-8')
    assert '/*BEGIN_DATA*/' in source and '/*END_DATA*/' in source
    page=source.split('/*BEGIN_DATA*/')[0]+'/*BEGIN_DATA*/'+payload+'/*END_DATA*/'+source.split('/*END_DATA*/')[1]
    (out/'index.html').write_text(page,'utf-8')
    # Publish the second edition separately. The root stays on the first edition.
    template = Path('v2.html').read_text('utf-8')
    start, end = '/*BEGIN_DATA*/', '/*END_DATA*/'
    assert template.count(start) == template.count(end) == 1
    current = template.split(start)[0] + start + payload + end + template.split(end)[1]
    edition = out / 'v2'
    edition.mkdir(exist_ok=True)
    (edition / 'index.html').write_text(current, 'utf-8')
    (edition / 'live.json').write_text(payload, 'utf-8')
    print('Hotel sources confirmed:',ok,'Unavailable:',failure,'Listing:',bool(candidates),'OpenStreetMap:',osm_ok,'Total:',len(rows))
if __name__=='__main__':main()
