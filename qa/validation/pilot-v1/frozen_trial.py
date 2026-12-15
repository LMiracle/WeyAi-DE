"""Use an independent extraction of the approved trial. Never attach to the presenter's seat."""
from contextlib import contextmanager
from pathlib import Path
import hashlib, json, sys, tempfile, zipfile

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT/'qa/verification'))
import ledger


def require(value, code):
    if not value:
        raise AssertionError(code)


def attempt(key):
    spec = ledger.load(ledger.HERE/'gates.json')[key]
    fp, identity = ledger.fingerprint(spec)
    run = ledger.RUNS/key/fp
    require((run/'start.json').exists() and not (run/'result.json').exists(), 'LEDGER_ONLY')
    require(ledger.load(run/'start.json')['identity'] == identity, 'START_DRIFT')
    package, = [f for f in spec['inputs'] if f.startswith('dist/WeyAi-DE-v1.0-local-')]
    sha = identity['inputs'][package]
    require(sha == spec['archive_sha256'], 'ARCHIVE_DRIFT')
    return run, ROOT/package, spec


def source_scene(folder, spec):
    where = ROOT/folder
    require(ledger.inspect_run(where) == 'PASS', 'PRIOR_OUTCOME')
    result = ledger.load(where/'result.json')
    start = ledger.load(where/'start.json')
    require(result['exit_code'] == 0 and result['fingerprint'] == where.name, 'PRIOR_EXIT')
    ident = start['identity']
    require(hashlib.sha256(ledger.canonical(ident)).hexdigest() == where.name, 'PRIOR_IDENTITY')
    prior = ident['gate']
    require(prior['archive_sha256'] == spec['archive_sha256'] and
            all(ledger.digest(ROOT/k) == h for k,h in ident['inputs'].items()), 'PRIOR_FILES')
    scene = ledger.load(where/'scene.json')
    require(scene['archive'] == spec['archive_sha256'] and scene['stage'] == 'done' and
            scene['checked'] and scene['tree_removed'] and scene['exit'] == scene['private_exit'] == 0 and
            all(scene['cleanup'][k] for k in ('scope','slot','windows','local_model')), 'PRIOR_SCENE')
    require(ledger.digest(where/'receipt.json') == scene['receipt'] == spec['business_receipt_sha256'], 'PRIOR_RECEIPT')
    return scene, ledger.load(where/'receipt.json')


@contextmanager
def extraction(package, spec, proof):
    temp = None
    try:
        with tempfile.TemporaryDirectory(dir=ROOT.parent, prefix='WeyAi-DE-check-') as folder:
            temp = Path(folder)
            require(not temp.resolve().is_relative_to(ROOT) and not any(temp.iterdir()), 'EMPTY_ROOT')
            with package.open('rb') as stream:
                require(hashlib.file_digest(stream,'sha256').hexdigest() == spec['archive_sha256'], 'ARCHIVE_DRIFT')
                stream.seek(0)
                with zipfile.ZipFile(stream) as z:
                    names = z.namelist()
                    require(len(names) == len(set(k.casefold() for k in names)), 'DUPLICATE_MEMBER')
                    for k in names:
                        require(not set(('..','.')).intersection(k.split('/')) and ':' not in k and chr(92) not in k
                                and not k.startswith('/') and (temp/k).resolve().is_relative_to(temp), 'MEMBER_PATH')
                    z.extractall(temp)
            manifest = temp/'manifest.json'
            proof['manifest'] = ledger.digest(manifest)
            require(proof['manifest'] == spec['manifest_sha256'], 'MANIFEST_DRIFT')
            doc = ledger.load(manifest)
            require(set(names) == set(doc['files']) | {'Start.cmd','manifest.json'}, 'ZIP_MEMBERS')
            require(all(ledger.digest(temp/k) == v for k,v in doc['files'].items()), 'INPUT_DRIFT')
            yield temp, doc
    finally:
        proof['tree_removed'] = temp is not None and not temp.exists()
