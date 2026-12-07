"""Bounded synthetic durability checks. No real ValuApp data or credentials in output."""
import contextlib,hashlib,json,os,struct,time,uuid,zlib
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from urllib.parse import urlparse

MAX_OBJECT_BYTES=2*1024*1024
PREFIX="qa/persistence-v2/"
class CheckFailure(Exception):pass

def digest(data):return hashlib.sha256(data).hexdigest()
def allowed_endpoint(endpoint,region):
 u=urlparse(endpoint)
 return (u.scheme=="https" and not u.username and not u.password and u.port in (None,443)
  and bool(u.hostname) and ".storage." in u.hostname
  and region in ("us-east-2","us-east-1","eu-central-1","ap-southeast-1")
  and u.hostname.endswith("."+region+".aws.neon.tech") and not u.query and not u.fragment
  and u.path in ("","/"))
def connect(dsn):
 import psycopg2
 u=urlparse(dsn)
 if u.scheme not in ("postgres","postgresql") or not u.hostname or not u.hostname.endswith((".neon.tech",".neon.com")):
  raise CheckFailure("database_destination_rejected")
 return psycopg2.connect(dsn,connect_timeout=12,sslmode="verify-full",sslrootcert=os.environ.get("QA_CA_FILE","/etc/ssl/certs/ca-certificates.crt"))
@contextlib.contextmanager
def database(dsn):
 c=connect(dsn)
 try:
  with c:yield c
 finally:c.close()
def timeout(cur):
 cur.execute("SET LOCAL statement_timeout = '8s'")
 cur.execute("SET LOCAL lock_timeout = '3s'")
def read_manifest(dsn):
 with database(dsn) as c:
  with c.cursor() as cur:
   timeout(cur);cur.execute("SELECT fixture_id,sha256,byte_count,created_boot FROM valuapp_qa.objects_v2")
   return {name:{"sha256":sha,"bytes":size,"boot":boot} for name,sha,size,boot in cur.fetchall()}
def save_manifest(dsn,name,key,sha,size,boot):
 with database(dsn) as c:
  with c.cursor() as cur:
   timeout(cur);cur.execute("INSERT INTO valuapp_qa.objects_v2(fixture_id,object_key,sha256,byte_count,created_boot) VALUES(%s,%s,%s,%s,%s) ON CONFLICT(fixture_id) DO NOTHING",(name,key,sha,size,boot))
