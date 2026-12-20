"""Private originals & immutable revisions. The MCP process sees ONLY a separate locator DB."""
from datetime import datetime, timezone
import json, re, hashlib, os, sqlite3, tempfile, uuid
from pathlib import Path

KINDS=('lead','contact','call','message','note','file','task','appointment','showing','retrade','draft','archive','recording','training','profile')
HIDDEN=re.compile(r'^(?:url|url_expires_in|recording_?url|download_?url|signed_?url|authorization|access_?token|password|token|api_?key|secret)$',re.I)
SIGNED=re.compile(r'https?://[^\s<>"\']*(?:X-Amz-Signature|X-Goog-Signature|[?&](?:token|sig|secret|signature|access_token)=)[^\s<>"\']*',re.I)
def scrub(value):
    if isinstance(value,dict):
        return {k:scrub(v) for k,v in value.items() if not HIDDEN.fullmatch(k)}
    if isinstance(value,list): return [scrub(v) for v in value]
    if isinstance(value,str): return SIGNED.sub('[temporary link omitted]',value)
    return value

def normal(value):
    parts=re.findall(r'[a-z0-9]+',str(value).casefold())
    short=dict(road='rd',street='st',avenue='ave',drive='dr',lane='ln',boulevard='blvd',court='ct',circle='cir',highway='hwy')
    return ' '.join(short.get(i,i) for i in parts)

def tel(value):
    num=re.sub('[^0-9]','',str(value))
    if len(num)==11 and num.startswith('1'): num=num[1:]
    return num if len(num)==10 else None

def timestamp(s):
    d=datetime.fromisoformat(s.replace('Z','+00:00'))
    if not d.tzinfo: raise ValueError('timestamp needs timezone')
    return d.astimezone(timezone.utc).isoformat(timespec='microseconds')

def iso():return timestamp(datetime.now(timezone.utc).isoformat())
def sha(b):return hashlib.sha256(b).hexdigest()
def stable(o):return json.dumps(o,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':')).encode()
def principal(row):return row.get('leadId') or row.get('lead_id')
def field(row,a,b): return row.get(a) or row.get(b) or ''
def street(r):
    return ' '.join(str(v) for v in [field(r,'propertyLine1','property_line1'),field(r,'propertyUnit','property_unit')] if v)
def address(r):
    return ', '.join(str(v) for v in [street(r),field(r,'propertyCity','property_city'),field(r,'propertyState','property_state'),field(r,'propertyZip','property_zip')] if v)
def make_db(file):
    db=sqlite3.connect(file,timeout=20,isolation_level=None)
    db.execute('PRAGMA trusted_schema=OFF')
    return db

