"""Read only Google API integration. Publish only the public allowlist, never raw rows or credentials."""
import argparse, copy, io, json, os, re, shutil, sys, tempfile, hashlib
from pathlib import Path
from engine import *
ROOT=Path(__file__).resolve().parents[1]; SITE=ROOT/'site'; SNAP=SITE/'campaign.json'

def read_google():
 from google.oauth2.service_account import Credentials
 from google.auth.transport.requests import AuthorizedSession
 from urllib.parse import quote
 account=json.loads(os.environ['GOOGLE_READER_JSON']); creds=Credentials.from_service_account_info(account,scopes=['https://www.googleapis.com/auth/spreadsheets.readonly','https://www.googleapis.com/auth/drive.readonly']);session=AuthorizedSession(creds)
 sheet=os.environ['ATLAS_SHEET_ID'];folder=os.environ['ATLAS_PHOTO_FOLDER_ID']
 if not all(re.fullmatch(r'[A-Za-z0-9_-]+',x) for x in (sheet,folder)):fail('Google resource IDs are missing or invalid.')
 if os.environ.get('GITHUB_REPOSITORY')!='blake6391/season-2-practice':fail('Rehearsal can only read Google from its dedicated repository.')
 if any(hashlib.sha256(x.encode()).hexdigest() in {'42af38c253cc73b5e4547a7c94170cfe1e560d375f88e86e55ceffe37d2826ad', '86067215b551353e7a1b1210113038266208937df8a6578bb240581421725442'} for x in (sheet,folder)):fail('Official campaign source refused; configure separate rehearsal resources.')
 def get(url,**kwargs):
  r=session.get(url,timeout=90,**kwargs)
  if not r.ok:fail(f'Google read failed (HTTP {r.status_code}); no publish.')
  return r
 values=get(f'https://sheets.googleapis.com/v4/spreadsheets/{sheet}/values/'+quote('Battlelog!A:I',safe=''),params={'valueRenderOption':'FORMATTED_VALUE'}).json()
 rows=parse_rows(values.get('values'))
 # Verify the folder is accessible; an empty listing alone is insufficient to confirm access.
 folder_info=get(f'https://www.googleapis.com/drive/v3/files/{folder}',params={'fields':'mimeType,trashed','supportsAllDrives':'true'}).json()
 if folder_info.get('mimeType')!='application/vnd.google-apps.folder' or folder_info.get('trashed'):fail('Photographic archive is not an accessible folder.')
 files=[]; token=None
 while True:
  p={'q':f"'{folder}' in parents and trashed = false",'fields':'nextPageToken,incompleteSearch,files(id,name,mimeType,size,md5Checksum)','pageSize':1000,'supportsAllDrives':'true','includeItemsFromAllDrives':'true'}
  if token:p['pageToken']=token
  data=get('https://www.googleapis.com/drive/v3/files',params=p).json()
  if data.get('incompleteSearch'):fail('Incomplete Drive listing; no publish.')
  files+=data.get('files',[]);token=data.get('nextPageToken')
  if not token:break
 def download(f):
  if int(f.get('size',0))>25_000_000:fail('A numbered photo exceeds 25 MB. Resize it and retry.')
  r=get(f'https://www.googleapis.com/drive/v3/files/{f["id"]}',params={'alt':'media','supportsAllDrives':'true'},stream=True)
  chunks=[];total=0
  with r:
   for chunk in r.iter_content(65536):
    total+=len(chunk)
    if total>25_000_000:fail('A numbered photo exceeds 25 MB. Resize it and retry.')
    chunks.append(chunk)
  raw=b''.join(chunks)
  if f.get('md5Checksum') and hashlib.md5(raw).hexdigest()!=f['md5Checksum']:fail('Photo changed during download. Retry.')
  return raw
 return rows,files,download

