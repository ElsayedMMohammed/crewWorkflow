import pathlib, subprocess, sys, tempfile, unittest
SCRIPT=pathlib.Path(__file__).resolve().parents[1]/'bin'/'workflow.py'
class WorkflowTests(unittest.TestCase):
    def run_cmd(self, cwd, *args, ok=True):
        p=subprocess.run([sys.executable,str(SCRIPT),*args],cwd=cwd,capture_output=True,text=True)
        if ok: self.assertEqual(p.returncode,0,p.stderr)
        return p
    def test_state_and_approval(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d); (p/'.workflow').mkdir(); (p/'.workflow'/'task-template.md').write_text('ID {{TASK_ID}} {{TITLE}} {{DATE}}')
            self.run_cmd(d,'init'); self.assertIn('task-001',self.run_cmd(d,'new','Demo').stdout)
            self.assertNotEqual(self.run_cmd(d,'transition','task-001','IMPLEMENTING',ok=False).returncode,0)
            self.run_cmd(d,'mode','task-001','full'); self.run_cmd(d,'workspace','task-001','inplace')
            self.run_cmd(d,'transition','task-001','READY')
            self.assertNotEqual(self.run_cmd(d,'transition','task-001','IMPLEMENTING',ok=False).returncode,0)
            self.run_cmd(d,'transition','task-001','IMPLEMENTING','--approved')
            self.run_cmd(d,'transition','task-001','VALIDATING')
            self.run_cmd(d,'transition','task-001','CAPTAIN_REVIEW')
            self.assertNotEqual(self.run_cmd(d,'transition','task-001','COMMITTING',ok=False).returncode,0)
            self.run_cmd(d,'transition','task-001','COMMITTING','--captain-approved')
    def test_recovery_limit(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d); (p/'.workflow').mkdir(); (p/'.workflow'/'task-template.md').write_text('{{TASK_ID}}')
            self.run_cmd(d,'init'); self.run_cmd(d,'new','Demo')
            for _ in range(3): self.run_cmd(d,'recovery-attempt','task-001','tester')
            self.assertNotEqual(self.run_cmd(d,'recovery-attempt','task-001','tester',ok=False).returncode,0)

