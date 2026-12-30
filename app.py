import os, sqlite3, json, secrets, hashlib, hmac, csv, io, time
from contextlib import contextmanager
from pathlib import Path
from fastapi import FastAPI, Request, HTTPException, UploadFile, File
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from engine import analyze, normalize, parse_csv, sample, FIELDS

ROOT=Path(__file__).parent; DB=os.environ.get('DATABASE_PATH',str(ROOT/'auditlens.db'))
app=FastAPI(title='AuditLens API',version='1.0.0')
@contextmanager
def db():
    conn=sqlite3.connect(DB);conn.row_factory=sqlite3.Row
    try:
        conn.execute('PRAGMA foreign_keys=ON');yield conn;conn.commit()
    finally: conn.close()
def init():
    with db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,email TEXT UNIQUE,name TEXT,password TEXT);
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, uid INTEGER REFERENCES users(id), expiry INTEGER);
        CREATE TABLE IF NOT EXISTS invoices(id INTEGER PRIMARY KEY, uid INTEGER REFERENCES users(id), data TEXT, status TEXT DEFAULT 'Open', note TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, uid INTEGER, date TEXT DEFAULT CURRENT_TIMESTAMP, action TEXT);
        ''')
init()
def tokenhash(t): return hashlib.sha256(t.encode()).hexdigest()
def passwordhash(p,s): return hashlib.pbkdf2_hmac('sha256',p.encode(),bytes.fromhex(s),310000).hex()
def user(req):
    token=req.cookies.get('audit_session','')
    with db() as c:
        u=c.execute('SELECT users.id, email, name FROM sessions JOIN users ON users.id=sessions.uid WHERE token=? AND expiry>?',(tokenhash(token),int(time.time()))).fetchone()
    if not u: raise HTTPException(401,'Sign in to continue')
    return dict(u)
def event(c,uid,action): c.execute('INSERT INTO events(uid,action) VALUES(?,?)',(uid,action))
def put(c,uid,rows):
    c.execute('DELETE FROM invoices WHERE uid=?',(uid,))
    c.executemany('INSERT INTO invoices(uid,data) VALUES(?,?)',[(uid,json.dumps(r)) for r in analyze(rows)])
class Credentials(BaseModel):
    email:str; password:str; name:str=''
@app.post('/api/auth/{mode}')
def auth(mode:str, data:Credentials, req:Request):
    email=data.email.strip().lower()
    if '@' not in email or len(email)>150 or len(data.password)>200: raise HTTPException(400,'Invalid credentials')
    with db() as c:
        u=c.execute('SELECT * FROM users WHERE email=?',(email,)).fetchone()
        if mode=='register':
            if len(data.password)<10 or len(data.password)>200 or not data.name.strip() or len(data.name)>80: raise HTTPException(400,'Enter a name and a password of at least 10 characters')
            if u: raise HTTPException(409,'Account already exists')
            salt=secrets.token_hex(16)
            uid=c.execute('INSERT INTO users(email,name,password) VALUES(?,?,?)',(email,data.name.strip(),salt+':'+passwordhash(data.password,salt))).lastrowid
            put(c,uid,sample());event(c,uid,'Workspace created · fictional sample dataset')
        elif mode=='login':
            if not u: raise HTTPException(401,'Invalid email or password')
            salt,h=u['password'].split(':')
            if not hmac.compare_digest(passwordhash(data.password,salt),h): raise HTTPException(401,'Invalid email or password')
            uid=u['id']
        else: raise HTTPException(404)
        t=secrets.token_urlsafe(32);c.execute('DELETE FROM sessions WHERE expiry<=?',(int(time.time()),));c.execute('INSERT INTO sessions VALUES(?,?,?)',(tokenhash(t),uid,int(time.time())+604800))
    res=JSONResponse({'ok':True});res.set_cookie('audit_session',t,httponly=True,samesite='strict',secure=req.url.scheme=='https' or os.getenv('SECURE_COOKIES')=='1',max_age=604800);return res
@app.post('/api/logout')
def logout(req:Request):
    with db() as c: c.execute('DELETE FROM sessions WHERE token=?',(tokenhash(req.cookies.get('audit_session','')),))
    res=JSONResponse({'ok':True});res.delete_cookie('audit_session');return res
@app.get('/api/workspace')
def workspace(req:Request):
    u=user(req)
    with db() as c:
        rows=[{**json.loads(r['data']),'id':r['id'],'status':r['status'],'note':r['note']} for r in c.execute('SELECT * FROM invoices WHERE uid=? ORDER BY id',(u['id'],))]
        events=[dict(r) for r in c.execute('SELECT date,action FROM events WHERE uid=? ORDER BY id DESC LIMIT 30',(u['id'],))]
    return {'user':u,'rows':rows,'events':events}
@app.post('/api/import')
async def import_data(req:Request,file:UploadFile=File(...)):
    u=user(req);raw=await file.read(4*1024*1024+1)
    if len(raw)>4*1024*1024: raise HTTPException(413,'File exceeds 4 MB')
    try:
        if (file.filename or '').lower().endswith('.xlsx'):
            from openpyxl import load_workbook
            import zipfile
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                if sum(i.file_size for i in z.infolist())>25*1024*1024: raise ValueError('Expanded workbook exceeds 25 MB')
            ws=load_workbook(io.BytesIO(raw),read_only=True,data_only=True).active; it=ws.values
            headers=[str(h).strip() for h in next(it)]
            if not {'invoice_id','vendor','invoice_date','amount'}.issubset(headers): raise ValueError('Required columns: invoice_id, vendor, invoice_date, amount')
            rows=[]
            for i,r in enumerate(it,2):
                if i>5001: raise ValueError('Maximum 5,000 records')
                if not any(v is not None for v in r): continue
                rows.append(normalize(dict(zip(headers,r))))
            if not rows: raise ValueError('No transactions found')
        elif (file.filename or '').lower().endswith('.csv'): rows=parse_csv(raw)
        else: raise ValueError('Only CSV or XLSX files accepted')
    except Exception as e: raise HTTPException(400,str(e)[:300])
    with db() as c: put(c,u['id'],rows);event(c,u['id'],f'Imported and analyzed {len(rows)} transactions')
    return {'count':len(rows)}
@app.post('/api/sample')
def seed(req:Request):
    u=user(req)
    with db() as c: put(c,u['id'],sample());event(c,u['id'],'Restored fictional sample dataset')
    return {'ok':True}
class Review(BaseModel): status:str; note:str=''
@app.patch('/api/invoices/{ident}')
def review(ident:int,data:Review,req:Request):
    u=user(req)
    if data.status not in ('Open','Investigating','Resolved','Dismissed') or len(data.note)>1500: raise HTTPException(400,'Invalid review')
    with db() as c:
        r=c.execute('SELECT data FROM invoices WHERE id=? AND uid=?',(ident,u['id'])).fetchone()
        if not r: raise HTTPException(404,'Transaction not found')
        c.execute('UPDATE invoices SET status=?,note=? WHERE id=?',(data.status,data.note,ident))
        event(c,u['id'],f"{json.loads(r['data'])['invoice_id']} · {data.status}")
    return {'ok':True}
def csv_safe(x):
    s=str(x)
    return "'"+s if s.startswith(('=','+','-','@','\t','\r')) else s
@app.get('/api/export')
def export(req:Request):
    u=user(req);s=io.StringIO();w=csv.writer(s)
    w.writerow([*FIELDS,'score','risk','flags','status','note'])
    with db() as c:
        for row in c.execute('SELECT * FROM invoices WHERE uid=?',(u['id'],)):
            r=json.loads(row['data']);w.writerow([csv_safe(r[k]) for k in FIELDS]+[r['score'],r['risk'],csv_safe('; '.join(f['code'] for f in r['flags'])),row['status'],csv_safe(row['note'])])
    return StreamingResponse(iter([s.getvalue()]),media_type='text/csv',headers={'Content-Disposition':'attachment; filename=auditlens-report.csv'})
@app.get('/api/health')
def health():return {'status':'ok'}
@app.get('/')
def home():return FileResponse(ROOT/'static/index.html')
app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')
