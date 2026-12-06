"""Widebody W/B transport bounds and authenticated exchange regression."""
import hashlib
import unittest
from flask import Flask
from flask_login import LoginManager
from models import db, User, Leg, ReleaseCache
from aircraft_exchange import register
from cg_fleets import build_load_packet


def build_a321_target(record, aircraft):
    return build_load_packet(dict(record, fleet_type=aircraft))

class A330PacketTests(unittest.TestCase):
    def record(self, aircraft='A333', zfw=374771):
        return dict(id=1,fleet_type=aircraft,flight_number='741',origin='EGLL',destination='KRDU',dep_date='2026-10-24',planned_cargo_lbs=25230,planned_pax=241,pax_weight_lbs=220,planned_zfw_lbs=zfw)
    def test_a330_ceo_and_neo_complete_loads_have_zfwcg(self):
        for aircraft in ('A333','A339'):
            record=self.record(aircraft)
            packet=build_a321_target(record,aircraft)
            self.assertEqual(packet['aircraft'],aircraft)
            self.assertEqual(packet['aim_cg']['basis'],'ZFW')
            self.assertEqual(packet['wbd_load']['planned']['zfw_lbs'],374771)
            actual=packet['wbd_load']['actual']
            self.assertEqual(actual['forward_lbs']+actual['aft_lbs'],actual['cargo_lbs'])
            self.assertEqual(packet,build_a321_target(record,aircraft))
    def test_narrowbody_bound_is_not_relaxed(self):
        with self.assertRaisesRegex(ValueError,'outside supported'):
            build_a321_target(self.record('A321'),'A321')
    def test_widebody_still_rejects_outlier_and_nonfinite_inputs(self):
        for zfw in (500001,float('nan'),float('inf'),-1):
            with self.assertRaises(ValueError):build_a321_target(self.record(zfw=zfw),'A333')
    def test_authenticated_exchange_returns_a330_load_and_explains_failure(self):
        app=Flask(__name__);app.config.update(SECRET_KEY='test',SQLALCHEMY_DATABASE_URI='sqlite://',TESTING=True)
        db.init_app(app);LoginManager(app)
        register(app,db,Leg,ReleaseCache,lambda i:None,lambda a:a,lambda r,p=None:build_load_packet(r,p))
        with app.app_context():
            db.create_all()
            user=User(username='a330-test',password_hash='test');db.session.add(user);db.session.flush()
            token='test-token';record=self.record();record['aircraft_auth']={'token_hash':hashlib.sha256(token.encode()).hexdigest()}
            leg=Leg(user_id=user.id,data=record);db.session.add(leg);db.session.commit();leg_id=leg.id
            client=app.test_client();url=f'/api/aircraft/{leg_id}';headers={'Authorization':'Bearer '+token}
            self.assertEqual(client.get(url).status_code,401)
            reply=client.get(url,headers=headers)
            self.assertEqual(reply.status_code,200);self.assertIsNone(reply.json['loadError'])
            self.assertEqual(reply.json['loadPacket']['wbd_load']['planned']['zfw_lbs'],374771)
            leg.data={**leg.data,'planned_zfw_lbs':999999};db.session.commit()
            reply=client.get(url,headers=headers)
            self.assertIsNone(reply.json['loadPacket']);self.assertIn('outside supported',reply.json['loadError'])
            db.session.remove()

if __name__=='__main__':unittest.main()