def postgres_check(dsn,boot):
 payload=b"ValuApp synthetic PostgreSQL durability fixture v2\x00\xff";sha=digest(payload)
 out={"configured":True,"ok":False}
 started=time.monotonic()
 try:
  import psycopg2
  with database(dsn) as c:
   out.update({"tls":bool(c.info.ssl_in_use),"tls_verify_full":c.info.dsn_parameters.get("sslmode")=="verify-full","tls_protocol":c.info.ssl_attribute("protocol")})
   with c.cursor() as cur:
    timeout(cur)
    cur.execute("CREATE SCHEMA IF NOT EXISTS valuapp_qa")
    cur.execute("CREATE TABLE IF NOT EXISTS valuapp_qa.persistence_v2(fixture_id TEXT PRIMARY KEY,payload BYTEA NOT NULL,sha256 TEXT NOT NULL,boot TEXT NOT NULL,updates BIGINT NOT NULL DEFAULT 0)")
    cur.execute("CREATE TABLE IF NOT EXISTS valuapp_qa.objects_v2(fixture_id TEXT PRIMARY KEY,object_key TEXT NOT NULL,sha256 TEXT NOT NULL,byte_count BIGINT NOT NULL,created_boot TEXT NOT NULL)")
    cur.execute("CREATE TABLE IF NOT EXISTS valuapp_qa.counter_v2(fixture_id TEXT PRIMARY KEY,value BIGINT NOT NULL)")
    cur.execute("SELECT sha256,boot FROM valuapp_qa.persistence_v2 WHERE fixture_id=%s",("durable-v2",));old=cur.fetchone()
    out["persisted_from_prior_boot"]=bool(old and old[0]==sha and old[1]!=boot)
    cur.execute("INSERT INTO valuapp_qa.persistence_v2(fixture_id,payload,sha256,boot) VALUES(%s,%s,%s,%s) ON CONFLICT(fixture_id) DO UPDATE SET payload=EXCLUDED.payload,sha256=EXCLUDED.sha256,boot=EXCLUDED.boot,updates=persistence_v2.updates+1",("durable-v2",psycopg2.Binary(payload),sha,boot))
  # A new TLS connection proves committed data is visible outside the writer transaction.
  with database(dsn) as c:
   with c.cursor() as cur:
    timeout(cur);cur.execute("SELECT payload,sha256 FROM valuapp_qa.persistence_v2 WHERE fixture_id=%s",("durable-v2",));row=cur.fetchone()
    out["committed_binary_integrity"]=bool(row and bytes(row[0])==payload and row[1]==sha)
  rollback_id="rollback-"+boot
  c=connect(dsn)
  try:
   with c.cursor() as cur:
    timeout(cur);cur.execute("INSERT INTO valuapp_qa.counter_v2(fixture_id,value) VALUES(%s,1)",(rollback_id,))
   c.rollback()
   with c.cursor() as cur:
    timeout(cur);cur.execute("SELECT count(*) FROM valuapp_qa.counter_v2 WHERE fixture_id=%s",(rollback_id,));out["rollback_verified"]=cur.fetchone()[0]==0
  finally:c.close()
  counter="concurrency-"+boot
  with database(dsn) as c:
   with c.cursor() as cur:timeout(cur);cur.execute("INSERT INTO valuapp_qa.counter_v2(fixture_id,value) VALUES(%s,0)",(counter,))
  barrier=Barrier(2)
  def worker(_):
   with database(dsn) as c:
    with c.cursor() as cur:
     timeout(cur)
     barrier.wait(timeout=15)
     for _ in range(3):cur.execute("UPDATE valuapp_qa.counter_v2 SET value=value+1 WHERE fixture_id=%s",(counter,))
  with ThreadPoolExecutor(max_workers=2) as executor:list(executor.map(worker,range(2)))
  with database(dsn) as c:
   with c.cursor() as cur:
    timeout(cur);cur.execute("SELECT value FROM valuapp_qa.counter_v2 WHERE fixture_id=%s",(counter,));out["concurrent_atomic_updates"]=cur.fetchone()[0]==6
    cur.execute("DELETE FROM valuapp_qa.counter_v2 WHERE fixture_id=%s",(counter,))
  out["ok"]=out.get("tls_protocol")=="TLSv1.3" and all(out.get(k) for k in ("tls","tls_verify_full","committed_binary_integrity","rollback_verified","concurrent_atomic_updates"))
 except Exception as exc:out["error_type"]=type(exc).__name__
 out["seconds"]=round(time.monotonic()-started,3)
 return out

def read_object(s3,bucket,key):
 from botocore.exceptions import ClientError
 try:response=s3.get_object(Bucket=bucket,Key=key)
 except ClientError as exc:
  if exc.response.get("ResponseMetadata",{}).get("HTTPStatusCode")==404:return None
  raise
 try:
  data=response["Body"].read(MAX_OBJECT_BYTES+1)
  if len(data)>MAX_OBJECT_BYTES:raise CheckFailure("object_size_limit")
  return data,response.get("Metadata",{})
 finally:response["Body"].close()

def png_fixture():
 def chunk(kind,data):return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data)&0xffffffff)
 return b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",1,1,8,6,0,0,0))+chunk(b"IDAT",zlib.compress(b"\x00\x20\x50\x90\xff"))+chunk(b"IEND",b"")

