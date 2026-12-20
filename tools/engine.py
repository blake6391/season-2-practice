"""Append-only narrative engine for the locked Atlas. No network or sheet writes."""
import copy, datetime as dt, hashlib, json, math, re
from pathlib import Path
GEO=json.loads(Path(__file__).with_name('geography.json').read_text())
SECTORS=GEO['sectors']; FACTIONS=GEO['factions']; NAMES={k:v['name'] for k,v in FACTIONS.items()}
class StopSync(Exception): pass

def norm(s): return re.sub(r'[^a-z0-9]','',str(s).lower())
ALIAS={norm(v):k for k,v in NAMES.items()}; ALIAS.update(tau='tau',necorns='necrons',sororitas='sisters',gsc='gsc',guard='guard',votann='votann',eldar='aeldari')
FIELDS=('id','a','b','pa','pb','sa','sb','size','date')
def empty():
 return dict(schema=1,armed=False,revision='year-zero',games=[],territories={k:dict(status='unclaimed',factions=[],history=[]) for k in SECTORS},photos={})
def fail(msg): raise StopSync(msg)
def parse_rows(rows):
 if not isinstance(rows,list) or not rows: fail('Missing Battlelog header; no state changed.')
 head=(rows[0]+['']*9)[:9]
 if [norm(x) for x in head[1:]]!=['victor','faction','pts','pts','defeated','faction','ptvalue','dateentered']:fail('Battlelog A:I header changed; inspect the source.')
 out=[]; seen=set()
 for line,row in enumerate(rows[1:],2):
  cells=[str(v).strip() for v in (row+['']*9)[:9]]
  if not any(cells[1:]):continue # pre-numbered unused rows
  id_,pa,a,sa,sb,pb,b,size,date=cells
  if not all(cells):fail(f'Incomplete Battlelog row {line}.')
  if not re.fullmatch(r'[0-9]{1,8}',id_) or int(id_)<1:fail(f'Invalid battle number at row {line}.')
  num=int(id_)
  if num in seen:fail(f'Duplicate battle number at row {line}.')
  seen.add(num)
  if norm(a) not in ALIAS or norm(b) not in ALIAS:fail(f'Unknown faction at row {line}; review spelling.')
  if not all(re.fullmatch(r'[0-9]{1,3}',x) and int(x)<=100 for x in (sa,sb)):fail(f'Invalid score at row {line}.')
  if int(sa)<int(sb):fail(f'Victor and score conflict at row {line}.')
  if size not in ('CP/500','1000','2000'):fail(f'Unknown game format at row {line}.')
  try:
   parts=re.split(r'[/\-]',date); month,day=map(int,parts[:2]);year=int(parts[2]) if len(parts)==3 else 2027
   if year==27:year=2027
   if len(parts) not in (2,3) or year!=2027 or month not in (1,2):raise ValueError()
   dt.date(2027,month,day)
  except (ValueError,IndexError):fail(f'Invalid regular-season date at row {line} (Jan–Feb 2027 expected).')
  for p in (pa,pb):
   if len(p)>48 or '@' in p or any(ord(c)<32 for c in p):fail(f'Non-public-safe player display label at row {line}.')
  if pa.casefold()==pb.casefold():fail(f'Same player on both sides at row {line}.')
  out.append(dict(id=f'{num:03d}',a=ALIAS[norm(a)],b=ALIAS[norm(b)],pa=pa,pb=pb,sa=int(sa),sb=int(sb),size=size,date=f'{month}/{day}'))
 out.sort(key=lambda g:int(g['id']))
 return out

def last(v):return v['history'][-1] if v['history'] else {}
def active(v):return last(v).get('active_ids',[])
def wins(v,k):return last(v).get('local_wins',{}).get(k,0)
def choose(territories,g):
 a,b=g['a'],g['b']; participants={a,b}; winner=a if g['sa']>g['sb'] else None
 def legal(k):
  fs=set(active(territories[k]));return not fs or (len(fs)==1 and bool(fs&participants)) or (len(fs)==2 and fs==participants)
 pool=[k for k in SECTORS if legal(k)]
 if not pool:return None,'No eligible sector; location pending'
 def tie(k):return (len(territories[k]['history']),k)
 ongoing=[k for k in pool if len(active(territories[k]))==2]
 if ongoing:return min(ongoing,key=tie),'Ongoing two-faction conflict'
 # A stronghold with three local wins can expand while contested by a different opponent.
 # Defend if the losing side has a sole occupied theatre and winner has no established foothold there.
 expansion=set()
 if winner and a!=b:
  for k,v in territories.items():
   if winner in active(v) and wins(v,winner)>=3:
    expansion.update(n for n in SECTORS[k]['neighbors'] if n in pool and winner not in active(territories[n]))
 if expansion:return min(expansion,key=tie),'Neighboring-sector expansion'
 existing=[k for k in pool if active(territories[k])]
 if existing:
  # Keep the established theatre instead of filling untouched sectors to a quota.
  return min(existing,key=lambda k:(0 if winner in active(territories[k]) else 1,-len(territories[k]['history']),k)),'Established theatre'
 # Prefer a world already containing either side, then deterministic new front. No random reassignments.
 nearby={SECTORS[k]['world'] for k,v in territories.items() if set(active(v))&participants}
 return min(pool,key=lambda k:(SECTORS[k]['world'] not in nearby,k)),'New front'

