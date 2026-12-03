"""Immutable private releases. Only the coordinator supplies a checkpoint and target memberships."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import ssl
import subprocess
import tempfile
import uuid

ABI = 'centaur-standalone-gtk4-1'
SYSTEMS = ('aarch64-linux', 'x86_64-linux')
DOMAIN = b'Centaur private application release v1\0'
MAX_ARTIFACT = 1024 * 1024
HASH = re.compile(r'[a-f0-9]{64}')
CHECKPOINT = re.compile(r'(?:[a-f0-9]{40}|[a-f0-9]{64})')
MANIFEST = Path(__file__).with_name('deploy-runtime-v1.json')

def deploy_system(system):
    if system == 'arm64-linux':  # Older Qt peers used this spelling.
        return 'aarch64-linux'
    return system if system in SYSTEMS else ''


def local_deploy_system():
    return deploy_system(platform.machine() + '-' + platform.system().lower())


def encode(value):
    return json.dumps(value, separators=(',', ':'), sort_keys=True, allow_nan=False).encode('ascii')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_limit(path, limit):
    with path.open('rb') as stream:
        value = stream.read(limit + 1)
    if len(value) > limit:
        raise ValueError('Release data exceeds the supported size.')
    return value


def project_id(value):
    if not isinstance(value, str) or str(uuid.UUID(value)) != value:
        raise ValueError('Invalid project identity.')
    return value


def app_id(project):
    return 'org.centaur.App' + uuid.UUID(project_id(project)).hex


def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_file(path, data):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        try:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
            os.replace(temp.name, path)
            fsync_dir(path.parent)
        finally:
            Path(temp.name).unlink(missing_ok=True)


def cert_pin(cert):
    return sha(ssl.PEM_cert_to_DER_cert(read_limit(cert, 16384).decode('ascii')))


def openssl(args, data):
    binary = json.loads(MANIFEST.read_bytes())['openssl']
    return subprocess.run([binary, *args], input=data, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, check=True, timeout=10).stdout


def icon_bytes(encoded):
    from PIL import Image
    raw = base64.b64decode(encoded, validate=True)
    if len(raw) > 320000:
        raise ValueError('The application icon is too large.')
    with Image.open(io.BytesIO(raw)) as image:
        if image.format != 'PNG' or max(image.size) > 1024 or min(image.size) < 1 or image.width != image.height:
            raise ValueError('Choose a square application icon.')
        image.load()
    return raw


def metadata(project, version, revision, name, targets, publisher):
    if type(version) != int or not 1 <= version <= 2147483647 or not CHECKPOINT.fullmatch(revision):
        raise ValueError('A saved application revision is required.')
    if not name or len(name) > 100 or name != name.strip() or not all(ch.isprintable() for ch in name):
        raise ValueError('Enter a single-line application name of up to 100 characters.')
    if not isinstance(targets, list) or not 1 <= len(targets) <= 64 or len(set(targets)) != len(targets):
        raise ValueError('Select the computers to receive this release.')
    for member in targets:
        if member != 'host':
            project_id(member)
    if not HASH.fullmatch(publisher):
        raise ValueError('Unknown publisher identity.')
    return dict(format=1, project=project, applicationId=app_id(project), version=version,
                revision=revision, name=name, targets=sorted(targets), publisher=publisher,
                runtime=ABI, systems=list(SYSTEMS))


def sign_release(meta, source, icon, key):
    from PIL import Image
    with Image.open(io.BytesIO(icon)) as original:
        small=original.convert('RGBA')
        small.thumbnail((80,80),Image.Resampling.LANCZOS)
        preview=io.BytesIO()
        small.save(preview,format='PNG')
    meta=dict(meta,sourceSHA256=sha(source),iconSHA256=sha(icon),
              iconPreview=base64.b64encode(preview.getvalue()).decode('ascii'))
    content = dict(meta, source=base64.b64encode(source).decode('ascii'),
                   icon=base64.b64encode(icon).decode('ascii'))
    payload = encode(content)
    signature = openssl(['dgst', '-sha256', '-sign', str(key)], DOMAIN + payload)
    artifact = encode(dict(content=content, signature=base64.b64encode(signature).decode('ascii')))
    if len(artifact) > MAX_ARTIFACT:
        raise ValueError('The release is too large to transfer.')
    return dict(meta, digest=sha(artifact)), artifact


def verify_release(artifact, offer, project, recipient, cert):
    """The certificate comes from local membership state, never from the package."""
    if len(artifact) > MAX_ARTIFACT or sha(artifact) != offer['digest']:
        raise ValueError('Release integrity check failed.')
    envelope = json.loads(artifact)
    content = dict(envelope['content'])
    image = content.pop('icon')
    source = content.pop('source')
    expected = metadata(project, offer['version'], offer['revision'], offer['name'],
                        offer['targets'], cert_pin(cert))
    expected.update(sourceSHA256=offer['sourceSHA256'],iconSHA256=offer['iconSHA256'],iconPreview=offer['iconPreview'])
    if content != expected or any(offer.get(k) != v for k, v in expected.items()) or recipient not in expected['targets']:
        raise ValueError('This release is not authorised for this project and computer.')
    signature = base64.b64decode(envelope['signature'], validate=True)
    public_key = openssl(['x509', '-pubkey', '-noout', '-in', str(cert)], b'')
    with tempfile.TemporaryDirectory() as folder:
        key, sig = Path(folder)/'public.pem', Path(folder)/'signature'
        key.write_bytes(public_key)
        sig.write_bytes(signature)
        openssl(['dgst', '-sha256', '-verify', str(key), '-signature', str(sig)],
                DOMAIN + encode(envelope['content']))
    raw = base64.b64decode(source, validate=True)
    if not raw or len(raw) > 256000:
        raise ValueError('Unsupported application source size.')
    icon = icon_bytes(image)
    if sha(raw) != expected['sourceSHA256'] or sha(icon) != expected['iconSHA256']:
        raise ValueError('The released source or artwork differs from its signed manifest.')
    return raw, icon


def release_file(project_path, digest):
    if not HASH.fullmatch(digest):
        raise ValueError('Unknown release digest.')
    return project_path / '.centaur' / 'releases' / (digest + '.json')
