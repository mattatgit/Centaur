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
    def check_provider_refresh_and_browser_completion(self,app,audit,until,click):
        settings=app.settings
        retry=app.targets['provider-retry']
        self.assertNotIn('provider-refresh',app.targets)
        self.assertFalse(retry.get_visible())
        audit.with_suffix('.read-error').touch()
        app.navigate('projects'); app.navigate('settings')
        until(retry.get_visible)
        audit.with_suffix('.read-error').unlink()
        click('provider-retry')
        until(lambda: not settings.refreshing)
        self.assertFalse(retry.get_visible())

        # The fixture deliberately keeps its external catalog in process
        # memory, as OMP does. Reopening must observe an out-of-process login.
        audit.with_suffix('.external').touch()
        app.navigate('projects'); app.navigate('settings')
        until(lambda: 'model-option-openai-codex/gpt-6.2-astra' in app.targets)
        self.assertIn('model-option-openai-codex/gpt-6.2-sol',app.targets)
        audit.with_suffix('.external').unlink()
        app.navigate('projects'); app.navigate('settings')
        until(lambda: 'model-option-openai-codex/gpt-6.2-astra' not in app.targets)

        audit.with_suffix('.browser').touch()
        with patch('settings_ui.Gio.AppInfo.launch_default_for_uri') as launch:
            click('provider-anthropic')
            until(settings.manual_code.get_visible)
            launch.assert_called_once()
            self.assertIsNone(app.active_form)
            with patch.object(settings.rpc,'answer',wraps=settings.rpc.answer) as answer:
                settings.auth_event({'method':'cancel','targetId':'unrelated'})
                self.assertTrue(settings.manual_code.get_visible())
                settings.auth_event({'method':'cancel','targetId':'fixture-confirm'})
                self.assertFalse(settings.manual_code.get_visible())
                settings.auth_event({'method':'input','id':'second-prompt','title':'Manual fallback'})
                self.assertIsNone(app.active_form)
                click('provider-manual-code')
                self.assertEqual(app.active_form.get_title(),'Manual fallback')
                audit.with_suffix('.browser-complete').touch()
                until(lambda: 'model-option-anthropic/chosen' in app.targets)
                self.assertIsNone(app.active_form)
                self.assertFalse(settings.manual_code.get_visible())
                answer.assert_not_called()
        audit.with_suffix('.browser').unlink()
        click('provider-anthropic')
        until(lambda: app.active_form and app.active_form.get_title()=='Disconnect account')
        account=next(child for child in app.active_form.content
                     if getattr(child,'centaur_label',None) and child.centaur_label.get_text()=='Disposable account')
        account.emit('clicked')
        until(lambda: 'model-option-anthropic/chosen' not in app.targets)
        self.assertFalse(retry.get_visible())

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
            def check_action_hover(action, name):
                from gi.repository import Graphene
                from PIL import Image
                row=action.get_parent()
                ok,bounds=row.compute_bounds(app.settings_inner)
                self.assertTrue(ok)
                app.settings.scroll.get_vadjustment().set_value(max(0,bounds.get_y()-64))
                pump()
                def action_bounds():
                    ok,bounds=action.compute_bounds(row)
                    self.assertTrue(ok)
                    return (row.get_height(),round(bounds.get_y()),round(bounds.get_height()))
                expected=(64,16,32) if action==setup.settings_row.action else (48,8,32)
                self.assertEqual(action_bounds(),expected)
                def background():
                    snapshot=Gtk.Snapshot.new()
                    Gtk.WidgetPaintable.new(action).snapshot(snapshot,action.get_width(),action.get_height())
                    area=Graphene.Rect().init(0,0,action.get_width(),action.get_height())
                    texture=app.window.get_renderer().render_texture(snapshot.to_node(),area)
                    sample=Path(tmp)/'action-sample.png'
                    self.assertTrue(texture.save_to_png(str(sample)))
                    with Image.open(sample) as image:
                        return image.convert('RGBA').getchannel('A')
                self.assertEqual(background().getpixel((5,8)),0)
                capture(name+'-rest')
                row.set_state_flags(Gtk.StateFlags.PRELIGHT,False)
                pump()
                pixels=background()
                self.assertEqual(action_bounds(),expected)
                self.assertEqual(pixels.getpixel((5,8)),255)
                self.assertEqual(pixels.getpixel((0,0)),0)
                self.assertEqual(pixels.getpixel((8,0)),255)
                capture(name+'-row-hover')
                if action==setup.settings_row.action:
                    job['available']=False
                    setup.refresh()
                else:
                    action.set_sensitive(False)
                pump()
                self.assertFalse(action.is_sensitive())
                self.assertEqual(background().getpixel((5,8)),0)
                if action==setup.settings_row.action:
                    job['available']=True
                    setup.refresh()
                else:
                    action.set_sensitive(True)
                row.unset_state_flags(Gtk.StateFlags.PRELIGHT)
                app.settings.scroll.get_vadjustment().set_value(0)
                pump()
            service = bridge.return_value
            service.send.return_value=True
            setup = app.agent_setup
            try:
                app.data.update(localAgentRuntime={'status':'missing'}, connected=True, author='Test participant')
                setup.refresh()
                self.assertEqual(app.targets['create-main'].centaur_label.get_text(), 'Set up agent')
                capture('projects-246-4699')
                def open_project_menu(expected):
                    arrow=app.targets['project-menu']
                    self.assertTrue(arrow.get_mapped())
                    arrow.popup();pump()
                    actual=[item.centaur_label.get_text() for item in app.targets['create-actions'] if item.get_mapped()]
                    self.assertEqual(actual,expected)
                open_project_menu(['Set up agent','Join project'])
                click('setup-option')
                self.assertEqual(app.page,'settings')
                self.assertIsNone(app.active_form)
                self.assertTrue(app.updates.status.get_selectable())
                self.assertIs(app.updates.chip.get_child(),app.updates.version)
                app.navigate('projects')
                link=app.empty_projects.status
                self.assertEqual(link.get_text(),'Join a project or set up your agent to start')
                self.assertIn('>Join a project</a>',link.get_label())
                self.assertTrue(link.emit('activate-link','centaur:join'))
                self.assertIn('join',app.active_form.get_title().lower())
                def join_geometry():
                    pump()
                    card=app.active_form.content
                    ok,bounds=app.join_submit.compute_bounds(card)
                    self.assertTrue(ok)
                    self.assertEqual(round(card.get_width()-bounds.get_x()-bounds.get_width()),24)
                    return bounds.get_x()
                join_at=join_geometry()
                capture('join-51-1453')
                app.join_problem.set('This invitation has already been used.',True)
                self.assertEqual(join_geometry(),join_at)
                capture('join-inline-error')
                app.join_problem.clear()
                self.assertEqual(join_geometry(),join_at)
                app.dismiss_dialog(app.active_form)
                app.data['projects']=[{'id':'joined'}]
                setup.refresh()
                open_project_menu(['Set up agent','Join project'])
                click('join')
                self.assertEqual(app.active_form.get_title(),'Join a project')
                app.dismiss_dialog(app.active_form)
                app.data['projects']=[]
                setup.refresh()
                app.navigate('settings')
                pump()
                check_action_hover(setup.settings_row.action,'settings-install-action')
                check_action_hover(app.targets['settings-open-folder'],'settings-folder-action')
                app.navigate('projects')
                click('create-main')
                self.assertEqual(app.page,'settings')
                self.assertIsNone(app.active_form)
                click('settings-agent-install')
                self.assertFalse(setup.settings_row.bar.get_visible())
                app.navigate('projects')
                job.update(bytesDone=12_000_000, bytesTotal=20_000_000)
                setup.refresh()
                app.navigate('settings')
                self.assertTrue(setup.settings_row.bar.get_visible())
                self.assertEqual(setup.settings_row.count.get_text(),'12.0 of 20.0 MB')
                capture('settings-progress-246-3035')
                click('settings-agent-install')
                install.cancel.assert_called_once()
                install.start.assert_called_once()
                job.update(phase='cancelled', active=False, cancellable=False, message='Installation cancelled.')
                setup.refresh()
                self.assertEqual(setup.settings_row.action.centaur_label.get_text(),'Retry')
                self.assertFalse(setup.settings_row.detail.get_visible())
                job.update(phase='failed', message='There is not enough space for the agent.')
                setup.refresh()
                self.assertIn('enough space',setup.settings_row.detail.get_text())
                click('settings-agent-install')
                self.assertEqual(install.start.call_count,2)
                job.update(phase='activating', cancellable=False)
                app.navigate('projects')
                click('create-main')
                self.assertFalse(setup.settings_row.action.get_sensitive())
                self.assertFalse(setup.settings_row.bar.get_visible())
                job.update(phase='installed',active=False)
                setup.refresh()
                self.assertTrue(any(c.args==('refreshAgentRuntime',) for c in service.send.call_args_list))
                app.data['localAgentRuntime']={'status':'ready','version':'19.3.0'}
                setup.refresh()
                capture('installed-246-3595')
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
                self.check_provider_refresh_and_browser_completion(app,Path(tmp)/'operations',until,click)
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
                self.assertTrue(app.targets['project-menu'].get_visible())
                self.assertEqual(app.empty_projects.status.get_text(),'Create, import or join one')
                app.settings.scroll.get_vadjustment().set_value(0)
                capture('settings-installed-246-2580')
                app.navigate('projects')
                pump()
                open_project_menu(['Create project','Import project','Join project'])
                app.targets['project-menu'].popdown()
                click('create-main')
                app.targets['create-name'].set_text('Unsubmitted project')
                app.targets['create-prompt'].get_buffer().set_text('Build Inkpad')
                app.data['localAgentRuntime']={'status':'missing'}
                job.update(phase='idle')
                setup.refresh()
                click('create-submit')
                self.assertEqual(app.page,'settings')
                self.assertIsNone(app.active_form)
                pump()
                app.settings.scroll.get_vadjustment().set_value(0)
                capture('settings-initial-246-3154')
                app.navigate('projects')
                self.assertIsNone(app.active_form)
                app.data['localAgentRuntime']={'status':'ready','version':'19.3.0'}
                setup.refresh()
                pump()
                open_project_menu(['Create project','Import project','Join project'])
                click('create')
                self.assertEqual(app.targets['create-name'].get_text(),'Unsubmitted project')
                buf=app.targets['create-prompt'].get_buffer()
                self.assertEqual(buf.get_text(*buf.get_bounds(),False),'Build Inkpad')
                self.assertFalse(any(c.args==('create',) for c in service.send.call_args_list))
                app.dismiss_dialog(app.active_form)
                app.data['localAgentRuntime']={'status':'missing'}
                setup.refresh()
                app.project={'id':'fixture','agentName':'centaur'}
                text=app.editor.get_buffer()
                text.set_text('@centaur check the reference')
                refs=[{'type':'figma','url':'https://www.figma.com/design/fixture'}]
                app.composer_input.drafts['fixture']=refs
                app.update_send()
                app.send()
                self.assertEqual(app.page,'settings')
                self.assertIsNone(app.active_form)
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
                # Open the project with an existing prompt twice. History stays selectable
                # on demand while keyboard focus goes to the composer on each entry.
                app.pending_message=None
                app.project['messages']=[{'id':'initial','kind':'human','author':'Test participant','text':'Build Inkpad'}]
                app.refresh_messages()
                for _ in range(2):
                    app.navigate('projects'); app.open_project('fixture'); pump()
                    self.assertTrue(app.editor.has_focus())
                    body=app.targets['chat-body']
                    self.assertTrue(body.get_selectable())
                    self.assertFalse(body.get_selection_bounds()[0])
                    body.select_region(0,5)
                    self.assertTrue(body.get_selection_bounds()[0])
                    body.select_region(0,0)
            finally:
                job.update(active=False)
                app.close()
                app.window.destroy()
