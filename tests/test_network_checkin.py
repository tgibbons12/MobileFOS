"""Timetable direction/filter coverage and trip check-in retry safety."""
import csv
import os
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['DATABASE_URL']='sqlite:///'+str(Path(tempfile.mkdtemp())/'test.db')
os.environ['SECRET_KEY']='network-checkin-tests'
os.environ['FOS_ENV']='development'
import server
from network_search import search_network

class Features(unittest.TestCase):
    def test_network(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'routes.csv'
            with path.open('w',newline='') as stream:
                writer=csv.writer(stream)
                writer.writerow(['']*16)
                writer.writerow(['DOM','320/D','321N','100','101','MIA','SAN','','','0900','1200','0600','1300','2100','0500','NAC'])
                writer.writerow(['DOM','E175','E75','200','201','MIA','SAN','','','1000','1300','0600','1400','2200','0500','EMY'])
            self.assertEqual(search_network({},path)['total'],4)
            result=search_network({'origin':'san','operator':'NAC'},path)
            self.assertEqual(result['results'][0]['flight'],'101')
            self.assertEqual(result['results'][0]['departure'],'1300')
            self.assertEqual(search_network({'fleet':'E175','destination':'SAN'},path)['total'],1)
            self.assertEqual(search_network({'flight':'999'},path)['total'],0)
            self.assertEqual(search_network({'page':'1'},path)['results'],[])

    def test_checkin(self):
        def account(name):
            client=server.app.test_client(); client.get('/login')
            with client.session_transaction() as session:
                client.environ_base['HTTP_X_CSRF_TOKEN']=session['csrf_token']
            client.post('/register',data={'username':name,'password':'password123'})
            return client
        client,other=account('pilot'),account('other')
        with server.app.app_context():
            owner=server.User.query.filter_by(username='pilot').one()
            server.db.session.add(server.PbsImport(user_id=owner.id,sequences=[{'seq':'111','duty_days':[]},{'seq':'222','duty_days':[]}]))
            server.db.session.commit()
        url='/pbs/sequences/111/pick-up'
        self.assertEqual(other.post(url).status_code,404)
        first=client.post(url); self.assertEqual(first.status_code,200)
        again=client.post(url); self.assertTrue(again.json['already_checked_in'])
        self.assertEqual(first.json['signed_at'],again.json['signed_at'])
        self.assertEqual(client.post('/pbs/sequences/222/pick-up').status_code,400)
        with server.app.app_context(): self.assertEqual(server.TripCheckIn.query.count(),1)
        client.post('/pbs/sequences/111/close')
        self.assertEqual(client.post('/pbs/sequences/222/pick-up').status_code,200)
        self.assertEqual(client.get('/network/search?page=no').status_code,400)

if __name__=='__main__': unittest.main()