def position(sid,number,sites,landmarks):
 # Stable coordinates chosen once, away from landmarks and earlier structures including ruins.
 seed=int(hashlib.sha256(f'{sid}:{number}'.encode()).hexdigest()[:12],16)
 candidates=[]
 for i in range(240):
  x=65+((seed+i*173)%710);y=95+((seed//709+i*107)%350)
  gap=min([math.hypot(x-p['x'],y-p['y']) for p in sites+landmarks] or [999]);candidates.append((gap,x,y))
  if gap>=105:return x,y
 return max(candidates)[1:]

def apply(state,g):
 g=copy.deepcopy(g);g['sequence']=len(state['games'])+1;g['phase']='Season II';sid,reason=choose(state['territories'],g);g['site']=sid or '';state['games'].append(g)
 if not sid:return
 v=state['territories'][sid];prev=last(v);ids=copy.deepcopy(active(v));local=copy.deepcopy(prev.get('local_wins',{}));sites=copy.deepcopy(prev.get('sites',[]));streak=prev.get('invader_streak',0)
 a,b=g['a'],g['b'];winner=a if g['sa']>g['sb'] and a!=b else None;incumbent=ids[0] if ids else None
 if not winner:
  consequence='Intra-faction engagement; control unchanged.' if a==b else 'Draw; control unchanged.'
 else:
  expelled=[]
  if not ids:ids=[winner];streak=0;consequence=f'{NAMES[winner]} claims unoccupied ground.'
  elif winner==incumbent:
   expelled=ids[1:];ids=[winner];streak=0;consequence=f'{NAMES[winner]} '+('restores exclusive control.' if expelled else 'retains control.')
  elif len(ids)==1:
   ids.append(winner);streak=1;local[winner]=0;consequence=f'{NAMES[winner]} contests {NAMES[incumbent]} control.'
  elif winner==ids[1]:
   streak+=1
   if streak>=2:expelled=[incumbent];ids=[winner];streak=0;consequence=f'{NAMES[winner]} conquers the sector.'
   else:consequence=f'{NAMES[winner]} continues the invasion.'
  else:fail('Illegal third active faction.')
  for f in expelled:
   local[f]=0
   for t in sites:
    if t['faction']==NAMES[f] and t['condition']!='ruin':t['condition']='ruin'
  local[winner]=local.get(winner,0)+1;stage=1+(local[winner]-1)%3
  rebuild=next((t for t in sites if t['faction']==NAMES[winner] and t['stage']==stage and t['condition']=='ruin'),None)
  if rebuild:rebuild.update(condition='active',wins=local[winner],rebuiltAt=int(g['id']))
  else:
   x,y=position(sid,g['id'],sites,SECTORS[sid]['landmarks']);sites.append(dict(id=f'{sid}-{g["id"]}',faction=NAMES[winner],stage=stage,builtAt=int(g['id']),condition='active',wins=local[winner],x=x,y=y))
  for t in sites:
   if t['condition']!='ruin':t['condition']='damaged' if len(ids)==2 else 'active'
 status=('unclaimed','occupied','contested')[len(ids)];fs=[NAMES[k] for k in ids]
 lm=SECTORS[sid]['landmarks'][len(v['history'])%2]; source='Battle '+g['id']
 action='drew with' if g['sa']==g['sb'] else 'defeated'
 notes=f'{g["pa"]} ({NAMES[a]}) {action} {g["pb"]} ({NAMES[b]}) {g["sa"]}–{g["sb"]} ({g["size"]}). Battlefield: {lm["name"]}. {consequence} Placement: {reason}.'
 h=dict(status=status,factions=fs,date=g['date'],source=source,notes=notes,chronicle='',point={k:lm[k] for k in ('x','y')},participants=[NAMES[a],NAMES[b]],score=[g['sa'],g['sb']],size=g['size'],sites=sites,sequence=g['sequence'],active_ids=ids,local_wins=local,invader_streak=streak)
 v.update(status=status,factions=fs);v['history'].append(h)

def append(state,rows):
 old=state['games']; parsed=rows
 if len(parsed)<len(old):fail('Battlelog shortened. Published history retained; review manually.')
 for i,g in enumerate(old):
  if any(g[k]!=parsed[i][k] for k in FIELDS):fail(f'Existing Battle {g["id"]} was removed, reordered or edited. Published history retained; review manually.')
 result=copy.deepcopy(state)
 for g in parsed[len(old):]:
  if result['games']:
   prev=result['games'][-1]
   if tuple(map(int,g['date'].split('/')))<tuple(map(int,prev['date'].split('/'))):fail('Backdated new result; review chronology manually.')
  apply(result,g)
 return result

def photo_number(name):
 m=re.fullmatch(r'(?:Battle\s*#?\s*)?([0-9]{1,8})(?:\s*\([A-Za-z0-9]+\)|\s*-\s*[A-Za-z0-9]+)?\.(?:jpg|jpeg|png|webp|heic|heif)',name,re.I)
 return int(m[1]) if m and int(m[1])>0 else None

def revision(state):
 content={k:v for k,v in state.items() if k!='revision'};state['revision']=hashlib.sha256(json.dumps(content,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()[:24]
 return state
