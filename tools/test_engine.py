import copy, tempfile, io, json, unittest
from pathlib import Path
from engine import *
HEADER=['','Victor','Faction','Pts','Pts','Defeated','Faction','PT Value','Date Entered']
def g(i,a='sons',b='guard',sa=100,sb=87):return dict(id=f'{i:03}',a=a,b=b,pa='Test A',pb='Test B',sa=sa,sb=sb,size='1000',date='1/1')
class EngineTests(unittest.TestCase):
 def test_empty(self):
  s=empty();self.assertEqual(len(s['territories']),13);self.assertFalse(s['games']);self.assertEqual(sum(len(z['landmarks']) for z in SECTORS.values()),26)
 def test_parse(self):
  r=HEADER,['1','Test A','Thousand Sons','100','87','Test B','Tau','2000','1/1'],['2','','','','','','','','']
  self.assertEqual(parse_rows(list(r))[0]['b'],'tau');self.assertEqual(len(parse_rows(list(r))),1)
  for rows in [[],[HEADER,['1','A']],[HEADER,r[1],r[1]],[HEADER,['1','A','Unknown','100','87','B','Tau','2000','1/1']]]:
   with self.assertRaises(StopSync):parse_rows(rows)
 def test_append_only(self):
  s=append(empty(),[g(1)]);original=copy.deepcopy(s);new=append(s,[g(1),g(2)])
  self.assertEqual(new['games'][0],original['games'][0]);sid=s['games'][0]['site'];self.assertEqual(new['territories'][sid]['history'][0],original['territories'][sid]['history'][0]);self.assertEqual(s,original)
  with self.assertRaises(StopSync):append(s,[])
  with self.assertRaises(StopSync):append(s,[g(1,sa=99)])
  with self.assertRaises(StopSync):append(s,[g(0),g(1)])
 def test_territory(self):
  rows=[g(1),g(2,'guard','sons'),g(3,'guard','sons'),g(4,'sons','guard'),g(5,'sons','guard')];s=append(empty(),rows);sid=s['games'][0]['site'];v=s['territories'][sid];h=v['history'];self.assertEqual([x['status'] for x in h],['occupied','contested','occupied','contested','occupied']);self.assertEqual(h[2]['sites'][0]['condition'],'ruin');self.assertEqual(h[-1]['sites'][0]['condition'],'active');self.assertEqual(h[0]['sites'][0]['x'],h[-1]['sites'][0]['x']);self.assertEqual(h[-1]['factions'],['Thousand Sons'])
 def test_draw_mirror(self):
  s=append(empty(),[g(1),g(2,'guard','sons',90,90),g(3,'sons','sons')]);sid=s['games'][0]['site'];h=s['territories'][sid]['history'];self.assertEqual(h[0]['sites'],h[-1]['sites']);self.assertEqual(h[-1]['factions'],['Thousand Sons'])
 def test_expansion(self):
  s=append(empty(),[g(i) for i in range(1,5)]);orig=s['games'][0]['site'];self.assertEqual([x['site'] for x in s['games'][:3]],[orig]*3);self.assertIn(s['games'][3]['site'],SECTORS[orig]['neighbors']);self.assertEqual([x['stage'] for x in s['territories'][orig]['history'][-1]['sites']],[1,2,3])
 def test_cycle_and_saturation(self):
  # Force no neighboring options through existing two-sided conflicts. Never displace an earlier record.
  s=empty();apply(s,g(1));sid=s['games'][0]['site'];
  for k in SECTORS:
   if k!=sid:s['territories'][k]['history']=[dict(active_ids=['orks','tau'],local_wins={},sites=[])];s['territories'][k]['status']='contested';s['territories'][k]['factions']=['Orks','T’au Empire']
  for i in range(2,8):apply(s,g(i))
  self.assertEqual([x['stage'] for x in last(s['territories'][sid])['sites']],[1,2,3,1,2,3,1]);apply(s,g(8,'necrons','aeldari'));self.assertFalse(s['games'][-1]['site'])
 def test_photo_names(self):
  for n in ['18.png','Battle18.jpg','Battle #18 (c).webp','18 - A.HEIC']:self.assertEqual(photo_number(n),18)
  for n in ['IMG_7230.HEIC','Thousand Sons - Brian - 18.png','18-not-a-photo.txt','0.png']:self.assertIsNone(photo_number(n))
 def test_photo_decode(self):
  from PIL import Image
  from sync import photos_for
  raw=io.BytesIO();Image.new('RGB',(32,32),'blue').save(raw,format='PNG');s=append(empty(),[g(1)])
  files=[{'name':'1.png','id':'one','mimeType':'image/png'},{'name':'2.png','id':'two','mimeType':'image/png'},{'name':'IMG_001.png','id':'three','mimeType':'image/png'}]
  with tempfile.TemporaryDirectory() as d:
   p=photos_for(s,files,lambda f:raw.getvalue(),Path(d));self.assertEqual(list(p),['Battle 001']);self.assertEqual(len(list(Path(d).glob('*.jpg'))),1)
 def test_stress(self):
  import random
  random.seed(43);ids=list(FACTIONS);rows=[]
  for i in range(1,101):
   a,b=random.sample(ids,2);rows.append(g(i,a,b))
  s=append(empty(),rows[:38]);new=append(s,rows);self.assertEqual(new['games'][:38],s['games'])
  for k,v in s['territories'].items():self.assertEqual(new['territories'][k]['history'][:len(v['history'])],v['history'])
  for v in new['territories'].values():
   for h in v['history']:self.assertLessEqual(len(h['active_ids']),2)
  self.assertEqual(len(new['games']),100)
if __name__=='__main__':unittest.main(verbosity=2)
