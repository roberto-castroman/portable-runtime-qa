import json,os,struct,sys,types,unittest,zlib
from unittest.mock import patch
import persistence_qa as qa

class TestSafetyAndEvidence(unittest.TestCase):
 def test_destinations_require_tls_neon_and_correct_region(self):
  good='https://br-synthetic.storage.c-6.us-east-2.aws.neon.tech'
  self.assertTrue(qa.allowed_endpoint(good,'us-east-2'))
  for bad in [good.replace('https:','http:'),good.replace('https://','https://user:secret@'),good+':8443',good+'/other',good+'?token=secret',good.replace('.neon.tech','.neon.tech.evil.example')]:
   self.assertFalse(qa.allowed_endpoint(bad,'us-east-2'))
  self.assertFalse(qa.allowed_endpoint(good,'us-west-2'))
 def test_unconfigured_does_not_claim_success(self):
  with patch.dict(os.environ,{},clear=True):
   r=qa.run()
  self.assertFalse(r['postgres']['configured']);self.assertFalse(r['objects']['configured'])
  self.assertFalse(r['objects']['restart_persistence_verified'])
 def test_connection_errors_do_not_disclose_credentials(self):
  secret='secret-password-never-print'
  with patch.dict(sys.modules,{'psycopg2':types.SimpleNamespace()}),patch.object(qa,'connect',side_effect=RuntimeError(secret)):
   r=qa.postgres_check('unused','boot-test')
  self.assertFalse(r['ok']);self.assertEqual(r['error_type'],'RuntimeError');self.assertNotIn(secret,json.dumps(r))
 def test_generated_image_has_valid_png_chunks_and_pixel(self):
  data=qa.png_fixture();self.assertEqual(data[:8],b'\x89PNG\r\n\x1a\n')
  offset=8;image=b'';names=[]
  while offset<len(data):
   length=struct.unpack('>I',data[offset:offset+4])[0];kind=data[offset+4:offset+8];payload=data[offset+8:offset+8+length]
   crc=struct.unpack('>I',data[offset+8+length:offset+12+length])[0]
   self.assertEqual(crc,zlib.crc32(kind+payload)&0xffffffff);names.append(kind)
   if kind==b'IDAT':image+=payload
   offset+=length+12
  self.assertEqual(names,[b'IHDR',b'IDAT',b'IEND']);self.assertEqual(len(zlib.decompress(image)),5)
 def test_object_body_is_closed_even_on_size_violation(self):
  class ClientError(Exception):pass
  class Body:
   closed=False
   def read(self,n):return b'x'*(qa.MAX_OBJECT_BYTES+1)
   def close(self):self.closed=True
  body=Body();client=types.SimpleNamespace(get_object=lambda **kw:{'Body':body})
  with patch.dict(sys.modules,{'botocore.exceptions':types.SimpleNamespace(ClientError=ClientError)}):
   with self.assertRaises(qa.CheckFailure):qa.read_object(client,'valuapp-qa','fixture')
  self.assertTrue(body.closed)
 def test_database_context_closes_on_exception(self):
  class Connection:
   closed=False
   def __enter__(self):return self
   def __exit__(self,*args):return False
   def close(self):self.closed=True
  c=Connection()
  with patch.object(qa,'connect',return_value=c):
   with self.assertRaises(ValueError):
    with qa.database('unused'):raise ValueError('test')
  self.assertTrue(c.closed)

if __name__=='__main__':unittest.main()
