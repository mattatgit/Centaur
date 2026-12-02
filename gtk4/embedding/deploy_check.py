"""Native release and membership checks using two disposable Centaur coordinators."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import uuid


class Client:
    def __init__(self, package, root):
        self.root = root
        self.snapshot = {}
        self.errors = []
        self.package = package
        env = dict(os.environ, CENTAUR_HOST=str(package/'bin/centaur-host'),
                   CENTAUR_DEPLOY_BROKER=str(package/'bin/centaur-deploy-broker'),
                   CENTAUR_GTK_RUNNER=str(package/'bin/centaur-gtk4-preview'))
        self.env = env
        self.proc = subprocess.Popen([package/'bin/centaur-gtk4-bridge','--data-dir',root],env=env,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        def read():
            for line in self.proc.stdout:
                event = json.loads(line)
                if event['type']=='snapshot': self.snapshot=event
                if event['type']=='error': self.errors.append(event['message'])
        self.thread = threading.Thread(target=read,daemon=True)
        self.thread.start()

    def send(self,kind,**fields):
        self.proc.stdin.write(json.dumps(dict(type=kind,**fields))+'\n')
        self.proc.stdin.flush()

    def wait(self,fn,description,seconds=60):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if self.proc.poll() is not None: break
            value=fn(self.snapshot)
            if value: return value
            time.sleep(.1)
        state=self.snapshot.get('project',{})
        raise AssertionError(f'{description}: {self.errors[-2:]} {state.get("deployJob",{}).get("phase","")} {state.get("deployJob",{}).get("error","")}')

    def close(self):
        if self.proc.stdin.closed:
            return
        self.proc.stdin.close()
        self.proc.wait(6)
        self.thread.join(2)
        subprocess.run([self.package/'bin/centaur-host','--stop','--data-dir',self.root],
                       env=self.env,timeout=10,stdout=subprocess.DEVNULL)


def main():
    from deploy_device import contents, decision, decide, folder, membership
    from deploy_install import install, installed, uninstall
    from deploy_release import release_file
    parser=argparse.ArgumentParser()
    parser.add_argument('package',type=Path)
    parser.add_argument('--editor',type=Path)
    parser.add_argument('--rotate-publisher',action='store_true',help='Rotate only the disposable Host identity and verify explicit re-enrolment.')
    parser.add_argument('--desktop-profile',type=Path,help='Create a new disposable profile for a subsequent standalone desktop check.')
    parser.add_argument('--transport',choices=('127.0.0.1','iroh'),default='127.0.0.1')
    args=parser.parse_args()
    package=args.package.resolve()
    if args.desktop_profile:
        import contextlib
        args.desktop_profile.mkdir(mode=0o700,parents=False,exist_ok=False)
        directory=contextlib.nullcontext(args.desktop_profile)
    else:
        directory=tempfile.TemporaryDirectory(prefix='centaur-deploy-acceptance-')
    with directory as tmp:
        root=Path(tmp)
        for env,relative in [('HOME','home'),('XDG_DATA_HOME','desktop'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache')]:
            path=root/relative; path.mkdir(mode=0o700); os.environ[env]=str(path)
        import sys
        fixture=root/'fixture-response.json'
        provider=root/'fixture-provider'
        from omp_test_fixture import CONFIGURED_SETTINGS,sample_app
        provider.write_text('#!'+sys.executable+'\n'+CONFIGURED_SETTINGS+'from pathlib import Path\nprint(Path('+repr(str(fixture))+').read_text())\n')
        provider.chmod(0o700)
        os.environ['CENTAUR_AGENT']=str(provider)
        host=Client(package,root/'host')
        guest=Client(package,root/'guest')
        try:
            host.wait(lambda s:s.get('snapshotReady'),'Host start')
            initial=json.loads(args.editor.read_bytes()) if args.editor else sample_app()
            fixture.write_text(json.dumps(dict(kind='proposal',message='Create the test editor',conflict=None,gtk=initial)))
            host.send('create',name='Private Editor',description='Create the test editor',generate=True)
            project=host.wait(lambda s:s['project']['id'] if s.get('project',{}).get('revision')==2 else None,'built project')
            if args.editor:
                path=Path(host.snapshot['sourcePath'])
                if path.read_bytes()!=args.editor.read_bytes():
                    path.write_bytes(args.editor.read_bytes())
                    subprocess.run(['git','-C',path.parent,'add','App.gtk.json'],check=True)
                    subprocess.run(['git','-C',path.parent,'-c','user.name=Test','-c','user.email=test@invalid','commit','-qm','Saved editor'],check=True)
            host.send('invite',address=args.transport)
            invitation=host.wait(lambda s:s.get('invitation'),'invitation')
            guest.send('join',code=invitation,name='Test Guest')
            participant=guest.wait(lambda s:s.get('participantId') if s.get('remote') and s.get('connected') else None,'guest membership')
            stopped=str(uuid.uuid4())
            host.send('deploy',job=stopped,projectId=project,name='Cancelled release',
                       baseRevision=host.snapshot['project']['revision'],targets=[participant])
            host.send('stopDeploy',projectId=project,job=stopped)
            host.send('stopDeploy',projectId=project,job=stopped)
            guest.wait(lambda s:s.get('project',{}).get('deployJob',{}).get('phase')=='cancelled','shared cancellation')
            assert not host.snapshot['project'].get('releases')
            job=str(uuid.uuid4())
            guest.send('deploy',job=job,projectId=project,name='Private Editor',baseRevision=host.snapshot['project']['revision'],
                       targets=['host',participant],instructions='Keep existing documents.')
            offer=guest.wait(lambda s:next(iter(s.get('apps',{}).values()),None),'signed Guest-initiated release')
            local=host.wait(lambda s:s.get('apps',{}).get(offer['digest']),'matching Host offer')
            assert offer['origin']==participant and offer['job']==job
            assert offer['outcomes']=={'host':'available',participant:'available'}
            assert not decision(host.root,local) and not decision(guest.root,offer) and not installed(project)
            decide(guest.root,offer,'deferred')
            guest.send('deployOutcome',projectId=project,digest=offer['digest'],outcome='deferred')
            host.wait(lambda s:s['apps'][offer['digest']]['outcomes'].get(participant)=='deferred','Not now')
            assert decision(guest.root,offer)=='deferred' and not decision(host.root,local) and not installed(project)
            decide(guest.root,offer,'install')
            guest.send('getRelease',projectId=project,digest=offer['digest'])
            artifact=release_file(folder(guest.root,offer),offer['digest'])
            guest.wait(lambda s:artifact.is_file(),'P2P transfer')
            raw,icon=contents(guest.root,offer)
            if args.editor: assert raw==args.editor.read_bytes()
            install(offer,raw,icon,lambda:membership(guest.root,offer))
            assert installed(project)['digest']==offer['digest']
            guest.send('deployOutcome',projectId=project,digest=offer['digest'],outcome='installed')
            host.wait(lambda s:s['apps'][offer['digest']]['outcomes'].get(participant)=='installed','receipt')
            assert host.snapshot['apps'][offer['digest']]['outcomes']['host']=='available' and not decision(host.root,local)
            if args.editor:
                # Model an invalid saved checkpoint in this disposable project only.
                def checkpoint(data, message):
                    path.write_bytes(data)
                    subprocess.run(['git','-C',path.parent,'-c','user.name=Test','-c','user.email=test@invalid',
                                    'commit','-qm',message,'--','App.gtk.json'],check=True)
                checkpoint(b'{}','Invalid saved application for packaging check')
                rejected=str(uuid.uuid4())
                host.send('deploy',job=rejected,projectId=project,name='Private Editor',
                          baseRevision=host.snapshot['project']['revision'],targets=[participant])
                host.wait(lambda s:s.get('project',{}).get('deployJob',{}).get('phase')=='failed','native validation failure')
                failure=host.snapshot['project']['deployJob']
                assert failure['id']==rejected and 'validation' in failure['error'] and len(host.snapshot['apps'])==1
                assert installed(project)['digest']==offer['digest']
                checkpoint(raw,'Restore the valid disposable editor')
            # A normal Build request commits the edit. The installed generation must stay byte-identical.
            bundle=json.loads(raw)
            bundle['width']+=20
            fixture.write_text(json.dumps(dict(kind='proposal',message='Widen editor by 20 pixels.',conflict=None,gtk=bundle)))
            base=host.snapshot['project']['revision']
            host.send('message',projectId=project,text='@build Widen this editor by 20 pixels.',clientId=str(uuid.uuid4()))
            host.wait(lambda s:s['project']['revision']>base,'saved Build change')
            from deploy_release import app_id
            from deploy_install import data_dir
            installation=data_dir()/'centaur-apps'/app_id(project)
            assert (installation/'current/App.gtk.json').read_bytes()==raw
            docs=data_dir()/'centaur-app-data'/app_id(project)/'Documents'
            docs.mkdir(parents=True,exist_ok=True)
            prefs=docs.parent/'.config'/'editor-preferences.json'
            prefs.parent.mkdir(exist_ok=True)
            prefs.write_text('{"wrap":true}')
            (docs/'test.md').write_text('Saved Markdown')
            job2=str(uuid.uuid4())
            guest.close()
            host.send('deploy',job=job2,projectId=project,name='Private Editor',baseRevision=host.snapshot['project']['revision'],
                      targets=[participant])
            host.wait(lambda s:s.get('project',{}).get('deployJob',{}).get('id')==job2 and
                      s['project']['deployJob']['phase']=='available','release offered while guest offline')
            guest=Client(package,root/'guest')
            guest.wait(lambda s:s.get('snapshotReady'),'guest relaunch')
            guest.send('open',projectId=project)
            guest.wait(lambda s:s.get('connected') and s.get('participantId')==participant,'reconnected original member')
            new=guest.wait(lambda s:next((v for v in s.get('apps',{}).values() if v['version']==2),None),'release 2 available')
            assert new['origin']=='host' and new['targets']==[participant] and new['digest'] not in host.snapshot.get('apps',{})
            assert not decision(guest.root,new)
            assert installed(project)['digest']==offer['digest']
            guest.send('getRelease',projectId=project,digest=new['digest'])
            guest.wait(lambda s:release_file(folder(guest.root,new),new['digest']).is_file(),'transferred update')
            changed,art=contents(guest.root,new)
            assert json.loads(changed)['width']==bundle['width']
            decide(guest.root,new,'install')
            install(new,changed,art,lambda:membership(guest.root,new))
            install(new,changed,art,lambda:membership(guest.root,new))
            assert installed(project)['version']==2 and (docs/'test.md').read_text()=='Saved Markdown'
            uninstall(project)
            assert not installed(project) and (docs/'test.md').read_text()=='Saved Markdown'
            install(new,changed,art,lambda:membership(guest.root,new))
            assert installed(project)['digest']==new['digest']
            assert prefs.read_text()=='{"wrap":true}'
            offer=new
            if args.rotate_publisher:
                old_member=participant
                host.close()
                guest.wait(lambda s:not s.get('connected'),'Host disconnected for key rotation')
                for name in ('certificate.pem','key.pem'):
                    key=root/'host/network'/name
                    key.rename(key.with_suffix('.previous'))
                host=Client(package,root/'host')
                host.wait(lambda s:s.get('snapshotReady'),'rotated Host')
                host.send('open',projectId=project)
                host.wait(lambda s:s.get('project',{}).get('id')==project,'saved host project')
                host.send('invite',address=args.transport)
                invitation=host.wait(lambda s:s.get('invitation'),'new invitation')
                guest.wait(lambda s:any('identity changed' in error.lower() for error in guest.errors),
                           'old membership refused changed publisher',90)
                guest.send('join',code=invitation,name='Re-enrolled Guest')
                participant=guest.wait(lambda s:s.get('participantId') if s.get('connected') and s.get('remote') and
                                       s.get('participantId')!=old_member else '', 'new authenticated membership')
                host.send('deploy',job=str(uuid.uuid4()),projectId=project,name='Private Editor',
                          baseRevision=host.snapshot['project']['revision'],targets=[participant])
                rotated=guest.wait(lambda s:next((v for v in s.get('apps',{}).values() if v['version']==3),None),
                                   'offer from re-enrolled publisher')
                assert rotated['publisher']!=new['publisher']
                guest.send('getRelease',projectId=project,digest=rotated['digest'])
                guest.wait(lambda s:release_file(folder(guest.root,rotated),rotated['digest']).is_file(),'new signed artifact')
                data,art=contents(guest.root,rotated)
                try: install(rotated,data,art,lambda:membership(guest.root,rotated))
                except ValueError as error: assert 'publisher changed' in str(error)
                else: raise AssertionError('A changed publisher replaced an installed application')
                assert installed(project)['digest']==new['digest']
                uninstall(project)
                decide(guest.root,rotated,'install')
                install(rotated,data,art,lambda:membership(guest.root,rotated))
                assert (docs/'test.md').read_text()=='Saved Markdown'
                offer=rotated
                print('PASS changed Host refused, new invitation established membership, replacement required explicit reinstall',flush=True)
            host.send('stopSharing',projectId=project)
            guest.wait(lambda s:s.get('endedShares'),'revocation')
            try: membership(guest.root,offer)
            except (OSError,ValueError): pass
            else: raise AssertionError('Revoked membership still has release access')
            assert installed(project)['digest']==offer['digest']
            if args.desktop_profile:
                (root/'desktop-check.json').write_text(json.dumps(dict(applicationId=app_id(project),version=2,
                                                                      width=bundle['width'],height=bundle['height'])))
            else:
                uninstall(project)
                assert not installed(project)
            print('PASS repeated cancellation, direct Guest and Host deployment, independent recipient consent, signed saved revision, P2P transfer, native install and receipt, Build fixture edit, offline offer on reconnect, explicit release 2, idempotent update, reinstall with preserved document and revocation',flush=True)
        finally:
            guest.close(); host.close()


if __name__=='__main__': main()


def check_interface(evidence=None):
    import tempfile
    from gi.repository import GLib, Gtk
    from shell import Centaur
    package=Path(os.environ['CENTAUR_GTK_PACKAGE'])
    with tempfile.TemporaryDirectory(prefix='centaur-deploy-ui-') as temp:
        root=Path(temp)
        for env in ('HOME','XDG_DATA_HOME','XDG_CONFIG_HOME','XDG_CACHE_HOME'):
            target=root/env
            target.mkdir()
            os.environ[env]=str(target)
        workspace=root/'workspace'
        workspace.mkdir()
        from omp_test_fixture import build_app_fixture
        provider=root/'sample-provider'
        build_app_fixture(provider)
        os.environ['CENTAUR_AGENT']=str(provider)
        app=Centaur(workspace,None,None)
        result=[]
        exceptions = []
        import sys
        hook = sys.excepthook
        def record(kind, value, traceback):
            exceptions.append(kind.__name__)
            hook(kind,value,traceback)
        sys.excepthook=record
        if evidence: evidence.mkdir(parents=True,exist_ok=True)
        def capture(name):
            if not evidence:
                return True
            widget=app.root_overlay
            if not widget.get_mapped() or min(widget.get_width(),widget.get_height()) <= 0:
                return False
            shot=Gtk.Snapshot.new()
            Gtk.WidgetPaintable.new(widget).snapshot(shot,widget.get_width(),widget.get_height())
            node=shot.to_node()
            if node is None:
                return False
            assert app.window.get_renderer().render_texture(node,None).save_to_png(str(evidence/(name+'.png')))
            return True
        def start():
            app.navigate('apps')
            assert app.deployment.empty.get_visible()
            app.service.send('create',name='Release Preview',description='Create the test app',generate=True)
            GLib.timeout_add(200,form)
            return False
        def form():
            if not app.project or app.project.get('creationPending'): return True
            app.navigate('workspace')
            app.deployment.form()
            GLib.timeout_add(500,submit)
            return False
        def submit():
            if not capture('deploy-form'): return True
            assert app.targets['deploy-name'].get_text()=='Release Preview'
            assert app.targets['deploy-submit'].get_sensitive()
            app.targets['deploy-submit'].emit('clicked')
            app.targets['deploy-close'].emit('clicked')
            GLib.timeout_add(200,offer)
            return False
        def offer():
            if app.project.get('deployJob',{}).get('phase')=='failed':
                app.quit(); return False
            if 'app-not-now' not in app.targets: return True
            GLib.timeout_add(400,defer)
            return False
        def defer():
            if not capture('install-consent'): return True
            app.targets['app-not-now'].emit('clicked')
            app.navigate('apps')
            GLib.timeout_add(400,finish)
            return False
        def finish():
            if not capture('apps-available'): return True
            assert not app.deployment.empty.get_visible()
            assert any(row.has_css_class('deploy-card') for _,row,_,_,_ in app.message_widgets.values())
            assert len(app.deployment.cards.cards)==1
            result.append(True)
            app.quit()
            return False
        GLib.timeout_add(900,start)
        GLib.timeout_add_seconds(60,lambda:(app.quit(),False)[1])
        try:
            app.run([])
            assert result and not exceptions, 'Native Deploy flow did not finish cleanly: '+str(exceptions)
            print('PASS native empty state, Deploy form, close during preparation, Not now and available tile',flush=True)
        finally:
            sys.excepthook=hook
            if hasattr(app,'service'): app.service.close()
            subprocess.run([package/'bin/centaur-host','--stop','--data-dir',workspace],check=False,timeout=10)
    return 0
