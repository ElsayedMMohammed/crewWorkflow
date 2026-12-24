#!/usr/bin/env python3
"""Small, dependency-free task registry, PR review registry, agent launcher and safe Git commit helper."""
import argparse, datetime, hashlib, json, os, pathlib, re, signal, subprocess, sys
ROOT = pathlib.Path.cwd()
STATE = ROOT / '.workflow' / 'state.json'
CONFIG = ROOT / '.workflow' / 'config.json'
TASKS_DIRNAME = '.agent-tasks'
TASKS = ROOT / TASKS_DIRNAME
OLD_TASKS = ROOT / 'tasks'  # pre-V1.3 location; migrated by `init`
STATUSES = {'DRAFT','READY','IMPLEMENTING','VALIDATING','CAPTAIN_REVIEW','COMMITTING','COMPLETED','BLOCKED','CANCELLED'}
ALLOWED = {'DRAFT':{'READY','CANCELLED'}, 'READY':{'IMPLEMENTING','DRAFT','CANCELLED'}, 'IMPLEMENTING':{'VALIDATING','CAPTAIN_REVIEW','BLOCKED'}, 'VALIDATING':{'IMPLEMENTING','CAPTAIN_REVIEW','BLOCKED'}, 'CAPTAIN_REVIEW':{'IMPLEMENTING','COMMITTING','BLOCKED'}, 'COMMITTING':{'COMPLETED','BLOCKED'}, 'BLOCKED':{'IMPLEMENTING','VALIDATING','CAPTAIN_REVIEW','DRAFT','READY','CANCELLED'}, 'COMPLETED':set(), 'CANCELLED':set()}
WORKING = {'IMPLEMENTING','VALIDATING','CAPTAIN_REVIEW','COMMITTING'}  # statuses that hold the single active-task slot
REVIEW_STATUSES = {'REVIEWING','AWAITING_ANSWERS','DONE','CLOSED'}
VERDICTS = ('APPROVE','REQUEST_CHANGES','REJECT')
MAX_QUESTION_ROUNDS = 2
ROLES = ('captain','developer','tester','reviewer')
EFFORTS = ('low','medium','high','xhigh','max')
# None means: pass no flag and let Claude Code use its own default.
AGENT_DEFAULTS = {'captain':{'model':'sonnet','effort':'medium'}, 'developer':{'model':'opus','effort':'medium'},
                  'tester':{'model':'opus','effort':'high'}, 'reviewer':{'model':'opus','effort':'medium'}}
DEFAULT_MAX_PARALLEL = 3
# Git history belongs to the user alone: no assistant name, co-author trailer or "generated with" line.
AI_ATTRIBUTION = re.compile(r'claude|anthropic|co-authored-by|generated (with|by)|\bAI[- ](assistant|generated)|🤖', re.I)
NO_ATTRIBUTION_SETTINGS = json.dumps({'attribution':{'commit':'','pr':''}})  # stops Claude Code adding its own trailers
CAPTAIN_PROMPT = 'Read .workflow/captain.md and hc --skill. You are Captain for this project.'
def load_config():
    c = json.loads(CONFIG.read_text()) if CONFIG.exists() else {}
    c.setdefault('agents', {}); c.setdefault('max_parallel', DEFAULT_MAX_PARALLEL); c.setdefault('ctrl_z_guard', True)
    return c
def save_config(c):
    CONFIG.parent.mkdir(parents=True,exist_ok=True)
    tmp=CONFIG.with_suffix('.tmp'); tmp.write_text(json.dumps(c,indent=2)+'\n'); tmp.replace(CONFIG)
def load():
    s = json.loads(STATE.read_text()) if STATE.exists() else {'tasks':{},'active_task':None}
    s.setdefault('reviews', {})
    return s
def save(s):
    STATE.parent.mkdir(parents=True,exist_ok=True)
    tmp=STATE.with_suffix('.tmp'); tmp.write_text(json.dumps(s,indent=2)+'\n'); tmp.replace(STATE)
def task_entry(s, t):
    d = s['tasks'].get(t)
    if not d: sys.exit(f'Unknown task: {t}')
    return d
def slugify(title):
    slug = re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')
    return (slug[:60].rstrip('-') or 'untitled')
def worktree_dir(name):
    base = os.environ.get('WORKFLOW_WORKTREE_ROOT') or str(pathlib.Path.home()/'.cache'/'myagenticworkflow'/'worktrees')
    tag = hashlib.sha1(str(ROOT.resolve()).encode()).hexdigest()[:8]
    return pathlib.Path(base)/f'{ROOT.resolve().name}-{tag}'/name
def workspace_of(d): return d.get('workspace') or 'inplace'  # tasks from before V1.4 ran in the user's checkout
def task_worktree(d):
    """The task's live worktree, or None (in-place task, not started yet, or already cleaned up)."""
    wt = d.get('worktree')
    return pathlib.Path(wt) if wt and (pathlib.Path(wt)/'.git').exists() else None
def taskfile(t, state=None):
    state = state or load()
    main = main_taskfile(t, state); wt = task_worktree(state['tasks'].get(t, {}))
    copy = wt / TASKS_DIRNAME / main.name if wt and main.parent.name == TASKS_DIRNAME else None
    return copy if copy and copy.exists() else main  # a tracked spec travels with the task branch; a gitignored one stays put
def main_taskfile(t, state):
    entry = state['tasks'].get(t, {})
    recorded = entry.get('file')
    if recorded:
        path = ROOT / recorded
        if path.resolve().parent not in (TASKS.resolve(), OLD_TASKS.resolve()):
            sys.exit('Invalid task path in registry')
        if path.parent.resolve() == OLD_TASKS.resolve() and not path.exists() and (TASKS / path.name).exists():
            return TASKS / path.name  # moved but registry not yet updated
        return path
    for folder in (TASKS, OLD_TASKS):
        legacy = folder / (t + '.md')
        if legacy.exists(): return legacy
        matches = sorted(folder.glob(t + '-*.md'))
        if len(matches) == 1: return matches[0]
        if len(matches) > 1: sys.exit('Ambiguous task files: ' + t)
    return TASKS / (t + '.md')

