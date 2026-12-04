"""Direct layover edits extend time off without changing logged flying."""
from tests.test_pairing_logged_edits import server, LoggedEdits
import copy
import unittest
from pairing_edit import extend_layover

class LayoverEdits(LoggedEdits):
    def test_extend_bermuda_keeps_clocks_and_shifts_remaining_days(self):
        seq=copy.deepcopy(self.seq)
        first=seq['duty_days'][0];first['legs']=[first['legs'][0]];first['legs'][0]['destination']='BDA';first['hotel_rest']='10.00'
        seq['duty_days'].append(dict(duty_day=2,legs=[dict(flight_number='200',origin='BDA',destination='PHX',dep_local='0900',arr_local='1200',da='2/2')]))
        updated,meta=extend_layover(seq,1,'2026-01-03')
        self.assertEqual(meta['extra_days'],1)
        self.assertEqual(updated['duty_days'][0],dict(first,hotel_rest='34.00'))
        self.assertEqual(updated['duty_days'][1]['legs'][0]['da'],'2/3')
        self.assertEqual(updated['duty_days'][1]['legs'][0]['dep_local'],'0900')
        self.assertEqual(seq['duty_days'][1]['legs'][0]['da'],'2/2')
    def test_preview_and_apply_keep_completed_arrival(self):
        with server.app.app_context():
            row=server.PbsImport.query.filter_by(user_id=self.uid).one()
            seq=copy.deepcopy(row.sequences[0]);legs=seq['duty_days'][0]['legs']
            seq['duty_days'][0]['legs']=legs[:1]
            seq['duty_days'].append(dict(duty_day=2,legs=[dict(legs[1],da='2/2'),dict(legs[2],da='2/2')]))
            row.sequences=[seq];server.db.session.commit()
        path='/pbs/sequences/123/layovers/1/propose-edit'
        result=self.client.post(path,json=dict(resume_date='2026-01-03'))
        self.assertEqual(result.status_code,200,result.json)
        self.assertEqual(result.json['preview']['duty_days'][1]['date'],'2026-01-03')
        saved=self.client.post('/pbs/sequences/123/legs/resolve-edit',json=dict(action='confirm',preview_id=result.json['preview_id']))
        self.assertEqual(saved.status_code,200,saved.json)
        actual=self.client.get(f'/fos/{self.lid}/completion').json['completion']
        self.assertEqual(actual,self.events)
    def test_rejects_shifting_a_recorded_later_duty(self):
        with server.app.app_context():
            row=server.PbsImport.query.filter_by(user_id=self.uid).one();seq=copy.deepcopy(row.sequences[0]);legs=seq['duty_days'][0]['legs'];seq['duty_days'][0]['legs']=legs[:1];seq['duty_days'].append(dict(duty_day=2,legs=[dict(legs[1],da='2/2')]));row.sequences=[seq]
            server.db.session.add(server.Leg(user_id=self.uid,flight_number='101',data=dict(seq='123',pbs_duty_day=2,origin='LAX',destination='SFO',actual_times={'out':'2026-01-02T11:00:00Z'})));server.db.session.commit()
        result=self.client.post('/pbs/sequences/123/layovers/1/propose-edit',json=dict(resume_date='2026-01-03'))
        self.assertEqual(result.status_code,409,result.json)

if __name__=='__main__':unittest.main()
