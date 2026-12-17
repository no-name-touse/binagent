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

import sys,os,threading,collections
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/'worker-python'))
import mq_worker
os.environ['RABBITMQ_URL']='amqp://guest:guest@127.0.0.1:25673/%2F'
conn=pika.BlockingConnection(pika.URLParameters(os.environ['RABBITMQ_URL']))
ch=conn.channel()
queue='binagent.generation.jobs'
print("mq",ch.queue_declare(queue,passive=True).method.message_count)
cid=login()
u=url+'/conversations/'+cid+'/messages'
cookies=s.cookies.get_dict()
def submit(mid):
 r=requests.post(u,cookies=cookies,timeout=20,**args(mid))
 return r.status_code
def submit_many(ids):
 with cf.ThreadPoolExecutor(8) as ex: return dict(collections.Counter(ex.map(submit,ids)))
def jobs():return [x[0] for x in q('select id from generation_jobs where conversation_id=%s',(cid,))]
print("same",submit_many([str(uuid.uuid4())]*100),len(jobs()))
assert len(jobs())==1
jid=jobs()[0]
print('distinct',submit_many([str(uuid.uuid4()) for _ in range(12)]),len(jobs()))
assert len(jobs())==3
uid=q('select user_id from conversations where id=%s',(cid,)).fetchone()[0]
key='binagent:rate:submit:'+uid
print('redis count',rc.get(key),rc.pttl(key))
assert rc.get(key)==b'112'
rc.set(key,1000,ex=10)
assert submit(str(uuid.uuid4()))==429
rc.delete(key)
time.sleep(1)
print('sent',q("select count(*) from outbox_events where payload->>'conversation_id'=%s and status='SENT'",(cid,)).fetchone())
joburl=url+'/generation/jobs/'+jid
with s.get(joburl+'/events',stream=True,timeout=12) as stream:
 lines=stream.iter_lines(chunk_size=1)
 print('snapshot',next(lines),next(lines)[:95])
 stop=threading.Event()
 def process():
  row=q("update generation_jobs set status='failed',error_message='test stub' where id=(select id from generation_jobs where status='queued' order by created_at,id limit 1) returning id").fetchone()
  if row and row[0]==jid:stop.set()
  if not row:stop.set()
  return row[0] if row else None
 def snapshot(id):return q('select status from generation_jobs where id=%s',(id,)).fetchone()[0]
 mq_worker.serve(process,snapshot,stop)
 tail=b''.join(lines)
 print('SSE',tail[:190])
 assert jid.encode() in tail and b'failed' in tail
conn.close()
print("PASS")