class Archive:
    """Only for the collector. Never expose this path to the reader."""
    def __init__(self,root):
        self.root=Path(root)
        self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
        if self.root.is_symlink() or self.root.stat().st_mode & 0o077:raise PermissionError('private folder required')
        self.db=make_db(self.root/'evidence.sqlite')
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS objects(digest TEXT PRIMARY KEY,bytes BLOB NOT NULL);
        CREATE TABLE IF NOT EXISTS seen(kind TEXT NOT NULL,rid TEXT NOT NULL,lead TEXT NOT NULL,
          captured TEXT NOT NULL, happened TEXT NOT NULL,content BLOB NOT NULL,digest TEXT NOT NULL,
          object_id TEXT NOT NULL, PRIMARY KEY(kind,rid,lead,captured,digest));
        CREATE INDEX IF NOT EXISTS by_lead ON seen(lead,kind,happened);
        CREATE INDEX IF NOT EXISTS lookup ON seen(kind,rid,lead,captured DESC);
        CREATE TABLE IF NOT EXISTS checks(source TEXT PRIMARY KEY,through TEXT NOT NULL);
        CREATE VIEW IF NOT EXISTS latest AS SELECT * FROM seen WHERE rowid IN
          (SELECT rowid FROM (SELECT rowid,row_number() OVER(PARTITION BY kind,rid,lead ORDER BY captured DESC,rowid DESC) n FROM seen) WHERE n=1);
        """)
    def close(self):self.db.close()
    def mark(self,source,when):
        self.db.execute('INSERT INTO checks VALUES(?,?) ON CONFLICT(source) DO UPDATE SET through=max(through,excluded.through)',(source,timestamp(when)))
    def has_blob(self,kind,rid):
        return bool(self.db.execute("SELECT 1 FROM seen WHERE kind=? AND rid=? AND object_id!='' LIMIT 1",(kind,rid)).fetchone())
    def add(self,kind,row,when,*,lead_id=None,blob=None):
        if kind not in KINDS or not isinstance(row,dict) or not row.get('id'):raise ValueError('native kind + id required')
        rid=str(row['id'])
        lead_id=lead_id or principal(row) or (rid if kind=='lead' else None)
        lid=str(uuid.UUID(str(lead_id))) if lead_id else ''
        if (principal(row) and str(principal(row))!=lid) or (kind=='lead' and rid!=lid):raise ValueError('identity mismatch')
        clean=scrub(row)
        data=stable(clean)
        retrieved=timestamp(when)
        occurred=next((row[k] for k in ('startedAt','createdAt','created_at','startAt','scheduledAt','date') if row.get(k)),when)
        try:occurred=timestamp(occurred)
        except (TypeError,ValueError,AttributeError):occurred=retrieved
        if blob is not None and (not isinstance(blob,bytes) or not blob or (row.get('size_bytes') and len(blob)!=int(row['size_bytes']))):raise ValueError('binary length or type')
        prev=self.db.execute('SELECT captured,digest,object_id FROM seen WHERE kind=? AND rid=? AND lead=? ORDER BY captured DESC,rowid DESC LIMIT 1',(kind,rid,lid)).fetchone()
        binary=sha(blob) if blob is not None else (prev[2] if prev and prev[2] and self.db.execute('SELECT 1 FROM seen WHERE kind=? AND rid=? AND lead=? AND content=? AND object_id=?',(kind,rid,lid,data,prev[2])).fetchone() else '')
        digest=sha(data+b'\n'+binary.encode())
        if prev and prev[1]==digest:return False
        if blob is not None:
            self.db.execute('INSERT OR IGNORE INTO objects VALUES(?,?)',(binary,blob))
        self.db.execute('INSERT OR IGNORE INTO seen VALUES(?,?,?,?,?,?,?,?)',(kind,rid,lid,retrieved,occurred,data,digest,binary))
        return True
    def verify(self):
        assert_ok=self.db.execute('PRAGMA integrity_check').fetchall()==[('ok',)]
        if not assert_ok:raise ValueError('raw database check failed')
        objs=set()
        for key,raw in self.db.execute('SELECT * FROM objects'):
            if sha(raw)!=key:raise ValueError('blob mismatch')
            objs.add(key)
        for body,digest,key in self.db.execute('SELECT content,digest,object_id FROM seen'):
            if sha(body+b'\n'+key.encode())!=digest or (key and key not in objs):raise ValueError('manifest mismatch')
        return dict(self.db.execute('SELECT kind,count(*) FROM latest GROUP BY kind'))
    def blob(self,kind,rid,lead_id):
        r=self.db.execute('SELECT object_id,bytes FROM latest JOIN objects ON object_id=objects.digest WHERE kind=? AND rid=? AND lead=?',(kind,rid,str(uuid.UUID(lead_id)) if lead_id else '')).fetchone()
        if not r:raise KeyError('no verified copy')
        if sha(r[1])!=r[0]:raise ValueError('binary failed readback')
        return r[1]
    def publish(self,path):
        """Atomic, structured locator projection. No notes, call bodies, transcripts, contact names or raw numbers."""
        path=Path(path)
        path.parent.mkdir(parents=True,exist_ok=True)
        fp,fn=tempfile.mkstemp(dir=path.parent);os.close(fp)
        out=make_db(fn)
        try:
            out.executescript("""BEGIN;
            CREATE TABLE identity(lead TEXT PRIMARY KEY, label TEXT NOT NULL, ask TEXT, active_price TEXT, updated TEXT);
            CREATE TABLE aliases(term TEXT,lead TEXT, PRIMARY KEY(term,lead));
            CREATE TABLE records(lead TEXT,kind TEXT,rid TEXT,stamp TEXT,proof TEXT,convo TEXT);
            CREATE INDEX deal_lookup ON records(lead,kind,stamp DESC);
            CREATE TABLE marks(source TEXT PRIMARY KEY,through TEXT);
            """)
            out.executemany("INSERT INTO marks VALUES(?,?)",self.db.execute("SELECT source,through FROM checks"))
            for kind,rid,lid,when,at,body,ob in self.db.execute("SELECT kind,rid,lead,captured,happened,content,object_id FROM latest WHERE lead!=''"):
                r=json.loads(body)
                state='copy verified' if ob else 'record only'
                if kind=='call' and r.get('hasRecording') and not ob:state='recording flagged; audio unverified'
                if kind=='file' and not ob:state='metadata only'
                if kind=='recording' and r.get('archive_verified') and not ob:state='separate recovery volume'
                if kind=='lead':
                    label=address(r)
                    if not label:label='No property on file'
                    out.execute('INSERT INTO identity VALUES(?,?,?,?,?)',(lid,label,r.get('askingPrice',r.get('asking_price')),r.get('contractPrice',r.get('contract_price')),r.get('updatedAt') or r.get('updated_at') or when))
                    choices=[label,street(r),', '.join([street(r),field(r,'propertyCity','property_city'),field(r,'propertyState','property_state')])]
                    out.executemany('INSERT OR IGNORE INTO aliases VALUES(?,?)',[(normal(c),lid) for c in choices if c and normal(c)])
                if kind in ('contact','profile','lead'):
                    prof=r.get('_profile',r)
                    phones=[p.get('e164') for p in prof.get('phones') or [] if isinstance(p,dict) and not p.get('bad_at')]
                    phones.extend([prof.get('phone'),r.get('phone')])
                    for n in phones:
                        if tel(n):out.execute('INSERT OR IGNORE INTO aliases VALUES(?,?)',('phone:'+sha(tel(n).encode()),lid))
                if kind in ('message','call') and r.get('contactId') and r.get('direction') in ('inbound','outbound'):
                    target=tel(r.get('fromE164' if r['direction']=='inbound' else 'toE164'))
                    if target:
                        out.execute('INSERT OR IGNORE INTO aliases VALUES(?,?)',('phone:'+sha(target.encode()),lid))
                out.execute('INSERT INTO records VALUES(?,?,?,?,?,?)',(lid,kind,rid,at,state,r.get('conversationId')))
            out.execute("""UPDATE records SET proof='audio copy verified' WHERE kind='call' AND (lead,rid) IN (SELECT lead,rid FROM records WHERE kind='recording' AND proof='copy verified')""")
            out.execute('COMMIT')
            if out.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise ValueError('locator check')
            out.close()
            os.chmod(fn,0o640);os.replace(fn,path)
        finally:
            out.close();Path(fn).unlink(missing_ok=True)

class Catalog:
    def __init__(self,file):
        self.file=Path(file).resolve()
    def read(self,sql,args=()):
        db=sqlite3.connect(self.file.as_uri()+'?mode=ro&immutable=1',uri=True)
        try:
            db.row_factory=sqlite3.Row;db.execute('PRAGMA trusted_schema=OFF')
            return [dict(r) for r in db.execute(sql,args)]
        finally:db.close()
    def resolve(self,lookup):
        lookup=lookup.strip()
        if not 5<=len(lookup)<=180:raise ValueError('use ID, property with house number, or phone')
        try: return self.read('SELECT lead,label FROM identity WHERE lead=?',(str(uuid.UUID(lookup)),))
        except ValueError:pass
        if re.fullmatch(r'[\d+() .-]+',lookup) and tel(lookup):q='phone:'+sha(tel(lookup).encode())
        else:
            q=normal(lookup)
            if not re.search(r'\d',q):return []
        return self.read('SELECT lead,label FROM identity JOIN aliases USING(lead) WHERE term=? ORDER BY lead LIMIT 6',(q,))
    def records(self,lead_id,kind='all',since=None,limit=10):
        if kind!='all' and kind not in KINDS:raise ValueError('invalid kind')
        if type(limit) is not int or not 1<=limit<=25:raise ValueError('limit')
        lid=str(uuid.UUID(lead_id))
        return self.read("SELECT kind,rid,stamp,proof,convo FROM records WHERE lead=? AND (?='all' OR kind=?) AND stamp>=? ORDER BY stamp DESC,rid LIMIT ?",(lid,kind,kind,timestamp(since) if since else '',limit))

