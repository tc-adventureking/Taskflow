"""Foreground-only MCP admission and retry tests. Optionally import a frozen bundle."""
from pathlib import Path
import os,sys,unittest,json
if len(sys.argv)>1 and sys.argv[1].endswith('.zip'):
    pkg=Path(sys.argv.pop(1)).resolve()
    sys.path.insert(0,str(pkg)+'/src')
    import core, server, routing, planner
    assert all(str(pkg) in m.__file__ for m in [core,server,routing,planner])
    print('bundle',server.VERSION,flush=True)
import manager24 as lab

class Batch(lab.Test):
    def exercise(self,a,reverse,budget,withdraw,slots=2,prior=False):
        self.calls.clear();self.responses.clear()
        menu=[dict(model=m,efforts=['δ']) for m in ['marble','olive']]
        os.environ['TF_CHAT_MODELS']=json.dumps(menu)
        nodes=[lab.worker(a,'marble','δ',seconds=2,credits=1),lab.worker('Mint','olive','δ',seconds=2,credits=6)]
        if reverse:nodes.reverse()
        if prior:
            nodes.append(lab.worker('Seed','marble','δ',seconds=4,credits=1))
            for n in nodes[:2]:n['needs']=['Seed']
        p=lab.graph(*nodes,limit=slots,budget=budget)
        s=self.call('propose',plan=p)
        self.assertEqual(s['phase'],'approval');self.assertFalse(self.queue or self.calls)
        if withdraw:os.environ['TF_CHAT_MODELS']=json.dumps(menu[:1])
        self.responses.extend(lab.answer() for _ in nodes)
        self.call('approve',s)
        phase='blocked' if withdraw else 'budget' if budget<7+int(prior) else 'review'
        z=self.finish(s,phase)
        report=(phase,len(self.calls),len(z['attempts']),len(z['running']))
        print('case',a,reverse,budget,withdraw,slots,prior,'=>',report,flush=True)
        return p,z,report,menu
    def test_original(self):
        for budget,withdraw in [(9,True),(5,False),(9,False)]:
            seen=[self.exercise(name,False,budget,withdraw)[2] for name in ['Alpha','Zulu']]
            with self.subTest(budget=budget,withdraw=withdraw):
                self.assertEqual(seen[0],seen[1])
                self.assertEqual(seen[0][1:],(2,2,0) if seen[0][0]=='review' else (0,0,0))
    def test_recovery(self):
        for name in ['Amber','z_17']:
            for reverse in [False,True]:
                for cap,off in [(9,True),(5,False),(6,False),(0,False)]:
                    p,z,r,m=self.exercise(name,reverse,cap,off)
                    self.assertEqual(r[1:],(0,0,0));self.assertFalse(z['meter']['missing'])
                    if off:
                        os.environ['TF_CHAT_MODELS']=json.dumps(m)
                        self.call('resume',z)
                    else:
                        z=self.call('revise',z,plan=dict(p,budget=7))
                        self.assertEqual(z['phase'],'approval');self.assertFalse(self.queue or self.calls)
                        self.call('approve',z)
                    z=self.finish(z)
                    self.assertEqual(z['meter']['reported']['requests'],2)
                    self.assertCountEqual([b['model'] for b in self.calls],['marble','olive'])
    def test_previous_paid_work_retained(self):
        p,z,r,m=self.exercise('A',False,7,False,prior=True)
        self.assertEqual(r[1:],(1,1,0))
        before=z['done']['Seed']
        z=self.call('revise',z,plan=dict(p,budget=8))
        self.call('approve',z);z=self.finish(z)
        self.assertEqual(z['done']['Seed'],before)
        self.assertEqual(len(self.calls),3)
    def test_single_slot(self):
        for name in ['Alpha','Zulu']:
            p,z,r,m=self.exercise(name,False,9,True,slots=1)
            self.assertEqual(r[1:],(1,1,0))
            os.environ['TF_CHAT_MODELS']=json.dumps(m)
            self.call('resume',z);z=self.finish(z)
            self.assertEqual([b['model'] for b in self.calls],['marble','olive'])
    def test_exact(self):
        for name in ['A','Z']:
            for reverse in [True,False]:
                self.assertEqual(self.exercise(name,reverse,7,False)[2],('review',2,2,0))

if __name__=='__main__':unittest.main(verbosity=2)

