"""Fresh reassignment fills remaining days and can borrow qualified pairing legs."""
import copy
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DATABASE_URL'] = 'sqlite:///' + str(Path(tempfile.mkdtemp(prefix='fos-rebuild-')) / 'test.db')
os.environ['SECRET_KEY'] = 'rebuild-tests-only'
os.environ['FOS_ENV'] = 'development'
import server
import pairing_edit as edit


class Airports:
    def off(self, station): return 0
    def cc(self, station): return 'US'
    def known(self, station): return True


def leg(n, o, d, departure, block=1):
    return dict(f=str(n), o=o, d=d, dep=departure, arr=departure+block,
                blk=block, fleet='320/D', ac='320', opr='NAC')


def published(n, o, d, departure):
    return dict(flight_number=str(n),origin=o,destination=d,dep_local=f'{int(departure):02d}{round(departure%1*60):02d}',
                arr_local=f'{int(departure+1):02d}{round(departure%1*60):02d}',block='1.00',equipment='320')


START = dict(station='PHX',avail=11.5,legs_flown=1,block_flown=2,report_utc=8.5,day_number=1,hbt=0)
NETWORK = [leg(1,'PHX','SFO',12.5),leg(2,'PHX','SAN',12.5),leg(3,'SAN','LAS',14.5),
           leg(4,'LAS','PHX',16.5),leg(5,'PHX','LAX',10),leg(6,'LAX','SFO',12)]
SEQ = dict(seq='1000',_pack_opr='NAC',_pack_fleet='320/D',_pack_base='SFO',duty_days=[
    dict(duty_day=1,report='0830',legs=[dict(published(100,'SFO','PHX',9.5),arr_local='1130',block='2.00'),published(1,'PHX','SFO',12.5)]),
    dict(duty_day=2,report='0900',legs=[published(5,'PHX','LAX',10),published(6,'LAX','SFO',12)])])


