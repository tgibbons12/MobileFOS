"""Recovery search, qualification boundaries and acceptance use the same rules."""
import copy
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['DATABASE_URL'] = 'sqlite:///' + str(Path(tempfile.mkdtemp(prefix='fos-recovery-')) / 'test.db')
os.environ['SECRET_KEY'] = 'recovery-tests-only'
os.environ['FOS_ENV'] = 'development'
import server
import pairing_engine as engine
import pairing_edit as edit


class Airports:
    def off(self, station): return 0
    def known(self, station): return True
    def cc(self, station): return "US"


class InternationalAirports(Airports):
    def cc(self, station):
        return {'MEX': 'MX', 'AUS': 'US', 'YUL': 'CA'}.get(station, 'US')


def leg(number, origin, destination, departure, block=1):
    return dict(f=str(number), o=origin, d=destination, dep=departure,
                arr=departure+block, blk=block, fleet='320/D', ac='320', opr='NAC')


START = dict(station='PHX', avail=11.5, legs_flown=1, block_flown=2,
             report_utc=8.5, day_number=1, hbt=0)
SEQ = dict(seq='9991', _pack_opr='NAC', _pack_fleet='320/I', duty_days=[
    dict(duty_day=1, date='09/22/26', report='0830', legs=[
        dict(flight_number='100', origin='SFO', destination='PHX', dep_local='0930',
             arr_local='1130', block='2.00', equipment='320', da='1/1')])])


