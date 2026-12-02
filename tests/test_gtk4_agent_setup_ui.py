"""Exercise the real GTK controls with a disposable device, installer and bridge."""
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'gtk4/embedding'))


@unittest.skipUnless(os.environ.get('CENTAUR_GTK_PACKAGE') and
                     (os.environ.get('WAYLAND_DISPLAY') or os.environ.get('DISPLAY')),
                     'requires the native packaged GTK environment and display')
class SetupInterfaceTests(unittest.TestCase):
    def test_shared_setup_navigation_and_guest_routing(self):
        from gi.repository import GLib
        from shell import Centaur, Gtk
        from agent_install import AgentInstall
        from omp_test_fixture import blank_settings_fixture

        package = Path(os.environ['CENTAUR_GTK_PACKAGE'])
        self.assertTrue(package.is_dir())
        evidence = os.environ.get('CENTAUR_SETUP_CAPTURES')
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            key: str(Path(tmp)/key) for key in ('HOME', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME', 'XDG_DATA_HOME', 'XDG_STATE_HOME')
        }), patch('shell.Service') as bridge, patch('update_ui.check_update', return_value=None), patch('agent_install.AgentInstall') as factory:
            app = Centaur(Path(tmp))
            install = factory.return_value
            job = AgentInstall().snapshot()
            job.update(available=True, error='', message='')
            install.snapshot.side_effect = job.copy
            def start():
                job.update(phase='downloading', active=True, cancellable=True)
            install.start.side_effect = start
            app.register(None)
            app.activate()
            def pump():
                end = time.monotonic() + .15
                while time.monotonic() < end:
                    ctx = GLib.MainContext.default()
                    while ctx.iteration(False): pass
                    time.sleep(.005)
            def capture(name):
                pump()
                if evidence:
                    path = Path(evidence)
                    path.mkdir(parents=True, exist_ok=True)
                    widget = app.window
                    deadline = time.monotonic()+12
                    while True:
                        shot = Gtk.Snapshot.new()
                        Gtk.WidgetPaintable.new(widget).snapshot(shot,widget.get_width(),widget.get_height())
                        node=shot.to_node()
                        if node: break
                        self.assertLess(time.monotonic(),deadline,'GTK did not render the requested frame')
                        pump()
                    texture = widget.get_renderer().render_texture(node,None)
                    self.assertTrue(texture.save_to_png(str(path/(name+'.png'))))
            def click(name):
                widget=app.targets[name]
                self.assertTrue(widget.is_sensitive(),name)
                widget.emit('clicked')
            service = bridge.return_value
            service.send.return_value=True
            setup = app.agent_setup
            try:
                app.data.update(localAgentRuntime={'status':'missing'}, connected=True, author='Test participant')
                setup.refresh()
                self.assertEqual(app.targets['create-main'].centaur_label.get_text(), 'Set up agent')
                capture('projects-246-4699')
                click('join')
                self.assertIn('join',app.active_form.get_title().lower())
                app.dismiss_dialog(app.active_form)
                click('create-main')
                capture('initial-246-3511')
                click('setup-install')
                job.update(bytesDone=12_000_000, bytesTotal=20_000_000)
                setup.refresh()
                self.assertEqual(setup.modal_row.count.get_text(),'12.0 of 20.0 MB')
                self.assertFalse(setup.modal_action.get_sensitive())
                capture('progress-246-3547')
                click('setup-later')
                app.navigate('settings')
                self.assertTrue(setup.settings_row.bar.get_visible())
                self.assertEqual(setup.settings_row.count.get_text(),'12.0 of 20.0 MB')
                capture('settings-progress-246-3035')
                click('settings-agent-install')
                install.cancel.assert_called_once()
                install.start.assert_called_once()
                job.update(phase='cancelled', active=False, cancellable=False)
                setup.refresh()
                self.assertEqual(setup.settings_row.action.centaur_label.get_text(),'Retry')
                job.update(phase='failed', message='There is not enough space for the agent.')
                setup.refresh()
                self.assertIn('enough space',setup.settings_row.detail.get_text())
                click('settings-agent-install')
                self.assertEqual(install.start.call_count,2)
                job.update(phase='activating', cancellable=False)
                app.navigate('projects')
                click('create-main')
                self.assertFalse(setup.modal_row.action.get_sensitive())
                job.update(phase='installed',active=False)
                setup.refresh()
                self.assertTrue(any(c.args==('refreshAgentRuntime',) for c in service.send.call_args_list))
                app.data['localAgentRuntime']={'status':'ready','version':'19.3.0'}
                setup.refresh()
                capture('installed-246-3595')
                click('setup-install')
                self.assertEqual(app.page,'settings')
                self.assertIsNone(app.active_form)
                app.navigate('projects')
                click('create-main')
                self.assertEqual(app.page,'settings')
                self.assertEqual(install.start.call_count,2)
                executable=Path(tmp)/'omp'
                blank_settings_fixture(executable,Path(tmp)/'operations')
                app.data.update(type='snapshot', snapshotReady=True, agentExecutable=str(executable))
                app.settings.receive(app.data)
                def until(condition):
                    deadline=time.monotonic()+12
                    while not condition():
                        self.assertLess(time.monotonic(),deadline,'Settings operation timed out')
                        pump()
                until(lambda: app.settings.login_providers)
                self.assertEqual(app.settings.current_model,{})
                self.assertFalse(setup.ready())
                click('provider-anthropic')
                until(lambda: app.active_form and app.active_form.get_title()=='Confirm disposable connection')
                entry=app.window.get_focus()
                while entry and not isinstance(entry,Gtk.Entry): entry=entry.get_parent()
                self.assertIsNotNone(entry)
                entry.set_text('test')
                entry.emit('activate')
                until(lambda: 'model-option-anthropic/chosen' in app.targets)
                self.assertFalse(setup.ready())
                click('model-option-anthropic/chosen')
                until(lambda: any(c.args==('agentDefaults',) for c in service.send.call_args_list))
                save=next(c for c in service.send.call_args_list if c.args==('agentDefaults',))
                self.assertEqual(save.kwargs['model'],'anthropic/chosen')
                self.assertFalse(setup.ready())
                app.data['selectedModel']=save.kwargs['model']
                app.settings.receive({'type':'settingsSaved','success':True,'requestId':save.kwargs['requestId']})
                app.settings.receive(app.data)
                setup.refresh()
                self.assertEqual(app.page,'settings')
                self.assertEqual(app.targets['create-main'].centaur_label.get_text(),'Create')
                app.settings.scroll.get_vadjustment().set_value(0)
                capture('settings-installed-246-2580')
                app.navigate('projects')
                click('create-main')
                app.targets['create-name'].set_text('Unsubmitted project')
                app.targets['create-prompt'].get_buffer().set_text('Build Inkpad')
                app.data['localAgentRuntime']={'status':'missing'}
                job.update(phase='idle')
                setup.refresh()
                click('create-submit')
                capture('agent-required-246-3272')
                click('agent-required-later')
                self.assertEqual(app.active_form.get_title(),'Create a project')
                click('create-submit')
                click('agent-required-settings')
                self.assertIsNone(app.active_form)
                pump()
                app.settings.scroll.get_vadjustment().set_value(0)
                capture('settings-initial-246-3154')
                app.navigate('projects')
                self.assertIsNone(app.active_form)
                click('create')
                self.assertEqual(app.targets['create-name'].get_text(),'Unsubmitted project')
                buf=app.targets['create-prompt'].get_buffer()
                self.assertEqual(buf.get_text(*buf.get_bounds(),False),'Build Inkpad')
                self.assertFalse(any(c.args==('create',) for c in service.send.call_args_list))
                app.dismiss_dialog(app.active_form)
                app.project={'id':'fixture','agentName':'centaur'}
                text=app.editor.get_buffer()
                text.set_text('@centaur check the reference')
                refs=[{'type':'figma','url':'https://www.figma.com/design/fixture'}]
                app.composer_input.drafts['fixture']=refs
                app.update_send()
                app.send()
                self.assertEqual(app.active_form.get_title(),'Please set up your Centaur agent')
                click('agent-required-settings')
                self.assertEqual(text.get_text(*text.get_bounds(),False),'@centaur check the reference')
                self.assertEqual(app.composer_input.refs,refs)
                self.assertIsNone(app.pending_message)
                app.data.update(remote=True, sourcePath=str(Path(tmp)/'App.gtk.json'))
                app.send()
                pump()
                calls=[c for c in service.send.call_args_list if c.args==('message',)]
                self.assertEqual(len(calls),1)
                self.assertEqual(calls[0].kwargs['attachments'],refs)
                self.assertEqual(calls[0].kwargs['text'],'@centaur check the reference')
                app.pending_message=None
                app.data['remote']=False
                text.set_text('An ordinary message')
                app.update_send()
                app.send()
                self.assertIsNone(app.active_form)
                self.assertEqual(service.send.call_args.kwargs['text'],'An ordinary message')
            finally:
                job.update(active=False)
                app.close()
                app.window.destroy()
