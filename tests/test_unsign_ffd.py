"""Undo a mistaken FFD without disturbing another flight or account."""
import copy
from tests import test_mot_ffd as fixture

server = fixture.server


class UnsignFFD(fixture.FirstFFD):
    def test_clear_only_signature_and_anchor(self):
        self.sign(1, 0, '2026-11-06T10:00:00+00:00')
        self.sign(1, 0, '2026-11-06T11:00:00+00:00', 'eflightplan')
        with server.app.app_context():
            row = server.db.session.get(server.Leg, self.ids[1, 0])
            row.data = {**row.data, 'aircraft_state': {'acceptance': {'fit': True},
                       'acceptanceHistory': {'token': {'fit': True}}},
                       'ffd_source': 'ACARS', 'ffd_packet': {'revision': '1'}}
            server.db.session.commit()
        for _ in range(2):  # Repeating undo must leave the flight unsigned.
            response = self.client.post(f'/fos/{self.ids[1, 0]}/unsign-ffd')
            self.assertEqual(response.status_code, 200, response.json)
        with server.app.app_context():
            data = server.db.session.get(server.Leg, self.ids[1, 0]).data
            self.assertFalse(data['fit_for_duty'])
            self.assertNotIn('ffd_signed_at', data)
            self.assertNotIn('ffd_first_signed_at', data)
            self.assertNotIn('ffd_source', data)
            self.assertNotIn('ffd_packet', data)
            self.assertTrue(data['eflightplan_signature'])
            self.assertNotIn('acceptance', data['aircraft_state'])
            self.assertTrue(data['aircraft_state']['acceptanceHistory'])
            pbs = server.PbsImport.query.filter_by(user_id=self.user).one()
            self.assertNotIn('ffd_started_at', pbs.sequences[0]['duty_days'][0])
            self.assertEqual(server.SignatureLog.query.filter_by(user_id=self.user).count(), 2)

    def test_remaining_signature_anchors_only_affected_day(self):
        self.sign(1, 0, '2026-11-06T10:00:00+00:00')
        self.sign(1, 1, '2026-11-06T11:00:00+00:00')
        self.sign(2, 0, '2026-11-07T10:00:00+00:00')
        response = self.client.post(f'/fos/{self.ids[1, 0]}/unsign-ffd')
        self.assertEqual(response.status_code, 200)
        with server.app.app_context():
            days = server.PbsImport.query.filter_by(user_id=self.user).one().sequences[0]['duty_days']
            self.assertEqual(days[0]['ffd_started_at'], '2026-11-06T11:00:00+00:00')
            self.assertEqual(days[1]['ffd_started_at'], '2026-11-07T10:00:00+00:00')

    def test_foreign_leg_is_not_changed(self):
        with server.app.app_context():
            other = server.User(username='other-unsigned-user', password_hash='unused')
            server.db.session.add(other)
            server.db.session.flush()
            row = server.Leg(user_id=other.id, flight_number='279', data={'fit_for_duty': True})
            server.db.session.add(row)
            server.db.session.commit()
            foreign_id = row.id
        response = self.client.post(f'/fos/{foreign_id}/unsign-ffd')
        self.assertEqual(response.status_code, 404)
        with server.app.app_context():
            self.assertTrue(server.db.session.get(server.Leg, foreign_id).data['fit_for_duty'])

    def test_unsign_link_is_ffd_only(self):
        ctx = {'ffd_signed_at': '2026-11-06T10:00:00Z'}
        self.assertIn('unsignFFD()', server._sign_row_html(ctx, 'ffd', 'ffd-check', 'FFD', True)[1])
        self.assertNotIn('unsignFFD()', server._sign_row_html(ctx, 'eflightplan', 'plan-check', 'Plan', True)[1])
