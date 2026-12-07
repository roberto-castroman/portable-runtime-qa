"""Bounded startup checks. Synthetic data only. Never report credentials or connection details."""
import hashlib, json, os, time
from urllib.parse import urlparse

def run():
    result={"postgres":{"configured":False,"ok":False},"objects":{"configured":False,"ok":False}}
    dsn=os.environ.get("QA_DATABASE_URL")
    if dsn:
        pg=result["postgres"]
        pg["configured"]=True
        t=time.monotonic()
        try:
            import psycopg2
            u=urlparse(dsn)
            if u.scheme not in ("postgres","postgresql") or not u.hostname or not u.hostname.endswith((".neon.tech",".neon.com")):
                raise ValueError("unexpected destination")
            with psycopg2.connect(dsn,connect_timeout=12,sslmode="verify-full",sslrootcert="/etc/ssl/certs/ca-certificates.crt") as conn:
                with conn.cursor() as cur:
                    cur.execute("SET LOCAL statement_timeout = '8s'")
                    # Verify the client transport, not the pooler-to-backend socket.
                    pg["tls"]=bool(conn.info.ssl_in_use)
                    pg["tls_verify_full"]=conn.info.dsn_parameters.get("sslmode")=="verify-full"
                    pg["tls_protocol"]=conn.info.ssl_attribute("protocol")
                    cur.execute("SELECT label,encode(payload,'hex') FROM valuapp_qa.fixture WHERE id=1")
                    pg["existing_fixture"]=cur.fetchone()==("synthetic-only","56414c554150502d5141")
                    pg["ok"]=pg["tls"] and pg["tls_verify_full"] and pg["existing_fixture"]
            conn.close()
        except Exception as exc:
            pg["error_type"]=type(exc).__name__
            # Fixed diagnostic categories only. Never return the raw exception.
            message=str(exc).lower()
            categories={
                "tls_certificate":("certificate verify failed","certificate verification","root certificate","certificate has expired","does not match host name","certificate file"),
                "authentication":("password authentication failed","authentication failed","invalid password","no password supplied"),
                "channel_binding":("channel binding","channel_binding"),
                "dns":("could not translate host name","name or service not known","temporary failure in name resolution"),
                "network":("connection refused","connection timed out","timeout expired","network is unreachable","server closed the connection","connection reset"),
                "database_role":("role does not exist","database does not exist","does not exist"),
                "ssl":("ssl error","ssl connection","ssl required","tls"),
                "connection_options":("invalid connection option","invalid dsn","invalid uri","invalid integer value"),
                "pooler_startup":("unsupported startup parameter","unsupported startup option"),
                "endpoint":("endpoint is disabled","endpoint is not active","endpoint not found","compute is suspended"),
            }
            pg["diagnostic"]=[name for name,patterns in categories.items() if any(pattern in message for pattern in patterns)] or ["unclassified"]
            del message
        pg["seconds"]=round(time.monotonic()-t,3)
    keys=("QA_S3_ENDPOINT","QA_S3_BUCKET","QA_S3_ACCESS_KEY_ID","QA_S3_SECRET_ACCESS_KEY","QA_S3_REGION")
    if all(os.environ.get(k) for k in keys):
        obj=result["objects"]
        obj["configured"]=True
        t=time.monotonic()
        try:
            import boto3
            from botocore.config import Config
            from botocore import UNSIGNED
            from botocore.exceptions import ClientError
            endpoint=os.environ["QA_S3_ENDPOINT"]
            u=urlparse(endpoint)
            if u.scheme!="https" or not u.hostname or not u.hostname.endswith((".neon.tech",".neon.com")):
                raise ValueError("unexpected destination")
            common=dict(endpoint_url=endpoint,region_name=os.environ["QA_S3_REGION"])
            config=dict(connect_timeout=8,read_timeout=8,retries={"max_attempts":1},s3={"addressing_style":"path"})
            s3=boto3.client("s3",**common,aws_access_key_id=os.environ["QA_S3_ACCESS_KEY_ID"],aws_secret_access_key=os.environ["QA_S3_SECRET_ACCESS_KEY"],config=Config(**config))
            bucket=os.environ["QA_S3_BUCKET"]
            if bucket!="valuapp-qa":
                raise ValueError("unexpected bucket")
            key="qa/persistence-fixture.txt"
            data=b"ValuApp synthetic private storage fixture v1"
            digest=hashlib.sha256(data).hexdigest()
            try:
                existing=s3.get_object(Bucket=bucket,Key=key)
                obj["previously_present"]=hashlib.sha256(existing["Body"].read(1024)).hexdigest()==digest
                existing["Body"].close()
            except ClientError as exc:
                if exc.response.get("ResponseMetadata",{}).get("HTTPStatusCode")!=404:
                    raise
                obj["previously_present"]=False
            s3.put_object(Bucket=bucket,Key=key,Body=data,ContentType="text/plain")
            reply=s3.get_object(Bucket=bucket,Key=key)
            obj["integrity"]=hashlib.sha256(reply["Body"].read(1024)).hexdigest()==digest
            reply["Body"].close()
            anonymous=boto3.client("s3",**common,config=Config(signature_version=UNSIGNED,**config))
            try:
                reply=anonymous.get_object(Bucket=bucket,Key=key)
                reply["Body"].close()
                obj["anonymous_denied"]=False
            except ClientError as exc:
                obj["anonymous_denied"]=exc.response.get("ResponseMetadata",{}).get("HTTPStatusCode") in (401,403,404)
            obj["ok"]=obj["integrity"] and obj["anonymous_denied"]
        except Exception as exc:
            obj["error_type"]=type(exc).__name__
        obj["seconds"]=round(time.monotonic()-t,3)
    return result
if __name__=="__main__":
    print(json.dumps(run()))