def migrate_tasks_dir(s):
    """Move workflow task documents from the old `tasks/` folder into `.agent-tasks/`.
    Only registry-recorded files and `task-NNN*.md` files move; anything else in `tasks/` is left alone."""
    if not OLD_TASKS.is_dir(): return []
    recorded = {pathlib.Path(d['file']).name for d in s['tasks'].values() if d.get('file','').startswith('tasks/')}
    moved = []
    for f in sorted(OLD_TASKS.iterdir()):
        if f.is_file() and (f.name in recorded or re.fullmatch(r'task-\d+(-.*)?\.md', f.name)):
            dest = TASKS / f.name
            if dest.exists(): sys.exit(f'Cannot migrate {f}: {dest} already exists')
            TASKS.mkdir(exist_ok=True); f.rename(dest); moved.append(f.name)
    for d in s['tasks'].values():
        if d.get('file','').startswith('tasks/') and (TASKS / pathlib.Path(d['file']).name).exists():
            d['file'] = f'{TASKS_DIRNAME}/{pathlib.Path(d["file"]).name}'
    if not any(OLD_TASKS.iterdir()): OLD_TASKS.rmdir()
    return moved

def init(args):
    TASKS.mkdir(exist_ok=True); STATE.parent.mkdir(exist_ok=True); s=load()
    moved = migrate_tasks_dir(s); save(s)
    if moved: print(f'Migrated {len(moved)} task file(s) from tasks/ to {TASKS_DIRNAME}/ (not staged; commit the move yourself): ' + ', '.join(moved))
    print('Initialized workflow registry')
def new(args):
    s=load(); n=max([int(k.split('-')[1]) for k in s['tasks'] if re.fullmatch(r'task-\d+',k)] or [0])+1
    t=f'task-{n:03d}'; filename=f'{t}-{slugify(args.title)}.md'; s['tasks'][t]={'file':f'{TASKS_DIRNAME}/{filename}','mode':None,'workspace':None,'title':args.title,'status':'DRAFT','dependencies':[],'related':[],'attempts':{'developer':0,'tester':0},'validation_round':0,'sessions':{},'events':[]}
    TASKS.mkdir(exist_ok=True); template=(ROOT/'.workflow'/'task-template.md').read_text()
    main_taskfile(t,s).write_text(template.replace('{{TASK_ID}}',t).replace('{{TITLE}}',args.title).replace('{{DATE}}',datetime.date.today().isoformat()))
    save(s); print(t)
FINISHED = {'COMPLETED','CANCELLED'}
def status(args):
    """Compact by design: Captain reads this instead of state.json, which grows with every task."""
    s=load()
    if args.task:
        d=dict(task_entry(s,args.task)); ev=d.get('events',[])
        if not args.events and len(ev)>5: d['events']=ev[-5:]; d['earlier_events']=len(ev)-5  # full history: --events
        print(json.dumps(d,indent=2)); return
    tasks=s['tasks']; counts={}
    for v in tasks.values(): counts[v['status']]=counts.get(v['status'],0)+1
    brief=lambda k,v: {'title':v.get('title',''),'status':v['status'],'mode':v.get('mode'),'workspace':v.get('workspace'),**({'branch':v['branch']} if v.get('workspace')=='worktree' and v.get('branch') else {})}
    out={'active_task':s['active_task'],'counts':counts,
         'tasks':{k:(brief(k,v) if not args.all else {'title':v.get('title',''),'status':v['status']}) for k,v in tasks.items() if args.all or v['status'] not in FINISHED},
         'reviews':{k:{'status':v['status'],'verdict':v.get('verdict')} for k,v in s['reviews'].items() if args.all or v['status']!='CLOSED'}}
    if not args.all: out['note']='open tasks only; --all lists finished ones too'
    print(json.dumps(out,indent=2))
# ---------------------------------------------------------------- task summaries and lessons
LESSON_HEADINGS = ('Summary and lessons','Lessons and follow-ups')  # current template, pre-V1.5 template
def lessons_section(text):
    """The task document's summary-and-lessons section, or None. Ends at the next heading of the same or a higher level."""
    for title in LESSON_HEADINGS:
        m = re.search(r'^(#{2,4})[ \t]+'+re.escape(title)+r'[^\n]*\n', text, re.M)
        if not m: continue
        nxt = re.search(r'^#{1,%d}[ \t]' % len(m.group(1)), text[m.end():], re.M)
        return title, text[m.end(): m.end()+nxt.start() if nxt else len(text)].strip()
    return None
def lessons_missing(body):
    """Names of the summary fields that are still empty or placeholders."""
    missing=[]
    for field in ('Outcome','Dead ends','Limitations','Lessons'):
        m = re.search(r'^[-*][ \t]*\**'+field+r'[^:\n]*:\**[ \t]*(.*(?:\n(?![-*][ \t]*\**[A-Z][^:\n]*:).*)*)', body, re.M)
        value = (m.group(1) if m else '').strip()
        if not value or re.match(r'(pending|tbd)\b', value, re.I): missing.append(field)  # template placeholder still there
    return missing
