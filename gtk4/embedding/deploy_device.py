"""User decisions belong to the recipient's local profile, including when a project is reopened."""
import json
from pathlib import Path

from deploy_install import data_dir, installed
from deploy_release import (HASH, MAX_ARTIFACT, app_id, atomic_file, cert_pin, encode,
                            project_id, read_limit, release_file, verify_release)


def folder(root, offer):
    return Path(root)/('shared' if offer['remote'] else 'projects')/project_id(offer['project'])


def decision_file(root, offer):
    digest = offer['digest']
    if not HASH.fullmatch(digest):
        raise ValueError('Invalid release identity.')
    member = offer['member']
    if member != 'host':
        project_id(member)
    return Path(root)/'deployment-decisions'/project_id(offer['project'])/member/(digest+'.json')


def decision(root, offer):
    try:
        return json.loads(decision_file(root, offer).read_bytes())['choice']
    except FileNotFoundError:
        return ''


def decide(root, offer, choice):
    if choice not in ('deferred','cancelled','install','installed','failed','uninstalled'):
        raise ValueError('Invalid installation decision.')
    atomic_file(decision_file(root, offer), encode(dict(choice=choice, digest=offer['digest'],
                                                       project=offer['project'], member=offer['member'])))


def membership(root, offer):
    path = folder(root, offer)
    if offer['remote']:
        connection = json.loads((path/'connection.json').read_bytes())
        cert = path/'publisher.pem'
        if (connection.get('project') != offer['project'] or connection.get('ended') or connection.get('leaving')
                or not connection.get('memberToken') or connection.get('memberId') != offer['member']
                or connection.get('pin') != cert_pin(cert)):
            raise ValueError('This project membership has ended or changed.')
        state = json.loads((path/'snapshot.json').read_bytes())['state']
    else:
        cert = Path(root)/'network/certificate.pem'
        state = json.loads((path/'.centaur/state.json').read_bytes())
    current = state.get('releases', {}).get(offer['digest'], {})
    if (state.get('id') != offer['project'] or current.get('publisher') != cert_pin(cert)
            or offer['member'] not in current.get('targets', ())):
        raise ValueError('This release is no longer offered to this computer.')
    return cert


def contents(root, offer):
    cert = membership(root, offer)
    raw = read_limit(release_file(folder(root, offer), offer['digest']), MAX_ARTIFACT)
    return verify_release(raw, offer, offer['project'], offer['member'], cert)


def local_apps():
    apps = {}
    for entry in (data_dir()/'centaur-apps').glob('org.centaur.App*'):
        try:
            import uuid
            project = str(uuid.UUID(hex=entry.name.removeprefix('org.centaur.App')))
            record = installed(project)
            if record and app_id(project) == entry.name:
                apps[project] = record
        except (OSError, ValueError, KeyError):
            continue
    return apps
