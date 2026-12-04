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

    def test_manual_pick_cannot_bypass_fdp_limit(self):
        network = [leg(1, 'PHX', 'SFO', 13, 2.5)]
        start = dict(START, avail=15.25, legs_flown=4, block_flown=9,
                     report_utc=4, dlegs_today=4, dblk_today=9, duty_report_utc=4)
        self.assertFalse(edit.step_options(self.ap, network, start, manual=True)['same_day'])
        picks = [dict(index=0, after_rest=False, cci_delay_minutes=165)]
        self.assertIsNotNone(edit.replay_picks(self.ap, network, start, picks, manual=True)[3])

    def test_six_minute_hold_completes_rest_and_starts_next_duty(self):
        network = [leg(1, 'PHX', 'SFO', 7.4)]
        start = dict(START, avail=20, report_utc=8, day_number=3,
                     dlegs_today=2, dblk_today=3, duty_report_utc=8)
        options = edit.step_options(self.ap, network, start, manual=True)
        self.assertFalse(options['same_day'])
        option = options['after_rest'][0]
        self.assertEqual(option['cci_delay_minutes'],6)
        self.assertEqual(option['dep_local'],'0730')
        self.assertEqual(option['rest_hours'],10)
        self.assertTrue(option['legal'])
        for manual in (False,True):
            steps, rests, end, error = edit.replay_picks(self.ap, network, start,
                [dict(index=0,after_rest=True,cci_delay_minutes=6)], manual=manual)
            self.assertIsNone(error)
            self.assertEqual(end['day_number'],4)
            self.assertEqual(rests,[10])
            self.assertAlmostEqual(steps[0]['dep'],31.5)
            self.assertLessEqual((steps[0]['arr'] + engine.Rules.DEBRIEF)-end['report_utc'],14)
        self.assertEqual(edit._rest_departure(leg(2,'PHX','SFO',4.5),31.5),(31.5,180))
        self.assertEqual(edit._rest_departure(leg(3,'PHX','SFO',4.5-1/60),31.5)[1],0)

    def test_api_rejects_overnight_fdp_and_accepts_held_next_day(self):
        client = server.app.test_client()
        client.get('/login')
        with client.session_transaction() as session:
            client.environ_base['HTTP_X_CSRF_TOKEN'] = session['csrf_token']
        client.post('/register',data={'username':'rest-delay-owner','password':'password123'})
        seq = copy.deepcopy(SEQ)
        seq['seq'] = 'rest-delay'
        seq['duty_days'][0]['legs'][0]['arr_local'] = '2000'
        with server.app.app_context():
            user = server.User.query.filter_by(username='rest-delay-owner').one()
            server.db.session.add(server.PbsImport(user_id=user.id,sequences=[seq]))
            server.db.session.commit()
        network = [leg(1,'PHX','SFO',7.4)]
        payload = dict(duty_day=1,leg_index=0,kind='late_arrival',at='2000',options_only=True)
        with patch.object(server,'_recovery_route_data',return_value=(network,self.ap)):
            result = client.post('/pbs/sequences/rest-delay/recover-step',json=payload)
            self.assertEqual(result.status_code,200,result.json)
            self.assertFalse(result.json['options']['same_day'])
            rejected = client.post('/pbs/sequences/rest-delay/recover-accept',
                json={**payload,'tier':'manual','picks':[dict(index=0,after_rest=False)]})
            self.assertEqual(rejected.status_code,400)
            picks = [dict(index=0,after_rest=True,cci_delay_minutes=6)]
            preview = client.post('/pbs/sequences/rest-delay/recover-step',json={**payload,'picks':picks})
            self.assertEqual(preview.status_code,200,preview.json)
            self.assertEqual(preview.json['trail'][0]['day'],2)
            accepted = client.post('/pbs/sequences/rest-delay/recover-accept',
                json={**payload,'tier':'manual','picks':picks})
            self.assertEqual(accepted.status_code,200,accepted.json)
            day = accepted.json['sequence']['duty_days'][-1]
            self.assertEqual(day['duty_day'],2)
            self.assertEqual(day['legs'][0]['dep_local'],'0730')
            self.assertEqual(day['legs'][0]['cci_delay_minutes'],6)

    def test_planned_overnight_is_layover_and_replay_matches(self):
        network = [leg(1006, 'MIA', 'EGE', 11.75, 3)]
        state = dict(station='MIA', avail=20.7, dlegs_today=2, dblk_today=6,
                     duty_report_utc=9, day_number=4, hbt=0)
        planned = dict(flight_number='1006', origin='MIA', destination='EGE', _duty_day=5)
        priced = edit.step_options(self.ap, network, state, planned=planned)['planned']
        self.assertTrue(priced['as_planned']['legal'])
        self.assertTrue(priced['as_planned']['after_rest'])
        self.assertIsNone(priced['delayed'])
        self.assertAlmostEqual(priced['as_planned']['rest_hours'], 13.55)
        start = dict(station='MIA', avail=20.7, legs_flown=2, block_flown=6,
                     report_utc=9, day_number=4, hbt=0)
        steps, rests, end, error = edit.replay_picks(self.ap, network, start, [dict(index=0, after_rest=True)])
        self.assertIsNone(error)
        self.assertEqual(end['day_number'], 5)
        self.assertAlmostEqual(steps[0]['dep'], priced['as_planned']['dep_utc'])
        self.assertAlmostEqual(rests[0], 13.55)

    def test_layover_can_be_held_but_same_duty_sit_stays_flagged(self):
        state = dict(station='PHX', avail=12, dlegs_today=1, dblk_today=1,
                     duty_report_utc=9, day_number=1, hbt=0)
        planned = dict(flight_number='1', origin='PHX', destination='SFO', _duty_day=2)
        priced = edit.step_options(self.ap, [leg(1,'PHX','SFO',21)], state, planned=planned)['planned']['as_planned']
        self.assertTrue(priced['legal'])
        self.assertEqual(priced['rest_hours'],10)
        self.assertEqual(priced['cci_delay_minutes'],150)
        priced = edit.step_options(self.ap, [leg(1,'PHX','SFO',18)], state, planned=dict(planned,_duty_day=1))['planned']['as_planned']
        self.assertFalse(priced['legal'])
        self.assertIn('sit', priced['why_not'])

    def test_next_planned_preserves_duty_boundary_and_consumes_flown_legs(self):
        days = [dict(duty_day=4, legs=[dict(flight_number='2496',origin='LAX',destination='BNA'), dict(flight_number='201',origin='BNA',destination='MIA')]),
                dict(duty_day=5, legs=[dict(flight_number='1006',origin='MIA',destination='EGE')])]
        steps = [dict(leg=leg(2496,'LAX','BNA',10)), dict(leg=leg(201,'BNA','MIA',17))]
        planned = server._next_planned_recovery_leg(days,4,0,'late_departure',steps,'MIA')
        self.assertEqual(planned['flight_number'], '1006')
        self.assertEqual(planned['_duty_day'], 5)
        self.assertEqual(server._next_planned_recovery_leg(days,4,1,'late_arrival',[],'MIA'), planned)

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

    def test_cancellation_availability_before_departure_stays_today(self):
        cancelled = dict(origin='MIA', destination='LGA', dep_local='2109')
        self.assertEqual(edit.anchor_available(self.ap, cancelled, [], '2000',
                                               cancelled=True), ('MIA', 20))
        inbound = dict(destination='MIA', arr_local='2029')
        station, available = edit.anchor_available(self.ap, cancelled, [inbound],
                                                   '2000', cancelled=True)
        self.assertEqual(station, 'MIA')
        self.assertAlmostEqual(available, 20 + 29 / 60)
        self.assertEqual(edit.anchor_available(self.ap, cancelled, [], '0030'),
                         ('MIA', 24.5))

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
        self.assertEqual(option['dep_local'], '1539')
        self.assertEqual(option['cci_delay_minutes'], 39)
        steps, _, _, error = edit.replay_picks(self.ap, network, start,
            [dict(index=0, after_rest=False, cci_delay_minutes=39)])
        self.assertIsNone(error)
        self.assertEqual(edit._dec_to_hhmm(steps[0]['dep']), '1539')

    def test_mia_negative_twenty_minute_connection_and_replay(self):
        network = [leg(99, 'MIA', 'SXM', 15, 1)]
        start = dict(station='MIA', avail=15+20/60, legs_flown=1,
                     dlegs_today=1, block_flown=1, dblk_today=1,
                     report_utc=12, duty_report_utc=12, day_number=1,
                     hbt=0, last_origin='BOS', last_equipment='738')
        option = edit.step_options(self.ap, network, start)['same_day'][0]
        self.assertEqual(option['cci_delay_minutes'], 50)
        self.assertEqual(option['dep_local'], '1550')
        self.assertFalse(option['turn_reduced'])
        steps, _, _, error = edit.replay_picks(self.ap, network, start,
            [dict(index=0, after_rest=False, cci_delay_minutes=50)])
        self.assertIsNone(error)
        self.assertAlmostEqual(steps[0]['arr'], 16+50/60)
        self.assertEqual(steps[0]['cci_delay_minutes'], 50)
        sequence = dict(seq='hold-test', duty_days=[dict(duty_day=1, legs=[])])
        for search in (edit.route_home, edit.rebuild_pairing):
            routes = search(sequence, 'SXM', self.ap, network, start)
            self.assertTrue(routes)
            self.assertEqual(routes[0]['picks'][0]['cci_delay_minutes'], 50)
            self.assertAlmostEqual(routes[0]['steps'][0]['dep'], 15+50/60)
        accepted, errors = edit.apply_steps(sequence, 'SXM', self.ap, 1, 0, [], steps, [])
        self.assertFalse(errors)
        accepted_leg = accepted['duty_days'][0]['legs'][0]
        self.assertEqual(accepted_leg['cci_delay_minutes'], 50)
        self.assertEqual(accepted_leg['dep_local'], '1550')
        self.assertIsNotNone(edit.replay_picks(self.ap, network, start,
            [dict(index=0, after_rest=False, cci_delay_minutes=49)])[3])

    def test_international_turn_reduces_only_to_fit_ninety_minute_cap(self):
        ap = InternationalAirports()
        network = [leg(99, 'AUS', 'MEX', 15, 1)]
        start = dict(station='AUS', avail=16, legs_flown=1, dlegs_today=1,
                     block_flown=1, dblk_today=1, report_utc=12,
                     duty_report_utc=12, day_number=1, hbt=0,
                     last_origin='MEX', last_equipment='738')
        option = edit.step_options(ap, network, start)['same_day'][0]
        self.assertEqual(option['cci_delay_minutes'], 90)
        self.assertTrue(option['turn_reduced'])
        steps, _, _, error = edit.replay_picks(ap, network, start,
            [dict(index=0, after_rest=False, cci_delay_minutes=90)])
        self.assertIsNone(error)
        self.assertTrue(steps[0]['turn_reduced'])
        self.assertAlmostEqual(steps[0]['dep'], 16.5)
        normal = edit.step_options(ap, network, dict(start, avail=15.5))['same_day'][0]
        self.assertEqual(normal['cci_delay_minutes'], 90)
        self.assertFalse(normal['turn_reduced'])
        self.assertFalse(edit.step_options(ap, network, dict(start, avail=16+1/60))['same_day'])
        self.assertIsNotNone(edit.replay_picks(ap, network, start,
            [dict(index=0, after_rest=False, cci_delay_minutes=91)])[3])

    def test_midnight_hold_uses_same_occurrence(self):
        dep, delay = edit._planned_departure_with_cci_delay(
            leg(1, 'MIA', 'SXM', 23+50/60), 24+10/60, 24+40/60)
        self.assertEqual(delay, 50)
        self.assertAlmostEqual(dep, 24+40/60)

    def test_connection_hold_rescues_twenty_one_minute_shortfall(self):
        network = [leg(1586, 'AUS', 'MEX', 15, 2.25)]
        start = dict(
            station='AUS', avail=14.85, legs_flown=1, block_flown=3.15,
            dlegs_today=1, dblk_today=3.15, report_utc=11.5,
            duty_report_utc=11.5, day_number=5, hbt=0,
            last_origin='MIA', last_equipment='321E',
        )
        planned = dict(flight_number='1586', origin='AUS', destination='MEX')
        option = edit.step_options(self.ap, network, start, planned=planned)['planned']['as_planned']
        self.assertTrue(option['legal'])
        self.assertEqual(option['cci_delay_minutes'], 21)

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

    def test_pairing_schedule_overrides_changed_master_without_cache_mutation(self):
        network = [leg(100,'SFO','PHX',8,3)]
        original = copy.deepcopy(network)
        seq = copy.deepcopy(SEQ)
        seq['duty_days'][0]['legs'][0].update(arr_local='1200',block='2.10')
        aligned = edit.with_pairing_legs(seq,self.ap,network,'320/I','NAC')
        self.assertEqual(network,original)
        self.assertEqual(len(aligned),1)
        self.assertEqual(aligned[0]['dep'],9.5)
        self.assertEqual(aligned[0]['arr'],12)
        self.assertAlmostEqual(aligned[0]['blk'],2+10/60)
        missing = edit.with_pairing_legs(seq,self.ap,[],'320/I','NAC')
        self.assertEqual(missing,aligned)

    def test_pairing_authorized_delay_replays_with_published_elapsed_time(self):
        seq = copy.deepcopy(SEQ)
        seq['duty_days'][0]['legs'][0].update(est_out='1030',arr_local='1200')
        network = edit.with_pairing_legs(seq,self.ap,[],'320/I','NAC')
        self.assertEqual(network[0]['dep'],10.5)
        self.assertEqual(network[0]['arr'],13)
        start = dict(START,station='SFO',avail=10.5,legs_flown=0,block_flown=0)
        steps, _, _, error = edit.replay_picks(self.ap,network,start,[dict(index=0,after_rest=False)])
        self.assertIsNone(error)
        self.assertEqual((steps[0]['dep'],steps[0]['arr']),(10.5,13))

    def test_missing_number_is_not_silently_substituted_in_planned_flying(self):
        result = edit.step_options(self.ap,[leg(999,'PHX','SFO',12.5)],
            dict(station='PHX',avail=11.5,dlegs_today=1,dblk_today=2,duty_report_utc=8.5),
            planned=dict(flight_number='100',origin='PHX',destination='SFO'))
        self.assertIsNone(result['planned'])
        self.assertTrue(result['same_day'])

    def test_recovery_preserves_published_arrival_separately_from_credit(self):
        network = [dict(leg(1,'PHX','SFO',12.5,1),arr=14.75)]
        options = edit.step_options(self.ap,network,dict(station='PHX',avail=11.5,
            dlegs_today=1,dblk_today=2,duty_report_utc=8.5))
        self.assertEqual(options['same_day'][0]['arr_local'],'1445')
        picks = [dict(index=0,after_rest=False)]
        steps, _, end, error = edit.replay_picks(self.ap,network,START,picks)
        self.assertIsNone(error)
        self.assertEqual(end['avail'],14.75)
        self.assertEqual(steps[0]['arr'],14.75)
        routes = edit.route_home(SEQ,'SFO',self.ap,network,START)
        self.assertEqual(routes[0]['steps'],steps)
        self.assertEqual(routes[0]['block'],1)

    def test_cascade_builds_full_multiday_remainder(self):
        network = [leg(1, 'PHX', 'SAN', 12.5), leg(2, 'SAN', 'SFO', 10)]
        planned = [dict(flight_number='1', origin='PHX', destination='SAN', _duty_day=1),
                   dict(flight_number='2', origin='SAN', destination='SFO', _duty_day=2)]
        picks, placed, stopped = edit.cascade_delay(self.ap, network, START, planned)
        self.assertIsNone(stopped)
        self.assertEqual(len(placed), 2)
        self.assertTrue(picks[-1]['after_rest'])
        steps, _, end, error = edit.replay_picks(self.ap, network, START, picks)
        self.assertIsNone(error)
        self.assertEqual(end['station'], 'SFO')
        self.assertEqual([s['day'] for s in steps], [1, 2])

    def test_api_planned_preview_and_accept_keep_assigned_flight_and_clocks(self):
        client = server.app.test_client()
        client.get('/login')
        with client.session_transaction() as session:
            client.environ_base['HTTP_X_CSRF_TOKEN'] = session['csrf_token']
        client.post('/register',data={'username':'pairing-clock-owner','password':'password123'})
        seq = copy.deepcopy(SEQ)
        seq['seq'] = '7771'
        seq['duty_days'][0]['legs'].append(dict(flight_number='200',origin='PHX',destination='SFO',
            dep_local='1300',arr_local='1430',block='1.10',equipment='320',da='1/1'))
        with server.app.app_context():
            user = server.User.query.filter_by(username='pairing-clock-owner').one()
            server.db.session.add(server.PbsImport(user_id=user.id,sequences=[seq]))
            server.db.session.commit()
        network = [leg(999,'PHX','SFO',12.5),leg(200,'PHX','SFO',15)]
        payload = dict(duty_day=1,leg_index=0,kind='late_arrival',at='1130')
        with patch.object(server.pairing_engine,'get_route_data',return_value=(network,self.ap)):
            result = client.post('/pbs/sequences/7771/recover-step',json=payload)
            self.assertEqual(result.status_code,200,result.json)
            cascade = result.json['cascade']
            proposed = cascade['legs'][0]
            self.assertEqual((proposed['flight_number'],proposed['dep_local'],proposed['arr_local']),('200','1300','1430'))
            preview = client.post('/pbs/sequences/7771/recover-step',json=dict(payload,picks=cascade['picks']))
            self.assertEqual(preview.status_code,200,preview.json)
            self.assertEqual(preview.json['trail'][0]['arr_local'],'1430')
            accepted = client.post('/pbs/sequences/7771/recover-accept',json=dict(payload,picks=cascade['picks'],tier='manual'))
            self.assertEqual(accepted.status_code,200,accepted.json)
            final = accepted.json['sequence']['duty_days'][0]['legs'][-1]
            self.assertEqual((final['flight_number'],final['dep_local'],final['arr_local']),('200','1300','1430'))
        self.assertEqual(network[1]['dep'],15)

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
            multiday = copy.deepcopy(SEQ)
            multiday['duty_days'][0]['legs'].append(dict(flight_number='2',origin='PHX',destination='SAN',dep_local='1230',arr_local='1330',block='1.00',equipment='320'))
            multiday['duty_days'].append(dict(duty_day=2,report='0900',legs=[dict(flight_number='3',origin='SAN',destination='SFO',dep_local='1000',arr_local='1100',block='1.00',equipment='320')]))
            with patch.object(server,'_pbs_sequences',return_value=[multiday]), patch.object(server,'_recovery_route_data',return_value=([leg(2,'PHX','SAN',12.5),leg(3,'SAN','SFO',10)],self.ap)):
                planned = client.post('/pbs/sequences/9991/recover-step',json=payload)
                self.assertEqual(planned.status_code,200,planned.json)
                cascade = planned.json['cascade']
                self.assertEqual((cascade['covers'],cascade['of']),(2,2))
                self.assertIsNone(cascade['stopped_because'])
                full = client.post('/pbs/sequences/9991/recover-step',json=dict(payload,picks=cascade['picks']))
                self.assertEqual(full.status_code,200,full.json)
                self.assertTrue(full.json['at_home'])
                self.assertEqual([t['day'] for t in full.json['trail']],[1,2])

            continuation_network = [leg(2,'PHX','SAN',12.5), leg(3,'SAN','SFO',15)]
            with patch.object(server,'_recovery_route_data',return_value=(continuation_network,self.ap)):
                partial = [dict(index=0,after_rest=False)]
                continuation = client.post('/pbs/sequences/9991/recover-step',json=dict(payload,picks=partial))
                self.assertEqual(continuation.status_code,200,continuation.json)
                full_picks = continuation.json['route_home'][0]['picks']
                self.assertEqual(full_picks[0], dict(partial[0],cci_delay_minutes=0))
                self.assertEqual(len(full_picks),2)
                complete = client.post('/pbs/sequences/9991/recover-step',json=dict(payload,picks=full_picks))
                self.assertEqual(complete.status_code,200,complete.json)
                self.assertTrue(complete.json['at_home'])
                self.assertEqual(len(complete.json['trail']),2)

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
            owner = server.User.query.filter_by(username='recovery-owner').one()
            sequences = server.PbsImport.query.filter_by(user_id=owner.id).one().sequences
            self.assertEqual(next(s for s in sequences if s['seq']=='9991'),SEQ)
            repaired = next(s for s in sequences if s['seq']=='9991*')
            self.assertEqual(repaired['_pack_fleet'],'320/I')
            self.assertEqual(repaired['duty_days'][-1]['legs'][-1]['destination'],'SFO')


if __name__ == '__main__': unittest.main()
