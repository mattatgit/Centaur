"""Native updater artwork, real input, confirmation and lifecycle presentation."""
import json,os,time,threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import gi
gi.require_version('Gtk','4.0');gi.require_version('Gdk','4.0')
from gi.repository import Gdk,Gio,GLib,Gtk
from PIL import Image
from ui import box,label,margins,Modal
from test_driver import command
from update_ui import UpdateControls
from updater import installation_lock,write_json


def check_update_presentation(driver,folder):
    folder.mkdir();Gtk.init()
    app=Gtk.Application(application_id='org.centaur.Gtk4',flags=Gio.ApplicationFlags.NON_UNIQUE);app.register()
    window=Gtk.ApplicationWindow(application=app,title='Centaur updater presentation check',default_width=552,default_height=480,decorated=False)
    provider=Gtk.CssProvider();provider.load_from_path(str(Path(__file__).with_name('shell.css')))
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(),provider,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    overlay=Gtk.Overlay();overlay.add_css_class('panel');root=margins(box(True,24),24);overlay.set_child(root);window.set_child(overlay)
    entry=Gtk.Entry();root.append(entry);section=box(True,16);section.append(label('App','section-title'));root.append(section)
    owner=SimpleNamespace(update_session=None,version=lambda:'0.4.0-preview+4451f19',targets={},
        closing=False,window=window,root_overlay=overlay,top=Gtk.Box(),active_form=None,page='settings')
    visits=[]
    owner.settings=SimpleNamespace(open_app=lambda:visits.append('App'))
    def dismiss(dialog):
        dialog.destroy()
        if owner.active_form is dialog:owner.active_form=None
    def dialog(title,width):
        value=Modal(owner,title,width);owner.active_form=value
        content=box(True,0,'dialog-card');value.set_child(content);owner.targets['dialog-card']=content
        return value,content
    def clear(widget):
        while widget.get_first_child():widget.remove(widget.get_first_child())
    owner.dialog=dialog;owner.dismiss_dialog=dismiss;owner.clear=clear
    controls=UpdateControls(owner,section);assert 0<controls.next_check-time.monotonic()<=2
    root.append(controls.chip_slot)
    controls.next_check=float('inf');context=GLib.MainContext.default();window.present()
    handle=None;gate=threading.Event();started=[]
    def pump():
        while context.pending():context.iteration(False)

    def settle(seconds=.2):
        end=time.monotonic()+seconds
        while time.monotonic()<end:pump();time.sleep(.01)
    def wait(test,message,seconds=8):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            pump()
            if test():return
            time.sleep(.02)
        raise AssertionError(message)
    def bounds(widget):
        ok,r=widget.compute_bounds(window);assert ok
        return list(map(round,(r.get_x(),r.get_y(),r.get_width(),r.get_height())))
    def click(widget):
        x,y,w,h=bounds(widget);driver.click(handle,x+w//2,y+h//2);settle()
    def photo(name):driver.screenshot(handle,folder/(name+'.png'))
    def chip_background(name,expected):
        x,y,w,h=bounds(controls.chip)
        with Image.open(folder/(name+'.png')) as im:
            assert im.convert('RGB').getpixel((x+4,y+h//2))==expected, name
    def hover(widget):
        x,y,w,h=bounds(widget); x+=w//2; y+=h//2
        if driver.wayland:
            rect=driver.rect(handle)
            driver.ipc(f"seat seat0 cursor set {rect['x']+x} {rect['y']+y}")
            driver.seat_command('motion 0 0')
        else: command('xdotool','mousemove','--window',str(handle),str(x),str(y))
        settle(.1)

    def sample(name,phase,message=None,**values):
        write_json(work/'status.json',dict(phase=phase,message=message or phase,**values))
        controls.tick(); settle(.24); photo(name)

    try:
        wait(window.get_mapped,'Updater fixture did not map')
        if driver.wayland:
            wait(lambda:any(n.get('app_id')=='org.centaur.Gtk4' and n.get('pid')==os.getpid() for n in driver.nodes()),
                 'Compositor did not publish the updater fixture window')
        handle=driver.find_window('org.centaur.Gtk4',os.getpid());settle()
        hover(entry)
        assert bounds(controls.row)[2:]==[504,48],bounds(controls.row)
        assert bounds(controls.chip)[3]==24 and bounds(controls.icon)[2:]==[16,16]
        def check_chip_width():
            cx,cy,cw,ch=bounds(controls.chip)
            tx,_,tw,_=bounds(controls.version)
            assert tx-cx==6 and cx+cw-(tx+tw)==6 and ch==24, (cx,cw,tx,tw,ch)
            assert tw==controls.version.get_layout().get_pixel_size()[0]
            return cw
        original_width=check_chip_width()
        controls.version.set_text("V12.34.567");settle()
        assert check_chip_width()>original_width
        controls.version.set_text(controls.running);settle()
        assert bounds(controls.button)[2:]==[114,32] and not controls.dot.get_visible()
        assert controls.status.get_text()=='V0.4.0 is installed'
        photo('272-5616-installed');chip_background('272-5616-installed',(235,235,235))
        hover(controls.button);photo('272-5635-check-hover')
        with patch('update_ui.check_update',return_value=None) as discover:
            click(controls.button);wait(lambda:not controls.checking,'Manual check did not finish')
            assert controls.status.get_text()=='No update is available' and discover.call_count==1
        photo('272-5746-no-update')
        controls.notice_until=0;controls.tick();hover(entry)
        assert controls.status.get_text().endswith('is installed')
        manifest={'version':'Centaur GTK4 0.4.1+abcdef0','sourceRevision':'a'*40}
        entry.grab_focus();settle();focus=window.get_focus()
        def discover(*_): gate.wait(8);return manifest
        with patch('update_ui.check_update',side_effect=discover) as check:
            controls.check();controls.check()
            assert controls.checking and not controls.button.get_sensitive()
            gate.set();wait(lambda:not controls.checking,'Discovery did not finish')
            assert check.call_count==1
        assert window.get_focus()==focus and controls.icon.state=='available'
        wait(lambda:controls.dot.get_visible() and bounds(controls.dot)[2:]==[8,8], 'Availability badge did not allocate at 8px')
        cx,cy,cw,_=bounds(controls.chip); dx,dy,dw,dh=bounds(controls.dot)
        assert dx+dw==cx+cw+controls.chip.get_margin_end() and dy==cy-controls.chip.get_margin_top()
        photo('270-2970-available');chip_background('270-2970-available',(235,235,235));hover(controls.status)
        assert controls.status.get_text()=='V0.4.1 is available'
        photo('272-5647-row-hover');hover(controls.button);photo('270-3061-button-hover')
        hover(controls.chip);settle(.3);photo('sidebar-version-hover')
        chip_background('sidebar-version-hover',(205,209,205));click(controls.chip)
        assert visits==['App'] and controls.dot.get_visible()
        assert controls.status.get_text().endswith('is installed')
        with patch('update_ui.check_update',side_effect=OSError('Could not check for updates.')):
            controls.check();wait(lambda:not controls.checking,'Failure did not settle')
        assert controls.dot.get_visible() and controls.button.get_label()=='Retry'
        assert controls.status.get_text()=='Could not check for updates.'
        assert not controls.status.get_has_tooltip()
        photo('failed-check-with-known-offer')
        with patch('update_ui.check_update',return_value=manifest) as retry:
            click(controls.button);wait(lambda:not controls.checking,'Retry did not settle')
            assert retry.call_count==1 and not owner.active_form
        with patch('updater.state_path',return_value=folder/'fixture-state'), patch.object(controls,'blocked',return_value=False):
            with installation_lock():
                click(controls.button);click(owner.targets['update-confirm'])
                assert 'installation or update is in progress' in controls.status.get_text() and not controls.work
        with patch.object(controls,'start_update',side_effect=lambda m:started.append(m)):
            click(controls.button);click(owner.targets['update-cancel']);assert not started
            controls.button.grab_focus();driver.key('Return');wait(lambda:bool(owner.active_form),'Keyboard confirmation did not open')
            click(owner.targets['update-confirm']);assert started==[manifest]
        controls.result=None;work=folder/'transaction';work.mkdir();controls.work=work
        hover(entry)
        sample('unmeasured','downloading','Reading the update file list from the signed cache…',downloadStage=True)
        assert controls.icon.fraction==0 and not controls.button.get_sensitive() and 'MB' not in controls.status.get_text()
        green_masks=[]
        for done,name in [(0,'ring-empty'),(4650000,'ring-quarter'),(13200000,'270-2976-downloading'),(18600000,'ring-full')]:
            sample(name,'downloading',downloadBytes=done,totalBytes=18600000)
            assert controls.icon.state=='progress' and abs(controls.icon.fraction-done/18600000)<.001
            assert controls.icon.tick is None and controls.status.get_text()==f'Downloading {done/1e6:.1f} of 18.6MB'
            with Image.open(folder/(name+'.png')) as im:
                x,y,w,h=bounds(controls.icon)
                pixels=im.convert('RGB').crop((x,y,x+w,y+h))
                green_masks.append({(i%w,i//w) for i,(r,g,b) in enumerate(pixels.getdata()) if g-r>55 and g-b>45})
        amounts=list(map(len,green_masks))
        assert all(a<b for a,b in zip(amounts,amounts[1:])),amounts
        first_quarter=green_masks[1]-green_masks[0]
        assert first_quarter and all(x>=8 and y<8 for x,y in first_quarter),'First quarter must travel from top to right'
        for phase,caption in [('verifying','Verifying…'),('ready','Waiting to restart…'),('installing','Installing…')]:
            sample(phase,phase);assert controls.status.get_text()==caption and controls.icon.state!='complete'
        sample('failed-install','recovered','The update could not start. The previous version was restored.')
        assert not controls.status.get_has_tooltip()
        assert controls.button.get_label()=='Retry' and controls.version.get_text()=='V0.4.0'
        controls.work=work
        # The signed receipt and the Host's snapshot releasing the startup gate
        # arrive independently, especially on a slow restart.
        controls.starting=True;controls.ready_written=True;controls.checked=False;owner.data={'updateHeld':True}
        write_json(work/'status.json',dict(phase='complete',version='Centaur GTK4 '+owner.version()))
        controls.tick()
        assert controls.work==work and controls.icon.state=='progress','Completion expired behind the startup gate'
        owner.data['updateHeld']=False
        controls.tick();settle();photo('270-2982-complete')
        assert controls.checked and controls.icon.state=='complete' and not controls.dot.get_visible() and not controls.button.get_sensitive()
        controls.notice_until=0;controls.tick();settle();photo('270-3463-installed-again')
        assert controls.icon.state=='idle' and controls.button.get_label()=='Check for updates'
        (folder/'geometry.json').write_text(json.dumps(dict(row=bounds(controls.row),chip=bounds(controls.chip),
            icon=bounds(controls.icon),greenPixels=amounts,passed=True),indent=2))
    finally:
        gate.set();window.destroy();pump()
