"""Local backups, environment checks and bounded text search. No model calls."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import time
import uuid
import zipfile

TERMINAL = {'completed', 'blocked', 'failed', 'interrupted'}

def digest(path):
    with path.open('rb') as file: return hashlib.file_digest(file, 'sha256').hexdigest()

def idle(manager):
    if manager.workers or manager.domains or any(j['status'] not in TERMINAL for j in manager.jobs.values()):
        raise ValueError('진행·대기 작업을 모두 마치거나 중단한 뒤 실행하세요.')

def _settings(manager, changes=None):
    path = manager.data / 'settings.json'
    try:
        data = json.loads(path.read_text())
        if not isinstance(data, dict): data = {}
    except (OSError, ValueError): data = {}
    if changes:
        data.update(changes)
        temp = path.with_suffix('.tmp')
        temp.write_text(json.dumps(data), encoding='utf-8')
        os.replace(temp, path)
    limit=data.get('limit',2)
    if type(limit) is not int or not 1<=limit<=4: data['limit']=2
    return data

def settings(manager, changes=None):
    from contextlib import nullcontext
    with getattr(manager, 'cv', nullcontext()):
        return _settings(manager, changes)

def backups(manager):
    folder = manager.data / 'backups'
    return [{'name': p.name, 'bytes': p.stat().st_size, 'created': p.stat().st_mtime}
            for p in sorted(folder.glob('workbench-*.zip'), reverse=True) if p.is_file() and not p.is_symlink()]

def backup(manager, preferences=None):
    with manager.cv, manager.store.lock:
        idle(manager)
        target = manager.data / 'backups'; target.mkdir(mode=0o700, exist_ok=True)
        name = 'workbench-' + time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8] + '.zip'
        with tempfile.TemporaryDirectory(dir=manager.data) as tmp:
            stage = Path(tmp)
            with sqlite3.connect(stage / 'jobs.sqlite3') as dest:
                manager.store.db.backup(dest)
            for file in ('quota.json', 'settings.json'):
                if (manager.data/file).is_file(): shutil.copy2(manager.data/file, stage/file)
            if preferences is not None:
                if not isinstance(preferences, dict) or set(preferences) - {'compose', 'projects'} or len(json.dumps(preferences)) > 100000:
                    raise ValueError('브라우저 설정 형식 또는 크기를 확인하세요.')
                (stage/'preferences.json').write_text(json.dumps(preferences, ensure_ascii=False))
            files = [(p, p.relative_to(stage).as_posix()) for p in stage.iterdir() if p.is_file()]
            runs = manager.data/'runs'
            if runs.is_symlink(): raise ValueError('실행 기록 폴더가 심볼릭 링크이면 백업할 수 없습니다.')
            if runs.exists():
                files += [(p, p.relative_to(manager.data).as_posix()) for p in runs.rglob('*') if p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(runs.resolve())]
            manifest = {'format': 1, 'created': time.time(), 'files': {n: digest(p) for p,n in files}}
            with zipfile.ZipFile(target/(name+'.tmp'), 'w', zipfile.ZIP_DEFLATED) as z:
                for p,n in files: z.write(p,n)
                z.writestr('manifest.json', json.dumps(manifest))
            os.chmod(target/(name+'.tmp'),0o600)
            os.replace(target/(name+'.tmp'), target/name)
        return {'name': name, 'path': str(target/name), 'files': len(files)}

def backup_path(manager, name):
    if not isinstance(name, str) or not name.startswith('workbench-') or not name.endswith('.zip') or Path(name).name != name:
        raise ValueError('백업 이름을 확인하세요.')
    p=manager.data/'backups'/name
    if p.is_symlink() or not p.is_file(): raise ValueError('백업을 찾을 수 없습니다.')
    return p

def _unpack(manager, name, stage):
    with zipfile.ZipFile(backup_path(manager,name)) as z:
        infos=z.infolist()
        names=[i.filename for i in infos]
        if len(infos)>100000 or len(names)!=len(set(names)) or sum(i.file_size for i in infos)>4*1024**3:
            raise ValueError('백업 항목 수 또는 크기 제한을 초과했습니다.')
        for i in infos:
            n=i.filename; parts=Path(n).parts
            allowed=n in ('jobs.sqlite3','quota.json','settings.json','preferences.json','manifest.json') or n.startswith('runs/')
            if not allowed or n.startswith('/') or '..' in parts or '\\' in n or i.is_dir() or ((i.external_attr>>16)&0o170000)==0o120000:
                raise ValueError('백업에 허용되지 않은 경로가 있습니다.')
        if 'manifest.json' not in names or 'jobs.sqlite3' not in names: raise ValueError('전체 백업 형식이 아닙니다.')
        if z.getinfo('manifest.json').file_size>20*1024*1024: raise ValueError('백업 목록이 너무 큽니다.')
        manifest=json.loads(z.read('manifest.json'))
        if manifest.get('format')!=1 or set(manifest.get('files',{})) != set(names)-{'manifest.json'}: raise ValueError('백업 목록이 일치하지 않습니다.')
        for n, expected_digest in manifest['files'].items():
            dest=stage/n;dest.parent.mkdir(parents=True,exist_ok=True)
            with z.open(n) as source, dest.open('wb') as output: shutil.copyfileobj(source,output)
            if digest(dest)!=expected_digest: raise ValueError('백업 파일 검증에 실패했습니다: '+n)
    with sqlite3.connect(stage/'jobs.sqlite3') as db:
        if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok': raise ValueError('백업 DB가 손상됐습니다.')
        jobs=[json.loads(r[0]) for r in db.execute('SELECT data FROM jobs')]
        db.execute('SELECT id,job,at,data FROM events LIMIT 1')
        db.execute('SELECT id,job,data,status,answer FROM questions LIMIT 1')
        if any(not isinstance(j,dict) or not all(k in j for k in ('id','status','created','title')) for j in jobs): raise ValueError('작업 형식이 잘못됐습니다.')
    for n in ('quota.json','settings.json','preferences.json'):
        if (stage/n).exists() and not isinstance(json.loads((stage/n).read_text()),dict): raise ValueError('설정 형식이 잘못됐습니다.')
    return {'jobs':len(jobs),'files':len(manifest['files']),'created':manifest['created']}

def unpack(manager, name, stage):
    try: return _unpack(manager, name, stage)
    except (zipfile.BadZipFile, sqlite3.Error, KeyError, TypeError, RuntimeError) as exc:
        raise ValueError('백업 형식 또는 DB를 확인할 수 없습니다.') from exc

def inspect_backup(manager, name):
    with tempfile.TemporaryDirectory(dir=manager.data) as tmp: return unpack(manager,name,Path(tmp))

def restore(manager, name):
    with manager.cv, manager.store.lock:
        idle(manager)
        with tempfile.TemporaryDirectory(dir=manager.data) as tmp:
            stage=Path(tmp);info=unpack(manager,name,stage)
            safety=backup(manager)
            old=stage/'old-runs';runs=manager.data/'runs'
            try:
                if runs.exists(): os.replace(runs,old)
                if (stage/'runs').exists(): os.replace(stage/'runs',runs)
                with sqlite3.connect(stage/'jobs.sqlite3') as source: source.backup(manager.store.db)
                for n in ('quota.json','settings.json'):
                    if (stage/n).exists(): shutil.copy2(stage/n,manager.data/n)
                    else: (manager.data/n).unlink(missing_ok=True)
                manager.jobs=manager.store.jobs()
                manager.cancelled.clear()
                manager.store.db.execute("UPDATE questions SET status='expired' WHERE status='pending'")
                manager.store.db.commit()
                for j in manager.jobs.values():
                    if j['status'] not in TERMINAL:
                        j.update(status='interrupted',error='백업에서 복구했습니다. 상태 확인 후 이어서 실행하세요.')
                        manager.store.save(j)
                manager.quota=json.loads((manager.data/'quota.json').read_text()) if (manager.data/'quota.json').exists() else {}
                manager.limit=settings(manager).get('limit',2)
            except Exception:
                # Keep complete pre-restore backup even if rollback itself fails.
                with tempfile.TemporaryDirectory(dir=manager.data) as rb:
                    rollback=Path(rb);unpack(manager,safety['name'],rollback)
                    if runs.exists(): shutil.rmtree(runs)
                    if old.exists(): os.replace(old,runs)
                    with sqlite3.connect(rollback/'jobs.sqlite3') as source: source.backup(manager.store.db)
                    for n in ('quota.json','settings.json'):
                        if (rollback/n).exists(): shutil.copy2(rollback/n,manager.data/n)
                        else: (manager.data/n).unlink(missing_ok=True)
                    manager.jobs=manager.store.jobs()
                raise
            preferences=json.loads((stage/'preferences.json').read_text()) if (stage/'preferences.json').exists() else {}
            return {**info,'safety_backup':safety['name'],'preferences':preferences}

def search(manager, query):
    if not isinstance(query,str) or not 1<=len(query.strip())<=200: raise ValueError('검색어는 1~200자입니다.')
    needle=query.strip().casefold();results=[]
    # ponytail: linear scan for a personal archive; use SQLite FTS when measured search latency warrants it.
    with manager.cv, manager.store.lock:
        reviews={}
        for jid,data in manager.store.db.execute("SELECT job,data FROM events WHERE json_extract(data,'$.kind')='review' ORDER BY id DESC"):
            reviews.setdefault(jid,[]).append(json.loads(data).get('review',{}))
        for job in sorted(manager.jobs.values(),key=lambda j:j['created'],reverse=True):
            fields=[('title',job['title']),('project',job['project']),('request',job.get('request','')),('result',job.get('result','')),('review',json.dumps(reviews.get(job['id'],[]),ensure_ascii=False))]
            for field,text in fields:
                pos=text.casefold().find(needle)
                if pos>=0:
                    results.append({'id':job['id'],'field':field,'snippet':text[max(0,pos-45):pos+len(query)+95]});break
            if len(results)>=100: break
    return {'matches':results,'limit':100}

def diagnostics(manager, project='', root=None):
    from providers import cli_path, installed_runner
    rows=[]
    def add(name,state,detail): rows.append({'name':name,'state':state,'detail':detail})
    for provider in ('claude','codex'):
        cli=cli_path(provider)
        if not cli: add(provider,'error','CLI를 설치하거나 실행 경로를 지정하세요.');continue
        try:
            version=subprocess.run([str(cli),'--version'],capture_output=True,text=True,timeout=5)
            add(provider+' 버전','ok' if version.returncode==0 else 'error',(version.stdout or version.stderr).strip()[:300])
            argv=['auth','status','--json'] if provider=='claude' else ['login','status']
            auth=subprocess.run([str(cli),*argv],capture_output=True,text=True,timeout=8)
            if provider=='claude':
                try: logged=json.loads(auth.stdout).get('loggedIn');state='ok' if logged is True else 'error' if logged is False else 'unknown'
                except ValueError: state='unknown'
            else: state='ok' if auth.returncode==0 else 'error'
            add(provider+' 로그인',state,'로그인 확인됨' if state=='ok' else 'CLI에서 로그인 상태를 확인하세요. 지원되지 않는 명령은 미확인입니다.')
        except (OSError,subprocess.TimeoutExpired): add(provider,'unknown','CLI 응답을 확인하지 못했습니다. 직접 실행 상태를 확인하세요.')
    for provider,skill in [('claude',Path.home()/'.claude/skills/fable-orchestrator/SKILL.md'),('codex',Path.home()/'.codex/skills/astra-orchestrator/SKILL.md')]:
        add(provider+' 지휘 스킬','ok' if skill.is_file() and os.access(skill,os.R_OK) else 'error','접근 가능' if skill.is_file() else '스킬 경로를 확인하세요.')
    try: installed_runner();add('독립 검토 러너','ok','러너를 찾았습니다.')
    except (OSError,RuntimeError,ValueError,ImportError) as exc: add('독립 검토 러너','error',str(exc)[:300])
    if project:
        p=Path(project).expanduser();ok=p.is_absolute() and p.is_dir() and os.access(p,os.R_OK|os.X_OK)
        add('프로젝트 폴더','ok' if ok else 'error','폴더 접근 가능 · 개별 파일 완독을 보장하지 않습니다.' if ok else '절대 경로와 폴더 접근 권한을 확인하세요.')
    add('저장 폴더','ok' if os.access(manager.data,os.W_OK) else 'error','로컬 저장 폴더 쓰기 권한')
    return {'checks':rows,'note':'모델 호출 없이 확인했습니다. MCP별 로그인과 실제 모델 사용 가능성은 별도입니다.'}

def native_status(manager):
    with manager.cv,manager.store.lock:
        statuses=[j['status'] for j in manager.jobs.values()]
        rows=manager.store.db.execute("SELECT id,at,data FROM events WHERE json_extract(data,'$.kind') IN ('question','status') ORDER BY id DESC LIMIT 100").fetchall()
        notifications=[]
        for eid,at,data in reversed(rows):
            event=json.loads(data)
            if event.get('kind')=='question' or event.get('kind')=='status' and event.get('status') in TERMINAL:
                notifications.append({'id':eid,'at':at,'kind':event['kind'],'status':event.get('status','')})
        return {'can_shutdown':not manager.workers and not manager.domains and all(s in TERMINAL for s in statuses),'active':sum(s not in TERMINAL for s in statuses),'waiting':statuses.count('waiting'),'questions':len(manager.store.questions()),'notifications':notifications,'notification_enabled':settings(manager).get('native_notifications',False)}

def auto_backup(manager):
    while not manager.closing:
        try:
            history=settings(manager)
            if time.time()-history.get('last_auto_backup',0)>86400:
                result=backup(manager)
                automatic=history.get('automatic_backups',[])+[result['name']]
                settings(manager,{'last_auto_backup':time.time(),'automatic_backups':automatic[-7:]})
                for name in automatic[:-7]:
                    try: backup_path(manager,name).unlink()
                    except (OSError,ValueError): pass
        except ValueError: pass # running jobs: defer, never interrupt them for a backup
        except Exception as exc:
            manager.store.event(None,{'kind':'diagnostic','text':'자동 백업 실패: '+str(exc)[:300]})
        for _ in range(60):
            if manager.closing:return
            time.sleep(1)


# Storage scans never follow symlinks, including links to external project files.
def storage_files(folder):
    if folder.is_symlink(): return []
    if folder.is_file(): return [folder]
    if not folder.is_dir(): return []
    files=[]
    for parent, dirs, names in os.walk(folder, followlinks=False):
        dirs[:]=[d for d in dirs if not (Path(parent)/d).is_symlink()]
        files.extend(p for n in names if not (p:=Path(parent)/n).is_symlink() and p.is_file())
    return files

def storage(manager):
    with manager.cv:
        # ponytail: scan a personal archive on demand; cache totals if measured latency warrants it.
        files=storage_files(manager.data)
        sizes={p:p.stat().st_size for p in files}
        rows=[]; candidates=[]
        for j in sorted(manager.jobs.values(),key=lambda j:j['created'],reverse=True):
            folder=manager.data/'runs'/j['id']; owned=[p for p in files if p.is_relative_to(folder)]
            logs=[p for p in owned if p.name.endswith('.stderr.log')]
            rows.append({'id':j['id'],'title':j['title'],'bytes':sum(sizes[p] for p in owned),
                         'logs':sum(sizes[p] for p in logs),
                         'artifacts':sum(sizes[p] for p in owned if p.is_relative_to(folder/'artifacts'))})
            if logs and j['status'] in TERMINAL:
                candidates.append({'id':'logs:'+j['id'],'label':j['title']+' · 오류 출력 로그','bytes':sum(sizes[p] for p in logs)})
        for folder,pattern,prefix,label in [('backups','workbench-*.zip','backup:','백업'),('macos-build','before-native-*.app','build:','이전 앱 사본')]:
            parent=manager.data/folder
            history=[] if parent.is_symlink() else sorted((p for p in parent.glob(pattern) if not p.is_symlink() and (p.is_file() if folder=='backups' else p.is_dir())),reverse=True)
            for p in history[1:]:
                candidates.append({'id':prefix+p.name,'label':label+' · '+p.name,'bytes':sum(sizes[f] for f in files if f==p or f.is_relative_to(p))})
        try: idle(manager);busy=False
        except ValueError: busy=True
        return {'bytes':sum(sizes.values()),'jobs':rows,'backups':sum(n for p,n in sizes.items() if p.is_relative_to(manager.data/'backups')),
                'candidates':candidates,'busy':busy,'preserved':'결과·산출물·검토 기록·복구용 사본·작업 DB·설정과 최신 백업·최신 이전 앱 사본은 보존합니다. 외부 프로젝트 원본과 심볼릭 링크는 정리하지 않습니다.'}

def storage_preview(manager, selected):
    with manager.cv:
        if not isinstance(selected,list) or not 1<=len(selected)<=100 or any(not isinstance(s,str) for s in selected) or len(selected)!=len(set(selected)):
            raise ValueError('정리할 항목을 1~100개 선택하세요.')
        usage=storage(manager); known={c['id'] for c in usage['candidates']}
        if not set(selected)<=known: raise ValueError('정리 목록이 변경됐습니다. 저장 공간을 새로 확인하세요.')
        paths=[]
        for key in sorted(selected):
            kind,name=key.split(':',1)
            if kind=='logs': paths.extend(p for p in storage_files(manager.data/'runs'/name) if p.name.endswith('.stderr.log'))
            else: paths.append(manager.data/('backups' if kind=='backup' else 'macos-build')/name)
        rows=[]; stamps=[]
        for p in paths:
            if p.is_symlink() or not p.resolve().is_relative_to(manager.data.resolve()): raise ValueError('허용되지 않은 정리 경로입니다.')
            # Include directory entries too: replacement or newly added files invalidate the preview.
            children=storage_files(p)
            for f in [p,*sorted(f for f in children if f!=p)]:
                st=f.stat();stamps.append([str(f.relative_to(manager.data)),st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns])
            rows.append({'path':p.relative_to(manager.data).as_posix(),'bytes':sum(f.stat().st_size for f in children)})
        fingerprint=hashlib.sha256(json.dumps([sorted(selected),stamps],sort_keys=True).encode()).hexdigest()
        return {'selected':selected,'files':rows,'bytes':sum(r['bytes'] for r in rows),'fingerprint':fingerprint,'preserved':usage['preserved']}

def storage_cleanup(manager, selected, fingerprint):
    with manager.cv:
        idle(manager)
        plan=storage_preview(manager,selected)
        if not isinstance(fingerprint,str) or fingerprint!=plan['fingerprint']:
            raise ValueError('확인한 파일이 변경됐습니다. 정리 대상을 다시 확인하세요.')
        helpers=[Path.home()/'Applications/Claudex Workbench.app/Contents/MacOS/Workbench',Path('/Applications/Claudex Workbench.app/Contents/MacOS/Workbench')]
        helper=next((p for p in helpers if p.is_file()),None)
        if helper is None: raise ValueError('Mac 앱을 업데이트한 뒤 휴지통 정리를 사용하세요.')
        try:
            result=subprocess.run([str(helper),'--trash-items'],input=json.dumps([str(manager.data/r['path']) for r in plan['files']]),capture_output=True,text=True,timeout=30)
            answer=json.loads(result.stdout)
        except (OSError,ValueError,subprocess.TimeoutExpired) as exc:
            raise ValueError('휴지통 이동 결과를 확인하지 못했습니다. 저장 공간 목록을 새로 확인하세요.') from exc
        if not isinstance(answer,dict) or type(answer.get('moved')) is not int: raise ValueError('휴지통 이동 응답을 확인하지 못했습니다.')
        return {'moved':answer['moved'],'error':answer.get('error',''),'bytes':plan['bytes'] if answer['moved']==len(plan['files']) else None}
