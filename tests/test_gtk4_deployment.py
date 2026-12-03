import base64
import errno
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import uuid

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'gtk4/embedding'))
import deploy_install as device
import deploy_release as releases

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()
        self.project,self.member=str(uuid.uuid4()),str(uuid.uuid4())
        self.runtime=self.root/'runtime-1'
        launcher=self.runtime/'bin/standalone-launch'
        launcher.parent.mkdir(parents=True)
        launcher.touch()
        env=patch.dict(os.environ,XDG_DATA_HOME=str(self.root/'data'))
        env.start(); self.addCleanup(env.stop)
        self.offer=dict(project=self.project,digest='a'*64,version=1,name='Sketch',publisher='c'*64)

    def test_desktop_commands_advertise_only_validated_file_support(self):
        identity = releases.app_id(self.project)
        for types in ((), ('text/markdown',)):
            entry = device.desktop_entry(self.root, identity, 'My App', types).decode()
            self.assertIn(f'about {identity}', entry)
            self.assertEqual('MimeType=text/markdown;\n' in entry, bool(types))
            self.assertEqual(f'open {identity} %f\n' in entry, bool(types))
            self.assertEqual('[Desktop Action OpenDocument]' in entry, bool(types))

    def test_recipient_system_aliases_match_the_signed_runtime_platforms(self):
        for advertised, expected in [('arm64-linux','aarch64-linux'), ('aarch64-linux','aarch64-linux'),
                                     ('x86_64-linux','x86_64-linux'), ('arm64-darwin',''), ('i686-linux',''), (None,'')]:
            with self.subTest(advertised=advertised):
                self.assertEqual(releases.deploy_system(advertised), expected)

    @unittest.skipUnless(os.getenv('DISPLAY') or os.getenv('WAYLAND_DISPLAY'), 'GTK display required')
    def test_guest_deploy_form_selects_remote_arm_host_when_its_capability_arrives(self):
        try:
            import gi
            gi.require_version('Gtk','4.0')
            gi.require_version('Gdk','4.0')
            gi.require_version('Rsvg','2.0')
            from gi.repository import Gtk
        except (ImportError, ValueError):
            self.skipTest('The packaged GTK runtime is required')
        Gtk.init()
        # The Guest's local machine cannot determine the architecture of its Host.
        people = [dict(id='host', name='Host'), dict(id=self.member, name='Guest', system='x86_64-linux')]
        project = dict(id=self.project, appFormat='gtk4-v1', name='Inkpad', revision=5,
                       sharing=dict(participants=people))
        owner = SimpleNamespace(
            root=self.root, project=project, data=dict(remote=True, participantId=self.member),
            targets={}, stack=Gtk.Stack(), window=Gtk.Window(), service=Mock(),
            dialog=Mock(return_value=(Mock(closed=False), Gtk.Box())),
        )
        self.addCleanup(owner.window.destroy)
        assets = Path(__file__).resolve().parents[1]/'assets/figma'
        with patch.dict(os.environ, CENTAUR_GTK_ASSETS=str(assets)):
            import deploy_ui
            view = deploy_ui.DeploymentView(owner)
            view.form()
            host = 'deploy-target-host'
            guest = 'deploy-target-' + self.member
            def assert_first_local(local, other):
                local_row = owner.targets[local].get_parent()
                self.assertEqual(local_row.get_parent().get_first_child(), local_row)
                self.assertEqual(local_row.get_next_sibling(), owner.targets[other].get_parent())
                self.assertEqual(owner.targets[local].get_prev_sibling().get_text(), 'This computer')

            assert_first_local(guest, host)
            self.assertTrue(owner.targets[guest].get_active())
            self.assertFalse(owner.targets[host].get_sensitive())
            owner.targets['deploy-name'].set_text('My release')
            people[0]['system'] = 'arm64-linux'
            view.update_form()
            self.assertTrue(owner.targets[host].get_sensitive())
            owner.targets[host].set_active(True)
            people[0]['system'] = 'aarch64-linux'
            view.update_form()
            assert_first_local(guest, host)
            self.assertTrue(owner.targets[host].get_active())
            people[0]['system'] = 'arm64-darwin'
            view.update_form()
            self.assertFalse(owner.targets[host].get_sensitive())
            self.assertFalse(owner.targets[host].get_active())
            people[0]['system'] = 'arm64-linux'
            view.update_form()
            owner.targets[host].set_active(True)
            self.assertTrue(owner.targets[guest].get_active())
            owner.targets['deploy-submit'].emit('clicked')
            args, fields = owner.service.send.call_args
            self.assertEqual(args, ('deploy',))
            self.assertEqual(fields['name'], 'My release')
            self.assertCountEqual(fields['targets'], ['host', self.member])

            people.reverse()
            owner.data = dict(remote=False)
            view.form()
            assert_first_local(host, guest)
            self.assertTrue(owner.targets[host].get_active())
            self.assertFalse(owner.targets[guest].get_active())

    @unittest.skipUnless(shutil.which('openssl'),'OpenSSL is required for signature verification')
    def test_release_is_bound_to_project_member_revision_and_independent_publisher_trust(self):
        try: from PIL import Image
        except ImportError: self.skipTest('The packaged Python supplies Pillow')
        manifest=self.root/'manifest'
        manifest.write_text(json.dumps(dict(openssl=shutil.which('openssl'))))
        def pair(prefix):
            cert=self.root/(prefix+'.pem')
            key=self.root/(prefix+'.key')
            subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
                            '-subj','/CN=Disposable','-keyout',str(key),'-out',str(cert)],check=True,capture_output=True)
            return cert,key
        cert,key=pair('host')
        foreign,_=pair('other')
        record=releases.metadata(self.project,1,'a'*40,'Sketch',[self.member],releases.cert_pin(cert))
        with patch.object(releases,'MANIFEST',manifest):
            offer,artifact=releases.sign_release(record,b'{}',PNG,key)
            self.assertEqual(releases.verify_release(artifact,offer,self.project,self.member,cert),(b'{}',PNG))
            for data,claim,project,who,publisher in (
                    (artifact+b' ',offer,self.project,self.member,cert),
                    (artifact,dict(offer,version=2),self.project,self.member,cert),
                    (artifact,offer,str(uuid.uuid4()),self.member,cert),
                    (artifact,offer,self.project,'host',cert),
                    (artifact,offer,self.project,self.member,foreign)):
                with self.assertRaises(ValueError):
                    releases.verify_release(data,claim,project,who,publisher)
            envelope=json.loads(artifact)
            envelope['content']['source']=base64.b64encode(b'changed').decode()
            raw=releases.encode(envelope)
            with self.assertRaises(subprocess.CalledProcessError):
                releases.verify_release(raw,dict(offer,digest=releases.sha(raw)),self.project,self.member,cert)

    def test_interruption_disk_error_and_cross_runtime_rollback(self):
        doc=device.data_dir()/'centaur-app-data'/releases.app_id(self.project)/'Documents'/'sample.md'
        doc.parent.mkdir(parents=True); doc.write_text('saved text')
        cfg=dict(runtime=str(self.runtime))
        with patch.object(device,'runtime_config',return_value=cfg), patch.object(device,'pin_runtime'), patch.object(device,'validate'):
            device.install(self.offer,b'one',PNG,lambda:None)
            old=dict(self.offer)
            new=dict(self.offer,version=2,digest='b'*64,name='Renamed')
            root=device.data_dir()/'centaur-apps'/releases.app_id(self.project)
            desktop=next((device.data_dir()/'applications').glob('*.desktop'))
            old_desktop=desktop.read_bytes()
            runtime2=self.root/'runtime-2'
            shutil.copytree(self.runtime,runtime2)
            cfg['runtime']=str(runtime2)
            def full(): raise OSError(errno.ENOSPC,'disk full')
            with self.assertRaises(OSError): device.install(new,b'two',PNG,full)
            self.assertEqual(device.installed(self.project),old)
            device.install(new,b'two',PNG,lambda:None)
            device.install(new,b'two',PNG,lambda:None)
            releases.atomic_file(root/'activating',old['digest'].encode())
            self.assertEqual(device.installed(self.project),old)
            with device.lock(root): device.recover(root,desktop)
            self.assertEqual((root/'current/runtime').resolve(),self.runtime)
            self.assertEqual(desktop.read_bytes(),old_desktop)
            with self.assertRaises(InterruptedError): device.install(new,b'two',PNG,lambda:None,lambda:True)
            self.assertEqual(device.installed(self.project),old)
            device.uninstall(self.project)
            self.assertFalse(desktop.exists())
            self.assertEqual(doc.read_text(),'saved text')
            device.install(old,b'one',PNG,lambda:None)
            self.assertEqual(doc.read_text(),'saved text')
