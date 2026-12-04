"""Recent-flight clearing, lazy bid navigation and request-local work reuse."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['DATABASE_URL'] = 'sqlite:///' + str(Path(tempfile.mkdtemp(prefix='fos-workflows-')) / 'test.db')
os.environ['SECRET_KEY'] = 'workflow-tests-only'
os.environ['FOS_ENV'] = 'development'
import server

class Workflows(unittest.TestCase):
    def test_recent_clear_keeps_history_and_other_users(self):
        client = server.app.test_client()
        client.get('/login')
        with client.session_transaction() as session:
            client.environ_base['HTTP_X_CSRF_TOKEN'] = session['csrf_token']
        client.post('/register', data={'username':'workflow-owner', 'password':'password123'})
        with server.app.app_context():
            owner = server.User.query.filter_by(username='workflow-owner').one()
            other = server.User(username='workflow-other'); other.set_password('password123')
            server.db.session.add(other); server.db.session.flush()
            completed = server.Leg(user_id=owner.id, flight_number='101', data={'completed_flight':{'out':'2026-10-01T10:00:00Z','in':'2026-10-01T11:00:00Z'}})
            pending = server.Leg(user_id=owner.id, flight_number='102', data={})
            foreign = server.Leg(user_id=other.id, flight_number='103', data={})
            server.db.session.add_all([completed,pending,foreign]); server.db.session.flush()
            owner.current_leg_id = pending.id
            server.db.session.commit()
            completed_id, pending_id, foreign_id = completed.id, pending.id, foreign.id
        response = client.delete('/archive')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['removed'], 1)
        self.assertEqual(response.json['history_retained'], 1)
        self.assertEqual(client.get('/archive').json, [])
        with server.app.app_context():
            self.assertIsNone(server.db.session.get(server.Leg, pending_id))
            self.assertIsNotNone(server.db.session.get(server.Leg, foreign_id))
            self.assertTrue(server.db.session.get(server.Leg, completed_id).data['recent_hidden'])
            self.assertIsNone(server.User.query.filter_by(username='workflow-owner').one().current_leg_id)
            owner = server.User.query.filter_by(username='workflow-owner').one()
            owner.bid_layers = [dict(id='a',name='My bid',opr='NAC',base='PHX',fleet='320',criteria=[])]
            sequence = dict(seq='9',positions=['CA'],ops_per_period=1,duty_days=[dict(duty_day=1,report='0800',release='1030',legs=[dict(origin='PHX',destination='LAX',flight_number='123',equipment='320',da='1/1')])])
            server.db.session.add(server.PairingPack(user_id=owner.id,opr='NAC',base='PHX',fleet='320/I',sequences=[sequence],seq_count=1))
            server.db.session.commit()
        self.assertEqual(client.get('/pbs/packs/NAC/PHX/320/I/sequences').json[0]['seq'], '9')
        self.assertEqual(client.get('/pbs/packs/NAC/PHX/320/I/sequences/9').json['seq'], '9')
        self.assertEqual(client.post('/pbs/packs/NAC/PHX/320/I/sequences/9/promote').status_code,200)
        with patch.object(server, '_count_layer_matches', side_effect=AssertionError('navigation must not scan packs')):
            result = client.get('/pbs/layers?counts=0')
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json[0]['name'], 'My bid')
            self.assertIsNone(result.json[0]['count'])
        with patch.object(server, '_count_layer_matches', return_value=7):
            self.assertEqual(client.get('/pbs/layers').json[0]['count'], 7)

    def test_bid_alternatives_and_qualified_pack_filters(self):
        client = server.app.test_client()
        client.get('/login')
        with client.session_transaction() as session:
            client.environ_base['HTTP_X_CSRF_TOKEN'] = session['csrf_token']
        client.post('/register', data={'username': 'bid-rules-owner', 'password': 'password123'})

        def sequence(number, days, report, release, legs_per_day):
            legs = [dict(origin='MIA', destination='LAX', flight_number='123',
                         equipment='738')] * legs_per_day
            return dict(seq=str(number), positions=['CA'], ops_per_period=1, duty_days=[
                dict(duty_day=i + 1, report=report, release=release, legs=legs)
                for i in range(days)
            ])

        with server.app.app_context():
            owner = server.User.query.filter_by(username='bid-rules-owner').one()
            server.db.session.add_all([
                server.PairingPack(user_id=owner.id, opr='NAC', base='MIA', fleet='737/I',
                    sequences=[sequence(1, 4, '0900', '1800', 2), sequence(2, 4, '0901', '1030', 1),
                               sequence(3, 5, '1200', '1130', 1), sequence(4, 5, '0800', '1131', 1)],
                    seq_count=4),
                server.PairingPack(user_id=owner.id, opr='NAC', base='MIA', fleet='737/D',
                    sequences=[sequence(5, 5, '1200', '1130', 1)], seq_count=1),
            ])
            server.db.session.commit()

        filtered = client.get('/pbs/packs/NAC/MIA/737/I/sequences?days=4&sort=legs')
        self.assertEqual([(s['seq'], s['legs']) for s in filtered.json], [('2', 4), ('1', 8)])
        for query, expected in [
            ('fleet=737&division=ALL', 5),
            ('fleet=737&division=I', 4),
            ('fleet=ALL&division=D', 1),
            ('fleet=737&division=I&days=4&sort=legs', 2),
            ('fleet=320&division=ALL', 0),
        ]:
            result = client.get('/pbs/library/pairings?' + query)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json['total'], expected)
            if 'sort=legs' in query:
                self.assertEqual([(s['seq'], s['fleet']) for s in result.json['pairings']],
                                 [('2', '737/I'), ('1', '737/I')])

        criteria = [
            dict(field='days', op='exact', value=4),
            dict(field='report', op='max', value='0900'),
            dict(field='days', op='exact', value=5, join='or'),
            dict(field='release', op='max', value='1130'),
            dict(field='qualification', value=['i']),
            dict(field='division', value=['nac']),
        ]
        bid = dict(name='MIA bid', opr='ALL', base='MIA', fleet='ALL', criteria=criteria)
        preview = client.post('/pbs/layers/preview', json=bid)
        self.assertEqual(preview.json['funnel'], [2, 1, 4, 3, 2, 2])
        saved = client.post('/pbs/layers', json=bid)
        self.assertLess(saved.status_code, 300, saved.json)
        results = client.get('/pbs/layers/' + saved.json['id'] + '/pairings?sort=legs').json
        self.assertEqual([s['seq'] for s in results['pairings']], ['3', '1'])
        self.assertTrue(all(s['qualification'] == 'I' for s in results['pairings']))
        self.assertEqual(results['funnel'], preview.json['funnel'])
        self.assertEqual(preview.json['count'], len(results['pairings']))

        with server.app.app_context():
            pack = server.PairingPack.query.filter_by(opr='NAC', base='MIA', fleet='737/I').one()
            pack.sequences = [{**seq, 'qualifications': ['LA'] if seq['seq'] == '1' else ['LT']}
                              for seq in pack.sequences]
            server.db.session.commit()
        rule = dict(field='qualification_path', value=['EIQ > LA'])
        for fleet in ('737/I', '737/ALL', 'ALL/I'):
            preview = client.post('/pbs/layers/preview', json={**bid, 'fleet': fleet, 'criteria': [rule]})
            self.assertEqual(preview.json['count'], 1)
        preview = client.post('/pbs/layers/preview', json={**bid, 'fleet': '737/D', 'criteria': [rule]})
        self.assertEqual(preview.json['count'], 0)

        with server.app.app_context():
            owner = server.User.query.filter_by(username='bid-rules-owner').one()
            server.db.session.add(server.PairingPack(user_id=owner.id, opr='NAC', base='MIA',
                fleet='A339', sequences=[sequence(6, 4, '0900', '1600', 1)], seq_count=1))
            server.db.session.commit()
        pack = next(p for p in client.get('/pbs/packs').json if p['fleet'] == 'A339')
        self.assertEqual((pack['eqp'], pack['division']), ('330', ''))
        self.assertEqual(client.get('/pbs/library/pairings?fleet=330').json['total'], 1)
        self.assertEqual(client.post('/pbs/layers/preview', json={**bid, 'fleet': '330/ALL',
                         'criteria': []}).json['count'], 1)

        overlapping = [dict(field='days', op='min', value=4),
                       dict(field='days', op='exact', value=4, join='or'),
                       dict(field='report', op='max', value='', join='or')]
        preview = client.post('/pbs/layers/preview', json={**bid, 'criteria': overlapping})
        self.assertEqual(preview.json['funnel'], [6, 6, 6])

    def test_compact_equipment_codes_share_a_family(self):
        self.assertEqual([server.scheduling_eqp(code) for code in ('320', '320D', '320I', '320/I')],
                         [('320', ''), ('320', 'D'), ('320', 'I'), ('320', 'I')])
        with server.app.app_context():
            owner = server.User(username='compact-eqp-owner')
            owner.set_password('password123')
            server.db.session.add(owner)
            server.db.session.flush()
            for code in ('320', '320D', '320I', '320/I'):
                server.db.session.add(server.PairingPack(user_id=owner.id, opr='NAC',
                    base='LAX', fleet=code, sequences=[], seq_count=0))
            server.db.session.commit()
            for scope, expected in [('320/ALL', {'320', '320D', '320I', '320/I'}),
                                    ('320/D', {'320D'}), ('320/I', {'320I', '320/I'}),
                                    ('ALL/I', {'320I', '320/I'})]:
                self.assertEqual({p.fleet for p in server._packs_for_scope('NAC', 'LAX', scope)}, expected)

    def test_release_rollover_counts_through_midnight(self):
        last = dict(origin='MIA', destination='BNA', da='5/5',
                    dep_local='2313', arr_local='0038', dep_z='2313', arr_z='0138')
        day = dict(duty_day=5, report='1907', release='0108', legs=[last])
        seq = dict(seq='17', positions=['CA'], ops_per_period=1, duty_days=[day])
        summary = server._summarize_sequence(seq)
        self.assertEqual((summary['days'], summary['release_day']), (6, 6))
        criteria = [dict(field='days', op='exact', value=5),
                    dict(field='release', op='max', value='1000')]
        self.assertFalse(server._criteria_matches(seq, summary, criteria))
        criteria[0]['value'] = 6
        self.assertTrue(server._criteria_matches(seq, summary, criteria))

        # Release can cross midnight even if the last arrival does not.
        day['legs'] = [dict(last, dep_local='2230', arr_local='2348',
                            dep_z='2230', arr_z='2348')]
        self.assertEqual(server.pbs_parser.duty_release_calendar_day(day), 6)

        # A westward time-zone change can turn the clock back without rollover.
        day.update(release='1145', legs=[dict(last, dep_local='1200', arr_local='1130',
                                             dep_z='1200', arr_z='1330')])
        self.assertEqual(server.pbs_parser.duty_release_calendar_day(day), 5)

    def test_release_after_overnight_connection_with_repeated_day_marker(self):
        # Final duty of LAX 320/I sequence 303092.
        seq = server.pbs_parser.parse_pbs(
            "SEQ 303092  4 OPS   POSN CA FO   MO TU WE TH FR SA SU\n"
            "                RPT 1845/1745\n"
            "5 5/5 H319 3087 PHX 1945/1845 D TUS 2059/1959 1.14 0.40\n"
            "5 5/5 H319 3087 TUS 2139/2039 M PHX 2254/2154 1.15 1.22\n"
            "5 5/5 321R 1396 PHX 0016/2316 M LAX 0045/0045 1.29\n"
            "                RLS 0115/0115 3.58 0.00 3.58 7.30 7.30\n"
        )[0]
        day = seq['duty_days'][0]
        self.assertEqual(list(server.pbs_parser.duty_leg_calendar_days(day)),
                         [(5, 5), (5, 5), (6, 6)])
        summary = server._summarize_sequence(seq)
        self.assertEqual((summary['days'], summary['release_day']), (6, 6))
        criteria = [
            dict(field='days', op='exact', value=5),
            dict(field='release', op='max', value='1100'),
            dict(field='days', op='exact', value=4, join='or'),
            dict(field='report', op='max', value='1225'),
        ]
        self.assertFalse(server._criteria_matches(seq, summary, criteria))
        self.assertEqual(server._layer_funnel([(seq, summary)], criteria), [0, 0, 0, 0])

    def test_hnd_ap_and_lt_qualification_coverage(self):
        from types import SimpleNamespace
        pack = SimpleNamespace(opr='NAC', base='LAX', fleet='A339')
        seq = dict(seq='340680', positions=['CA'], ops_per_period=1, duty_days=[
            dict(duty_day=1, report='1500', release='2300',
                 legs=[dict(origin='LAX', destination='HND')])])
        summary = server._bid_sequence_summary(seq, pack)
        self.assertEqual(summary['qualifications'], ['AP'])
        self.assertTrue(server._criterion_matches(seq, summary, dict(field='qualification_tag', value='AP')))
        self.assertFalse(server._criterion_matches(seq, summary, dict(field='qualification_held', value='AP')))
        self.assertTrue(server._criterion_matches(seq, summary, dict(field='qualification_held', value=['LIQ', 'AP'])))
        mixed = {**summary, 'qualifications': ['AE', 'AP']}
        self.assertTrue(server._criterion_matches(seq, mixed, dict(field='qualification_tag', value='AP')))
        self.assertFalse(server._criterion_matches(seq, mixed, dict(field='qualification_held', value=['LIQ', 'AP'])))
        self.assertTrue(server._criterion_matches(seq, mixed, dict(field='qualification_held', value=['LIQ', 'AE', 'AP'])))
        self.assertEqual(server.position('RDU', '737/I'), ('EIQ', 'LT'))
        self.assertFalse(server.can_cover(['LT'], ['EIQ', 'LA']))
        self.assertFalse(server._criterion_matches(seq, summary, dict(field='qualification_held', value='LT')))
        for tags, tier in [(['LA'], 'EIQ'), ([], 'EIQ')]:
            self.assertTrue(server._criterion_matches(
                {}, dict(qualifications=tags, qualification_tier=tier),
                dict(field='qualification_held', value='LT')))

    def test_draft_transfer_is_dated_atomic_and_retryable(self):
        client = server.app.test_client()
        client.get('/login')
        with client.session_transaction() as session:
            client.environ_base['HTTP_X_CSRF_TOKEN'] = session['csrf_token']
        client.post('/register', data={'username':'draft-transfer-owner', 'password':'password123'})
        with server.app.app_context():
            owner = server.User.query.filter_by(username='draft-transfer-owner').one()
            owner.bid_layers = [dict(id='draft', name='Draft', opr='NAC', base='MIA', fleet='737/ALL', criteria=[])]
            sequences = [dict(seq=str(number), positions=['CA'], ops_per_period=1, duty_days=[
                dict(duty_day=1, report='0800', release='1000',
                     legs=[dict(origin='MIA', destination='LAX', da='1/1')])]) for number in (71,72)]
            server.db.session.add(server.PairingPack(user_id=owner.id, opr='NAC', base='MIA',
                                  fleet='737/I', sequences=sequences, seq_count=2))
            server.db.session.commit()
        entries = [dict(opr='NAC', base='MIA', fleet='737/I', seq='71', start='2026-11-01'),
                   dict(opr='NAC', base='MIA', fleet='737/I', seq='72', start='2026-11-01')]
        url = '/pbs/layers/draft/schedule'
        self.assertEqual(client.post(url, json={'entries':entries}).status_code, 409)
        self.assertEqual(client.get('/pbs/sequences').json, [])
        entries[1]['start'] = '2026-11-03'
        result = client.post(url, json={'entries':entries})
        self.assertEqual(result.status_code, 200, result.json)
        self.assertEqual(result.json['added'], 2)
        self.assertEqual(client.post(url, json={'entries':entries}).json['added'], 0)
        with server.app.app_context():
            owner = server.User.query.filter_by(username='draft-transfer-owner').one()
            seqs = server.PbsImport.query.filter_by(user_id=owner.id).one().sequences
            self.assertEqual([(seq['seq'],seq['start_date'],seq['duty_days'][0]['date']) for seq in seqs],
                             [('71','2026-11-01','2026-11-01'),('72','2026-11-03','2026-11-03')])
        entries[0]['start'] = '2026-11-06'
        self.assertEqual(client.post(url, json={'entries':entries}).status_code,409)

    def test_funnel_does_not_retest_earlier_criteria(self):
        scoped = [(dict(id=i), {}) for i in range(10)]
        criteria = [dict(field='a'),dict(field='b'),dict(field='c')]
        with patch.object(server, '_criterion_matches', side_effect=lambda seq, summary, c: seq['id'] < 5) as match:
            self.assertEqual(server._layer_funnel(scoped,criteria), [5,5,5])
            self.assertEqual(match.call_count,20)
        with server.app.test_request_context('/'), patch.object(server, '_packs_for_scope', return_value=[]) as query:
            self.assertIsNone(server._scope_sequences('NAC','PHX','320'))
        from types import SimpleNamespace
        with server.app.test_request_context('/'), patch.object(server, '_packs_for_scope', return_value=[SimpleNamespace(opr="NAC", base="PHX", fleet="320", sequences=[{}])]) as query, patch.object(server, '_summarize_sequence', return_value={}) as summarize:
            server._scope_sequences('NAC','PHX','320')
            server._scope_sequences('NAC','PHX','320')
            self.assertEqual(query.call_count,1)
            self.assertEqual(summarize.call_count,1)

if __name__ == '__main__':
    unittest.main()
