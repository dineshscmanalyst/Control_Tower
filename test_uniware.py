import unittest
from unittest.mock import Mock
from fastapi.testclient import TestClient
from uniware import Uniware, create_app, HTTPError, SEARCH

def auth(value):
    return dict(access_token=value,refresh_token='rotated-'+value,expires_in=1800)

def error(code):
    return HTTPError('https://invalid/?secret',code,'private',{},None)

ok=dict(successful=True,totalRecords=21,elements=[{'name':'private'}])

class Tests(unittest.TestCase):
    def setUp(self):
        self.u=Uniware('example','sample','fake_password')
        self.u.call=Mock(side_effect=[auth('one'),ok])
    def test_frontend(self):
        with TestClient(create_app(self.u),base_url='http://127.0.0.1') as client:
            page=client.get('/').text
            self.assertIn('ucStatus',page)
            self.assertNotIn('fake_password',page)
            for _ in range(3):
                result=client.get('/api/uniware/orders').json()
                self.assertEqual(set(result),{'orders','state','asOf'})
                self.assertEqual(result['orders'],21)
            self.assertEqual(self.u.call.call_count,2)
            first,second=self.u.call.call_args_list
            self.assertNotIn('fake_password',first.args[0])
            self.assertEqual(first.args[1]['password'],'fake_password')
            self.assertEqual(second.args[0],SEARCH)
            self.assertTrue(second.args[2]['fromDate'].endswith('18:30:00.000Z'))
            self.assertEqual(client.get('/uniware.py').status_code,404)
            self.assertEqual(client.get('/',headers={'host':'external.invalid'}).status_code,400)
    def test_refresh(self):
        self.u.call.side_effect=[auth('one'),error(401),auth('two'),ok]
        self.assertEqual(self.u.snapshot()['orders'],21)
        self.assertIn('refresh_token=rotated-one',self.u.call.call_args_list[2].args[0])
        self.assertEqual(self.u.refresh,'rotated-two')
    def test_invalid_refresh(self):
        self.u.call.side_effect=[auth('one'),error(400),auth('two')]
        self.u.token()
        self.u.expiry=0
        self.assertEqual(self.u.token(),'two')
    def test_stale(self):
        self.u.snapshot()
        self.u.next_check=0
        self.u.call.side_effect=[error(429)]
        result=self.u.snapshot()
        self.assertEqual(result['orders'],21)
        self.assertEqual(result['state'],'Uniware HTTP 429')
    def test_invalid(self):
        self.u.call.side_effect=[auth('one'),{'successful':False,'totalRecords':0}]
        self.assertNotIn('orders',self.u.snapshot())
    def test_host(self):
        with self.assertRaises(ValueError):
            Uniware('example.com/path','x','y')
if __name__=='__main__':
    unittest.main()
