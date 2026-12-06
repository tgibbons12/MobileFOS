"""DECS viewer shares the aircraft packet and enforces flight ownership."""
import hashlib
import unittest
import copy
from unittest.mock import patch
from datetime import datetime, timezone
from flask import Flask, g
from flask_login import LoginManager, current_user
from models import db, User, Leg, ReleaseCache
from aircraft_exchange import register


class DecsPacketTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(SECRET_KEY='test-only', SQLALCHEMY_DATABASE_URI='sqlite://', TESTING=True)
        db.init_app(self.app)
        login = LoginManager(self.app)
        @login.user_loader
        def load_user(identifier):
            return db.session.get(User, int(identifier))
        def owned(identifier):
            return Leg.query.filter_by(id=identifier, user_id=current_user.id).first()
        register(self.app, db, Leg, ReleaseCache, owned, lambda code: code, lambda row, payload=None: {'planned': True})
        self.context = self.app.app_context(); self.context.push()
        db.create_all()
        owner = User(username='owner', password_hash='test')
        other = User(username='other', password_hash='test')
        db.session.add_all([owner, other]); db.session.flush()
        self.owner_id, self.other_id = owner.id, other.id
        data = dict(flight_number='1914', origin='KDCA', destination='KMSP', dep_date='2026-10-28', aircraft_auth={'token_hash': hashlib.sha256(b'device-secret').hexdigest()}, aircraft_state={'updatedAt':'2026-10-28T14:01:00Z', 'reports':{'r1':{'body':{'message':'<script>unsafe</script>'}}}})
        leg = Leg(user_id=owner.id, flight_number='1914', data=data)
        db.session.add(leg); db.session.flush(); self.leg_id = leg.id
        db.session.add(ReleaseCache(leg_id=leg.id, filename='release.pdf', generated_at=datetime(2026,10,28,14,tzinfo=timezone.utc), payload={'aircraft_release':{'token':'release-id','revision':'2','empId':'123'}, 'takeoff_performance':{'runways':[]},'wb_pdf_b64':'document-data'}))
        db.session.commit()
        self.client = self.app.test_client()
        self.url = f'/fos/{leg.id}/decs-packet?format=json'

    def tearDown(self):
        db.session.remove(); db.drop_all(); self.context.pop()

    def login(self, identifier):
        g.pop('_login_user', None)
        with self.client.session_transaction() as session:
            session['_user_id'] = str(identifier); session['_fresh'] = True

    def test_access_controls(self):
        self.assertEqual(self.client.get(self.url).status_code, 401)
        self.login(self.other_id)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_same_packet_and_download_without_device_secrets(self):
        self.login(self.owner_id)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        device = self.client.get(f'/api/aircraft/{self.leg_id}?documents=1', headers={'Authorization':'Bearer device-secret'})
        self.assertEqual(response.json, device.json)
        self.assertEqual(response.json['sync']['lastAircraftUpdateAt'], '2026-10-28T14:01:00Z')
        self.assertTrue(response.json['sync']['cciReleaseGeneratedAt'].endswith('+00:00'))
        self.assertNotIn('aircraft_auth', response.get_data(as_text=True))
        self.assertNotIn('device-secret', response.get_data(as_text=True))
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        download = self.client.get(self.url+'&download=1')
        self.assertEqual(download.json, response.json)
        self.assertIn('DECS-packet-', download.headers['Content-Disposition'])

    def test_release_scoped_fmc_uplink_in_json_and_xml(self):
        self.login(self.owner_id)
        cache = ReleaseCache.query.filter_by(leg_id=self.leg_id).first()
        flight = dict(flight='1914', orig='KDCA', dest='KMSP', date='2026-10-28')
        uplink = dict(schemaVersion=1, flight=flight, releaseId='release-id', revision='2',
                      route={'text':'DCT TEST'}, winds={'navlog':[]})
        cache.payload = {**cache.payload, 'fmc_uplink':uplink}; db.session.commit()
        self.assertEqual(self.client.get(self.url).json['fmcUplink'], {**uplink, 'takeoffReference':None})
        tps = dict(flight=flight, releaseId='release-id', revision=2, runways=[{'runway':'01', 'configurations':[{'flaps':'5','v1':130,'vr':132,'v2':140}]}])
        with patch('aircraft_exchange.takeoff_data', return_value=tps):
            packet = self.client.get(self.url).json
            self.assertEqual(packet['fmcUplink']['takeoffReference'], packet['takeoffData'])
            self.assertEqual(packet['fmcUplink']['takeoffReference']['runways'][0]['configurations'][0]['v2'],140)
        import xml.etree.ElementTree as ET
        xml = self.client.get(f'/fos/{self.leg_id}/decs-packet?download=1')
        self.assertEqual(ET.fromstring(xml.data).findtext('fmcUplink/route/text'), 'DCT TEST')
        cache.payload = {**cache.payload, 'aircraft_release':{
            'token':'new-release', 'revision':'3', 'empId':'123'}}; db.session.commit()
        self.assertIsNone(self.client.get(self.url).json['fmcUplink'])

    def test_cached_737_tps_cg_reaches_packet_and_device(self):
        import xml.etree.ElementTree as ET
        self.login(self.owner_id)
        cache = ReleaseCache.query.filter_by(leg_id=self.leg_id).first()
        takeoff = dict(release_id='release-id', revision='2', aircraft='B38M',
                       tps_text='*MAX*    N1      TOW CG    STAB\n'
                                'BLD ON   98.2     21.4    X.X\nBLD OFF  99.0\n')
        cache.payload = {**cache.payload, 'takeoff_performance': takeoff}
        db.session.commit()

        data = self.client.get(self.url).json['takeoffData']
        self.assertEqual(data['balance']['plannedTakeoffCgPercentMac'], 21.4)
        self.assertEqual(data['balance']['cgTarget']['basis'], 'TOW')
        device = self.client.get(f'/api/aircraft/{self.leg_id}',
                                 headers={'Authorization': 'Bearer device-secret'})
        self.assertEqual(device.json['takeoffData'], data)
        response = self.client.get(f'/fos/{self.leg_id}/decs-packet?download=1')
        root = ET.fromstring(response.data)
        self.assertEqual(root.findtext('takeoffData/balance/cgTarget/value'), '21.4')

        for updates, expected in (
            ({'calculated': {'cg_display': '22.0'}}, 22),
            ({'tps_text': takeoff['tps_text'].replace('21.4', 'XX.X')}, None),
            ({'aircraft': 'A320'}, None),
        ):
            with self.subTest(updates=updates):
                cache.payload = {**cache.payload, 'takeoff_performance': {**takeoff, **updates}}
                db.session.commit()
                balance = self.client.get(self.url).json['takeoffData']['balance']
                self.assertEqual(balance['plannedTakeoffCgPercentMac'], expected)

    def test_xml_download(self):
        import xml.etree.ElementTree as ET
        self.login(self.owner_id)
        response = self.client.get(f'/fos/{self.leg_id}/decs-packet?download=1')
        self.assertEqual(response.mimetype, 'application/xml')
        root = ET.fromstring(response.data)
        self.assertEqual(root.tag, 'DECSPacket')
        self.assertEqual(root.findtext('flight/flight'), '1914')
        self.assertFalse((root.find('documents/wb_pdf_b64').text or '').strip())
        self.assertEqual(root.findtext('documents/wb_pdf_b64/available'), 'true')
        self.assertIn('.xml',response.headers['Content-Disposition'])
        self.assertNotIn('document-data',response.get_data(as_text=True))

    def undated_disruption(self):
        row = db.session.get(Leg,self.leg_id)
        row.dep_date = ''
        row.data = {**row.data,'seq':'1000*','origin':'KPHL','destination':'KPLS','dep_date':'','date':''}
        db.session.commit()
        return copy.deepcopy(row.data)

    def test_undated_disrupted_phl_pls_packet_is_readable_without_fabricated_identity(self):
        original = self.undated_disruption()
        self.login(self.owner_id)
        with patch('aircraft_exchange.takeoff_data',side_effect=AssertionError('Undated flight must not export takeoff identity')):
            response=self.client.get(self.url)
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json['flight'],dict(flight='1914',orig='KPHL',dest='KPLS',date=None))
            self.assertIn('Departure date is not set',response.json['identityError'])
            self.assertIsNone(response.json['takeoffData'])
            self.assertIsNone(response.json['acceptance'])
            viewer=self.client.get(f'/fos/{self.leg_id}/decs-packet?format=viewer')
            self.assertEqual(viewer.status_code,200)
            self.assertIn('identityError',viewer.json['packet'])
            xml=self.client.get(f'/fos/{self.leg_id}/decs-packet?download=1')
            self.assertEqual(xml.status_code,200)
            import xml.etree.ElementTree as ET
            self.assertEqual(ET.fromstring(xml.data).find('flight/date').get('nil'),'true')
        self.assertEqual(db.session.get(Leg,self.leg_id).data,original)
        row=db.session.get(Leg,self.leg_id); row.data={**row.data,'dep_date':'2026-10-29'};db.session.commit()
        dated=self.client.get(self.url)
        self.assertEqual(dated.status_code,200)
        self.assertEqual(dated.json['flight']['date'],'2026-10-29')
        self.assertNotIn('identityError',dated.json)

    def test_undated_flight_cannot_create_connection_or_use_device_identity(self):
        original=self.undated_disruption()
        self.login(self.owner_id)
        for method in (self.client.get,self.client.post):
            result=method(f'/fos/{self.leg_id}/aircraft')
            self.assertEqual(result.status_code,409)
            self.assertIn('departure date',result.json['error'])
        device=self.client.get(f'/api/aircraft/{self.leg_id}',headers={'Authorization':'Bearer device-secret'})
        self.assertEqual(device.status_code,409)
        self.assertEqual(db.session.get(Leg,self.leg_id).data,original)

    def test_missing_release_is_visible(self):
        ReleaseCache.query.delete(); db.session.commit()
        self.login(self.owner_id)
        packet = self.client.get(self.url).json
        self.assertIsNone(packet['release'])
        self.assertIsNone(packet['takeoffData'])
        self.assertIsNone(packet['sync']['cciReleaseGeneratedAt'])
        self.assertIn('r1', packet['reports'])


if __name__ == '__main__':
    unittest.main()
