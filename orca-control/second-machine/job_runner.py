"""Runs jobs of another machine on this one. It lives in the home folder of the machine that lends its processor.

  python -I job_runner.py status | pause [why] | resume
  python -I job_runner.py run <job>      (send_job.py calls this over SSH; <job> is JSON in base64)

Settings: job_runner.json beside this file, {"PROJECT": {"repo": ..., "jobs": ..., ...}}. second-machine.md explains each key.
A pause lets the running jobs finish and refuses new ones.
"""
import base64, glob, json, os, re, subprocess, sys, time
HOME = os.path.dirname(os.path.abspath(__file__))
PAUSE, RUNNING = os.path.join(HOME, 'job_runner.pause'), os.path.join(HOME, 'job_runner.running')
WINDOWS = os.name == 'nt'


def hold(path, text):
    """A file that this process keeps open: it shows that the job lives, also after a crash."""
    f = open(path, 'w', encoding='utf-8')
    if not WINDOWS:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX)
    f.write(text); f.flush()
    return f


def alive(path):
    if WINDOWS:
        try: os.remove(path)  # Windows removes no file that a process holds open
        except PermissionError: return True
        return False
    import fcntl
    with open(path) as f:
        try: fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError: return True
    os.remove(path)
    return False


def status():
    print('PAUSED: ' + open(PAUSE, encoding='utf-8').read().strip() if os.path.exists(PAUSE) else 'open for jobs')
    jobs = [open(p, encoding='utf-8').read() for p in sorted(glob.glob(os.path.join(RUNNING, '*'))) if alive(p)]
    print(f'{len(jobs)} running', *jobs, sep='\n  ')


def run(j):
    if os.path.exists(PAUSE): sys.exit('PAUSED: the owner needs this machine. Run the job on your own machine, without send_job.py.')
    c = json.load(open(os.path.join(HOME, 'job_runner.json'), encoding='utf-8')).get(j['project'])
    if not c: sys.exit('refused: job_runner.json has no project ' + repr(j['project']))
    if not (re.fullmatch(r'[a-z0-9-]{1,40}', j['lane']) and j['tool'] in c['tools'] and all(isinstance(a, str) for a in j['args'])):
        sys.exit('refused: tools here are ' + ', '.join(c['tools']))
    repo, d = c['repo'], c['repo'] if j['lane'] == c.get('main') else os.path.join(c['jobs'], j['lane'])
    path = [os.path.dirname(p) for g in c.get('path', []) for p in glob.glob(os.path.expanduser(g), recursive=True)]
    env = {**os.environ, 'PATH': os.pathsep.join(path + [os.environ['PATH']]), 'PYTHONUTF8': '1'}
    text = dict(env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding='utf-8', errors='replace')
    os.makedirs(RUNNING, exist_ok=True)
    held = hold(os.path.join(RUNNING, str(os.getpid())), f"{time.strftime('%H:%M')} {j['project']} {j['lane']}: {j['tool']} {' '.join(j['args'])}"[:160])
    ref = 'job/' + j['lane']
    r = subprocess.run(['git', *(['checkout', '-q', '--force', '--detach', ref] if os.path.isdir(d) else ['worktree', 'add', '-q', '--detach', d, ref])], cwd=d if os.path.isdir(d) else repo, **text)
    if r.returncode: sys.exit('checkout failed: ' + r.stderr[-400:])
    t = time.time()
    print('second machine:', subprocess.run(['git', 'log', '-1', '--format=%h %s'], cwd=d, **text).stdout.strip()[:100], flush=True)
    python = lambda a: [sys.executable if x == 'PYTHON' else x for x in a]
    for name, a in c.get('before', {}).get(j['tool'], {}).items():
        b = subprocess.run(python(a), cwd=d, **text)
        print(f'{name} exit {b.returncode} at {time.time() - t:.0f} s', flush=True)
        if b.returncode: sys.exit((b.stdout + b.stderr)[-3000:])
    p = subprocess.Popen(python(c['tools'][j['tool']]) + j['args'], cwd=d, env=env, stdin=subprocess.DEVNULL)
    try: code = p.wait(60 * min(c.get('max_minutes', 90), j.get('minutes', 45)))
    except subprocess.TimeoutExpired:
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(p.pid)], capture_output=True) if WINDOWS else p.kill()
        code = 'time limit'
    held.close()
    print(f'exit {code} in {time.time() - t:.0f} s')
    sys.exit(0 if code == 0 else 1)


a = sys.argv[1:]
if a[:1] == ['run'] and len(a) == 2: run(json.loads(base64.b64decode(a[1])))
elif a[:1] == ['pause']: open(PAUSE, 'w', encoding='utf-8').write(f"{time.strftime('%Y-%m-%d %H:%M')} {' '.join(a[1:])}"); status()
elif a == ['resume']:
    if os.path.exists(PAUSE): os.remove(PAUSE)
    status()
elif a == ['status']: status()
else: sys.exit(__doc__)