class RecoveryRoutes(unittest.TestCase):
    def setUp(self):
        self.ap = Airports()

    def test_final_day_and_earlier_than_original_finish(self):
        network = [leg(1, 'PHX', 'SFO', 12.5)]
        for final_day in (1, 4):
            seq = dict(duty_days=[dict(duty_day=final_day)])
            routes = edit.route_home(seq, 'SFO', self.ap, network, START, max_extra=0)
            self.assertEqual(len(routes), 1)
            self.assertEqual(routes[0]['ends_day'], 1)
            self.assertEqual(routes[0]['extra_days'], 0)

    def test_builder_fudge_and_cci_operational_mct_are_separate(self):
        ap = InternationalAirports()
        self.assertEqual(engine.mct_after_arrival(ap, 'MIA', 'AUS'), .45)
        self.assertEqual(engine.mct_after_arrival(ap, 'MIA', 'AUS', operational=True), .5)
        self.assertEqual(engine.mct_after_arrival(ap, 'MEX', 'AUS'), .95)
        self.assertEqual(engine.mct_after_arrival(ap, 'MEX', 'AUS', operational=True), 1.0)
        self.assertEqual(engine.mct_after_arrival(
            ap, 'MEX', 'AUS', operational=True, regional=True), .5)

    def test_arrival_order_and_domestic_connections(self):
        network = [leg(1,'PHX','ANC',12.5,5), leg(2,'ANC','SFO',19,4),
                   leg(3,'PHX','SAN',12.5), leg(4,'SAN','SFO',14.5),
                   leg(5,'PHX','SFO',14)]
        routes = edit.route_home(SEQ,'SFO',self.ap,network,START)
        self.assertEqual([s['leg']['d'] for s in routes[0]['steps']], ['SFO'])
        self.assertIn(['SAN','SFO'], [[s['leg']['d'] for s in r['steps']] for r in routes])
        self.assertTrue(all(r['extra_days'] == 0 for r in routes))
        for route in routes:
            steps, _, _, error = edit.replay_picks(self.ap,network,START,route['picks'])
            self.assertIsNone(error)
            self.assertEqual(steps,route['steps'])

    def test_rest_when_remaining_block_is_exhausted(self):
        network = [leg(1,'PHX','SFO',12.5,2)]
        start = dict(START, block_flown=8)
        routes = edit.route_home(SEQ,'SFO',self.ap,network,start)
        self.assertTrue(routes)
        self.assertTrue(routes[0]['picks'][0]['after_rest'])
        self.assertEqual(routes[0]['ends_day'],2)
        self.assertIsNotNone(edit.replay_picks(self.ap,network,start,[dict(index=0,after_rest=False)])[3])

    def test_cancelled_today_not_cancelled_tomorrow(self):
        network = [leg(1,'PHX','SFO',12.5)]
        excluded = [('1','PHX','SFO')]
        routes = edit.route_home(SEQ,'SFO',self.ap,network,START,exclude=excluded)
        self.assertTrue(routes[0]['picks'][0]['after_rest'])
        self.assertIsNotNone(edit.replay_picks(self.ap,network,START,
                            [dict(index=0,after_rest=False)],exclude=excluded)[3])

    def test_unreported_duty_starts_with_departure(self):
        start = dict(START, avail=8, legs_flown=0, block_flown=0, report_utc=7)
        steps, _, end, error = edit.replay_picks(self.ap,[leg(1,'PHX','SFO',17)],start,
                                               [dict(index=0,after_rest=False)])
        self.assertIsNone(error)
        self.assertEqual(end['report_utc'],17-engine.Rules.BRIEF)
        self.assertEqual(steps[0]['day'],1)

    def test_cci_applies_only_nine_minutes_needed_and_keeps_day_five(self):
        network = [
            # Zero-offset test airports use local-clock spans here; the real
            # network stores the same legs as 2:15/2:13 in UTC.
            leg(1586, 'AUS', 'MEX', 15, 1.25),
            leg(1586, 'MEX', 'AUS', 17.25, 3.2167),
        ]
        start = dict(
            station='AUS', avail=14.65, legs_flown=1, block_flown=3.15,
            dlegs_today=1, dblk_today=3.15, report_utc=11.5,
            duty_report_utc=11.5, day_number=5, hbt=0,
            last_origin='MIA', last_equipment='321E',
        )
        planned = dict(flight_number='1586', origin='AUS', destination='MEX')
        option = edit.step_options(self.ap, network, start, planned=planned)['planned']['as_planned']
        self.assertTrue(option['legal'])
        self.assertEqual(option['dep_local'], '1509')
        self.assertEqual(option['cci_delay_minutes'], 9)

        picks = [dict(index=0, after_rest=False, cci_delay_minutes=9),
                 dict(index=1, after_rest=False)]
        steps, rests, end, error = edit.replay_picks(self.ap, network, start, picks)
        self.assertIsNone(error)
        self.assertEqual(rests, [])
        self.assertEqual([step['day'] for step in steps], [5, 5])
        self.assertEqual(end['station'], 'AUS')
        self.assertEqual(end['day_number'], 5)

    def test_authorized_schedule_delay_is_the_planned_recovery_time(self):
        network = [leg(1586, 'AUS', 'MEX', 15, 1.25)]
        start = dict(
            station='AUS', avail=15.15, legs_flown=1, block_flown=3.15,
            dlegs_today=1, dblk_today=3.15, report_utc=11.5,
            duty_report_utc=11.5, day_number=5, hbt=0,
            last_origin='MIA', last_equipment='321E',
        )
        planned = dict(flight_number='1586', origin='AUS', destination='MEX',
                       est_out='1509')
        option = edit.step_options(self.ap, network, start, planned=planned)['planned']['as_planned']
        self.assertEqual(option['dep_local'], '1509')
        self.assertEqual(option['cci_delay_minutes'], 0)

    def test_cci_hold_does_not_rescue_more_than_fifteen_minute_shortfall(self):
        network = [leg(1586, 'AUS', 'MEX', 15, 2.25)]
        start = dict(
            station='AUS', avail=14.85, legs_flown=1, block_flown=3.15,
            dlegs_today=1, dblk_today=3.15, report_utc=11.5,
            duty_report_utc=11.5, day_number=5, hbt=0,
            last_origin='MIA', last_equipment='321E',
        )
        planned = dict(flight_number='1586', origin='AUS', destination='MEX')
        option = edit.step_options(self.ap, network, start, planned=planned)['planned']['as_planned']
        self.assertFalse(option['legal'])
        self.assertGreater(option['dep_utc'], 24)

    def test_schedule_delay_preview_and_authorization_persist_nine_minutes(self):
        delayed_seq = dict(
            seq='8881', positions=['CA'], ops_per_period=1, block='7.60',
            _pack_opr='NAC', _pack_fleet='320/I',
            duty_days=[dict(duty_day=5, date='09/25/26', report='1130', release='2100', legs=[
                dict(flight_number='1462', origin='MIA', destination='AUS',
                     dep_local='1230', arr_local='1439', block='3.15', equipment='321E', da='1/1'),
                dict(flight_number='1586', origin='AUS', destination='MEX',
                     dep_local='1500', arr_local='1615', block='1.15', equipment='320', da='1/1'),
            ])])
        client = server.app.test_client()
        client.get('/login')
        with client.session_transaction() as session:
            client.environ_base['HTTP_X_CSRF_TOKEN'] = session['csrf_token']
        client.post('/register', data={'username':'delay-owner','password':'password123'})
        with server.app.app_context():
            user = server.User.query.filter_by(username='delay-owner').one()
            user_id = user.id
            server.db.session.add(server.PbsImport(
                user_id=user.id, meta={'operator':'NAC','fleet':'320/I','base':'AUS'},
                sequences=[copy.deepcopy(delayed_seq)]))
            server.db.session.add(server.Leg(
                user_id=user.id, flight_number='1586', dep_date='',
                data={'seq':'8881', 'pbs_duty_day':5, 'flight_number':'1586',
                      'dep_date':'', 'origin':'AUS', 'destination':'MEX'}))
            server.db.session.commit()
        network = [leg(1586, 'AUS', 'MEX', 15, 1.25)]
        with patch.object(server, '_recovery_route_data', return_value=(network, self.ap)):
            url = '/pbs/sequences/8881/legs/5/1/delay'
            preview = client.post(url, json={'delay_code':'95'})
            self.assertEqual(preview.status_code, 200, preview.json)
            self.assertEqual(preview.json['new_dep_local'], '1509')
            self.assertEqual(preview.json['recommended_delay_minutes'], 9)
            self.assertIn('1500 to 1509 L', preview.json['authorization_text'])
            saved = client.post(url, json={
                'delay_code':'95', 'new_departure':'1509',
                'details':'Late inbound crew', 'confirm':True})
            self.assertEqual(saved.status_code, 200, saved.json)
        with server.app.app_context():
            sequence_leg = server.PbsImport.query.filter_by(user_id=user_id).one().sequences[0]['duty_days'][0]['legs'][1]
            self.assertEqual(sequence_leg['status'], 'Delayed')
            self.assertEqual(sequence_leg['est_out'], '1509')
            self.assertEqual(sequence_leg['delay_code'], '95')
            self.assertEqual(len(sequence_leg['delay_history']), 1)
            generated = server.Leg.query.filter_by(user_id=user_id, flight_number='1586').one().data
            self.assertEqual(generated['flight_status'], 'Delayed')
            self.assertEqual(generated['est_out'], '1509')

    def test_fleet_qualification_and_operator(self):
        for fleet in ['320','737']:
            for qualification, expected in [('D',{fleet+'/D'}),('I',{fleet+'/D',fleet+'/I'})]:
                with patch.object(server,'_seq_pack_meta',return_value={'operator':'NAC','fleet':fleet+'/'+qualification}):
                    legs, _ = server._recovery_route_data({})
                self.assertTrue(legs)
                self.assertEqual({l['fleet'] for l in legs},expected)
                self.assertEqual({l['opr'] for l in legs},{'NAC'})

    def test_arrival_keeps_original_report_and_base_timezone(self):
        ap = Airports()
        ap.off = lambda station: -7 if station == 'SFO' else -6
        day = SEQ['duty_days'][0]
        state, _, error = server._disruption_start(ap,SEQ['duty_days'],day,day['legs'][0],0,
                                                  'late_arrival','1130','')
        self.assertIsNone(error)
        self.assertEqual(state['report_utc'],9.5+7-engine.Rules.BRIEF)
        self.assertEqual(state['hbt'],-7)

    def test_no_suggestion_when_home_is_unreachable(self):
        routes = edit.route_home(SEQ,'SFO',self.ap,[leg(1,'PHX','SAN',12.5)],START)
        self.assertEqual(routes,[])

    def test_large_network_phx_has_domestic_recoveries(self):
        legs, ap = engine.get_route_data(fleet='320/D,320/I')
        start = dict(START, avail=11.5-ap.off('PHX'), report_utc=8-ap.off('SFO'), hbt=ap.off('SFO'))
        routes = edit.route_home(SEQ,'SFO',ap,legs,start,budget=4)
        self.assertTrue(routes)
        self.assertEqual([s['leg']['d'] for s in routes[0]['steps']],['SFO'])
        self.assertTrue(any(all(s['leg']['fleet']=='320/D' for s in r['steps']) for r in routes))
        for route in routes:
            self.assertIsNone(edit.replay_picks(ap,legs,start,route['picks'])[3])

    def test_preview_and_accept_late_arrival(self):
        client = server.app.test_client()
        client.get('/login')
        with client.session_transaction() as session:
            client.environ_base['HTTP_X_CSRF_TOKEN'] = session['csrf_token']
        client.post('/register',data={'username':'recovery-owner','password':'password123'})
        with server.app.app_context():
            user = server.User.query.filter_by(username='recovery-owner').one()
            server.db.session.add(server.PbsImport(user_id=user.id,sequences=[copy.deepcopy(SEQ)]))
            server.db.session.commit()
        network = [leg(1,'PHX','SFO',12.5)]
        payload = dict(duty_day=1,leg_index=0,kind='late_arrival',at='1130')
        with patch.object(server,'_recovery_route_data',return_value=(network,self.ap)):
            response = client.post('/pbs/sequences/9991/recover-step',json=payload)
            self.assertEqual(response.status_code,200,response.json)
            self.assertTrue(response.json['route_home'])
            overnight = client.post('/pbs/sequences/9991/recover-step',json=dict(payload,at='1830'))
            self.assertEqual(overnight.status_code,200,overnight.json)
            overnight_route = overnight.json['route_home'][0]
            self.assertEqual(overnight_route['ends_day'],2)
            self.assertEqual(overnight_route['legs'][0]['day'],2)
            overnight_preview = client.post('/pbs/sequences/9991/recover-step',json=dict(payload,at='1830',picks=overnight_route['picks']))
            self.assertEqual(overnight_preview.status_code,200,overnight_preview.json)
            self.assertEqual(overnight_preview.json['trail'][0]['day'],2)
            invalid = client.post('/pbs/sequences/9991/recover-accept',json=dict(payload,at='1830',picks=[dict(index=0,after_rest=False)],tier='manual'))
            self.assertEqual(invalid.status_code,400)
            picks = response.json['route_home'][0]['picks']
            preview = client.post('/pbs/sequences/9991/recover-step',json=dict(payload,picks=picks))
            self.assertEqual(preview.status_code,200,preview.json)
            self.assertTrue(preview.json['at_home'])
            accepted = client.post('/pbs/sequences/9991/recover-accept',json=dict(payload,picks=picks,tier='manual'))
            self.assertEqual(accepted.status_code,200,accepted.json)
        with server.app.app_context():
            sequences = server.PbsImport.query.one().sequences
            self.assertEqual(next(s for s in sequences if s['seq']=='9991'),SEQ)
            repaired = next(s for s in sequences if s['seq']=='9991*')
            self.assertEqual(repaired['_pack_fleet'],'320/I')
            self.assertEqual(repaired['duty_days'][-1]['legs'][-1]['destination'],'SFO')


if __name__ == '__main__': unittest.main()