class RebuildPairing(unittest.TestCase):
    def setUp(self): self.ap = Airports()

    def test_fill_days_then_most_flights_not_early_home_or_most_block(self):
        network = copy.deepcopy(NETWORK)
        network[0]['blk'] = 5 # More credit cannot outrank a fuller legal pairing.
        routes = edit.rebuild_pairing(SEQ,'SFO',self.ap,network,START)
        self.assertTrue(routes)
        best = routes[0]
        self.assertEqual((best['ends_day'],best['legs_count']),(2,5))
        self.assertEqual([s['leg']['d'] for s in best['steps']],['SAN','LAS','PHX','LAX','SFO'])
        for route in routes:
            steps, _, end, error = edit.replay_picks(self.ap,network,START,route['picks'])
            self.assertIsNone(error)
            self.assertEqual(end['station'],'SFO')
            self.assertEqual(steps,route['steps'])
            self.assertEqual(len({(s['leg']['f'],s['leg']['o'],s['leg']['d'],s['dep']) for s in steps}),len(steps))
            for day in {s['day'] for s in steps}:
                self.assertLessEqual(sum(s['day']==day for s in steps) + (1 if day==1 else 0),4)

    def test_block_is_tiebreak_after_days_and_flight_count(self):
        network = [leg(1,'PHX','SAN',12.5),leg(2,'SAN','SFO',14.5),
                   leg(3,'PHX','LAS',12.5,1.5),leg(4,'LAS','SFO',15.5,1.5)]
        routes = edit.rebuild_pairing(dict(duty_days=[dict(duty_day=1)]),'SFO',self.ap,network,START)
        self.assertEqual((routes[0]['legs_count'],routes[0]['block']),(2,3))
        self.assertEqual(routes[0]['steps'][0]['leg']['d'],'LAS')

    def test_can_fill_more_days_after_manually_reaching_base(self):
        start = dict(START,station='PHX',avail=17.5,legs_flown=4,block_flown=5)
        routes = edit.rebuild_pairing(SEQ,'PHX',self.ap,[leg(7,'PHX','SAN',9),leg(8,'SAN','PHX',11)],start)
        self.assertEqual((routes[0]['ends_day'],routes[0]['legs_count']),(2,2))
        self.assertTrue(routes[0]['picks'][0]['after_rest'])

    def test_empty_initial_day_is_not_counted_as_flying(self):
        start = dict(START,avail=17,legs_flown=0,block_flown=0)
        seq = dict(duty_days=[dict(duty_day=1)])
        routes = edit.rebuild_pairing(seq,'SFO',self.ap,[leg(1,'PHX','SFO',8)],start)
        self.assertTrue(routes[0]['picks'][0]['after_rest'])
        self.assertEqual(routes[0]['ends_day'],1)
        self.assertEqual(routes[0]['extra_days'],0)

    def test_cancellation_is_not_reused_today_and_extra_day_only_if_needed(self):
        seq = dict(duty_days=[dict(duty_day=1)])
        routes = edit.rebuild_pairing(seq,'SFO',self.ap,[leg(1,'PHX','SFO',12.5)],START,exclude=[('1','PHX','SFO')])
        self.assertTrue(routes[0]['picks'][0]['after_rest'])
        self.assertEqual(routes[0]['objective'],'return_fallback')
        self.assertEqual(routes[0]['extra_days'],1)

    def test_include_requires_every_airport_and_unreachable_does_not_fall_back(self):
        self.assertEqual(server._recovery_include(dict(include='san, KSAN LAS'),self.ap),['SAN','LAS'])
        with patch.object(self.ap,'known',return_value=False), self.assertRaisesRegex(ValueError,'Unknown Include airport'):
            server._recovery_include(dict(include='ZZZ'),self.ap)
        routes = edit.rebuild_pairing(SEQ,'SFO',self.ap,NETWORK,START,include=['SAN','LAS'])
        self.assertTrue(routes)
        for route in routes:
            self.assertTrue({'SAN','LAS'} <= {st['leg']['d'] for st in route['steps']})
        self.assertEqual(edit.rebuild_pairing(SEQ,'SFO',self.ap,NETWORK,START,include=['SEA']),[])
        self.assertTrue(edit.rebuild_pairing(SEQ,'SFO',self.ap,NETWORK,START,include=['PHX']))

    def test_required_airport_is_prioritized_beyond_early_departure_cap(self):
        network=[leg(1000+i,'PHX','SAN',12.5+i/1000) for i in range(110)]
        network += [leg(2,'SAN','SFO',15),leg(3,'PHX','LAS',13),leg(4,'LAS','SFO',15)]
        routes=edit.rebuild_pairing(dict(duty_days=[dict(duty_day=1)]),'SFO',self.ap,network,START,include=['LAS'])
        self.assertTrue(routes)
        self.assertTrue(all('LAS' in [step['leg']['d'] for step in route['steps']] for route in routes))

    def test_include_is_respected_by_extra_day_return_fallback(self):
        network = [leg(1,'PHX','SFO',13),leg(2,'PHX','SAN',13),leg(3,'SAN','SFO',15)]
        routes = edit.rebuild_pairing(dict(duty_days=[dict(duty_day=1)]),'SFO',self.ap,
            network,dict(START,block_flown=9),include=['SAN'])
        self.assertTrue(routes)
        self.assertEqual(routes[0]['objective'],'return_fallback')
        self.assertTrue(all('SAN' in [st['leg']['d'] for st in route['steps']] for route in routes))

    def test_new_duty_day_can_start_at_any_clock_time_after_minimum_rest(self):
        network = [leg(i+1,'PHX','SFO',hour) for i,hour in enumerate([0,6,11,12,18])]
        state = dict(station='PHX',avail=0,dlegs_today=1,dblk_today=1,duty_report_utc=-3)
        options = edit.step_options(self.ap,network,state,limit=None)['after_rest']
        self.assertEqual({o['dep_local'] for o in options},{'0000','0600','1130','1200','1800'})
        late = next(o for o in options if o['dep_local']=='1130')
        self.assertAlmostEqual(late['rest_hours'],10)
        self.assertAlmostEqual(late['duty_report_utc'],10.5)
        start = dict(START,avail=0,report_utc=-3,block_flown=1)
        steps,_,end,error = edit.replay_picks(self.ap,network,start,[dict(index=late['index'],after_rest=True,cci_delay_minutes=30)])
        self.assertIsNone(error)
        self.assertEqual((steps[0]['dep'],end['report_utc'],end['day_number']),(11.5,10.5,2))

    def test_manual_search_filters_full_pool_before_limit_and_sorts(self):
        network = [leg(1000+i,'PHX','SFO',6+i/100) for i in range(130)]
        state = dict(station='PHX',avail=0,dlegs_today=0,dblk_today=0,duty_report_utc=-1)
        first = server._recovery_flight_options(self.ap,network,state,None,(),{})
        self.assertEqual((len(first['same_day']),first['same_day_total']),(100,130))
        last = server._recovery_flight_options(self.ap,network,state,None,(),dict(flight_search='1129'))
        self.assertEqual([o['flight_number'] for o in last['same_day']],['1129'])
        self.assertEqual(last['same_day_total'],1)
        city = copy.copy(self.ap); city.city=lambda station: 'San Francisco'
        self.assertTrue(server._recovery_flight_options(city,network,state,None,(),dict(flight_search='Francisco'))['same_day'])
        network = [leg(20,'PHX','SAN',6,1),leg(3,'PHX','LAS',8,2),leg(100,'PHX','SFO',7,.5)]
        for mode, expected in [('flight',['3','20','100']),('block',['100','20','3']),('destination',['3','20','100']),('clock',['20','100','3'])]:
            options=server._recovery_flight_options(self.ap,network,state,None,(),dict(flight_sort=mode))
            self.assertEqual([o['flight_number'] for o in options['same_day']],expected)

    def test_reassignment_rejoins_published_suffix_without_cancelling(self):
        client = server.app.test_client()
        client.get('/login')
        with client.session_transaction() as session:
            client.environ_base['HTTP_X_CSRF_TOKEN'] = session['csrf_token']
        client.post('/register', data={'username':'rejoin-owner','password':'password123'})
        with server.app.app_context():
            user = server.User.query.filter_by(username='rejoin-owner').one()
            server.db.session.add(server.PbsImport(user_id=user.id, sequences=[copy.deepcopy(SEQ)]))
            server.db.session.commit()
        payload = dict(duty_day=1, leg_index=1, kind='reassigned', at='1200')
        with patch.object(server.pairing_engine,'get_route_data',return_value=(copy.deepcopy(NETWORK),self.ap)), patch.object(edit,'rebuild_pairing',return_value=[]):
            initial = client.post('/pbs/sequences/1000/recover-step',json=payload)
            self.assertEqual(initial.status_code,200,initial.json)
            self.assertEqual((initial.json['station'],initial.json['avail_local']),('PHX','1200'))
            self.assertTrue(any(o['flight_number']=='1' for o in initial.json['options']['same_day']))
            # Replace the upcoming leg with PHX-SAN-LAS-PHX, then join day 2.
            picks = [dict(index=index,after_rest=False) for index in (1,2,3)]
            preview = client.post('/pbs/sequences/1000/recover-step',json={**payload,'picks':picks})
            self.assertEqual(preview.status_code,200,preview.json)
            rejoin = preview.json['rejoin']
            self.assertIsNotNone(rejoin)
            self.assertEqual([leg['flight_number'] for leg in rejoin['legs']],['5','6'])
            self.assertEqual(rejoin['from_day'],2)
            result = client.post('/pbs/sequences/1000/recover-accept',
                json={**payload,'tier':'manual','picks':rejoin['picks']})
            self.assertEqual(result.status_code,200,result.json)
            actual = result.json['sequence']
            self.assertEqual([leg['flight_number'] for day in actual['duty_days'] for leg in day['legs']],
                             ['100','2','3','4','5','6'])
        with server.app.app_context():
            user = server.User.query.filter_by(username='rejoin-owner').one()
            stored = server.PbsImport.query.filter_by(user_id=user.id).one().sequences
            self.assertEqual(next(seq for seq in stored if seq['seq']=='1000'),SEQ)

    def test_api_borrows_only_eligible_pairings_preserves_donors_and_prefix(self):
        client = server.app.test_client(); client.get('/login')
        with client.session_transaction() as session:
            client.environ_base['HTTP_X_CSRF_TOKEN'] = session['csrf_token']
        client.post('/register',data={'username':'rebuild-owner','password':'password123'})
        donor = dict(seq='2000',duty_days=[dict(duty_day=1,legs=[published(2,'PHX','SAN',12.5),published(3,'SAN','LAS',14.5),published(4,'LAS','PHX',16.5)])])
        own_donor = dict(seq='1500',_pack_opr='NAC',_pack_fleet='320/D',_pack_base='SFO',
                         duty_days=[dict(duty_day=1,legs=[published(2,'PHX','SAN',12.5)])])
        ineligible = dict(seq='3000',duty_days=[dict(duty_day=1,legs=[published(30,'PHX','SEA',12)])])
        with server.app.app_context():
            user = server.User.query.filter_by(username='rebuild-owner').one()
            user_id=user.id
            server.db.session.add(server.PbsImport(user_id=user_id,sequences=[copy.deepcopy(SEQ),copy.deepcopy(own_donor)]))
            for fleet,opr,sequence in [('320D','NAC',donor),('320I','NAC',ineligible),('737D','NAC',ineligible),('320D','EMY',ineligible)]:
                server.db.session.add(server.PairingPack(user_id=user_id,opr=opr,base='PHX',fleet=fleet,seq_count=1,sequences=[sequence]))
            server.db.session.commit()
        base_network = [copy.deepcopy(NETWORK[0]),copy.deepcopy(NETWORK[4]),copy.deepcopy(NETWORK[5])]
        baseline = copy.deepcopy(base_network)
        payload = dict(duty_day=1,leg_index=0,kind='late_arrival',at='1130',include='SAN, KLAS')
        with patch.object(server.pairing_engine,'get_route_data',return_value=(base_network,self.ap)):
            response=client.post('/pbs/sequences/1000/recover-step',json=payload)
            self.assertEqual(response.status_code,200,response.json)
            self.assertEqual(response.json['include'],['SAN','LAS'])
            for request_body in [dict(payload,include='bad!'),dict(payload,include=22),dict(payload,flight_sort='bad'),dict(payload,flight_sort=['clock']),dict(payload,include=['SAN']*13),dict(payload,flight_search='x'*81)]:
                invalid=client.post('/pbs/sequences/1000/recover-step',json=request_body)
                self.assertEqual(invalid.status_code,400,invalid.json)
            no_match=client.post('/pbs/sequences/1000/recover-step',json=dict(payload,include='SEA'))
            self.assertIsNone(no_match.json['route_home'])
            rejected=client.post('/pbs/sequences/1000/recover-accept',json=dict(payload,picks=[dict(index=0,after_rest=False)],tier='manual'))
            self.assertEqual(rejected.status_code,400,rejected.json)
            self.assertIn('must include',rejected.json['error'])
            incomplete=client.post('/pbs/sequences/1000/recover-step',json=dict(payload,picks=[dict(index=0,after_rest=False)]))
            self.assertFalse(incomplete.json['at_home'])
            self.assertEqual(incomplete.json['include_missing'],['SAN','LAS'])
            with patch.object(edit,'rebuild_pairing') as rebuild:
                only=client.post('/pbs/sequences/1000/recover-step',json=dict(payload,options_only=True,flight_search='SAN',flight_sort='flight'))
                self.assertEqual(only.status_code,200,only.json)
                rebuild.assert_not_called()
                self.assertTrue(all(o['destination']=='SAN' for o in only.json['options']['same_day']))
            best=response.json['route_home'][0]
            self.assertEqual((best['ends_day'],best['legs_count']),(2,5))
            self.assertTrue(any(l['source_pairings'] and l['source_pairings'][0]['seq']=='2000' for l in best['legs']))
            self.assertFalse(any(l['flight_number']=='30' for r in response.json['route_home'] for l in r['legs']))
            partial=client.post('/pbs/sequences/1000/recover-step',json=dict(payload,picks=best['picks'][:1]))
            self.assertEqual(partial.json['include_missing'],['LAS'])
            self.assertTrue(all(any(l['destination']=='LAS' for l in r['legs']) for r in partial.json['route_home']))
            preview=client.post('/pbs/sequences/1000/recover-step',json=dict(payload,picks=best['picks']))
            self.assertEqual(preview.status_code,200,preview.json)
            self.assertTrue(preview.json['at_home'])
            accepted=client.post('/pbs/sequences/1000/recover-accept',json=dict(payload,picks=best['picks'],tier='manual'))
            self.assertEqual(accepted.status_code,200,accepted.json)
        self.assertEqual(base_network,baseline)
        with server.app.app_context():
            stored=server.PbsImport.query.filter_by(user_id=user_id).one().sequences
            self.assertEqual(next(s for s in stored if s['seq']=='1000'),SEQ)
            self.assertEqual(next(s for s in stored if s['seq']=='1500'),own_donor)
            repaired=next(s for s in stored if s['seq']=='1000*')
            self.assertEqual(repaired['duty_days'][0]['legs'][0]['flight_number'],'100')
            self.assertEqual(sum(len(d['legs']) for d in repaired['duty_days']),6)
            self.assertEqual(repaired['duty_days'][0]['legs'][1]['source_pairings'][0]['seq'],'1500')
            self.assertTrue(any(source['seq']=='2000' for day in repaired['duty_days'] for l in day['legs'] for source in l.get('source_pairings',[])))
            self.assertEqual(server.PairingPack.query.filter_by(fleet='320D',opr='NAC').one().sequences,[donor])


if __name__=='__main__': unittest.main()
