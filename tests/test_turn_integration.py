"""Operational changes cascade once and recover when inbound improves."""
import test_mot_ffd as fixture
server = fixture.server
import unittest


class TurnIntegration(unittest.TestCase):
    def test_sju_actual_zulu_ignores_home_base_clock_columns(self):
        import copy
        with server.app.app_context():
            pack = server.PbsImport.query.filter_by(user_id=self.user).one()
            seq = copy.deepcopy(pack.sequences)
            seq[0]['duty_days'] = [dict(duty_day=1, report='0815', legs=[
                dict(flight_number='1440', origin='PHL', destination='SJU', dep_local='0915', arr_local='1259', dep_z='0815', arr_z='1159'),
                dict(flight_number='3143', origin='SJU', destination='MIA', dep_local='1355', arr_local='1655', dep_z='1255', arr_z='1555')])]
            pack.sequences = seq
            for index, leg in enumerate(seq[0]['duty_days'][0]['legs']):
                row = server.db.session.get(server.Leg, self.ids[1,index])
                row.flight_number = leg['flight_number']
                row.data = {**row.data, **leg, 'dep_date':'09/24/26',
                            'sched_out':leg['dep_local'], 'sched_in':leg['arr_local']}
            server.db.session.commit()
        for _ in range(2):
            response = self.client.post('/fos/%s/completion' % self.ids[1,0], json={
                'out':'2026-09-24T18:10:00Z','in':'2026-09-24T21:49:00Z'})
            self.assertEqual(response.status_code, 200)
            with server.app.app_context():
                next_leg = server.db.session.get(server.Leg, self.ids[1,1])
                self.assertEqual(next_leg.data['est_out'], '18:19')
                self.assertEqual(next_leg.data['est_in'], '21:19')
        with server.app.app_context():
            next_leg = server.db.session.get(server.Leg, self.ids[1,1])
            data = dict(next_leg.data)
            data['est_out'], data['est_in'] = '23:19', '02:19'
            data['auto_turn'] = {**data['auto_turn'], 'est_out':'23:19', 'est_in':'02:19'}
            next_leg.data = data
            server.db.session.commit()
        response = self.client.get('/fos/%s' % self.ids[1,1])
        self.assertEqual(response.status_code, 200)
        with server.app.app_context():
            self.assertEqual(server.db.session.get(server.Leg, self.ids[1,1]).data['est_out'], '18:19')

    def setUp(self):
        fixture.FirstFFD.setUp(self)
        with server.app.app_context():
            for day in (1, 2):
                row = server.db.session.get(server.Leg, self.ids[day,1])
                row.data = {**row.data, 'sched_out':'12:00', 'sched_in':'14:00'}
            server.db.session.commit()

    def test_issued_packet_survives_actual_times_and_completion(self):
        with server.app.test_request_context('/'):
            server.login_user(server.db.session.get(server.User, self.user))
            row = server.db.session.get(server.Leg, self.ids[1,0])
            cache = server.ReleaseCache(leg_id=row.id, filename='issued.pdf', payload={'takeoff_performance':{'runways':[{'identifier':'01'}]}})
            server.db.session.add(cache)
            row.data = {**row.data, 'actual_times':{'out':'2026-01-01T15:00:00Z'}}
            server.db.session.commit()
            server._refresh_turn_estimates('MOT1')
            server.db.session.commit()
            self.assertIsNotNone(server.ReleaseCache.query.filter_by(leg_id=row.id).first())
            row.data = {**row.data, 'completed_flight':{'out':'2026-01-01T15:00:00Z','in':'2026-01-01T17:00:00Z'}, 'actual_times':{'out':'2026-01-01T15:00:00Z','in':'2026-01-01T17:00:00Z'}}
            server._refresh_turn_estimates('MOT1')
            server.db.session.commit()
            self.assertEqual(server.ReleaseCache.query.filter_by(leg_id=row.id).one().payload, cache.payload)

    def test_operational_update_refresh_and_restore(self):
        with server.app.test_request_context('/'):
            server.login_user(server.db.session.get(server.User, self.user))
            inbound = server.db.session.get(server.Leg, self.ids[1,0])
            outbound = server.db.session.get(server.Leg, self.ids[1,1])
            # Published arrival 1100, next departure 1200. 1150 arrival
            # requires 1220 departure, with arrival shifted by 20 minutes.
            server._save_leg(inbound, {**inbound.data, 'est_in':'11:50'})
            self.assertEqual(outbound.data['est_out'], '12:20')
            self.assertEqual(outbound.data['est_in'], '14:20')
            server._refresh_turn_estimates('MOT1')
            self.assertEqual(outbound.data['est_out'], '12:20')
            other_day = server.db.session.get(server.Leg, self.ids[2,1])
            self.assertNotIn('auto_turn', other_day.data)
            server._save_leg(inbound, {**inbound.data, 'est_in':'11:00'})
            self.assertNotIn('auto_turn', outbound.data)
            self.assertFalse(outbound.data.get('est_out'))

    def test_sequence_projection_for_ungenerated_leg(self):
        with server.app.app_context():
            server.db.session.delete(server.db.session.get(server.Leg, self.ids[1,1]))
            inbound = server.db.session.get(server.Leg, self.ids[1,0])
            inbound.data = {**inbound.data, 'est_in':'11:50'}
            server.db.session.commit()
        response = self.client.get('/pbs/sequences/MOT1')
        self.assertEqual(response.status_code, 200)
        projected = response.json['duty_days'][0]['legs'][1]
        self.assertEqual(projected['est_out'], '12:20')
        self.assertEqual(projected['dep_local'], '1200')

    def test_completion_updates_next_day_and_clear_restores(self):
        with server.app.app_context():
            import copy
            row = server.PbsImport.query.filter_by(user_id=self.user).one()
            seq = copy.deepcopy(row.sequences)
            # Day 1 finishes SFO at 1400; 1000 tomorrow leaves 20h.
            seq[0]['duty_days'][0]['release'] = '1430'
            seq[0]['duty_days'][0]['hotel_rest'] = '17.50'
            row.sequences = seq
            server.db.session.commit()
        # 0130 SFO actual arrival: +11h30, rest pushes next day 0900 to 1300.
        response = self.client.post('/fos/%s/completion' % self.ids[1,1], json={
            'out':'2026-01-01T20:00:00Z', 'in':'2026-01-02T09:30:00Z'})
        self.assertEqual(response.status_code, 200, response.json)
        self.assertTrue(any(item['duty_day'] == 2 for item in response.json['adjusted_legs']))
        with server.app.app_context():
            next_day = server.db.session.get(server.Leg, self.ids[2,0])
            self.assertEqual(next_day.data['est_out'], '13:00')
        self.client.delete('/fos/%s/completion' % self.ids[1,1])
        with server.app.app_context():
            next_day = server.db.session.get(server.Leg, self.ids[2,0])
            self.assertNotIn('auto_turn', next_day.data)

    def test_out_only_not_counted_and_bad_in_rejected(self):
        url = '/fos/%s/completion' % self.ids[1,0]
        response = self.client.post(url, json={'out':'2026-01-01T18:00:00Z', 'in':''})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['scorecard']['completed_legs'], 0)
        self.assertEqual(response.json['out_delay_minutes'], 60)
        self.assertIn('10:00 AM', response.json['departure_time_html'])
        self.assertNotIn('Actual OUT', response.json['departure_time_html'])
        self.assertIn('12:00 PM', response.json['arrival_time_html'])
        self.assertEqual(self.client.get(url).json['completion']['out'], '2026-01-01T18:00:00+00:00')
        sequence = self.client.get('/pbs/sequences/MOT1').json
        current = sequence['duty_days'][0]['legs'][0]
        self.assertTrue(current['actual_out_recorded'])
        self.assertEqual(current['departure_delay_minutes'], 60)
        self.assertEqual(current['est_out'], '10:00')
        self.assertEqual(current['est_in'], '12:00')
        with server.app.app_context():
            saved = server.db.session.get(server.Leg, self.ids[1,0]).data
            self.assertEqual(saved['actual_out_local'], '10:00')
            self.assertEqual(saved['actual_arrival_projection_local'], '12:00')
        self.assertEqual(self.client.post(url, json={'out':'2026-01-01T12:00:00Z','in':'bad'}).status_code, 400)
        cleared = self.client.delete(url)
        self.assertEqual(cleared.status_code, 200)
        self.assertNotIn('Actual OUT', cleared.json['departure_time_html'])
        self.assertIn('9:00 AM', cleared.json['departure_time_html'])
        self.assertIn('11:00 AM', cleared.json['arrival_time_html'])


if __name__ == '__main__':
    unittest.main()
