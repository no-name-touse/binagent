import requests,uuid,psycopg,redis,pika,pathlib,re,json,concurrent.futures as cf,time,statistics
db=psycopg.connect('host=127.0.0.1 port=25432 dbname=postgres user=binagent',autocommit=True)
q=db.execute
q('select id from binagent_disposable_test_only limit 0')
rc=redis.Redis(port=26379,protocol=2)
url='http://127.0.0.1:28080/api'
s=requests.Session()
def post(path,**kw):
 r=s.post(url+path,timeout=12,**kw)
 if r.status_code>=400:print(r.status_code,r.text[:200]);r.raise_for_status()
 return r.json()
def login():
 email='qa'+uuid.uuid4().hex[:12]+'@qq.com'
 post('/auth/email-code',json=dict(email=email))
 code=re.search(r'\d{6}',next(pathlib.Path('.local/outbox').glob('*-'+email.replace('@','_at_')+'*')).read_text('utf8').split('\n')[-1])[0]
 post('/auth/login',json=dict(email=email,code=code))
 post('/auth/password/setup',json=dict(password='Abc'+uuid.uuid4().hex))
 return post('/conversations')['id']
def args(mid):
 return {'files':{'text':(None,'a red apple'),'client_message_id':(None,mid)}}

cid=login()
uid=q("select user_id from conversations where id=%s",(cid,)).fetchone()[0]
rc.set('binagent:rate:submit:'+uid,999,ex=30)
def send(i):
 r=requests.post(url+'/conversations/'+cid+'/messages',cookies=s.cookies.get_dict(),**args(str(uuid.uuid4())),timeout=10)
 return r.status_code,r.text[:50]
with cf.ThreadPoolExecutor(8) as ex:print(list(ex.map(send,range(8))))
print(q("select indexname from pg_indexes where tablename='generation_jobs'").fetchall())
data=json.load(open('bench-results.json'))
for flag in [False,True]:
 rows=[r for r in data if r['indexed']==flag]
 print(flag,sorted(sum([r['ms'] for r in rows],[]))[1139],1200/sum(600/r['rps'] for r in rows))