def photos_for(state,files,download,tmp,cache=None):
 from PIL import Image,ImageOps
 try:
  from pillow_heif import register_heif_opener
  register_heif_opener()
 except ImportError:pass
 Image.MAX_IMAGE_PIXELS=60_000_000
 ids={int(g['id']):g for g in state['games'] if g['site']}; result={}; ignored=0
 for f in sorted(files,key=lambda f:(f['name'].casefold(),f['id'])):
  n=photo_number(f['name']);
  if n not in ids or not f.get('mimeType','').startswith('image/'):
   ignored+=1;continue
  g=ids[n];source='Battle '+g['id'];seq=len(result.get(source,[]))+1
  # No Google IDs or original names, no EXIF/GPS. Cache is keyed by content, never filename alone.
  checksum=f.get('md5Checksum');raw=None
  if checksum and re.fullmatch(r'[0-9a-f]{32}',checksum):digest=hashlib.sha256(('md5:'+checksum).encode()).hexdigest()[:20]
  else:raw=download(f);digest=hashlib.sha256(raw).hexdigest()[:20]
  name=f'{g["id"]}-{digest}.jpg';dest=tmp/name
  if not dest.exists() and cache and (cache/name).is_file():shutil.copyfile(cache/name,dest)
  if not dest.exists():
   if raw is None:raw=download(f)
   with Image.open(io.BytesIO(raw)) as im:
    im=ImageOps.exif_transpose(im);im.thumbnail((1600,1600));im.convert('RGB').save(dest,format='JPEG',quality=84,optimize=True)
  if any(p['url']=='photos/'+name for p in result.get(source,[])):continue
  result.setdefault(source,[]).append(dict(url='photos/'+name,caption=f'Battle {int(g["id"])} · Photograph {seq}'))
 print(f'Photo references: {sum(map(len,result.values()))}; ignored unmatched/non-image files: {ignored}.')
 return result

def main():
 ap=argparse.ArgumentParser();ap.add_argument('mode',choices=['check','arm','live']);args=ap.parse_args();state=json.loads(SNAP.read_text())
 if os.environ.get('ATLAS_PUBLIC_APPROVED')!='YES':fail('Public display labels and numbered photo publication have not been approved in repository settings.')
 if args.mode=='arm' and (state['armed'] or state['games']):fail('Cannot arm over an existing campaign.')
 if args.mode=='live' and not state['armed']:fail('Campaign is not armed. First complete the empty-source check.')
 if state['armed'] and revision(copy.deepcopy(state))['revision']!=state['revision']:fail('Saved campaign checksum mismatch. Restore the last valid snapshot before proceeding.')
 rows,files,download=read_google()
 if args.mode=='check':
  # Dry run: no raw data, no photos, no write, no deploy.
  simulated=append(empty(),rows)
  with tempfile.TemporaryDirectory() as d:photos_for(simulated,files,download,Path(d))
  print(f'Read OK. {len(rows)} complete battles; {sum(not g["site"] for g in simulated["games"])} pending locations; {sum(photo_number(f["name"]) is not None for f in files)} numbered photo filenames. No files changed.');return
 if args.mode=='arm':
  if rows or any(f.get('mimeType','').startswith('image/') for f in files):fail('Arming requires an empty Battlelog and no images in the photo archive. Archive rehearsal material privately first.')
  state['armed']=True;revision(state);SNAP.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n');print('Armed at Year Zero.');return
 # Rehearsal dates use the same Jan–Feb campaign calendar; real-world opening-day gate is intentionally omitted.
 new=append(state,rows)
 with tempfile.TemporaryDirectory() as d:
  tmp=Path(d);new['photos']=photos_for(new,files,download,tmp,SITE/'photos');revision(new)
  if new['revision']==state['revision']:print('No changes.');return
  # Local temporary checkout; only committed after the entire operation succeeds.
  target=SITE/'photos';target.mkdir(exist_ok=True)
  for p in tmp.iterdir():shutil.copyfile(p,target/p.name)
  wanted={p['url'].split('/')[-1] for ps in new['photos'].values() for p in ps}
  for p in target.glob('*.jpg'):
   if p.name not in wanted:p.unlink()
  staged=SNAP.with_suffix('.tmp');staged.write_text(json.dumps(new,ensure_ascii=False,indent=2)+'\n');staged.replace(SNAP)
 print(f'Snapshot ready: {len(new["games"])} battles; {sum(not g["site"] for g in new["games"])} pending locations.')
if __name__=='__main__':
 try:main()
 except StopSync as e:print(str(e),file=sys.stderr);sys.exit(1)
 except Exception as e:print(f'Synchronization failed ({type(e).__name__}); published snapshot retained.',file=sys.stderr);sys.exit(1)
