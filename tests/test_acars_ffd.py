import hashlib,unittest
from flask import Flask
from flask_login import LoginManager
from models import db,User,Leg,ReleaseCache
from aircraft_exchange import register,apply_update,acars_ffd_record
F={'flight':'831','orig':'KMIA','dest':'KSLC','date':'2026-10-27'}
R={'empId':'263540','revision':'1','token':'release-one'}
B={'kind':'acceptance','source':'ACARS','flight':F,'empId':'263540','revision':'1','releaseToken':'release-one','fit':True}
class AcarsFfd(unittest.TestCase):
 def test_cci_signature_does_not_gain_acars_provenance(self):
  state=apply_update({},dict(B,source='CCI'),R)
  self.assertEqual(state['acceptance']['source'],'CCI')
  self.assertEqual(acars_ffd_record({'fit_for_duty':False},state,dict(B,source='CCI')),{'fit_for_duty':False})
 def test_acars_explicitly_signs_even_when_cci_previously_signed(self):
  state=apply_update({},dict(B,source='CCI'),R,now='2026-10-27T05:00:00+00:00')
  state=apply_update(state,B,R,now='2026-10-27T06:00:00+00:00')
  self.assertEqual(state['acceptance']['source'],'ACARS');self.assertEqual(state['acceptance']['signedAt'],'2026-10-27T06:00:00+00:00')
  again=apply_update(state,B,R,now='2026-10-27T07:00:00+00:00');self.assertEqual(again['acceptance'],state['acceptance'])
 def test_authenticated_packet_sets_visible_cci_ffd_and_rejects_mismatch(self):
  app=Flask(__name__);app.config.update(SECRET_KEY='test',SQLALCHEMY_DATABASE_URI='sqlite://',TESTING=True)
  db.init_app(app);LoginManager(app)
  register(app,db,Leg,ReleaseCache,lambda i:None,lambda a:a,lambda r,p=None:None)
  with app.app_context():
   db.create_all();user=User(username='ffd-test',password_hash='test');db.session.add(user);db.session.flush()
   token='test-token';data={'flight_number':'831','origin':'KMIA','destination':'KSLC','dep_date':'2026-10-27','aircraft_auth':{'token_hash':hashlib.sha256(token.encode()).hexdigest()},'eflightplan_signature':'keep'}
   leg=Leg(user_id=user.id,data=data);db.session.add(leg);db.session.flush();db.session.add(ReleaseCache(leg_id=leg.id,payload={'aircraft_release':R}));db.session.commit()
   client=app.test_client();url=f'/api/aircraft/{leg.id}';headers={'Authorization':'Bearer '+token}
   self.assertEqual(client.post(url,json=B).status_code,401)
   self.assertEqual(client.post(url,headers=headers,json=dict(B,releaseToken='wrong')).status_code,409)
   response=client.post(url,headers=headers,json=B);self.assertEqual(response.status_code,200,response.json)
   db.session.refresh(leg);self.assertTrue(leg.data['fit_for_duty']);self.assertEqual(leg.data['ffd_signed_by'],'ACARS EMP 263540');self.assertEqual(leg.data['ffd_packet']['direction'],'ACARS → CCI');self.assertEqual(leg.data['eflightplan_signature'],'keep')
   self.assertEqual(response.json['acceptance']['source'],'ACARS')
   signed=leg.data['ffd_signed_at'];response=client.post(url,headers=headers,json=B);db.session.refresh(leg);self.assertEqual(leg.data['ffd_signed_at'],signed)
   self.assertEqual(client.post(url,headers=headers,json=dict(B,empId='999')).status_code,409)
   db.session.remove()
if __name__=='__main__':unittest.main()