def lessons(args):
    """Search earlier tasks' summaries so a new task can start from what was already learned."""
    s=load(); words=[w.lower() for w in args.keywords]; found=[]
    for t,d in s['tasks'].items():
        f=taskfile(t,s)
        if not f.exists(): continue
        sec=lessons_section(f.read_text(errors='replace'))
        if not sec or not sec[1] or re.match(r'(pending|tbd)\b', sec[1], re.I): continue
        if sec[0]==LESSON_HEADINGS[0] and 'Outcome' in lessons_missing(sec[1]): continue  # not written yet
        hay=(d.get('title','')+'\n'+sec[1]).lower(); hits=sum(hay.count(w) for w in words)
        if words and not hits: continue
        found.append((hits,t,d,f,sec[1]))
    found.sort(key=lambda x:(-x[0],x[1]) if words else (x[1],))
    if not found: print('No task summaries'+(' match: '+' '.join(args.keywords) if words else ' yet')); return
    if not words or args.list:  # one line per task keeps the overview small; pass keywords to read the full text
        for hits,t,d,f,body in found:
            m=re.search(r'^[-*][ \t]*\**Outcome[^:\n]*:\**[ \t]*(.+)', body, re.M); line=(m.group(1) if m else body.splitlines()[0]).strip()
            print(f"{t} [{d['status']}] {d.get('title','')}: {line[:200]}")
        return
    for hits,t,d,f,body in found[:args.limit]:
        print(f"## {t} — {d.get('title','')} [{d['status']}]\n{f}\n{body}\n")
    if len(found)>args.limit: print(f'({len(found)-args.limit} more match; raise --limit or use --list)')
# ---------------------------------------------------------------- scratch size and cleanup
def tree_size(p):
    total=0
    for root,dirs,files in os.walk(p):
        for f in files:
            try: total+=os.lstat(os.path.join(root,f)).st_size
            except OSError: pass
    return total
def human(n):
    for unit in ('B','KB','MB','GB'):
        if n<1024 or unit=='GB': return f'{n:.0f} {unit}' if unit=='B' else f'{n:.1f} {unit}'
        n/=1024
def is_report(p): return p.is_file() and p.suffix.lower()=='.md'
def run_status(s, name):
    if name in s['tasks']: return s['tasks'][name]['status']
    if name in s['reviews']: return 'review '+s['reviews'][name]['status']
    return 'unknown'
def runs(args):
    """Disk use of each scratch directory, largest first."""
    s=load(); base=ROOT/'.workflow'/'runs'; rows=[]
    for d in (sorted(base.iterdir()) if base.is_dir() else []):
        if not d.is_dir(): continue
        total=tree_size(d); reports=sum(f.stat().st_size for f in d.iterdir() if is_report(f)); rows.append((total,d.name,reports))
    rows.sort(reverse=True); grand=sum(r[0] for r in rows)
    print(f'{human(grand)} in {len(rows)} scratch directories under .workflow/runs/')
    for total,name,reports in rows[:None if args.all else 15]:
        print(f'{human(total):>10}  {name:<12} {run_status(s,name):<16} reports {human(reports)}, other data {human(total-reports)}')
    if not args.all and len(rows)>15: print(f'... {len(rows)-15} smaller ones (--all)')
def runs_clean(args):
    """Delete scratch of finished tasks. Dry run unless --yes. --data-only keeps the top-level .md reports."""
    import shutil
    s=load(); base=ROOT/'.workflow'/'runs'
    if bool(args.names)==bool(args.finished): sys.exit('Name tasks/reviews to clean, or pass --finished for every COMPLETED/CANCELLED task and CLOSED review')
    names=args.names or [d.name for d in sorted(base.iterdir()) if d.is_dir() and run_status(s,d.name) in ('COMPLETED','CANCELLED','review CLOSED')] if base.is_dir() else []
    freed=0
    for name in names:
        d=base/name; st=run_status(s,name)
        if '/' in name or name in ('.','..') or not d.is_dir(): sys.exit(f'No scratch directory: {name}')
        if st not in ('COMPLETED','CANCELLED','review CLOSED') and not args.force: sys.exit(f'{name} is {st}; only finished work is cleaned (pass --force to override)')
        targets=[p for p in d.iterdir() if not (args.data_only and is_report(p))] if args.data_only else [d]
        size=sum(tree_size(p) if p.is_dir() and not p.is_symlink() else p.lstat().st_size for p in targets); freed+=size
        print(f"{'delete' if args.yes else 'would delete'} {human(size):>10}  {name}"+(' (data only, reports kept)' if args.data_only else ''))
        if args.yes:
            for p in targets:
                if p.is_dir() and not p.is_symlink(): shutil.rmtree(p)
                else: p.unlink()
    print(f"{'Freed' if args.yes else 'Would free'} {human(freed)}"+('' if args.yes else '. Nothing was deleted; add --yes to delete.'))
