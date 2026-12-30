"""python -I test_job_runner.py: the runner on a small repository in a temporary folder, no second machine needed."""
import base64, json, os, shutil, subprocess, sys, tempfile
home = os.path.realpath(tempfile.mkdtemp()); repo = os.path.join(home, 'repo'); os.makedirs(repo)
shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'job_runner.py'), home)
git = lambda *a: subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *a], cwd=repo, check=True, capture_output=True)
open(os.path.join(repo, 'hello.py'), 'w').write("import sys; print('hello', *sys.argv[1:]); sys.exit(3 if 'bad' in sys.argv else 0)")
git('init', '-q'); git('add', '.'); git('commit', '-qm', 'first'); git('branch', 'job/lane-a')
json.dump({'demo': {'repo': repo, 'jobs': os.path.join(home, 'jobs'), 'tools': {'hello': ['PYTHON', 'hello.py']},
                    'before': {'hello': {'prepare': ['PYTHON', '-c', 'print(1)']}}}}, open(os.path.join(home, 'job_runner.json'), 'w'))


def go(*a, **job):
    if job: a = ('run', base64.b64encode(json.dumps({'project': 'demo', 'lane': 'lane-a', 'tool': 'hello', 'args': [], **job}).encode()).decode())
    r = subprocess.run([sys.executable, '-I', os.path.join(home, 'job_runner.py'), *a], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


for want, words, got in ((0, 'hello x', go(args=['x'])), (0, 'prepare exit 0', go(args=['again'])), (1, 'exit 3', go(args=['bad'])),
                         (1, 'refused', go(tool='rm')), (1, 'refused', go(lane='../x')), (1, 'no project', go(project='other')),
                         (0, 'PAUSED', go('pause', 'a game')), (1, 'PAUSED', go(args=['x'])), (0, '0 running', go('status')),
                         (0, 'open for jobs', go('resume')), (0, 'hello y', go(args=['y']))):
    assert got[0] == want and words in got[1], (want, words, got)
shutil.rmtree(home); print('ok')
