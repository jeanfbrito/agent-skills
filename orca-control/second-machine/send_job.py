"""Runs a build, a check or a test batch of this checkout on the second machine, and prints its output here.

  python -I send_job.py [--minutes 45] [--get build/results] TOOL ARGUMENTS...
  python -I send_job.py --status

Start it inside the checkout. It sends HEAD: commit first. Each checkout has its own folder there. --get copies a folder of results to
build/second-<name> here. A path of this machine does not exist there: use relative paths. Exit code: 0 when the job passed, else 1.
Settings: send_job.json beside this file. second-machine.md explains each key.
"""
import base64, json, os, re, shutil, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
C = json.load(open(os.path.join(HERE, 'send_job.json'), encoding='utf-8'))
BIN, EXE = C.get('ssh_bin', ''), '.exe' if os.name == 'nt' else ''
OPTIONS = ['-i', os.path.expanduser(C['key']).replace('\\', '/'), '-o', 'IdentitiesOnly=yes', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', '-o', 'ServerAliveInterval=30', '-o', 'LogLevel=ERROR']
SSH = [BIN + 'ssh' + EXE, *OPTIONS]


def git(*a):
    env = {**os.environ, 'GIT_SSH_COMMAND': ' '.join(f'"{x}"' for x in SSH)}
    return subprocess.run(['git', *a], capture_output=True, text=True, encoding='utf-8', errors='replace', env=env)


def there(*a): return subprocess.run([*SSH, '-T', C['host'], ' '.join([C.get('python', 'python'), '-I', C.get('runner', 'job_runner.py'), *a])], stdin=subprocess.DEVNULL).returncode


def main(a):
    if a == ['--status']: sys.exit(there('status'))
    o = {'--minutes': '45', '--get': ''}
    while a and a[0] in o: o[a[0]] = a[1]; a = a[2:]
    if not a or a[0] in ('-h', '--help'): sys.exit(__doc__)
    os.chdir(git('rev-parse', '--show-toplevel').stdout.strip())
    if git('status', '--porcelain', '-uno').stdout.strip(): sys.exit('commit first: the second machine gets HEAD only')
    lane = re.sub('[^a-z0-9-]', '-', os.path.basename(os.getcwd()).lower())[:40]
    pack = ['--receive-pack', C['receive_pack']] if C.get('receive_pack') else []
    r = git('push', '-q', '--force', *pack, f"{C['host']}:{C['repo']}", f'HEAD:refs/heads/job/{lane}')
    if r.returncode: sys.exit('the second machine does not answer. Run the job on this one: ' + r.stderr[-300:])
    code = there('run', base64.b64encode(json.dumps(dict(project=C['project'], lane=lane, tool=a[0], args=a[1:], minutes=int(o['--minutes']))).encode()).decode())
    if o['--get']:
        name = o['--get'].strip('/'); to, tmp = 'build/second-' + os.path.basename(name), 'build/second-tmp'
        folder = C['repo'] if lane == C.get('main') else f"{C['jobs']}/{lane}"
        os.makedirs('build', exist_ok=True); shutil.rmtree(tmp, ignore_errors=True)
        if subprocess.run([BIN + 'scp' + EXE, '-q', '-r', *OPTIONS, f"{C['host']}:{'/' if ':' in folder else ''}{folder}/{name}/", tmp]).returncode: print('no results copied')
        else: shutil.rmtree(to, ignore_errors=True); os.replace(tmp, to); print('results in ' + to)
    sys.exit(code)


main(sys.argv[1:])
