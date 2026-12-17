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

import threading,math
q('select id from binagent_disposable_test_only limit 0')
cid=login()
k=cid[:10]
n=100000-q('select count(*) from generation_jobs').fetchone()[0]
assert n>90000
target=k+str(n)
q("""insert into chat_messages(id,conversation_id,sequence,role,text,created_at)
select %s::text||'m'||i,%s,i,'user','bench',1 from generate_series(1,%s) i""",(k,cid,n*2))
q("""insert into generation_jobs(id,conversation_id,user_message_id,status_message_id,status,original_prompt,created_at,updated_at)
select %s::text||i,%s,%s::text||'m'||(2*i-1),%s::text||'m'||(2*i),case when i>%s then 'queued' else 'succeeded' end,'bench',i,i from generate_series(1,%s) i""",(k,cid,k,k,n-300,n))
q('vacuum analyze generation_jobs')
print(q('select status,count(*) from generation_jobs group by status').fetchall())
indexes=['ix_generation_jobs_queued_order','ix_generation_jobs_processing']
ddl=[q('select pg_get_indexdef(%s::regclass)',(name,)).fetchone()[0] for name in indexes]
endpoint=url+'/generation/jobs/'+target
cookies=s.cookies.get_dict()
def measure(count):
 barrier=threading.Barrier(8)
 def client(_):
  with requests.Session() as sess:
   sess.cookies.update(cookies)
   barrier.wait(timeout=10)
   out=[]
   for i in range(count):
    st=time.perf_counter()
    r=sess.get(endpoint,timeout=12)
    out.append((time.perf_counter()-st)*1000)
    r.raise_for_status()
    assert r.json()['queue_position']==300,r.text
   return out
 with cf.ThreadPoolExecutor(8) as ex:
  start=time.perf_counter()
  data=sum(ex.map(client,range(8)),[])
  duration=time.perf_counter()-start
 return dict(n=len(data),p95_ms=round(sorted(data)[math.ceil(len(data)*.95)-1],2),rps=round(len(data)/duration,2),ms=data)
allruns=[]
for turn in range(2):
 for indexed in (False,True):
  try:
   if not indexed:
    for name in indexes:q('drop index '+name)
   measure(10)
   rec=measure(75)
   rec.update(indexed=indexed,round=turn+1)
   allruns.append(rec)
   print({k:v for k,v in rec.items() if k!='ms'},flush=True)
   pathlib.Path('bench-results.json').write_text(json.dumps(allruns))
  finally:
   if not indexed:
    for sql in ddl:q(sql.replace('CREATE INDEX ','CREATE INDEX IF NOT EXISTS '))