def transition(args):
    s=load(); t=args.task; d=task_entry(s,t)
    old=d['status']; new=args.to
    if new not in ALLOWED[old]: sys.exit(f'Invalid transition: {old} -> {new}')
    starting = new=='IMPLEMENTING' and old=='READY'; inplace = workspace_of(d)=='inplace'
    if starting and not args.approved: sys.exit('Requires --approved: user approved specification')
    if starting and d.get('mode') not in ('light','full'): sys.exit('Select approved mode first: workflow.py mode TASK light|full')
    if starting and d.get('workspace') not in ('inplace','worktree'): sys.exit('Select approved workspace first: workflow.py workspace TASK inplace|worktree')
    if new in WORKING and inplace and s['active_task'] not in (None,t): sys.exit(f"Another in-place task is active ({s['active_task']}); only worktree tasks can run in parallel")
    if new=='COMMITTING' and not args.captain_approved: sys.exit('Requires --captain-approved: Captain reviewed implementation')
    if new=='CAPTAIN_REVIEW' and old=='IMPLEMENTING' and d.get('mode')!='light': sys.exit('Only light mode can skip independent validation')
    if new=='CANCELLED' and not args.note: sys.exit('Requires --note: reason for cancelling')
    if new=='COMPLETED':
        doc=taskfile(t,s); sec=lessons_section(doc.read_text(errors='replace')) if doc.exists() else None
        gaps=lessons_missing(sec[1]) if sec and sec[0]==LESSON_HEADINGS[0] else []  # documents from older templates are exempt
        if gaps: sys.exit(f"Fill in 'Summary and lessons' in {doc} first (still empty: {', '.join(gaps)}). Write 'None' where there is nothing to report.")
    if starting and not inplace:
        limit = load_config()['max_parallel']; running = [k for k,v in s['tasks'].items() if k!=t and v.get('workspace')=='worktree' and v['status'] in WORKING|{'BLOCKED'}]
        if len(running) >= limit: sys.exit(f"Parallel limit reached ({limit}): {', '.join(running)} (change with workflow.py parallel N)")
        ensure_task_worktree(s, t, d)
    if new in WORKING and inplace: s['active_task']=t
    elif new!='BLOCKED' and s['active_task']==t: s['active_task']=None  # completed, cancelled or back to planning
    d['status']=new; d['events'].append({'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'from':old,'to':new,'note':args.note or ''})
    save(s); print(f'{t}: {old} -> {new}')
    if starting and not inplace: print(json.dumps({k:d[k] for k in ('branch','base','worktree')},indent=2))
def mode(args):
    s=load(); d=task_entry(s,args.task)
    if d['status'] not in ('DRAFT','READY'): sys.exit('Cannot change mode after implementation begins')
    d['mode']=args.mode
    save(s); print(f'{args.task}: mode={args.mode} (user must approve in task spec)')
def workspace(args):
    s=load(); d=task_entry(s,args.task)
    if d['status'] not in ('DRAFT','READY'): sys.exit('Cannot change workspace after implementation begins')
    if args.workspace=='inplace' and (args.base or args.branch): sys.exit('--base and --branch only apply to worktree tasks')
    if args.workspace=='inplace' and task_worktree(d): sys.exit(f'{args.task} already has a worktree; run task-cleanup first')
    d['workspace']=args.workspace
    if args.workspace=='worktree':
        d['branch']=args.branch or d.get('branch') or f"task/{args.task.split('-')[1]}-{slugify(d.get('title',''))[:40].rstrip('-')}"
        d['base']=args.base or d.get('base') or 'HEAD'
        run(['git','check-ref-format','--branch',d['branch']])
    save(s); print(f'{args.task}: workspace={args.workspace}'+(f" branch={d['branch']} base={d['base']}" if args.workspace=='worktree' else '')+' (user must approve in task spec)')
def ensure_task_worktree(s, t, d):
    """Create (or reuse) the task's branch and worktree outside the repository and move the task document onto it."""
    wt = worktree_dir(t); branch = d['branch']; git('worktree','prune')
    if not (wt/'.git').exists():
        wt.parent.mkdir(parents=True,exist_ok=True)
        exists = subprocess.run(['git','rev-parse','--verify','--quiet',f'refs/heads/{branch}'],capture_output=True).returncode==0
        if exists: git('worktree','add',str(wt),branch)  # restarted task: keep its earlier commits
        else: git('worktree','add','-b',branch,str(wt),d.get('base') or 'HEAD')
    main = main_taskfile(t, s); d['worktree'] = str(wt); rel = f'{TASKS_DIRNAME}/{main.name}'
    # By default `.agent-tasks/` is gitignored and the document simply stays in the main repository.
    if main.exists() and main.parent.name == TASKS_DIRNAME and not ignored(rel):
        copy = wt/TASKS_DIRNAME/main.name
        if not copy.exists() or copy.read_bytes() != main.read_bytes():
            copy.parent.mkdir(exist_ok=True); copy.write_bytes(main.read_bytes())
        tracked = subprocess.run(['git','ls-files','--error-unmatch','--',rel],capture_output=True).returncode==0
        if tracked: git('checkout','--',rel)  # any uncommitted edits now live in the worktree copy
        else: main.unlink()
def ignored(path, cwd=None): return subprocess.run(['git','check-ignore','-q','--',str(path)],capture_output=True,cwd=cwd).returncode==0
def task_cleanup(args):
    s=load(); d=task_entry(s,args.task); wt=task_worktree(d)
    if d['status'] not in ('COMPLETED','CANCELLED','DRAFT','READY'): sys.exit(f"{args.task} is {d['status']}; finish, block-and-cancel or send it back to planning first")
    if not wt: sys.exit(f'{args.task} has no worktree')
    if not args.force and git('status','--porcelain',cwd=wt): sys.exit(f'Worktree has uncommitted changes: {wt} (commit or save them, or pass --force to discard)')
    main = main_taskfile(args.task,s); doc = wt/TASKS_DIRNAME/main.name
    if d['status']!='COMPLETED' and doc.exists() and not main.exists(): main.parent.mkdir(exist_ok=True); main.write_bytes(doc.read_bytes())  # keep the spec of an unfinished task
    git('worktree','remove','--force',str(wt)); git('worktree','prune'); d['worktree']=None
    save(s); print(f"{args.task}: worktree removed; branch {d.get('branch')} kept")
def parallel(args):
    c=load_config()
    if args.n is not None:
        if args.n < 1: sys.exit('Limit must be at least 1')
        c['max_parallel']=args.n; save_config(c)
    print(f"max parallel worktree tasks: {c['max_parallel']}")
def path(args):
    s=load(); task_entry(s,args.task)
    print(taskfile(args.task,s))
def scratch(args):
    s=load(); task_entry(s,args.task)
    d=ROOT/'.workflow'/'runs'/args.task
    d.mkdir(parents=True,exist_ok=True)
    print(d.resolve())
def attempt(args):
    s=load(); d=task_entry(s,args.task); n=d['attempts'][args.role]+1
    if n>3: sys.exit('Recovery exhausted: BLOCK and escalate to user; do not retry')
    d['attempts'][args.role]=n; save(s)
    print(f'{args.role} recovery attempt {n}/3')
def recovered(args):
    s=load(); task_entry(s,args.task)['attempts'][args.role]=0; save(s); print('Recovery counter reset after verified useful progress')
def session(args):
    s=load(); task_entry(s,args.task)['sessions'][args.role]=args.terminal; save(s); print('Session recorded')
def event(args):
    s=load(); d=task_entry(s,args.task); eid=args.id
    if any(x.get('id')==eid for x in d['events']): print('Duplicate event ignored'); return
    d['events'].append({'id':eid,'type':args.type,'from':args.sender,'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'artifact':args.artifact}); save(s); print('Event recorded')
def commit(args):
    s=load(); d=task_entry(s,args.task)
    if d['status']!='COMMITTING': sys.exit('Task must be COMMITTING')
    if not args.files: sys.exit('Explicit task-related paths required')
    cwd = task_worktree(d) if d.get('workspace')=='worktree' else None
    if d.get('workspace')=='worktree' and not cwd: sys.exit('Task worktree is missing')
    # Identity comes from the user's git config only, never from the agent's environment.
    env = {k:v for k,v in os.environ.items() if k not in ('GIT_AUTHOR_NAME','GIT_AUTHOR_EMAIL','GIT_COMMITTER_NAME','GIT_COMMITTER_EMAIL')}
    def git(*a): return subprocess.run(['git',*a],text=True,capture_output=True,check=True,cwd=cwd,env=env).stdout.strip()
    hit = AI_ATTRIBUTION.search(args.message+'\n'+args.body)
    if hit: sys.exit(f'Commit message must not mention an AI assistant or add co-authors (found {hit.group(0)!r}); the commit is attributed to the user only')
    try:
        git('rev-parse','--show-toplevel'); name=git('config','user.name'); email=git('config','user.email')
        if not name or not email: sys.exit('Configure your own git user.name and user.email first')
        if AI_ATTRIBUTION.search(name+' '+email): sys.exit(f'git user.name/user.email ({name} <{email}>) is not the user\'s own identity; fix the git config first')
        staged=git('diff','--cached','--name-only')
        if staged: sys.exit('Index already contains staged changes; unstage or handle manually')
        skipped=[f for f in args.files if ignored(f,cwd)]; files=[f for f in args.files if f not in skipped]
        if skipped: print('Not committed (gitignored): '+', '.join(skipped))
        if not files: sys.exit('Nothing to commit: every given path is gitignored')
        git('add','--',*files)
        staged=git('diff','--cached','--name-only')
        if not staged: sys.exit('No staged changes')
        git('commit','-m',args.message,'-m',args.body)
        print(git('rev-parse','HEAD'))
        if cwd: print(f"Committed on branch {d['branch']} in {cwd}; not merged into your checkout")
    except subprocess.CalledProcessError as exc:
        sys.exit(f'Git failed: {exc.stderr.strip()}')
# ---------------------------------------------------------------- PR reviews
def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def gh_bin(): return os.environ.get('WORKFLOW_GH','gh')
def run(cmd, cwd=None):
    try:
        return subprocess.run(cmd,cwd=cwd,text=True,capture_output=True,check=True).stdout.strip()
    except FileNotFoundError:
        sys.exit(f'Command not found: {cmd[0]}')
    except subprocess.CalledProcessError as exc:
        sys.exit(f'{" ".join(cmd[:3])} failed: {exc.stderr.strip()}')
def gh_json(*a): return json.loads(run([gh_bin(),*a]) or 'null')
def git(*a, cwd=None): return run(['git',*a],cwd=cwd)
def parse_pr(value):
    m = re.fullmatch(r'(?:#|pr-|PR-)?(\d+)', value.strip()) or re.search(r'/pull/(\d+)', value)
    if not m: sys.exit(f'Not a PR number: {value!r} (use 12, #12, pr-12 or a PR URL)')
    return int(m.group(1))
def worktree_path(n): return worktree_dir(f'pr-{n}')
def review_entry(s, n):
    r = s['reviews'].get(f'pr-{n}')
    if not r: sys.exit(f'Unknown review: pr-{n} (run review-start first)')
    return r
def log(r, event, note=''): r['events'].append({'at':now(),'event':event,'note':note})

def categorize(prs, login, requested_numbers=(), reviewed_numbers=()):
    """Split PRs into those involving the user's review (requested directly, via a team, or already reviewed) and others."""
    me = (login or '').lower(); via_search = set(requested_numbers); reviewed_set = set(reviewed_numbers); mine, others = [], []
    for pr in prs:
        assignees = [a.get('login','') for a in pr.get('assignees') or []]
        direct = me in [x.get('login','').lower() for x in pr.get('reviewRequests') or [] if x.get('login')]
        requested = direct or pr['number'] in via_search
        reviewed = pr['number'] in reviewed_set
        body = re.sub(r'<!--.*?-->', '', pr.get('body') or '', flags=re.S)
        body = ' '.join(body.split())
        item = {'number':pr['number'],'title':pr.get('title',''),'url':pr.get('url',''),
                'author':(pr.get('author') or {}).get('login',''),'assignees':assignees,
                'draft':bool(pr.get('isDraft')),'review_requested_from_me':requested,
                'requested_via_team':requested and not direct,
                'reviewed_by_me':reviewed,
                'assigned_to_me':me in [a.lower() for a in assignees],
                'authored_by_me':(pr.get('author') or {}).get('login','').lower()==me,
                'base':pr.get('baseRefName',''),'head':pr.get('headRefName',''),
                'body_excerpt':body[:400]+('...' if len(body)>400 else '')}
        (mine if requested or reviewed else others).append(item)
    return {'login':login,'my_reviews':mine,'others':others}
def prs(args):
    login = run([gh_bin(),'api','user','--jq','.login'])
    data = gh_json('pr','list','--state','open','--limit',str(args.limit),'--json',
                   'number,title,body,url,author,assignees,isDraft,reviewRequests,baseRefName,headRefName')
    # GitHub search also covers review requests made to teams the user belongs to.
    search = lambda q: [x['number'] for x in gh_json('pr','list','--state','open','--limit',str(args.limit),'--search',q,'--json','number') or []]
    out = categorize(data or [], login, search('review-requested:@me'), search('reviewed-by:@me'))
    if args.json: print(json.dumps(out,indent=2)); return
    for label, key in ((f'Your reviews (@{login}, requested or already reviewed)','my_reviews'),('Other open PRs','others')):
        print(f'## {label}: {len(out[key])}')
        for p in out[key]:
            status = 'review requested' if p['review_requested_from_me'] else ''
            if p['reviewed_by_me']: status = 'reviewed, re-requested' if status else 'already reviewed'
            tags = [t for t,on in ((status,bool(status)),('draft',p['draft']),('via team',p['requested_via_team']),('assigned to you',p['assigned_to_me']),('authored by you',p['authored_by_me'])) if on]
            print(f"#{p['number']} {p['title']}  [by @{p['author']}{'; ' + ', '.join(tags) if tags else ''}]")
            print(f"    {p['body_excerpt'] or '(no description)'}")
        print()

def review_start(args):
    n = parse_pr(args.pr); key = f'pr-{n}'
    meta = gh_json('pr','view',str(n),'--json','number,title,url,author,state,isDraft,baseRefName,headRefName,headRefOid,isCrossRepository')
    if meta.get('state','OPEN') != 'OPEN' and not args.force:
        sys.exit(f"PR #{n} is {meta.get('state')}; pass --force to review anyway")
    s = load(); r = s['reviews'].get(key)
    if r and r['status'] in ('REVIEWING','AWAITING_ANSWERS') and not args.force:
        sys.exit(f'Review {key} is already {r["status"]}; pass --force to restart it')
    head_ref, base_ref = f'refs/workflow/pr/{n}/head', f'refs/workflow/pr/{n}/base'
    git('fetch','--no-tags',args.remote,f'+refs/pull/{n}/head:{head_ref}',f"+refs/heads/{meta['baseRefName']}:{base_ref}")
    head_sha = git('rev-parse',head_ref)
    wt = worktree_path(n); git('worktree','prune')
    if (wt/'.git').exists():
        git('checkout','--detach','--force',head_ref,cwd=wt); git('clean','-fd',cwd=wt)
    else:
        wt.parent.mkdir(parents=True,exist_ok=True); git('worktree','add','--detach',str(wt),head_ref)
    scratch = ROOT/'.workflow'/'runs'/key; scratch.mkdir(parents=True,exist_ok=True)
    rnd = (r or {}).get('round',0)+1
    r = r or {'pr':n,'events':[],'session':None}
    r.update({'title':meta.get('title',''),'url':meta.get('url',''),'author':(meta.get('author') or {}).get('login',''),
              'base':meta['baseRefName'],'head':meta.get('headRefName',''),'head_sha':head_sha,'base_ref':base_ref,'head_ref':head_ref,
              'worktree':str(wt),'scratch':str(scratch.resolve()),'report':str((scratch/f'review-r{rnd}.md').resolve()),
              'questions':str((scratch/f'questions-r{rnd}.md').resolve()),'status':'REVIEWING','verdict':None,'question_rounds':0,'round':rnd})
    log(r,'START',f'round {rnd} at {head_sha[:12]}')
    s['reviews'][key] = r; save(s)
    print(json.dumps({k:r[k] for k in ('pr','title','url','author','base','head','head_sha','base_ref','head_ref','worktree','scratch','report','questions','round')},indent=2))
def review_questions(args):
    s = load(); n = parse_pr(args.pr); r = review_entry(s,n)
    if r['status'] != 'REVIEWING': sys.exit(f"Review pr-{n} is {r['status']}, not REVIEWING")
    if r['question_rounds'] >= MAX_QUESTION_ROUNDS:
        sys.exit('Question budget exhausted: tell Reviewer to proceed with explicitly stated assumptions')
    r['question_rounds'] += 1; r['status'] = 'AWAITING_ANSWERS'; log(r,'QUESTIONS',f"round {r['question_rounds']}/{MAX_QUESTION_ROUNDS}")
    save(s); print(f"pr-{n}: questions round {r['question_rounds']}/{MAX_QUESTION_ROUNDS}")
def review_answered(args):
    s = load(); n = parse_pr(args.pr); r = review_entry(s,n)
    if r['status'] != 'AWAITING_ANSWERS': sys.exit(f"Review pr-{n} is {r['status']}, not AWAITING_ANSWERS")
    r['status'] = 'REVIEWING'; log(r,'ANSWERED',args.note or ''); save(s); print(f'pr-{n}: answers relayed, REVIEWING')
def review_verdict(args):
    s = load(); n = parse_pr(args.pr); r = review_entry(s,n)
    if r['status'] not in ('REVIEWING','DONE'): sys.exit(f"Review pr-{n} is {r['status']}; cannot record a verdict")
    r['status'] = 'DONE'; r['verdict'] = args.verdict; log(r,'VERDICT',args.verdict+(f': {args.note}' if args.note else ''))
    save(s); print(f'pr-{n}: {args.verdict}')
def review_session(args):
    s = load(); r = review_entry(s,parse_pr(args.pr)); r['session'] = args.terminal; save(s); print('Session recorded')
def review_status(args):
    s = load()
    if args.pr: print(json.dumps(review_entry(s,parse_pr(args.pr)),indent=2)); return
    print(json.dumps({k:{'title':v.get('title'),'status':v['status'],'verdict':v.get('verdict'),'round':v.get('round')} for k,v in s['reviews'].items()},indent=2))
def review_cleanup(args):
    s = load(); n = parse_pr(args.pr); r = review_entry(s,n)
    wt = pathlib.Path(r['worktree'])
    if wt.exists(): git('worktree','remove','--force',str(wt))
    git('worktree','prune')
    for ref in (r['head_ref'],r['base_ref']):
        subprocess.run(['git','update-ref','-d',ref],capture_output=True)
    r['status'] = 'CLOSED'; log(r,'CLEANUP','worktree and refs removed; scratch reports kept' if not args.purge else 'worktree, refs and scratch removed')
    if args.purge:
        import shutil; shutil.rmtree(r['scratch'],ignore_errors=True)
    save(s); print(f'pr-{n}: cleaned up')
# ---------------------------------------------------------------- agents: model, effort, launch, Ctrl+Z guard
def agent_settings(role, entry=None):
    out = dict(AGENT_DEFAULTS[role]); out.update(load_config()['agents'].get(role, {}))
    if entry: out.update((entry.get('agents') or {}).get(role, {}))
    return out
def agents(args):
    s=load(); d=task_entry(s,args.task) if args.task else None
    print(json.dumps({r:agent_settings(r, d if r in ('developer','tester') else None) for r in ROLES},indent=2))
def agent_set(args):
    if args.task and args.role in ('captain','reviewer'): sys.exit('Per-task settings apply to developer and tester only')
    if not args.reset and args.model is None and args.effort is None: sys.exit('Give --model and/or --effort, or --reset')
    s=load(); c=load_config()
    store = task_entry(s,args.task).setdefault('agents',{}) if args.task else c['agents']
    if args.reset: store.pop(args.role,None)
    else:
        e = store.setdefault(args.role,{})
        if args.model is not None: e['model'] = None if args.model=='default' else args.model
        if args.effort is not None: e['effort'] = None if args.effort=='default' else args.effort
    save(s) if args.task else save_config(c)
    eff = agent_settings(args.role, s['tasks'][args.task] if args.task else None)
    print(f"{args.role}{' for '+args.task if args.task else ''}: model={eff['model'] or 'Claude Code default'} effort={eff['effort'] or 'Claude Code default'}")
def agent_name(prefix, title):
    """`dev-078.updating-warmup`: the ID plus a hint of the title. hc allows 1-32 of a-z 0-9 - _ . only."""
    words = [w for w in slugify(title or '').split('-') if w and w != 'untitled']; name = prefix
    for i, w in enumerate(words):
        nxt = name + ('.' if i == 0 else '-') + w
        if len(nxt) > 32: break
        name = nxt
    return name[:32]
def launch(args):
    s=load(); role=args.role; d=r=None
    if role=='captain':
        if args.task or args.pr: sys.exit('captain takes no --task/--pr')
        name, cwd, prompt = 'captain', ROOT.resolve(), args.prompt or CAPTAIN_PROMPT
    elif role=='reviewer':
        if not args.pr: sys.exit('reviewer needs --pr N')
        n=parse_pr(args.pr); r=review_entry(s,n); name, cwd, prompt = agent_name(f'rev-pr-{n}', r.get('title')), pathlib.Path(r['worktree']), args.prompt
    else:
        if not args.task: sys.exit(f'{role} needs --task task-NNN')
        d=task_entry(s,args.task); wt=task_worktree(d)
        if d.get('workspace')=='worktree' and not wt: sys.exit('Task worktree is missing; it is created by transition READY -> IMPLEMENTING')
        name = agent_name(('dev-' if role=='developer' else 'test-')+args.task.split('-',1)[1], d.get('title')); cwd = wt or ROOT.resolve(); prompt = args.prompt
    if not prompt: sys.exit('Assignment required: --prompt')
    name = args.name or name; cfg = load_config(); eff = agent_settings(role, d)
    cmd = [os.environ.get('WORKFLOW_HC','hc'),'run','--bg','--name',name,'--cwd',str(cwd)]
    if cfg['ctrl_z_guard'] and not args.no_guard: cmd += ['python3',str(pathlib.Path(__file__).resolve()),'guard']
    cmd += ['claude','--settings',NO_ATTRIBUTION_SETTINGS]
    if eff['model']: cmd += ['--model',eff['model']]
    if eff['effort']: cmd += ['--effort',eff['effort']]
    cmd.append(prompt)  # prompt stays before --add-dir: that flag is variadic and would swallow it
    if pathlib.Path(cwd).resolve() != ROOT.resolve(): cmd += ['--add-dir',str(ROOT.resolve())]
    if args.print:
        import shlex; print(' '.join(shlex.quote(x) for x in cmd)); return
    out = run(cmd); print(out)
    try: address = json.loads(out.splitlines()[-1]).get('address')
    except (ValueError, IndexError, AttributeError): address = None
    if address and d is not None: d['sessions'][role]=address; save(s)
    if address and r is not None: r['session']=address; save(s)
def guard(argv):
    """Run an agent so that an accidental Ctrl+Z cannot leave it suspended.
    Agents started by `hc run` have no shell to `fg` them from, so one Ctrl+Z would freeze the agent for good.
    The guard runs the agent in its own foreground process group and continues it as soon as it stops."""
    if not argv: sys.exit('Usage: workflow.py guard COMMAND [ARGS...]')
    signal.signal(signal.SIGTTOU, signal.SIG_IGN)
    pid = os.fork()
    if pid == 0:
        try:
            os.setpgid(0, 0)
            try: os.tcsetpgrp(0, os.getpgrp())
            except OSError: pass  # no terminal
            signal.signal(signal.SIGTTOU, signal.SIG_DFL)
            os.execvp(argv[0], argv)
        except OSError as exc:
            sys.stderr.write(f'Cannot run {argv[0]}: {exc}\n'); os._exit(127)
    try: os.setpgid(pid, pid)
    except OSError: pass
    def forward(sig, frame):
        try: os.kill(pid, sig)
        except ProcessLookupError: pass
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT): signal.signal(sig, forward)
    while True:
        try: _, st = os.waitpid(pid, os.WUNTRACED)
        except InterruptedError: continue
        if os.WIFSTOPPED(st):
            try: os.tcsetpgrp(0, pid)
            except OSError: pass
            os.killpg(pid, signal.SIGCONT); continue
        sys.exit(os.WEXITSTATUS(st) if os.WIFEXITED(st) else 128 + os.WTERMSIG(st))
def main():
    if sys.argv[1:2] == ['guard']: guard(sys.argv[2:])
    p=argparse.ArgumentParser(); sub=p.add_subparsers(dest='cmd',required=True)
    sub.add_parser('init').set_defaults(fn=init)
    a=sub.add_parser('new'); a.add_argument('title'); a.set_defaults(fn=new)
    a=sub.add_parser('status',help='compact overview of open tasks, or one task'); a.add_argument('task',nargs='?'); a.add_argument('--all',action='store_true',help='include finished tasks and closed reviews'); a.add_argument('--events',action='store_true',help='full event history of the task'); a.set_defaults(fn=status)
    a=sub.add_parser('lessons',help='summaries and lessons of earlier tasks; keywords print the full text of the best matches'); a.add_argument('keywords',nargs='*'); a.add_argument('--list',action='store_true',help='one line per match'); a.add_argument('--limit',type=int,default=5); a.set_defaults(fn=lessons)
    a=sub.add_parser('runs',help='disk use of scratch directories'); a.add_argument('--all',action='store_true'); a.set_defaults(fn=runs)
    a=sub.add_parser('runs-clean',help='delete scratch of finished tasks (dry run unless --yes)'); a.add_argument('names',nargs='*'); a.add_argument('--finished',action='store_true',help='every COMPLETED/CANCELLED task and CLOSED review'); a.add_argument('--data-only',action='store_true',help='keep the top-level .md reports'); a.add_argument('--force',action='store_true',help='allow unfinished tasks'); a.add_argument('--yes',action='store_true',help='really delete'); a.set_defaults(fn=runs_clean)
    a=sub.add_parser('transition'); a.add_argument('task'); a.add_argument('to',choices=sorted(STATUSES)); a.add_argument('--approved',action='store_true'); a.add_argument('--captain-approved',action='store_true'); a.add_argument('--note'); a.set_defaults(fn=transition)
    a=sub.add_parser('mode'); a.add_argument('task'); a.add_argument('mode',choices=['light','full']); a.set_defaults(fn=mode)
    a=sub.add_parser('workspace',help='where the task runs: in the user checkout (one at a time) or in its own worktree and branch (parallel)'); a.add_argument('task'); a.add_argument('workspace',choices=['inplace','worktree']); a.add_argument('--base',help='ref the task branch starts from (default HEAD when implementation starts)'); a.add_argument('--branch',help='task branch name (default task/NNN-slug)'); a.set_defaults(fn=workspace)
    a=sub.add_parser('task-cleanup',help='remove a finished task worktree; the branch is kept'); a.add_argument('task'); a.add_argument('--force',action='store_true',help='discard uncommitted changes in the worktree'); a.set_defaults(fn=task_cleanup)
    a=sub.add_parser('parallel',help='show or set how many worktree tasks may run at once'); a.add_argument('n',nargs='?',type=int); a.set_defaults(fn=parallel)
    a=sub.add_parser('agents',help='show model and effort per role'); a.add_argument('--task'); a.set_defaults(fn=agents)
    a=sub.add_parser('agent-set',help='set model/effort for a role (project-wide, or for one task with --task)'); a.add_argument('role',choices=ROLES); a.add_argument('--model',help="alias or full model name; 'default' passes no flag"); a.add_argument('--effort',choices=EFFORTS+('default',)); a.add_argument('--task'); a.add_argument('--reset',action='store_true',help='back to the workflow default'); a.set_defaults(fn=agent_set)
    a=sub.add_parser('launch',help='start an agent with its configured model/effort and the Ctrl+Z guard'); a.add_argument('role',choices=ROLES); a.add_argument('--prompt',help='the assignment (optional for captain)'); a.add_argument('--task'); a.add_argument('--pr'); a.add_argument('--name'); a.add_argument('--no-guard',action='store_true'); a.add_argument('--print',action='store_true',help='print the hc command instead of running it'); a.set_defaults(fn=launch)
    a=sub.add_parser('path'); a.add_argument('task'); a.set_defaults(fn=path)
    a=sub.add_parser('scratch'); a.add_argument('task'); a.set_defaults(fn=scratch)
    a=sub.add_parser('recovery-attempt'); a.add_argument('task'); a.add_argument('role',choices=['developer','tester']); a.set_defaults(fn=attempt)
    a=sub.add_parser('recovered'); a.add_argument('task'); a.add_argument('role',choices=['developer','tester']); a.set_defaults(fn=recovered)
    a=sub.add_parser('session'); a.add_argument('task'); a.add_argument('role',choices=['developer','tester']); a.add_argument('terminal'); a.set_defaults(fn=session)
    a=sub.add_parser('event'); a.add_argument('task'); a.add_argument('type'); a.add_argument('sender'); a.add_argument('id'); a.add_argument('--artifact',default=''); a.set_defaults(fn=event)
    a=sub.add_parser('commit'); a.add_argument('task'); a.add_argument('--message',required=True); a.add_argument('--body',required=True); a.add_argument('files',nargs='+'); a.set_defaults(fn=commit)
    a=sub.add_parser('prs',help='list open PRs grouped by assignment to the gh user'); a.add_argument('--json',action='store_true'); a.add_argument('--limit',type=int,default=100); a.set_defaults(fn=prs)
    a=sub.add_parser('review-start'); a.add_argument('pr'); a.add_argument('--remote',default='origin'); a.add_argument('--force',action='store_true'); a.set_defaults(fn=review_start)
    a=sub.add_parser('review-questions'); a.add_argument('pr'); a.set_defaults(fn=review_questions)
    a=sub.add_parser('review-answered'); a.add_argument('pr'); a.add_argument('--note'); a.set_defaults(fn=review_answered)
    a=sub.add_parser('review-verdict'); a.add_argument('pr'); a.add_argument('verdict',choices=VERDICTS); a.add_argument('--note'); a.set_defaults(fn=review_verdict)
    a=sub.add_parser('review-session'); a.add_argument('pr'); a.add_argument('terminal'); a.set_defaults(fn=review_session)
    a=sub.add_parser('review-status'); a.add_argument('pr',nargs='?'); a.set_defaults(fn=review_status)
    a=sub.add_parser('review-cleanup'); a.add_argument('pr'); a.add_argument('--purge',action='store_true',help='also delete scratch reports'); a.set_defaults(fn=review_cleanup)
    args=p.parse_args(); args.fn(args)
if __name__=='__main__': main()
