import os, tempfile, unittest, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
temp=tempfile.TemporaryDirectory()
os.environ['DATABASE_PATH']=str(Path(temp.name)/'test.db')
from fastapi.testclient import TestClient
from app import app
from engine import analyze,normalize,sample

class AuditTests(unittest.TestCase):
    def test_rules_and_score(self):
        data=sample(); results=analyze(data)
        self.assertEqual(len(results),85)
        self.assertTrue(any(r['risk']=='High' for r in results))
        self.assertTrue(any(f['code']=='Duplicate invoice' for r in results for f in r['flags']))
        self.assertTrue(all(0<=r['score']<=100 for r in results))
    def test_invalid_amount(self):
        with self.assertRaises(ValueError): normalize(dict(invoice_id='A',vendor='B',invoice_date='2026-12-01',amount='NaN'))
    def test_end_to_end(self):
        with TestClient(app) as c:
            self.assertEqual(c.get('/api/workspace').status_code,401)
            self.assertEqual(c.post('/api/auth/register',json={'email':'audit@example.test','password':'verylongpassword','name':'Analyst'}).status_code,200)
            rows=c.get('/api/workspace').json()['rows']
            self.assertEqual(len(rows),85)
            key=rows[0]['id']
            self.assertEqual(c.patch(f'/api/invoices/{key}',json={'status':'Resolved','note':'Checked'}).status_code,200)
            self.assertEqual(c.get('/api/workspace').json()['rows'][0]['status'],'Resolved')
            self.assertIn('Checked',c.get('/api/export').text)
            with TestClient(app) as other:
                other.post('/api/auth/register',json={'email':'other@example.test','password':'verylongpassword','name':'Other'})
                self.assertEqual(other.patch(f'/api/invoices/{key}',json={'status':'Resolved'}).status_code,404)
            csv=b'invoice_id,vendor,invoice_date,amount\nX,Vendor,2026-12-01,100\n'
            self.assertEqual(c.post('/api/import',files={'file':('test.csv',csv,'text/csv')}).status_code,200)
            self.assertEqual(len(c.get('/api/workspace').json()['rows']),1)
            self.assertEqual(c.post('/api/logout').status_code,200)
            self.assertEqual(c.get('/api/workspace').status_code,401)
            self.assertEqual(c.post('/api/auth/login',json={'email':'audit@example.test','password':'verylongpassword'}).status_code,200)
            self.assertEqual(len(c.get('/api/workspace').json()['rows']),1)
if __name__=='__main__': unittest.main()