class V11Tests(WorkflowTests):
    def fixture(self, d):
        p=pathlib.Path(d); (p/'.workflow').mkdir(); (p/'.workflow'/'task-template.md').write_text('{{TASK_ID}} {{TITLE}}')
        self.run_cmd(d,'init')
    def test_slugged_path_and_light_review(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            self.fixture(d)
            self.run_cmd(d,'new','Comparison Tab Readiness!')
            path=pathlib.Path(self.run_cmd(d,'path','task-001').stdout.strip())
            self.assertEqual(path.name,'task-001-comparison-tab-readiness.md')
            self.assertEqual(path.parent.name,'.agent-tasks')
            self.assertTrue(path.exists())
            state=json.loads((pathlib.Path(d)/'.workflow/state.json').read_text())
            self.assertEqual(state['tasks']['task-001']['file'],'.agent-tasks/task-001-comparison-tab-readiness.md')
            self.run_cmd(d,'mode','task-001','light'); self.run_cmd(d,'workspace','task-001','inplace')
            self.run_cmd(d,'transition','task-001','READY')
            self.run_cmd(d,'transition','task-001','IMPLEMENTING','--approved')
            self.run_cmd(d,'transition','task-001','CAPTAIN_REVIEW')
    def test_full_cannot_skip_tester(self):
        with tempfile.TemporaryDirectory() as d:
            self.fixture(d); self.run_cmd(d,'new','Feature')
            self.run_cmd(d,'mode','task-001','full'); self.run_cmd(d,'workspace','task-001','inplace'); self.run_cmd(d,'transition','task-001','READY')
            self.run_cmd(d,'transition','task-001','IMPLEMENTING','--approved')
            self.assertNotEqual(self.run_cmd(d,'transition','task-001','CAPTAIN_REVIEW',ok=False).returncode,0)
    def test_legacy_path(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            self.fixture(d); self.run_cmd(d,'new','Old task')
            root=pathlib.Path(d)
            old=root/'.agent-tasks/task-001.md'
            (root/'.agent-tasks/task-001-old-task.md').rename(old)
            state=json.loads((root/'.workflow/state.json').read_text())
            del state['tasks']['task-001']['file']
            (root/'.workflow/state.json').write_text(json.dumps(state))
            self.assertEqual(pathlib.Path(self.run_cmd(d,'path','task-001').stdout.strip()),old)
    def test_migrates_old_tasks_folder(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            self.fixture(d); root=pathlib.Path(d)
            # simulate a pre-V1.3 install: registry points at tasks/, files live there, plus an unrelated project file
            self.run_cmd(d,'new','Old layout')
            (root/'tasks').mkdir()
            (root/'.agent-tasks/task-001-old-layout.md').rename(root/'tasks/task-001-old-layout.md')
            (root/'tasks/task-002.md').write_text('unregistered legacy task')
            (root/'tasks/roadmap.md').write_text('project-owned, not a workflow task')
            state=json.loads((root/'.workflow/state.json').read_text())
            state['tasks']['task-001']['file']='tasks/task-001-old-layout.md'
            (root/'.workflow/state.json').write_text(json.dumps(state))
            self.assertIn('Migrated 2 task file(s)', self.run_cmd(d,'init').stdout)
            state=json.loads((root/'.workflow/state.json').read_text())
            self.assertEqual(state['tasks']['task-001']['file'],'.agent-tasks/task-001-old-layout.md')
            self.assertTrue((root/'.agent-tasks/task-001-old-layout.md').exists())
            self.assertTrue((root/'.agent-tasks/task-002.md').exists())
            self.assertTrue((root/'tasks/roadmap.md').exists())  # untouched
            self.assertEqual(pathlib.Path(self.run_cmd(d,'path','task-001').stdout.strip()).parent.name,'.agent-tasks')
            self.assertNotIn('Migrated', self.run_cmd(d,'init').stdout)  # idempotent
    def test_old_folder_removed_when_empty(self):
        with tempfile.TemporaryDirectory() as d:
            self.fixture(d); root=pathlib.Path(d)
            (root/'tasks').mkdir(); (root/'tasks/task-005.md').write_text('x')
            self.run_cmd(d,'init')
            self.assertFalse((root/'tasks').exists())
            self.assertTrue((root/'.agent-tasks/task-005.md').exists())
    def test_unknown_task_is_clean_error(self):
        with tempfile.TemporaryDirectory() as d:
            self.fixture(d)
            for cmd in (['transition','task-009','READY'],['mode','task-009','light'],['path','task-009'],['scratch','task-009'],
                        ['recovery-attempt','task-009','developer'],['recovered','task-009','tester'],['session','task-009','developer','t1'],
                        ['event','task-009','READY','dev','e1'],['commit','task-009','--message','m','--body','b','f']):
                p=self.run_cmd(d,*cmd,ok=False)
                self.assertNotEqual(p.returncode,0,cmd)
                self.assertIn('Unknown task: task-009',p.stderr,cmd)
                self.assertNotIn('Traceback',p.stderr,cmd)
    def test_blocked_back_to_planning_and_cancel(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            self.fixture(d); root=pathlib.Path(d)
            active=lambda: json.loads((root/'.workflow/state.json').read_text())['active_task']
            self.run_cmd(d,'new','One'); self.run_cmd(d,'new','Two')
            self.run_cmd(d,'mode','task-001','light'); self.run_cmd(d,'workspace','task-001','inplace'); self.run_cmd(d,'transition','task-001','READY')
            self.run_cmd(d,'transition','task-001','IMPLEMENTING','--approved')
            # an in-progress task cannot be cancelled directly
            self.assertNotEqual(self.run_cmd(d,'transition','task-001','CANCELLED','--note','x',ok=False).returncode,0)
            self.run_cmd(d,'transition','task-001','BLOCKED'); self.assertEqual(active(),'task-001')  # blocked keeps the slot
            self.run_cmd(d,'transition','task-001','READY'); self.assertIsNone(active())  # back to planning frees it
            self.assertNotEqual(self.run_cmd(d,'transition','task-001','IMPLEMENTING',ok=False).returncode,0)  # needs fresh approval
            self.run_cmd(d,'transition','task-001','IMPLEMENTING','--approved'); self.run_cmd(d,'transition','task-001','BLOCKED')
            self.assertNotEqual(self.run_cmd(d,'transition','task-001','CANCELLED',ok=False).returncode,0)  # reason required
            self.run_cmd(d,'transition','task-001','CANCELLED','--note','no longer wanted'); self.assertIsNone(active())
            self.assertNotEqual(self.run_cmd(d,'transition','task-001','DRAFT',ok=False).returncode,0)  # final
            # another task can now take the slot; drafts can be cancelled; numbering skips cancelled tasks
            self.run_cmd(d,'mode','task-002','light'); self.run_cmd(d,'workspace','task-002','inplace'); self.run_cmd(d,'transition','task-002','READY')
            self.run_cmd(d,'transition','task-002','IMPLEMENTING','--approved'); self.assertEqual(active(),'task-002')
            self.assertIn('task-003',self.run_cmd(d,'new','Three').stdout)
            self.run_cmd(d,'transition','task-003','CANCELLED','--note','dup'); self.assertEqual(active(),'task-002')
    TEMPLATE=(SCRIPT.parents[1]/'templates'/'task-template.md').read_text()
    def finish(self, d, task, fill=None):
        """Drive a light in-place task to COMMITTING; optionally fill in its summary."""
        self.run_cmd(d,'mode',task,'light'); self.run_cmd(d,'workspace',task,'inplace'); self.run_cmd(d,'transition',task,'READY')
        self.run_cmd(d,'transition',task,'IMPLEMENTING','--approved'); self.run_cmd(d,'transition',task,'CAPTAIN_REVIEW')
        self.run_cmd(d,'transition',task,'COMMITTING','--captain-approved')
        if fill:
            doc=pathlib.Path(self.run_cmd(d,'path',task).stdout.strip()); text=doc.read_text()
            for field,value in fill.items():
                line=next(l for l in text.splitlines() if l.startswith(f'- {field}:')); text=text.replace(line,f'- {field}: {value}')
            doc.write_text(text)
    def test_summary_required_and_lessons_search(self):
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d); (root/'.workflow').mkdir(); (root/'.workflow'/'task-template.md').write_text(self.TEMPLATE); self.run_cmd(d,'init')
            self.run_cmd(d,'new','Warmup schedule for training'); self.finish(d,'task-001')
            refused=self.run_cmd(d,'transition','task-001','COMPLETED',ok=False).stderr
            self.assertIn('Summary and lessons',refused); self.assertIn('Dead ends',refused)
            doc=pathlib.Path(self.run_cmd(d,'path','task-001').stdout.strip()); text=doc.read_text()
            for field,value in {'Outcome':'Linear warmup added.','Dead ends':'Cosine warmup diverged at high LR.','Limitations':'None','Lessons':'Keep warmup under 5% of steps.','Keywords':'warmup, scheduler'}.items():
                line=next(l for l in text.splitlines() if l.startswith(f'- {field}:')); text=text.replace(line,f'- {field}: {value}')
            doc.write_text(text); self.run_cmd(d,'transition','task-001','COMPLETED')
            self.run_cmd(d,'new','Export classifier'); self.finish(d,'task-002',{'Outcome':'Exported as joblib.','Dead ends':'None','Limitations':'CPU only.','Lessons':'None','Keywords':'export'})
            self.run_cmd(d,'transition','task-002','COMPLETED'); self.run_cmd(d,'new','Still a draft')
            overview=self.run_cmd(d,'lessons').stdout  # one line per finished task, drafts without a summary left out
            self.assertIn('task-001 [COMPLETED] Warmup schedule for training: Linear warmup added.',overview); self.assertIn('task-002',overview); self.assertNotIn('task-003',overview)
            hit=self.run_cmd(d,'lessons','warmup').stdout
            self.assertIn('Cosine warmup diverged',hit); self.assertNotIn('joblib',hit); self.assertNotIn('Follow-ups',hit)
            self.assertIn('No task summaries match',self.run_cmd(d,'lessons','kubernetes').stdout)
    def test_old_template_exempt_from_summary_check(self):
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d); (root/'.workflow').mkdir(); (root/'.workflow'/'task-template.md').write_text('# {{TASK_ID}}\n### Lessons and follow-ups\nUse the cache.\n'); self.run_cmd(d,'init')
            self.run_cmd(d,'new','Legacy'); self.finish(d,'task-001'); self.run_cmd(d,'transition','task-001','COMPLETED')
            self.assertIn('Use the cache.',self.run_cmd(d,'lessons','cache').stdout)
    def test_status_is_compact(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            self.fixture(d); self.run_cmd(d,'new','Done one'); self.finish(d,'task-001'); self.run_cmd(d,'transition','task-001','COMPLETED'); self.run_cmd(d,'new','Open one')
            for i in range(8): self.run_cmd(d,'event','task-002','NOTE','dev',f'e{i}')
            out=json.loads(self.run_cmd(d,'status').stdout)
            self.assertEqual(list(out['tasks']),['task-002']); self.assertEqual(out['counts'],{'COMPLETED':1,'DRAFT':1})
            self.assertEqual(sorted(json.loads(self.run_cmd(d,'status','--all').stdout)['tasks']),['task-001','task-002'])
            one=json.loads(self.run_cmd(d,'status','task-002').stdout); self.assertEqual(len(one['events']),5); self.assertEqual(one['earlier_events'],3)
            self.assertEqual(len(json.loads(self.run_cmd(d,'status','task-002','--events').stdout)['events']),8)
    def test_runs_size_and_clean(self):
        with tempfile.TemporaryDirectory() as d:
            self.fixture(d); root=pathlib.Path(d); self.run_cmd(d,'new','Big'); self.run_cmd(d,'new','Running')
            for t in ('task-001','task-002'):
                s=pathlib.Path(self.run_cmd(d,'scratch',t).stdout.strip()); (s/'developer-report.md').write_text('report'); (s/'data').mkdir(); (s/'data'/'tiles.bin').write_bytes(b'x'*300000)
            self.finish(d,'task-001'); self.run_cmd(d,'transition','task-001','COMPLETED'); big=root/'.workflow/runs/task-001'
            self.assertIn('task-001',self.run_cmd(d,'runs').stdout); self.assertIn('COMPLETED',self.run_cmd(d,'runs').stdout)
            self.assertIn('Nothing was deleted',self.run_cmd(d,'runs-clean','task-001','--data-only').stdout); self.assertTrue((big/'data'/'tiles.bin').exists())  # dry run
            self.run_cmd(d,'runs-clean','task-002','--yes',ok=False); self.run_cmd(d,'runs-clean',ok=False)  # unfinished task refused; a target is required
            self.run_cmd(d,'runs-clean','task-001','--data-only','--yes'); self.assertFalse((big/'data').exists()); self.assertTrue((big/'developer-report.md').exists())
            self.run_cmd(d,'runs-clean','--finished','--yes'); self.assertFalse(big.exists()); self.assertTrue((root/'.workflow/runs/task-002/data/tiles.bin').exists())
    def test_scratch(self):
        with tempfile.TemporaryDirectory() as d:
            self.fixture(d); self.run_cmd(d,'new','Report')
            scratch=pathlib.Path(self.run_cmd(d,'scratch','task-001').stdout.strip())
            self.assertTrue(scratch.is_dir())
            self.assertEqual(scratch.parent.name,'runs')

FAKE_GH = """#!/usr/bin/env python3
import json, os, pathlib, sys
d = pathlib.Path(os.environ['FAKE_GH_DIR']); a = sys.argv[1:]
if a[:2] == ['api', 'user']: print('me-user')
elif a[:2] == ['pr', 'list'] and 'review-requested:@me' in a: print((d / 'requested.json').read_text())
elif a[:2] == ['pr', 'list'] and 'reviewed-by:@me' in a: print((d / 'reviewed.json').read_text())
elif a[:2] == ['pr', 'list']: print((d / 'list.json').read_text())
elif a[:2] == ['pr', 'view']: print((d / 'view.json').read_text())
else: sys.exit('unexpected gh call: ' + ' '.join(a))
"""

class PRTests(unittest.TestCase):
    def setUp(self):
        import os, json
        self.tmp = tempfile.TemporaryDirectory(); t = pathlib.Path(self.tmp.name)
        self.gh_dir = t / 'gh'; self.gh_dir.mkdir()
        gh = self.gh_dir / 'gh'; gh.write_text(FAKE_GH); gh.chmod(0o755)
        self.env = dict(os.environ, WORKFLOW_GH=str(gh), FAKE_GH_DIR=str(self.gh_dir),
                        WORKFLOW_WORKTREE_ROOT=str(t / 'wt'), GIT_AUTHOR_NAME='T', GIT_AUTHOR_EMAIL='t@example.com',
                        GIT_COMMITTER_NAME='T', GIT_COMMITTER_EMAIL='t@example.com')
        # bare "GitHub" remote with main and a PR head ref
        remote = t / 'remote.git'; seed = t / 'seed'; self.repo = t / 'repo'
        self.git(t, 'init', '-q', '--bare', str(remote))
        self.git(t, 'init', '-q', '-b', 'main', str(seed))
        (seed / 'app.py').write_text('x = 1\n'); self.git(seed, 'add', '.'); self.git(seed, 'commit', '-qm', 'base')
        self.git(seed, 'push', '-q', str(remote), 'main')
        self.git(seed, 'checkout', '-qb', 'feature'); (seed / 'feature.py').write_text('y = 2\n')
        self.git(seed, 'add', '.'); self.git(seed, 'commit', '-qm', 'feature')
        self.git(seed, 'push', '-q', str(remote), 'feature:refs/pull/7/head')
        self.git(t, 'clone', '-q', str(remote), str(self.repo))
        (self.repo / '.workflow').mkdir(); (self.repo / '.workflow' / 'task-template.md').write_text('{{TASK_ID}}')
        (self.gh_dir / 'view.json').write_text(json.dumps({'number': 7, 'title': 'Add feature', 'url': 'u', 'author': {'login': 'bob'},
            'state': 'OPEN', 'isDraft': False, 'baseRefName': 'main', 'headRefName': 'feature', 'headRefOid': 'x', 'isCrossRepository': False}))
        self.run_cmd('init')
    def tearDown(self): self.tmp.cleanup()
    def git(self, cwd, *a):
        subprocess.run(['git', *a], cwd=cwd, check=True, capture_output=True, env=self.env)
    def run_cmd(self, *args, ok=True):
        p = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.repo, capture_output=True, text=True, env=self.env)
        if ok: self.assertEqual(p.returncode, 0, p.stderr)
        else: self.assertNotEqual(p.returncode, 0, p.stdout)
        return p

    def test_prs_categorized_by_review_request(self):
        import json
        (self.gh_dir / 'list.json').write_text(json.dumps([
            {'number': 1, 'title': 'Direct', 'body': '<!-- tpl -->Adds   caching', 'author': {'login': 'bob'},
             'assignees': [], 'isDraft': False, 'reviewRequests': [{'login': 'Me-User'}]},
            {'number': 2, 'title': 'Assigned only', 'body': '', 'author': {'login': 'me-user'},
             'assignees': [{'login': 'me-user'}], 'isDraft': True, 'reviewRequests': [{'login': 'alice'}]},
            {'number': 3, 'title': 'Team', 'body': '', 'author': {'login': 'bob'}, 'assignees': [],
             'isDraft': False, 'reviewRequests': [{'name': 'core', 'slug': 'core'}]},
            {'number': 4, 'title': 'Reviewed', 'body': '', 'author': {'login': 'bob'}, 'assignees': [],
             'isDraft': False, 'reviewRequests': []}]))
        (self.gh_dir / 'requested.json').write_text(json.dumps([{'number': 1}, {'number': 3}]))
        (self.gh_dir / 'reviewed.json').write_text(json.dumps([{'number': 4}]))
        out = json.loads(self.run_cmd('prs', '--json').stdout)
        self.assertEqual([p['number'] for p in out['my_reviews']], [1, 3, 4])
        self.assertEqual([p['number'] for p in out['others']], [2])  # assignment alone does not count
        mine = {p['number']: p for p in out['my_reviews']}
        self.assertEqual(mine[1]['body_excerpt'], 'Adds caching')
        self.assertFalse(mine[1]['requested_via_team']); self.assertTrue(mine[3]['requested_via_team'])
        self.assertTrue(mine[4]['reviewed_by_me']); self.assertFalse(mine[4]['review_requested_from_me'])
        self.assertTrue(out['others'][0]['assigned_to_me'])
        text = self.run_cmd('prs').stdout
        self.assertIn('Your reviews (@me-user, requested or already reviewed): 3', text)
        self.assertIn('#2 Assigned only', text); self.assertIn('already reviewed', text)

    def test_review_lifecycle(self):
        import json
        info = json.loads(self.run_cmd('review-start', '#7').stdout)
        wt = pathlib.Path(info['worktree'])
        self.assertTrue((wt / 'feature.py').exists()); self.assertEqual(info['head_ref'], 'refs/workflow/pr/7/head')
        self.assertFalse((self.repo / 'feature.py').exists())  # user's working tree untouched
        self.assertFalse(str(wt).startswith(str(self.repo)))
        self.assertTrue(pathlib.Path(info['scratch']).is_dir())
        self.run_cmd('review-start', '7', ok=False)  # already in progress
        # question budget: two rounds, then refused
        for _ in range(2):
            self.run_cmd('review-questions', '7'); self.run_cmd('review-answered', 'pr-7')
        self.run_cmd('review-questions', '7', ok=False)
        self.run_cmd('review-verdict', '7', 'MERGE', ok=False)
        self.run_cmd('review-verdict', '7', 'REQUEST_CHANGES')
        state = json.loads((self.repo / '.workflow/state.json').read_text())
        self.assertEqual(state['reviews']['pr-7']['verdict'], 'REQUEST_CHANGES')
        # re-review after verdict starts a new round with a fresh question budget
        info2 = json.loads(self.run_cmd('review-start', '7').stdout)
        self.assertEqual(info2['round'], 2); self.assertNotEqual(info2['report'], info['report'])
        self.run_cmd('review-questions', '7')
        self.run_cmd('review-answered', '7'); self.run_cmd('review-verdict', '7', 'APPROVE')
        self.run_cmd('review-cleanup', '7')
        self.assertFalse(wt.exists())
        refs = subprocess.run(['git', 'for-each-ref', 'refs/workflow'], cwd=self.repo, capture_output=True, text=True).stdout
        self.assertEqual(refs.strip(), '')
        self.assertEqual(json.loads(self.run_cmd('review-status', '7').stdout)['status'], 'CLOSED')

    def test_closed_pr_refused(self):
        import json
        view = json.loads((self.gh_dir / 'view.json').read_text()); view['state'] = 'MERGED'
        (self.gh_dir / 'view.json').write_text(json.dumps(view))
        self.run_cmd('review-start', '7', ok=False)

FAKE_HC = """#!/usr/bin/env python3
import json, os, sys
open(os.environ['FAKE_HC_LOG'], 'w').write(json.dumps(sys.argv[1:]))
print(json.dumps({'address': 't42', 'state': 'live'}))
"""

class ParallelAndAgentTests(unittest.TestCase):
    """Worktree tasks, model/effort settings, the launcher and the Ctrl+Z guard, in a real git repository."""
    def setUp(self):
        import os
        self.tmp = tempfile.TemporaryDirectory(); t = pathlib.Path(self.tmp.name); self.repo = t / 'repo'
        hc = t / 'hc'; hc.write_text(FAKE_HC); hc.chmod(0o755); self.hc_log = t / 'hc.json'
        self.env = dict(os.environ, WORKFLOW_HC=str(hc), FAKE_HC_LOG=str(self.hc_log), WORKFLOW_WORKTREE_ROOT=str(t / 'wt'),
                        GIT_AUTHOR_NAME='T', GIT_AUTHOR_EMAIL='t@example.com', GIT_COMMITTER_NAME='T', GIT_COMMITTER_EMAIL='t@example.com')
        self.git(t, 'init', '-q', '-b', 'main', str(self.repo))
        self.git(self.repo, 'config', 'user.name', 'T'); self.git(self.repo, 'config', 'user.email', 't@example.com')
        (self.repo / 'app.py').write_text('x = 1\n'); (self.repo / '.gitignore').write_text('/.workflow/\n')
        self.git(self.repo, 'add', '.'); self.git(self.repo, 'commit', '-qm', 'base')
        (self.repo / '.workflow').mkdir(); (self.repo / '.workflow' / 'task-template.md').write_text('{{TASK_ID}} {{TITLE}}')
        self.run_cmd('init')
    def tearDown(self): self.tmp.cleanup()
    def git(self, cwd, *a):
        return subprocess.run(['git', *a], cwd=cwd, check=True, capture_output=True, text=True, env=self.env).stdout.strip()
    def run_cmd(self, *args, ok=True):
        p = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.repo, capture_output=True, text=True, env=self.env)
        if ok: self.assertEqual(p.returncode, 0, p.stderr)
        else: self.assertNotEqual(p.returncode, 0, p.stdout)
        return p
    def state(self):
        import json
        return json.loads((self.repo / '.workflow/state.json').read_text())
    def start(self, task, title, workspace='worktree'):
        self.run_cmd('new', title); self.run_cmd('mode', task, 'light'); self.run_cmd('workspace', task, workspace)
        self.run_cmd('transition', task, 'READY'); return self.run_cmd('transition', task, 'IMPLEMENTING', '--approved')

    def test_workspace_must_be_chosen(self):
        self.run_cmd('new', 'A'); self.run_cmd('mode', 'task-001', 'light'); self.run_cmd('transition', 'task-001', 'READY')
        self.assertIn('workspace', self.run_cmd('transition', 'task-001', 'IMPLEMENTING', '--approved', ok=False).stderr)

    def test_parallel_worktree_tasks(self):
        self.start('task-001', 'First thing'); self.start('task-002', 'Second thing')
        s = self.state(); one, two = s['tasks']['task-001'], s['tasks']['task-002']
        self.assertIsNone(s['active_task'])  # worktree tasks do not take the in-place slot
        self.assertEqual(one['branch'], 'task/001-first-thing')
        wt1, wt2 = pathlib.Path(one['worktree']), pathlib.Path(two['worktree'])
        self.assertNotEqual(wt1, wt2); self.assertFalse(str(wt1).startswith(str(self.repo)))
        self.assertEqual(self.git(wt2, 'branch', '--show-current'), 'task/002-second-thing')
        # the task document moved onto the task branch and `path` follows it
        doc = pathlib.Path(self.run_cmd('path', 'task-001').stdout.strip())
        self.assertEqual(doc, wt1 / '.agent-tasks/task-001-first-thing.md'); self.assertTrue(doc.exists())
        self.assertFalse((self.repo / '.agent-tasks/task-001-first-thing.md').exists())
        # an in-place task can run next to them, but only one
        self.start('task-003', 'In place', 'inplace'); self.assertEqual(self.state()['active_task'], 'task-003')
        self.run_cmd('new', 'Also in place'); self.run_cmd('mode', 'task-004', 'light'); self.run_cmd('workspace', 'task-004', 'inplace')
        self.run_cmd('transition', 'task-004', 'READY')
        self.assertIn('in-place', self.run_cmd('transition', 'task-004', 'IMPLEMENTING', '--approved', ok=False).stderr)
        # commit lands on the task branch only; the user's checkout and branch are untouched
        (wt1 / 'feature.py').write_text('y = 2\n')
        self.run_cmd('transition', 'task-001', 'CAPTAIN_REVIEW'); self.run_cmd('transition', 'task-001', 'COMMITTING', '--captain-approved')
        out = self.run_cmd('commit', 'task-001', '--message', 'Add feature', '--body', 'why', 'feature.py', '.agent-tasks/task-001-first-thing.md').stdout
        self.assertIn('task/001-first-thing', out)
        self.assertEqual(self.git(wt1, 'log', '-1', '--format=%s'), 'Add feature')
        self.assertEqual(self.git(self.repo, 'log', '-1', '--format=%s'), 'base'); self.assertFalse((self.repo / 'feature.py').exists())
        self.assertEqual(self.git(self.repo, 'branch', '--show-current'), 'main')
        self.run_cmd('transition', 'task-001', 'COMPLETED')
        self.run_cmd('task-cleanup', 'task-002', ok=False)  # still running
        self.run_cmd('task-cleanup', 'task-001'); self.assertFalse(wt1.exists())
        self.assertIn('task/001-first-thing', self.git(self.repo, 'branch', '--list', 'task/*'))  # branch kept for the user to merge

    def test_parallel_limit_and_cancel_keeps_work(self):
        self.assertIn('3', self.run_cmd('parallel').stdout); self.run_cmd('parallel', '1'); self.run_cmd('parallel', '0', ok=False)
        self.start('task-001', 'One')
        self.run_cmd('new', 'Two'); self.run_cmd('mode', 'task-002', 'light'); self.run_cmd('workspace', 'task-002', 'worktree', '--branch', 'feature/two')
        self.run_cmd('transition', 'task-002', 'READY')
        self.assertIn('Parallel limit', self.run_cmd('transition', 'task-002', 'IMPLEMENTING', '--approved', ok=False).stderr)
        self.assertTrue((self.repo / '.agent-tasks/task-002-two.md').exists())  # refused start leaves the spec where it was
        wt = pathlib.Path(self.state()['tasks']['task-001']['worktree']); (wt / 'wip.py').write_text('z = 3\n')
        self.run_cmd('transition', 'task-001', 'BLOCKED'); self.run_cmd('transition', 'task-001', 'CANCELLED', '--note', 'dropped')
        self.run_cmd('transition', 'task-002', 'IMPLEMENTING', '--approved')  # cancelling freed a parallel slot
        self.assertEqual(self.state()['tasks']['task-002']['branch'], 'feature/two')
        self.assertIn('uncommitted', self.run_cmd('task-cleanup', 'task-001', ok=False).stderr); self.assertTrue((wt / 'wip.py').exists())
        self.run_cmd('task-cleanup', 'task-001', '--force'); self.assertFalse(wt.exists())
        self.assertTrue((self.repo / '.agent-tasks/task-001-one.md').exists())  # spec of the unfinished task is kept

    def test_committed_and_edited_spec_moves_to_worktree(self):
        self.run_cmd('new', 'Spec'); doc = self.repo / '.agent-tasks/task-001-spec.md'
        self.git(self.repo, 'add', str(doc)); self.git(self.repo, 'commit', '-qm', 'draft'); doc.write_text('revised spec')
        self.run_cmd('mode', 'task-001', 'light'); self.run_cmd('workspace', 'task-001', 'worktree'); self.run_cmd('transition', 'task-001', 'READY')
        self.run_cmd('transition', 'task-001', 'IMPLEMENTING', '--approved')
        self.assertEqual(pathlib.Path(self.run_cmd('path', 'task-001').stdout.strip()).read_text(), 'revised spec')
        self.assertEqual(self.git(self.repo, 'status', '--porcelain'), '')  # user's checkout left clean

    def test_gitignored_task_docs_stay_in_main_repo(self):
        (self.repo / '.gitignore').write_text('/.workflow/\n/.agent-tasks/\n'); self.git(self.repo, 'commit', '-qam', 'ignore')
        self.start('task-001', 'Local doc'); doc = self.repo / '.agent-tasks/task-001-local-doc.md'
        wt = pathlib.Path(self.state()['tasks']['task-001']['worktree'])
        self.assertTrue(doc.exists()); self.assertFalse((wt / '.agent-tasks').exists())
        self.assertEqual(pathlib.Path(self.run_cmd('path', 'task-001').stdout.strip()), doc)
        (wt / 'feature.py').write_text('y = 2\n')
        self.run_cmd('transition', 'task-001', 'CAPTAIN_REVIEW'); self.run_cmd('transition', 'task-001', 'COMMITTING', '--captain-approved')
        only_doc = self.run_cmd('commit', 'task-001', '--message', 'm', '--body', 'b', '.agent-tasks/task-001-local-doc.md', ok=False)
        self.assertIn('gitignored', only_doc.stderr)
        out = self.run_cmd('commit', 'task-001', '--message', 'Add feature', '--body', 'why', 'feature.py', '.agent-tasks/task-001-local-doc.md').stdout
        self.assertIn('Not committed (gitignored): .agent-tasks/task-001-local-doc.md', out)
        self.assertEqual(self.git(wt, 'show', '--name-only', '--format=', 'HEAD'), 'feature.py')

    def test_installer_gitignores_workflow_and_tasks_by_default(self):
        install = SCRIPT.parent / 'install.sh'; ignore = self.repo / '.gitignore'; ignore.write_text('node_modules/\n')
        run = lambda *a: subprocess.run(['bash', str(install), str(self.repo), *a], capture_output=True, text=True, env=self.env, check=True)
        run('--upgrade')
        lines = ignore.read_text().splitlines()
        self.assertIn('/.workflow/', lines); self.assertIn('/.agent-tasks/', lines); self.assertIn('node_modules/', lines)
        self.assertTrue((self.repo / '.claude/commands/workflow-models.md').exists())
        self.run_cmd('new', 'Hidden'); self.assertEqual(self.git(self.repo, 'status', '--porcelain', '--', '.agent-tasks', '.workflow'), '')
        # opting out: a removed line is not added again
        ignore.write_text(ignore.read_text().replace('/.agent-tasks/\n', '')); run('--upgrade')
        self.assertNotIn('/.agent-tasks/', ignore.read_text().splitlines())

    def test_commit_is_attributed_to_user_only(self):
        self.start('task-001', 'Attribution', 'inplace'); (self.repo / 'f.py').write_text('1\n')
        self.run_cmd('transition', 'task-001', 'CAPTAIN_REVIEW'); self.run_cmd('transition', 'task-001', 'COMMITTING', '--captain-approved')
        for body in ('Co-Authored-By: Claude <noreply@anthropic.com>', 'Generated with Claude Code', 'written by an AI assistant'):
            self.assertIn('attributed to the user only', self.run_cmd('commit', 'task-001', '--message', 'Add f', '--body', body, 'f.py', ok=False).stderr)
        self.assertEqual(self.git(self.repo, 'diff', '--cached', '--name-only'), '')  # nothing was staged by the refused attempts
        self.env.update(GIT_AUTHOR_NAME='Claude', GIT_AUTHOR_EMAIL='noreply@anthropic.com', GIT_COMMITTER_NAME='Claude', GIT_COMMITTER_EMAIL='noreply@anthropic.com')
        self.run_cmd('commit', 'task-001', '--message', 'Add f', '--body', 'Explain the main change.', 'f.py')
        self.assertEqual(self.git(self.repo, 'log', '-1', '--format=%an <%ae> / %cn <%ce>'), 'T <t@example.com> / T <t@example.com>')
        self.git(self.repo, 'config', 'user.name', 'Claude'); (self.repo / 'g.py').write_text('1\n')
        self.run_cmd('commit', 'task-001', '--message', 'Add g', '--body', 'b', 'g.py', ok=False)

    def test_agent_defaults_and_overrides(self):
        import json
        a = json.loads(self.run_cmd('agents').stdout)
        self.assertEqual(a['captain'], {'model': 'sonnet', 'effort': 'medium'}); self.assertEqual(a['developer'], {'model': 'opus', 'effort': 'medium'})
        self.assertEqual(a['tester'], {'model': 'opus', 'effort': 'high'}); self.assertEqual(a['reviewer'], {'model': 'opus', 'effort': 'medium'})
        self.run_cmd('agent-set', 'developer', '--model', 'sonnet'); self.run_cmd('agent-set', 'tester', '--effort', 'turbo', ok=False)
        self.run_cmd('new', 'A'); self.run_cmd('agent-set', 'developer', '--effort', 'xhigh', '--task', 'task-001')
        self.run_cmd('agent-set', 'captain', '--effort', 'high', '--task', 'task-001', ok=False)
        self.assertEqual(json.loads(self.run_cmd('agents', '--task', 'task-001').stdout)['developer'], {'model': 'sonnet', 'effort': 'xhigh'})
        self.assertEqual(json.loads(self.run_cmd('agents').stdout)['developer'], {'model': 'sonnet', 'effort': 'medium'})
        self.run_cmd('agent-set', 'developer', '--reset')
        self.assertEqual(json.loads(self.run_cmd('agents').stdout)['developer'], {'model': 'opus', 'effort': 'medium'})
        self.run_cmd('agent-set', 'captain', '--model', 'default', '--effort', 'default')
        self.assertNotIn('--model', self.run_cmd('launch', 'captain', '--print').stdout)

    def test_launch(self):
        import json
        cmd = self.run_cmd('launch', 'captain', '--print').stdout
        self.assertIn('--name captain', cmd); self.assertIn('guard claude --settings', cmd); self.assertIn('--model sonnet --effort medium', cmd); self.assertIn('You are Captain', cmd)
        self.assertFalse(self.hc_log.exists())  # --print runs nothing
        self.start('task-001', 'Thing'); wt = self.state()['tasks']['task-001']['worktree']
        self.run_cmd('launch', 'developer', '--task', 'task-001', ok=False)  # assignment required
        self.run_cmd('launch', 'tester', '--task', 'task-001', '--prompt', 'Validate it')
        argv = json.loads(self.hc_log.read_text())
        self.assertEqual(argv[:6], ['run', '--bg', '--name', 'test-001.thing', '--cwd', wt])
        tail = argv[argv.index('claude'):]
        self.assertEqual(json.loads(tail[2])['attribution'], {'commit': '', 'pr': ''}); del tail[1:3]  # Claude Code's own trailers are off
        self.assertEqual(tail, ['claude', '--model', 'opus', '--effort', 'high', 'Validate it', '--add-dir', str(self.repo.resolve())])
        self.assertEqual(argv[argv.index('claude') - 1], 'guard')
        self.assertEqual(self.state()['tasks']['task-001']['sessions']['tester'], 't42')
        self.run_cmd('new', 'Updating warmup: schedule & LR for the very long cosine phase!')
        name = self.run_cmd('launch', 'developer', '--task', 'task-002', '--print', '--prompt', 'x').stdout.split('--name ')[1].split()[0]
        self.assertEqual(name, 'dev-002.updating-warmup-schedule'); self.assertLessEqual(len(name), 32)  # hc name rules
        self.run_cmd('launch', 'developer', '--task', 'task-001', '--no-guard', '--prompt', 'Build it')
        self.assertNotIn('guard', json.loads(self.hc_log.read_text()))

    def test_guard_resumes_after_suspend(self):
        child = "import os, signal; os.kill(os.getpid(), signal.SIGTSTP); print('resumed'); raise SystemExit(7)"
        p = subprocess.run([sys.executable, str(SCRIPT), 'guard', sys.executable, '-c', child], cwd=self.repo, capture_output=True, text=True,
                           timeout=20, start_new_session=True)
        self.assertEqual(p.stdout.strip(), 'resumed'); self.assertEqual(p.returncode, 7)  # one Ctrl+Z no longer strands the agent

if __name__=='__main__': unittest.main()