def objects_check(artifacts,boot,dsn=None):
 out={"configured":False,"ok":False,"restart_persistence_verified":False}
 keys=("QA_S3_ENDPOINT","QA_S3_BUCKET","QA_S3_ACCESS_KEY_ID","QA_S3_SECRET_ACCESS_KEY","QA_S3_REGION")
 if not all(os.environ.get(k) for k in keys):return out
 out["configured"]=True;started=time.monotonic()
 try:
  import boto3
  from botocore.config import Config
  from botocore import UNSIGNED
  from botocore.exceptions import ClientError
  endpoint=os.environ["QA_S3_ENDPOINT"];region=os.environ["QA_S3_REGION"];bucket=os.environ["QA_S3_BUCKET"]
  if not allowed_endpoint(endpoint,region) or bucket!="valuapp-qa":raise CheckFailure("storage_destination_rejected")
  config={"connect_timeout":8,"read_timeout":8,"retries":{"max_attempts":1},"s3":{"addressing_style":"path"}}
  common={"endpoint_url":endpoint,"region_name":region,"verify":True}
  s3=boto3.client("s3",**common,aws_access_key_id=os.environ["QA_S3_ACCESS_KEY_ID"],aws_secret_access_key=os.environ["QA_S3_SECRET_ACCESS_KEY"],config=Config(signature_version="s3v4",**config))
  anonymous=boto3.client("s3",**common,aws_access_key_id="",aws_secret_access_key="",config=Config(signature_version=UNSIGNED,**config))
  manifests=read_manifest(dsn) if dsn else {}
  png=png_fixture()
  pdf=artifacts.get("report_pdf",b"")
  if not pdf.startswith(b"%PDF-"):raise CheckFailure("real_synthetic_pdf_fixture_required")
  fixtures={"report.pdf":(pdf,"application/pdf"),"pixel.png":(png,"image/png"),"binary.bin":(bytes(range(256))*256,"application/octet-stream")}
  checks={}
  for name,(generated,mime) in fixtures.items():
   key=PREFIX+name;prior=manifests.get(name);previous=read_object(s3,bucket,key)
   if previous is None and prior:raise CheckFailure("previously_recorded_object_missing")
   if previous is None:
    expected=digest(generated)
    s3.put_object(Bucket=bucket,Key=key,Body=generated,ContentType=mime,CacheControl="private, no-store",Metadata={"sha256":expected,"fixture":"portable-v2","created-boot":boot})
   else:
    expected=prior["sha256"] if prior else previous[1].get("sha256")
    if previous[1].get("fixture")!="portable-v2" or expected!=digest(previous[0]):raise CheckFailure("previous_object_integrity_failed")
   current=read_object(s3,bucket,key)
   integrity=bool(current and digest(current[0])==expected)
   denied=False
   try:
    response=anonymous.get_object(Bucket=bucket,Key=key);response["Body"].close()
   except ClientError as exc:denied=exc.response.get("ResponseMetadata",{}).get("HTTPStatusCode") in (401,403,404)
   checks[name]={"bytes":len(current[0]) if current else 0,"integrity":integrity,"anonymous_denied":denied,"previously_present":previous is not None,"prior_postgres_manifest_matches":bool(prior and prior["sha256"]==expected and prior["bytes"]==len(current[0])),"prior_boot_differs":bool(prior and prior["boot"]!=boot)}
   if not integrity or not denied:raise CheckFailure("storage_integrity_or_privacy_failed")
   if dsn:save_manifest(dsn,name,key,expected,len(current[0]),current[1].get("created-boot",boot))
  out["files"]=checks;out["ok"]=True
  out["restart_persistence_verified"]=all(x["previously_present"] and x["prior_postgres_manifest_matches"] and x["prior_boot_differs"] for x in checks.values())
 except Exception as exc:out["error_type"]=type(exc).__name__
 out["seconds"]=round(time.monotonic()-started,3)
 return out

def run(artifacts=None,boot_id=None):
 boot=boot_id or uuid.uuid4().hex
 dsn=os.environ.get("QA_DATABASE_URL")
 pg=postgres_check(dsn,boot) if dsn else {"configured":False,"ok":False}
 return {"schema_version":2,"boot_id":boot,"postgres":pg,"objects":objects_check(artifacts or {},boot,dsn if pg.get("ok") else None)}
if __name__=="__main__":print(json.dumps(run()))
