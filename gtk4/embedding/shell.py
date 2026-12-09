"""Native GTK4 Centaur frontend; service owns projects, identity and coordination."""
import argparse
import uuid
import json
import hashlib
import os
import re
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
from uuid import uuid4
from attachment_model import mentions_agent
from attachment_ui import ComposerInput, artwork, icon_button, available_images, conversation_references
from avatars import shared_avatar
from chat_identity import message_profile
from datetime import datetime
import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
gi.require_foreign('cairo')
gi.require_version('Graphene','1.0')
from gi.repository import Gdk, Gio, GLib, Graphene, Gtk, Pango
from backend import AppSpec, CasildaBackend
from bundle import load_bundle
from service import Service
from viewport import CanvasDots, PreviewViewport
from draft_canvas import DraftCanvas
from viewport_model import ZOOM_MODES, grid_lattice
from annotations import AnnotationSpace, position as annotation_position
from comment_pointer import CommentPointer,paint_arrow
from update_ui import UpdateControls
from desktop import APP_ID, launch_settings, register as register_desktop
from import_ui import show_import
from agent_activity import caption as activity_caption, details_text as activity_details
from build_display import project_build_mentions
from app_version import running_build
from workspace_motion import ModeSwitch, Motion, MotionLayer, fill_rounded, reduced_motion, smoothstep
from ui import (ASSETS, SIDEBAR, COMPACT_SIDEBAR, HEADER, CHAT_WIDTH, CHAT_MIN,
                CHAT_MAX, Svg, original, picture, close_art, send_art, ProjectGrid, Composer, Stepper, Switch, WidthLimit, Modal, ZoomMenu,
                label, box, margins, button, button_text, selected, accessible)


class Centaur(Gtk.Application):
    def __init__(self, root, report_dir=None, update_session=None):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.awaiting_canvas_paint = None
        self.creation_preview = None
        self.root = root
        self.reports = report_dir
        self.update_session = update_session
        self.runtime = tempfile.TemporaryDirectory(prefix='centaur-gtk4-')
        self.data = {}
        self.project = {}
        self.backend = self.viewport = None
        self.draft_canvas = None
        self.canvas_subscription = None
        self.canvas_token = None
        self.preview_key = None
        self.preview_status = 'Open a project to begin'
        self.mode = 'Interact'
        self.tool = 'draw'
        self.points = []
        self.pending_strokes = {}
        self.message_key = self.project_key = None
        self.page = 'projects'
        self.last_invite = ''
        self.closing = False
        self.pending_message = None
        self.project_pending = {}
        self.caption_key = None
        self.stopping_request = None
        self.caption_since = 0
        self.request_timing = {}
        self.preview_timing = {}
        self.drafts = {}
        self.active_form = None
        self.reviewed_shares = set()
        self.ended_share_dialog = None
        self.resolving_share = False
        self.open_id = None
        self.pending_source_change=None
        self.targets = {}
        self.comment=CommentPointer(); self.pointer_position=None; self.comment_geometry=None

    def do_activate(self):
        icons=Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        icons.add_search_path(str(Path(os.environ['CENTAUR_GTK_PACKAGE'])/'share/icons'))
        Gtk.Window.set_default_icon_name(APP_ID)
        provider = Gtk.CssProvider()
        provider.load_from_path(str(Path(__file__).with_name('shell.css')))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.window = Gtk.ApplicationWindow(application=self, title='Centaur', default_width=1440, default_height=1024,decorated=True)
        self.window.add_css_class('centaur-window')
        self.window.set_icon_name(APP_ID)
        self.window.set_size_request(360, 680)
        self.native_pointer=None; self.native_pointer_serial=0
        if self.reports:
            native_motion=Gtk.EventControllerMotion(propagation_phase=Gtk.PropagationPhase.CAPTURE)
            def report_pointer(controller,x,y):
                self.native_pointer=(x,y); self.native_pointer_serial+=1
            native_motion.connect('motion',report_pointer); self.window.add_controller(native_motion)
            native_motion.connect('enter',report_pointer)
        self.root_overlay = Gtk.Overlay()
        self.root_overlay.add_css_class('centaur-content')
        self.root_overlay.set_overflow(Gtk.Overflow.HIDDEN)
        motion=Gtk.EventControllerMotion(); motion.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        motion.connect('motion',self.pointer_motion); self.root_overlay.add_controller(motion)
        place=Gtk.GestureClick(button=1); place.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        place.connect('pressed',self.place_comment); self.root_overlay.add_controller(place)
        escape=Gtk.EventControllerKey(); escape.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        escape.connect('key-pressed',self.comment_key); self.root_overlay.add_controller(escape)
        self.scene = Gtk.Overlay()
        self.root_overlay.set_child(self.scene)
        root = self.project_pages = box(spacing=0)
        self.scene.set_child(root)
        self.sidebar = box(True, 0, 'sidebar'); self.sidebar.set_size_request(SIDEBAR, -1)
        self.nav = {}; self.nav_labels = []
        links = box(True, 8); links.set_margin_top(40); links.set_margin_start(24); links.set_margin_end(24)
        self.links=links
        for key, title, icon in [('projects','Projects','v2/bab90.svg'),('apps','Apps','deploy/43479.svg'),('systems','Design systems','v2/4f431.svg'),('settings','Settings','v2/2adf1.svg')]:
            item = button(title, lambda k=key:self.navigate(k), icon, 'navigation', tone='plain', height=32, icon_size=16)
            row=item.get_child(); row.set_halign(Gtk.Align.START)
            icon=item.centaur_image; row.remove(icon); slot=box(spacing=0); slot.set_size_request(32,32); slot.set_halign(Gtk.Align.CENTER); slot.append(icon); row.prepend(slot)
            self.nav[key] = item; self.nav_labels.append(item.centaur_label); self.targets['sidebar-'+key] = item
            self.targets['nav-'+key] = item; links.append(item)
        self.sidebar.append(links)
        spacer = box(); spacer.set_vexpand(True); self.sidebar.append(spacer)
        self.profile_bar=box(spacing=10,css='profile-bar')
        self.profile_bar.set_valign(Gtk.Align.END)
        self.identity=Gtk.Button(css_classes=['profile'],valign=Gtk.Align.CENTER)
        self.identity.connect('clicked',lambda *_:self.navigate('settings'))
        accessible(self.identity,'Open profile settings')
        self.profile_avatar=Gtk.Overlay(css_classes=['profile-avatar'])
        self.profile_avatar.set_size_request(40,40); self.profile_avatar.set_overflow(Gtk.Overflow.HIDDEN)
        self.profile_avatar.set_child(picture(ASSETS/'v2/dc3c7.png',40))
        self.identity.set_child(self.profile_avatar); self.profile_bar.append(self.identity)
        self.profile_text=box(True,0); self.profile_text.set_valign(Gtk.Align.CENTER)
        self.profile_name=label('','nav-label'); self.profile_name.set_ellipsize(Pango.EllipsizeMode.END)
        self.name_button=Gtk.Button(css_classes=['profile'],halign=Gtk.Align.START)
        self.name_button.set_margin_start(6); self.name_button.set_child(self.profile_name)
        self.name_button.connect('clicked',lambda *_:self.navigate('settings'))
        self.profile_text.append(self.name_button); self.profile_bar.append(self.profile_text)
        self.sidebar.append(self.profile_bar); root.append(self.sidebar)
        self.targets.update({'sidebar-profile':self.identity,'sidebar-avatar':self.profile_avatar})
        content = box(True,0); content.set_hexpand(True)
        self.top = Gtk.CenterBox(); self.top.add_css_class('topbar'); self.top.set_size_request(-1,HEADER)
        self.top_start = box(spacing=8); self.top_start.set_margin_start(24); self.top_start.set_valign(Gtk.Align.CENTER)
        self.workspace_brand = button('',lambda:self.navigate('projects'),'v2/d9e08.svg','brand',tone='plain',width=32,icon_size=32)
        accessible(self.workspace_brand,'Projects'); self.top_start.append(self.workspace_brand)
        self.projects_crumb = button('Projects',lambda:self.navigate('projects'),tone='plain'); self.top_start.append(self.projects_crumb)
        self.breadcrumb_arrow = label('→','breadcrumb muted'); self.top_start.append(self.breadcrumb_arrow)
        self.breadcrumb = label('', 'breadcrumb'); self.breadcrumb.set_ellipsize(Pango.EllipsizeMode.END); self.top_start.append(self.breadcrumb)
        self.top.set_start_widget(self.top_start)
        self.mode_switch=ModeSwitch(self.set_mode,self.targets)
        self.modes=self.mode_switch.widget
        # Modes belong to the canvas toolbar below the integrated window header.
        self.targets['mode-switch']=self.modes
        self.top_actions = box(spacing=8); self.top_actions.set_margin_end(24); self.top_actions.set_valign(Gtk.Align.CENTER)
        self.create_menu=box(spacing=0,css='project-create-split'); self.create_menu.set_size_request(96,32)
        create_main=button('Set up agent',lambda:self.agent_setup.projects_action(),css='project-create-main',tone='dark',width=96)
        self.create_menu.append(create_main); self.targets['create-main']=create_main
        create_caption=create_main.centaur_label
        create_caption.set_size_request(39,16); create_main.get_child().set_halign(Gtk.Align.START)
        arrow_menu=Gtk.MenuButton(css_classes=['project-create-arrow']); arrow_menu.set_size_request(32,32)
        accessible(arrow_menu,'Create, import or join a project')
        chevron=original('dd02a.svg',24); arrow_menu.set_child(chevron); self.create_menu.append(arrow_menu)
        create_pop=Gtk.Popover(has_arrow=False,position=Gtk.PositionType.BOTTOM); create_pop.add_css_class('project-menu')
        create_pop.add_css_class('create-project-menu')
        create_pop.set_halign(Gtk.Align.END)
        create_actions=box(True,0)
        def project_action(callback): create_pop.popdown(); callback()
        for key,title,callback in [('setup-option','Set up agent',lambda:self.agent_setup.projects_action()),
                                   ('create','Create project',self.new_project),('import','Import project',lambda:show_import(self)),('join','Join project',self.join)]:
            action=button(title,lambda cb=callback:project_action(cb),tone='plain',height=24)
            action.get_child().set_halign(Gtk.Align.START); create_actions.append(action); self.targets[key]=action
            self.targets[key+'-option-caption']=action.centaur_label
        create_pop.set_child(create_actions); arrow_menu.set_popover(create_pop)
        create_hover=[False]
        def create_state(*unused):
            opened=create_pop.get_visible()
            chevron.set_from_file(str(ASSETS/'v2'/('15a28.svg' if opened or create_hover[0] else 'dd02a.svg')))
            (chevron.add_css_class if opened else chevron.remove_css_class)('open')
        create_motion=Gtk.EventControllerMotion()
        create_motion.connect('enter',lambda c,x,y:(create_hover.__setitem__(0,True),create_state()))
        create_motion.connect('leave',lambda c:(create_hover.__setitem__(0,False),create_state()))
        self.create_menu.add_controller(create_motion); create_pop.connect('notify::visible',create_state)
        self.top_actions.append(self.create_menu)
        self.targets['project-menu']=arrow_menu
        self.targets['project-create-split']=self.create_menu
        self.targets.update({'create-caption':create_caption,'create-arrow':chevron,'create-actions':create_actions})
        self.import_button = button('Import',lambda:None,tone='dark'); self.import_button.set_sensitive(False); self.top_actions.append(self.import_button)
        self.invite_button = button('Invite',self.invite,tone='outline',width=62); self.top_actions.append(self.invite_button)
        self.deploy_button = button('Deploy',lambda:self.deployment.form(),tone='dark',width=72); self.top_actions.append(self.deploy_button)
        self.targets.update({'invite':self.invite_button,'deploy':self.deploy_button})
        self.saved_status=box(spacing=2,css='saved-status'); self.saved_status.set_valign(Gtk.Align.CENTER)
        self.saved_status.set_margin_end(1)
        self.saved_status.set_size_request(127,32); self.targets['saved-status']=self.saved_status
        self.saved_tick=original('9ed11.svg',24); self.saved_status.append(self.saved_tick)
        self.saved_caption=label('','saved-caption'); self.saved_status.append(self.saved_caption); self.top_actions.append(self.saved_status)
        self.saved_status.set_visible(False)
        self.window_controls=Gtk.WindowControls(side=Gtk.PackType.END,decoration_layout=':close')
        self.window_controls.set_valign(Gtk.Align.CENTER); self.top_actions.append(self.window_controls)
        self.top.set_end_widget(self.top_actions)
        handle=Gtk.WindowHandle(child=self.top); handle.add_css_class('integrated-header')
        handle.set_overflow(Gtk.Overflow.HIDDEN)
        self.window.set_titlebar(handle)
        # GtkWindowControls retains the real window.close action and platform
        # accessibility/keyboard behaviour; only its supplied artwork changes.
        def style_controls():
            child=self.window_controls.get_first_child()
            while child:
                if isinstance(child,Gtk.Button) and child.has_css_class('close'):
                    child.set_child(close_art()); child.set_tooltip_text(None); accessible(child,'Close'); self.targets['window-close']=child
                child=child.get_next_sibling()
            return False
        GLib.idle_add(style_controls)
        self.stack = Gtk.Stack(hexpand=True,vexpand=True,hhomogeneous=False,vhomogeneous=False)
        self.stack.set_margin_end(8); self.stack.set_margin_bottom(8); content.append(self.stack)
        root.append(content)
        self.error_toast = margins(box(spacing=8,css='toast'),24)
        self.error_toast.set_halign(Gtk.Align.CENTER); self.error_toast.set_valign(Gtk.Align.END)
        self.error_label = label('','error',True); self.error_toast.append(self.error_label)
        dismiss = button('Dismiss',self.clear_error,tone='plain')
        self.error_toast.append(dismiss); self.targets['dismiss-error']=dismiss
        self.root_overlay.add_overlay(self.error_toast); self.error_toast.set_visible(False)
        self.window.set_child(self.root_overlay)
        from deploy_ui import DeploymentView
        self.deployment = DeploymentView(self)
        from agent_install import AgentInstall
        from agent_setup_ui import AgentSetup
        self.agent_setup = AgentSetup(self, AgentInstall())
        self.build_projects(); self.build_workspace(); self.build_systems(); self.build_settings()
        self.agent_setup.refresh()
        self.navigate('projects'); self.set_mode('Interact')
        self.window.connect('close-request',lambda w:self.close()); self.window.present()
        self.service = Service(self.root,self.receive,self.runtime.name)
        os.environ.pop('CENTAUR_UPDATE_STARTING',None)
        GLib.timeout_add(200,self.poll)

    def build_projects(self):
        from v2_ui import ProjectStatusCard
        page = box(True,0,'panel')
        self.projects_inner = box(True,24); self.projects_inner.set_vexpand(True); page.append(self.projects_inner)
        self.sharing_notices=box(True,8); self.sharing_notices.set_margin_top(12)
        self.sharing_notices.set_margin_start(40); self.sharing_notices.set_margin_end(40)
        self.sharing_notices.set_visible(False); self.projects_inner.append(self.sharing_notices)
        scroll = Gtk.ScrolledWindow(vexpand=True,hexpand=True,hscrollbar_policy=Gtk.PolicyType.NEVER)
        # Padding belongs inside the viewport so first/last card shadows have
        # room to paint. Card positions and grid width retain their V2 insets.
        self.cards = margins(ProjectGrid(),40); scroll.set_child(self.cards)
        overlay = Gtk.Overlay(vexpand=True); overlay.set_child(scroll)
        self.empty_projects = ProjectStatusCard('No projects created yet','Create, import or join one')
        def open_empty_link(widget, uri):
            if uri == 'centaur:join':
                self.join()
            return True
        self.empty_projects.status.connect('activate-link',open_empty_link)
        self.empty_projects.set_can_target(True)
        self.empty_limit = WidthLimit(self.empty_projects,304,centred=True)
        self.empty_limit.set_valign(Gtk.Align.CENTER)
        self.empty_limit.set_margin_start(8); self.empty_limit.set_margin_end(8)
        # Centre across the Projects pane and vertically against the window.
        self.empty_limit.set_margin_bottom(HEADER-self.stack.get_margin_bottom())
        overlay.add_overlay(self.empty_limit); self.projects_inner.append(overlay)
        self.targets.update({'projects-empty':self.empty_projects,
                             'projects-empty-illustration':self.empty_projects.clay,
                             'projects-empty-shadow':self.empty_projects.shadow})
        self.stack.add_named(page,'projects')

    def build_systems(self):
        page=Gtk.Overlay(); page.add_css_class('panel'); page.set_child(box())
        group=box(True,16); group.set_halign(Gtk.Align.CENTER); group.set_valign(Gtk.Align.CENTER)
        image=Gtk.Picture.new_for_filename(str(ASSETS/'design-system-empty-suitcase.png'))
        image.set_content_fit(Gtk.ContentFit.CONTAIN); image.set_size_request(176,176); image.set_halign(Gtk.Align.CENTER)
        group.append(image)
        for text,css in [('No design systems added yet','muted'),('Design-system import is not available yet.','small muted')]:
            item=label(text,css,True); item.set_xalign(.5); group.append(item)
        page.add_overlay(group); self.stack.add_named(page,'systems')

    def build_settings(self):
        from settings_ui import SettingsView
        self.settings=SettingsView(self)

    def build_workspace(self):
        wrapper=self.workspace=margins(box(spacing=0),8)
        wrapper.set_margin_top(0)
        self.panes=Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL,wide_handle=True); self.panes.set_hexpand(True); self.panes.set_vexpand(True)
        wrapper.append(self.panes)
        self.overlay=Gtk.Overlay(hexpand=True,vexpand=True); self.overlay.add_css_class('canvas-panel'); self.overlay.set_overflow(Gtk.Overflow.HIDDEN)
        self.preview_holder=box(True,0); self.preview_holder.set_hexpand(True); self.preview_holder.set_vexpand(True)
        self.canvas_dots=CanvasDots(self.canvas_transform,lambda:self.data.get('grid',{}).get('size',8))
        self.overlay.set_child(self.canvas_dots)
        self.overlay.add_overlay(self.preview_holder); self.overlay.set_measure_overlay(self.preview_holder,True)
        self.targets['canvas']=self.overlay
        self.draft_canvas=DraftCanvas(self.overlay,self.redraw_canvas_guides)
        self.ink=Gtk.DrawingArea(hexpand=True,vexpand=True); self.ink.set_draw_func(self.draw_ink); self.overlay.add_overlay(self.ink)
        draw=Gtk.GestureDrag(button=1); draw.connect('drag-begin',self.ink_begin); draw.connect('drag-update',self.ink_update); draw.connect('drag-end',self.ink_end); self.ink.add_controller(draw)
        pan=Gtk.GestureDrag(button=2)
        pan.connect('drag-begin',lambda g,x,y:self.viewport.drag_begin(g,x,y) if self.viewport else None)
        pan.connect('drag-update',lambda g,x,y:self.viewport.drag_update(g,x,y) if self.viewport else None); self.ink.add_controller(pan)
        self.canvas_bar=box(spacing=8,css='canvas-bar'); self.canvas_bar.set_size_request(-1,55)
        self.canvas_bar.append(self.modes)
        spacer=box(); spacer.set_hexpand(True); self.canvas_bar.append(spacer)
        restart=button('',lambda:self.start_preview(force=True),'v2/1abf7.svg',tone='plain',width=24,height=24,icon_size=12)
        restart.set_tooltip_text('Reopen or reload preview'); accessible(restart,'Reopen or reload preview'); self.canvas_bar.append(restart); self.targets['reload']=restart
        self.grid_button=button('',self.toggle_grid,'v2/36f8d.svg','grid-toggle',tone='plain',width=24,height=24,icon_size=12)
        accessible(self.grid_button,'Show grid'); self.canvas_bar.append(self.grid_button); self.targets['grid']=self.grid_button
        self.zoom=ZoomMenu(ZOOM_MODES)
        self.zoom.connect('notify::selected',lambda c,p:self.zoom_changed()); self.canvas_bar.append(self.zoom); self.targets['zoom']=self.zoom
        self.preview_label=label('','small muted',True); self.preview_label.set_halign(Gtk.Align.CENTER); self.preview_label.set_valign(Gtk.Align.CENTER); self.preview_label.set_can_target(False)
        self.overlay.add_overlay(self.preview_label)
        self.reopen_preview=button('Reopen preview',lambda:self.start_preview(force=True))
        self.reopen_preview.set_halign(Gtk.Align.CENTER)
        self.reopen_preview.set_valign(Gtk.Align.CENTER)
        self.reopen_preview.set_visible(False)
        self.overlay.add_overlay(self.reopen_preview)
        from v2_ui import ImportWaiting, ProjectStatusCard, WorkingMark, rule
        self.import_working=ImportWaiting(); self.import_working.set_visible(False)
        self.empty_canvas=ProjectStatusCard('You haven’t created anything yet','Ask @centaur to make something')
        self.empty_canvas.set_size_request(304,256); self.empty_canvas.set_halign(Gtk.Align.CENTER)
        self.empty_canvas.set_visible(False); self.targets['empty-canvas']=self.empty_canvas
        self.targets.update({'canvas-waiting':self.import_working,'waiting-illustration':self.import_working.clay})
        self.build_tools=box(spacing=8,css='tools'); self.build_tools.set_halign(Gtk.Align.CENTER); self.build_tools.set_valign(Gtk.Align.END); self.build_tools.set_margin_bottom(16)
        self.tool_buttons={}
        for tool,title,icon in [('draw','Draw','v2/3f1c5.svg'),('comment','Comment','v2/e0a15.svg')]:
            item=button('',lambda t=tool:self.set_tool(t),icon,'canvas-tool',width=32)
            accessible(item,title)
            if tool=='comment': item.centaur_image.art_height=15.2939
            self.tool_buttons[tool]=item; self.build_tools.append(item)
            self.targets['tool-'+tool]=item
            self.targets['tool-'+tool+'-icon']=item.centaur_image
        self.undo_button=button('',self.undo,'v2/00bcd.svg','canvas-tool',width=32)
        accessible(self.undo_button,'Undo')
        self.build_tools.append(self.undo_button); self.targets['undo']=self.undo_button; self.targets['build-tools']=self.build_tools
        self.targets['undo-icon']=self.undo_button.centaur_image
        self.overlay.add_overlay(self.build_tools); self.canvas_column=box(True,0,'canvas-panel'); self.canvas_column.set_overflow(Gtk.Overflow.HIDDEN)
        self.canvas_column.append(self.canvas_bar); self.canvas_column.append(rule('2115d.svg')); self.canvas_column.append(self.overlay)
        canvas=Gtk.Overlay(); canvas.set_child(self.canvas_column); canvas.add_overlay(self.empty_canvas); canvas.add_overlay(self.import_working)
        canvas.add_overlay(Gtk.Box(can_target=False,css_classes=['panel-outline']))
        self.targets['canvas-panel']=canvas
        self.canvas_layer=MotionLayer(canvas)
        self.panes.set_end_child(self.canvas_layer); self.panes.set_resize_end_child(True); self.panes.set_shrink_end_child(False)
        self.chat=box(True,0,'chat'); self.chat.set_size_request(CHAT_MIN,-1)
        self.targets['chat-panel']=self.chat
        chat=box(True,0); chat.set_vexpand(True); self.chat.append(chat)
        heading=box(spacing=8,css='chat-header'); heading.set_size_request(-1,55)
        self.chat_role=label('','chat-heading'); heading.append(self.chat_role)
        self.chat_status=label('','chat-status muted'); self.chat_status.set_hexpand(True); self.chat_status.set_xalign(1); self.chat_status.set_ellipsize(Pango.EllipsizeMode.END); heading.append(self.chat_status)
        self.peer_dot=Gtk.Stack(valign=Gtk.Align.CENTER)
        for state,asset in [('online','71b82.svg'),('offline','8a8ca.svg')]:
            self.peer_dot.add_named(original(asset,8),state)
        heading.append(self.peer_dot)
        chat.append(heading)
        divider=rule('50b82.svg'); chat.append(divider)
        self.chat_scroll=Gtk.ScrolledWindow(vexpand=True,hexpand=True,hscrollbar_policy=Gtk.PolicyType.NEVER,
                                          vscrollbar_policy=Gtk.PolicyType.EXTERNAL)
        # V2 chat cards have a 16px gap; text retains its 18px line spacing.
        self.messages=box(True,16); self.messages.set_margin_top(16); self.messages.set_margin_bottom(16)
        self.messages.set_margin_start(16); self.messages.set_margin_end(0); self.chat_scroll.set_child(self.messages)
        scroll_row=box(spacing=0); scroll_row.append(self.chat_scroll)
        self.chat_scrollbar=Gtk.Scrollbar(orientation=Gtk.Orientation.VERTICAL,adjustment=self.chat_scroll.get_vadjustment())
        self.chat_scrollbar.add_css_class('chat-scrollbar'); self.chat_scrollbar.set_margin_top(16); self.chat_scrollbar.set_margin_bottom(16)
        self.chat_scrollbar.set_sensitive(False)
        self.chat_scrollbar.set_opacity(0)
        self.scrollbar_timeout=None; self.scrollbar_until=0; self.scrollbar_dragging=False
        self.chat_scroll_generation=0; self.chat_follow=True; self.chat_follow_generation=0
        scroll_input=Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        scroll_input.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        def scrolled(*unused):
            self.chat_scroll_generation+=1; self.chat_follow=False; self.reveal_chat_scrollbar(); return False
        scroll_input.connect('scroll',scrolled); self.chat_scroll.add_controller(scroll_input)
        scroll_keys=Gtk.EventControllerKey()
        scroll_keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        def scroll_key(controller,keyval,*unused):
            if keyval in (Gdk.KEY_Up,Gdk.KEY_Down,Gdk.KEY_Page_Up,Gdk.KEY_Page_Down,Gdk.KEY_Home,Gdk.KEY_End): scrolled()
            return False
        scroll_keys.connect('key-pressed',scroll_key); self.chat_scroll.add_controller(scroll_keys)
        bar_keys=Gtk.EventControllerKey(); bar_keys.connect('key-pressed',scroll_key); self.chat_scrollbar.add_controller(bar_keys)
        # Leave the native range's sequence unclaimed; observe real presses
        # through GTK gestures rather than raw GdkEvent introspection.
        bar_input=Gtk.GestureClick(button=0,propagation_phase=Gtk.PropagationPhase.CAPTURE)
        def bar_pressed(*unused):
            self.scrollbar_dragging=True; scrolled()
        def bar_released(*unused):
            self.scrollbar_dragging=False; self.reveal_chat_scrollbar()
        bar_input.connect('pressed',bar_pressed); bar_input.connect('released',bar_released)
        bar_input.connect('unpaired-release',bar_released); bar_input.connect('cancel',bar_released)
        self.chat_scrollbar.add_controller(bar_input)
        self.chat_scroll.get_vadjustment().connect('value-changed',lambda a:self.reveal_chat_scrollbar() if self.scrollbar_dragging or time.monotonic()<self.scrollbar_until else None)
        self.chat_scroll.get_vadjustment().connect('changed',lambda a:self.chat_scrollbar.set_sensitive(a.get_upper()>a.get_page_size()))
        def range_changed(adjustment):
            if self.chat_follow and self.chat_follow_generation==self.chat_scroll_generation:
                GLib.idle_add(self.settle_chat_bottom,self.message_key,self.chat_scroll_generation)
        self.chat_scroll.get_vadjustment().connect('changed',range_changed)
        scroll_row.append(self.chat_scrollbar)
        message_overlay=Gtk.Overlay(vexpand=True); message_overlay.set_child(scroll_row)
        self.empty_chat=box(True,16); self.empty_chat.set_halign(Gtk.Align.FILL); self.empty_chat.set_valign(Gtk.Align.CENTER)
        self.empty_chat.set_margin_start(24); self.empty_chat.set_margin_end(32)
        self.empty_chat.append(label('Start with a conversation.','empty-heading',True))
        self.empty_chat.append(label('Talk to each other here. When you’re ready for help, mention @centaur.','message',True))
        self.empty_chat.append(label('Sketch on the canvas or point with Comment. Your marks accompany the next request to the agent.','message muted',True))
        message_overlay.add_overlay(self.empty_chat); chat.append(message_overlay)
        self.busy=box(spacing=8,css='busy'); self.working_mark=WorkingMark(); self.busy.append(self.working_mark); self.busy_text=label('Centaur is working…','chat-status muted'); self.busy_text.set_hexpand(True); self.busy.append(self.busy_text)
        self.busy_text.set_ellipsize(Pango.EllipsizeMode.END)
        self.stop_button=button('Stop',self.stop_request,tone='plain'); self.busy.append(self.stop_button); self.busy.set_visible(False)
        self.targets['activity-tile']=self.busy; self.targets['activity-text']=self.busy_text
        self.targets['stop-agent']=self.stop_button
        self.import_actions=box(spacing=8); chat.append(self.import_actions); self.import_actions.set_visible(False)
        self.import_run=button('Run preview',lambda:self.service.send('runImport')); self.import_actions.append(self.import_run)
        self.import_retry=button('Retry import',lambda:show_import(self,retry=True)); self.import_actions.append(self.import_retry)
        self.targets.update({'import-run':self.import_run,'import-retry':self.import_retry})
        self.editor=Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR,accepts_tab=False); self.editor.add_css_class('message'); self.targets['editor']=self.editor
        key=Gtk.EventControllerKey(); key.set_propagation_phase(Gtk.PropagationPhase.CAPTURE); key.connect('key-pressed',self.editor_key); self.editor.add_controller(key)
        row=box(spacing=8)
        self.attach=icon_button('Attach images',artwork('db162.svg',16,(2,2,12,12)),lambda:self.composer_input.pick(),'composer-action')
        row.append(self.attach); self.targets['attach']=self.attach
        self.upload_status=Gtk.Label(accessible_role=Gtk.AccessibleRole.STATUS,css_classes=['small','upload-status'])
        self.upload_status.set_visible(False); row.append(self.upload_status)
        self.targets['upload-status']=self.upload_status
        spacer=box(); spacer.set_hexpand(True); row.append(spacer)
        self.model_badge=Gtk.Button(css_classes=['model-badge'])
        self.model_caption=Gtk.Label(ellipsize=Pango.EllipsizeMode.END,max_width_chars=27)
        self.model_badge.set_child(self.model_caption)
        self.model_badge.connect('clicked',lambda b:self.settings.open_models())
        row.append(self.model_badge); self.targets['composer-model']=self.model_badge
        self.send_icons=Gtk.Stack()
        for key,filename in [('enabled','0bc46.svg'),('disabled','5be6d.svg')]:
            icon=artwork(filename,16,(2.839,4.248,10.682,7.864)); icon.add_css_class('send-arrow')
            self.send_icons.add_named(icon,key)
        self.send_button=icon_button('Send message',self.send_icons,self.send,'composer-action')
        self.send_button.add_css_class('composer-send')
        row.append(self.send_button); self.targets['send']=self.send_button
        self.composer=Composer(self.editor,row); chat.append(self.composer)
        self.composer_input=ComposerInput(self)
        if self.reports:
            self.targets['attachment-tray']=self.composer.tray
            self.targets['model-caption']=self.model_caption
            self.blocked_travel=0
            self.composer.connect('notify::css-classes',self.observe_blocked_motion)
        self.targets['composer']=self.composer
        self.editor.get_buffer().connect('changed',lambda b:self.update_send())
        for item in (heading,self.import_actions,self.composer):
            item.set_margin_start(16); item.set_margin_end(16)
        for item in (self.import_actions,self.composer): item.set_margin_top(16)
        self.composer.set_margin_bottom(16)
        self.targets.update({'chat-messages':self.messages,'chat-scrollbar':self.chat_scrollbar,'chat-divider':divider,'chat-scroller':self.chat_scroll})

        self.comment_overlay=Gtk.DrawingArea(hexpand=True,vexpand=True); self.comment_overlay.set_can_target(False)
        self.comment_overlay.set_draw_func(self.draw_comment_pointers)
        self.chat_scroll.get_vadjustment().connect('value-changed',lambda adjustment:self.comment_overlay.queue_draw())
        self.root_overlay.add_overlay(self.comment_overlay)
        self.chat_layer=MotionLayer(self.chat)
        self.panes.set_start_child(self.chat_layer); self.panes.set_resize_start_child(False); self.panes.set_shrink_start_child(False)
        self.canvas_surface=Gtk.DrawingArea(can_target=False, hexpand=True, vexpand=True)
        self.canvas_surface.set_draw_func(self.draw_canvas_surface)
        self.scene.add_overlay(self.canvas_surface)
        self.scene.add_overlay(wrapper)
        self.scene.set_clip_overlay(wrapper,True)
        self.workspace_motion=Motion(self.scene,330,self.render_workspace)
        self.render_workspace()
        self.set_tool('draw')
        self.chat_split=CHAT_WIDTH
        self.narrow_workspace=None

    def reveal_chat_scrollbar(self):
        self.scrollbar_until=time.monotonic()+.9
        self.chat_scrollbar.set_opacity(1 if self.chat_scrollbar.get_sensitive() else 0)
        if self.scrollbar_timeout is not None: GLib.source_remove(self.scrollbar_timeout)
        def hide():
            if self.scrollbar_dragging: return True
            self.scrollbar_timeout=None; self.chat_scrollbar.set_opacity(0); return False
        self.scrollbar_timeout=GLib.timeout_add(900,hide)

    @staticmethod
    def version(): return running_build()

    def open_repo(self):
        if self.data.get('sourcePath'): Gio.AppInfo.launch_default_for_uri(Path(self.data['sourcePath']).parent.as_uri(),None)

    def restart_app(self):
        if self.project:
            self.navigate('workspace'); GLib.idle_add(lambda:self.start_preview(force=True))

    def draft_ready(self):
        buffer=self.editor.get_buffer()
        text=buffer.get_text(*buffer.get_bounds(),False)
        inputs=getattr(self,'composer_input',None)
        refs=inputs.refs if inputs else []
        return self.pending_message is None and bool(text.strip() or refs) and not any(r['type']=='loading' for r in refs)

    def update_send(self):
        ready=self.data.get('connected',False) and self.draft_ready()
        if not self.data.get('connected') and self.window.get_focus()==self.send_button:
            self.editor.grab_focus()
        self.send_button.set_sensitive(ready)
        self.send_icons.set_visible_child_name('enabled' if ready else 'disabled')
        submitted = (self.pending_message or {}).get('attachments',[])
        if hasattr(self,'composer_input'): self.composer_input.update_remove_controls(submitted)
        count=sum(r['type']=='image' for r in submitted)
        self.upload_status.set_visible(bool(count))
        if count:
            self.upload_status.set_text('Sending image…' if count==1 else f'Sending {count} images…')

    @staticmethod
    def clear(widget):
        while widget.get_first_child():
            widget.remove(widget.get_first_child())

    def navigate(self,page):
        previous=self.page
        if page!='workspace': self.cancel_comment()
        opened_settings=page=='settings' and self.page!='settings'
        self.page=page
        self.sync_draft_subscription()
        self.composer_input.refresh_notice()
        if opened_settings and hasattr(self,'settings'):
            self.settings.opened()
            self.agent_setup.refresh()
        if page=='settings' and hasattr(self,'updates') and not self.updates.checked: self.updates.check()
        if page=='settings' and hasattr(self,'settings'): self.settings.refresh()
        if page!='workspace': self.stack.set_visible_child_name(page)
        if page=='projects' and hasattr(self,'cards'): self.refresh_cards()
        if page=='apps': self.deployment.render()
        for key,item in self.nav.items():
            selected(item,key==page)
        self.nav['projects'].centaur_image.set_from_file(str(ASSETS/'v2'/('bab90.svg' if page=='projects' else 'aef7a.svg')))
        self.nav['settings'].centaur_image.set_from_file(str(ASSETS/'v2'/('e1970.svg' if page=='settings' else '2adf1.svg')))
        workspace=page=='workspace'
        self.top_start.set_margin_start(24)
        if hasattr(self,'settings'): self.settings.status()
        for item in (self.projects_crumb,self.breadcrumb_arrow,self.breadcrumb,self.deploy_button): item.set_visible(workspace)
        self.invite_button.set_visible(workspace and not self.data.get('remote'))
        self.create_menu.set_visible(page=='projects'); self.import_button.set_visible(page=='systems')
        self.targets['nav-projects']=self.projects_crumb if workspace else self.nav['projects']
        if workspace:
            self.layout_workspace()
            GLib.idle_add(self.start_preview)
        if page!=previous and (workspace or previous=='workspace'):
            self.project_pages.set_visible(True)
            self.workspace.set_visible(True)
            self.workspace.set_can_target(False)
            if {page,previous}=={'projects','workspace'} and self.window.get_width()>=720:
                self.workspace_motion.move(int(workspace),lambda t:t)
            else:
                self.workspace_motion.stop()
                self.workspace_motion.value=self.workspace_motion.destination=int(workspace)
            self.render_workspace()
            if workspace and not self.active_form:
                self.editor.grab_focus()

    def render_workspace(self):
        progress=self.workspace_motion.value
        if self.workspace_motion.callback is None:
            editing=self.page=='workspace'
            self.workspace.remove_css_class('workspace-transition')
            self.canvas_surface.set_visible(False)
            self.sidebar.set_opacity(1)
            self.projects_inner.set_opacity(1)
            self.stack.set_opacity(1)
            self.chat_layer.pose(0,1)
            self.canvas_layer.pose(0,1)
            self.workspace.set_visible(editing)
            self.workspace.set_can_target(editing)
            self.project_pages.set_visible(not editing)
            self.project_pages.set_can_target(not editing)
            self.sidebar.set_visible(not editing)
            return

        # The prototype first clears the Projects content, then moves the left
        # edge of its white surface right to reveal chat. Unwind the same pose
        # on return. Keep the Paned and the embedded app at their live sizes.
        self.sidebar.set_visible(True)
        self.workspace.add_css_class('workspace-transition')
        project_opacity=1-smoothstep(progress/.36)
        self.project_pages.set_can_target(self.page=='projects' and project_opacity>0)
        self.sidebar.set_opacity(project_opacity)
        self.projects_inner.set_opacity(project_opacity)
        self.stack.set_opacity(int(project_opacity>0))
        self.canvas_surface.set_visible(project_opacity==0)
        self.canvas_surface.queue_draw()
        _, bounds=self.canvas_layer.compute_bounds(self.scene)
        travel=smoothstep((progress-.36)/.52)
        offset=(self.sidebar.get_width()-bounds.get_x())*(1-travel)
        self.chat_layer.pose(offset,smoothstep(travel/.75))
        self.canvas_layer.pose(offset/2,smoothstep((progress-.58)/.42))

    def draw_canvas_surface(self, area, cr, width, height):
        ok, bounds=self.canvas_layer.compute_bounds(self.scene)
        if not ok or bounds.get_width()<=0 or bounds.get_height()<=0:
            return
        left=bounds.get_x()+2*self.canvas_layer.offset
        right=bounds.get_x()+bounds.get_width()
        fill_rounded(cr,left,bounds.get_y(),right-left,bounds.get_height(),16,1)

    def layout_workspace(self):
        narrow=self.window.get_width()<720
        if self.narrow_workspace==narrow:
            if not narrow and self.chat.get_width()>CHAT_MAX:
                self.panes.set_position(CHAT_MAX)
            return
        if self.narrow_workspace is False:
            self.chat_split=self.panes.get_position()
        self.narrow_workspace=narrow
        self.chat.set_size_request(-1 if narrow else CHAT_MIN,-1)
        self.panes.set_orientation(Gtk.Orientation.VERTICAL if narrow else Gtk.Orientation.HORIZONTAL)
        self.panes.set_position(300 if narrow else self.chat_split)

    def set_mode(self,mode):
        if mode!='Build': self.cancel_comment()
        self.mode=mode
        self.mode_switch.select(mode)
        self.build_tools.set_visible(mode=='Build')
        self.ink.set_can_target(mode=='Build' and not self.draft_canvas.active)

    def set_tool(self,tool):
        self.tool=tool
        if tool=='comment' and not self.draft_canvas.active and self.viewport and self.data.get('connected'):
            bounds=self.tool_buttons['comment'].compute_bounds(self.root_overlay)[1]
            self.comment.start(self.project.get('id'),self.project.get('revision'),
                               self.pointer_position or (bounds.get_x()+16,bounds.get_y()+16))
            self.comment_overlay.queue_draw()
            self.ink.set_cursor_from_name('crosshair')
        elif tool=='draw': self.cancel_comment()
        for key,item in self.tool_buttons.items():
            selected(item,key==tool)
        comment_icon=self.tool_buttons['comment'].centaur_image
        (comment_icon.add_css_class if tool=='comment' else comment_icon.remove_css_class)('tinted')
        self.tool_buttons['draw'].centaur_image.set_from_file(str(ASSETS/('v2/3f1c5.svg' if tool=='draw' else 'toolbar-draw.svg')))


    def cancel_comment(self):
        self.comment.clear()
        if hasattr(self,'comment_overlay'): self.comment_overlay.queue_draw()
        if hasattr(self,'ink'): self.ink.set_cursor_from_name(None)

    def comment_key(self,controller,keyval,keycode,state):
        if keyval==Gdk.KEY_Escape and self.comment.phase!='idle': self.cancel_comment(); return True
        return False

    def pointer_motion(self,controller,x,y):
        self.pointer_position=(x,y)
        if self.comment.phase=='following':
            self.comment.move((x,y)); self.comment_overlay.queue_draw()

    def place_comment(self,gesture,count,x,y):
        if self.comment.phase!='following' or self.mode!='Build' or not self.viewport: return
        if self.root_overlay.pick(x,y,Gtk.PickFlags.DEFAULT) is not self.ink: return
        ok,canvas=self.ink.compute_bounds(self.root_overlay)
        if not ok: return
        space=AnnotationSpace.capture(self.viewport.describe(),canvas.get_width(),canvas.get_height())
        if self.comment.place(space,x-canvas.get_x(),y-canvas.get_y()):
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            self.ink.set_cursor_from_name(None); self.editor.grab_focus(); self.comment_overlay.queue_draw()

    def comment_points(self):
        if self.draft_canvas.active or self.comment.phase=='idle' or self.page!='workspace' or not self.viewport: return None,None
        ok,canvas=self.ink.compute_bounds(self.root_overlay); good,composer=self.composer.compute_bounds(self.root_overlay)
        if not ok or not good: return None,None
        head=self.comment.head(self.viewport.describe(),(canvas.get_x(),canvas.get_y()))
        return (composer.get_x()+composer.get_width()-12,composer.get_y()+12),head

    def shared_comment_points(self):
        pointer=self.project.get('humanPointer') or {}
        row=self.message_widgets.get(pointer.get('messageId')) if hasattr(self,'message_widgets') else None
        if self.draft_canvas.active or not row or not self.viewport or self.page!='workspace' or pointer.get('revision')!=self.project.get('revision'):
            return None,None
        ok,message=getattr(row[1],"pointer_anchor",row[1]).compute_bounds(self.root_overlay)
        shown,viewport=self.chat_scroll.compute_bounds(self.root_overlay)
        mapped,canvas=self.ink.compute_bounds(self.root_overlay)
        if not (ok and shown and mapped): return None,None
        tail=(message.get_x()+message.get_width()-12,message.get_y()+12)
        if not viewport.get_y()<=tail[1]<viewport.get_y()+viewport.get_height(): return None,None
        x,y=annotation_position(pointer['point'],pointer['frame'],self.viewport.describe())
        return tail,(canvas.get_x()+x,canvas.get_y()+y)

    def draw_comment_pointers(self,area,cr,width,height):
        paint_arrow(cr,*self.shared_comment_points(),self.shared_pointer_color())
        paint_arrow(cr,*self.comment_points(),self.draft_pointer_color())

    def draft_pointer_color(self):
        rgba=Gdk.RGBA()
        if not rgba.parse(self.data.get('drawingColor') or ''):
            rgba.parse('#FF6157' if self.data.get('remote') else '#138EF5')
        return rgba.red,rgba.green,rgba.blue

    def shared_pointer_color(self):
        pointer=self.project.get('humanPointer') or {}
        participant=pointer.get('participant')
        people=self.project.get('sharing',{}).get('participants',[])
        color=pointer.get('color') or next((p.get('color') for p in people if p.get('id')==participant),None)
        rgba=Gdk.RGBA()
        if not color or not rgba.parse(color): rgba.parse('#138EF5' if participant=='host' else '#FF6157')
        return rgba.red,rgba.green,rgba.blue

    def can_undo(self):
        if self.comment.phase!='idle': return True
        for mark in self.project.get('annotations',[]):
            if mark.get('revision')!=self.project.get('revision'): continue
            if self.message_profile(mark).get('self'): return True
            if not mark.get('participant') and not self.data.get('remote') and not self.project.get('sharing',{}).get('enabled'):
                if mark.get('author')==self.data.get('author'): return True
        return False

    def undo(self):
        if self.comment.phase!='idle': self.cancel_comment()
        else: self.service.send('undo')

    def clear_error(self):
        self.error_label.set_text('')
        self.error_toast.set_visible(False)

    def show_error(self,text):
        self.error_label.set_text(text)
        self.error_toast.set_visible(True)

    def sync_draft_subscription(self):
        if os.environ.get('CENTAUR_LIVE_DRAFT_CANVAS')!='1' or not self.draft_canvas or not hasattr(self,'service'): return
        project=(self.project.get('id') or '') if (self.page=='workspace' and self.data.get('connected') and not self.data.get('remote')) else ''
        if self.canvas_subscription==project: return
        self.clear_canvas_draft()
        self.canvas_subscription=project
        self.canvas_token=str(uuid4())
        self.service.send('watchDraftCanvas',projectId=project,subscription=self.canvas_token)

    def clear_canvas_draft(self):
        if not self.draft_canvas or not self.draft_canvas.active: return
        if self.awaiting_canvas_paint:
            run,draft=self.awaiting_canvas_paint
            self.creation_event(run,'gtk_cleared_before_paint',draft)
            self.awaiting_canvas_paint=None
        self.draft_canvas.clear(self.viewport)
        self.preview_holder.set_opacity(1)
        self.preview_holder.set_sensitive(True)
        self.build_tools.set_sensitive(True)
        self.ink.set_can_target(self.mode=='Build')
        self.ink.queue_draw()
        self.comment_overlay.queue_draw()

    def creation_event(self, run, stage, draft=0):
        # The Host creates and rotates these bounded journals for new apps only.
        if not isinstance(run,str) or not re.fullmatch(r'[a-f0-9-]{36}',run): return
        if type(draft) is not int or not 0<=draft<=6: return
        path=self.root/'diagnostics'/'creations'/(run+'.jsonl')
        try:
            fd=os.open(path,os.O_WRONLY|os.O_APPEND|os.O_NOFOLLOW)
            with os.fdopen(fd,'wb') as log:
                if os.fstat(fd).st_size<16384:
                    log.write((json.dumps(dict(ms=time.monotonic_ns()//1000000,stage=stage,draft=draft))+'\n').encode())
        except OSError:
            pass

    def receive(self,data):
        if data.get('type')=='localDraftCommitted':
            if self.draft_canvas: self.draft_canvas.committed(data)
            if data.get('project')==self.canvas_subscription and data.get('creation'):
                self.creation_preview=(data['project'],data['revision'],data['run'])
            return
        if data.get('type')=='localDraftFrame':
            activity=self.project.get('agentActivity') or {}
            run,draft=data.get('run'),data.get('draft')
            self.creation_event(run,'gtk_received',draft)
            if (self.draft_canvas and self.page=='workspace' and not self.stopping_request
                    and self.data.get('connected') and not self.data.get('remote')
                    and data.get('subscription')==self.canvas_token
                    and data.get('project')==self.canvas_subscription==self.project.get('id')
                    and self.draft_canvas.show_frame(data,activity,self.project.get('revision'),self.viewport,
                                                     ZOOM_MODES[self.zoom.get_selected()])):
                if self.awaiting_canvas_paint:
                    previous,number=self.awaiting_canvas_paint
                    self.creation_event(previous,'gtk_superseded_before_paint',number)
                self.awaiting_canvas_paint=(run,draft)
                frame=self.draft_canvas.frame
                def painted():
                    if self.page=='workspace' and self.draft_canvas.frame is frame:
                        self.awaiting_canvas_paint=None
                        self.creation_event(run,'gtk_draft_painted',draft)
                self.draft_canvas.viewport.on_next_paint(painted)
                self.cancel_comment()
                self.points=[]
                self.build_tools.set_sensitive(False)
                self.preview_holder.set_opacity(0)
                self.preview_holder.set_sensitive(False)
                self.ink.set_can_target(False)
                self.ink.queue_draw()
                self.empty_canvas.set_visible(False)
                self.import_working.set_visible(False)
            else: self.creation_event(run,'gtk_frame_rejected',draft)
            return
        if data.get('type') in ('joined','joinFailed'):
            if self.active_form and self.active_form is getattr(self,'join_dialog',None):
                self.join_submitted=False
                if data['type']=='joined':
                    self.dismiss_dialog(self.join_dialog)
                else:
                    kind=data.get('code')
                    self.join_invalid=kind in ('invalid','expired','used','version')
                    reason=data.get('message','Could not join the project. Please retry.')
                    self.join_problem.set(reason,self.join_invalid)
                    self.join_feedback.set_visible(False)
                    self.update_join()
            return
        if data.get('type')=='annotationRejected':
            self.pending_strokes.pop(data.get('annotationId'),None)
            self.ink.queue_draw()
            self.show_error(data.get('message','Could not save the drawing.'))
            return
        if data.get('type') in ('settingsSaved','error'): self.settings.receive(data)
        if data.get('type')=='settingsSaved': return
        if data.get('type')=='error':
            self.stopping_request=None
            if self.resolving_share and self.ended_share_dialog:
                self.resolving_share=False
                self.ended_share_actions.set_sensitive(True)
                self.ended_share_feedback.set_text(data.get('message','Could not save your choice.'))
                self.ended_share_feedback.set_visible(True)
                return
            if data.get('code')=='local_service_disconnected':
                self.data['connected']=False
                self.sync_draft_subscription()
                if self.data.get('remote'):
                    self.data['peerConnection']='offline'
                    self.update_chat_header()
                self.project.pop('agentActivity',None); self.data['busy']=False
                self.message_key=None; self.refresh_messages(); self.working_mark.set_working(False); self.update_send()
            self.clear_preparation()
            reason=data.get('message','Could not complete that action.')
            if self.active_form and self.active_form is getattr(self,'join_dialog',None) and data.get('code')=='local_service_disconnected':
                self.join_submitted=False; self.join_problem.set(reason,False); self.update_join()
            else: self.show_error(reason)
            return
        if data.get('type')=='sent': return
        if data.get('type')!='snapshot': return
        old_id=self.project.get('id')
        self.data=data; self.project=data.get('project',{})
        self.deployment.refresh()
        if getattr(self,'requested_grid',None)==data.get('grid'): self.requested_grid=None
        new_id=self.project.get('id')
        revision=self.project.get('revision')
        self.sync_draft_subscription()
        if self.draft_canvas and self.draft_canvas.active and not self.draft_canvas.current(
                self.project.get('agentActivity') or {},revision,self.project.get('proposal') or {}):
            self.clear_canvas_draft()
        saved={mark.get('id') for mark in self.project.get('annotations',[])}
        projects={item['id'] for item in data.get('projects',[])}
        self.pending_strokes={key:mark for key,mark in self.pending_strokes.items()
                             if mark['project'] in projects
                             and (mark['project']!=new_id or (mark['revision']==revision and key not in saved))}
        buffer=self.editor.get_buffer()
        if old_id!=new_id:
            self.stop_preview()
            self.scrollbar_until=0; self.scrollbar_dragging=False; self.chat_scrollbar.set_opacity(0)
            self.chat_follow=True; self.chat_follow_generation=self.chat_scroll_generation
            self.cancel_comment()
            if old_id:
                self.drafts[old_id]=buffer.get_text(buffer.get_start_iter(),buffer.get_end_iter(),False)
                if self.pending_message and not self.pending_message.get('preparing'): self.project_pending[old_id]=self.pending_message
            buffer.set_text(self.drafts.get(new_id,'')); self.pending_message=self.project_pending.pop(new_id,None)
            self.composer_input.refresh()
        pending=self.pending_message
        if pending and any(m.get('id') not in pending['seen'] and m.get('text')==pending['text'].strip()[:12000] and self.message_profile(m).get('self')
                           and (m.get('clientId')==pending['clientId'] if 'clientId' in m else m.get('attachments',[])==pending['attachments'])
                           and (pending.get('comment') is None or m.get('comment')==pending['comment']) for m in self.project.get('messages',[])):
            if buffer.get_text(buffer.get_start_iter(),buffer.get_end_iter(),False)==pending['text']: buffer.set_text('')
            if self.reports and pending.get('activity'):
                self.request_timing['hostEchoMs']=round((time.monotonic()-pending['submitted'])*1000)
            self.pending_message=None
            self.composer_input.confirmed(pending['attachments'])
            if self.comment.clear(pending.get('commentToken')):
                self.comment_overlay.queue_draw(); self.ink.set_cursor_from_name(None)
        if self.comment.phase!='idle' and self.comment.revision!=self.project.get('revision'): self.cancel_comment()
        if hasattr(self,'join_submit'): self.update_join()
        self.profile_name.set_text(data.get('author','Your settings'))
        self.settings.receive(data)
        self.agent_setup.refresh(snapshot_received=True)
        self.sync_grid()
        key=json.dumps(data.get('projects',[]),sort_keys=True)
        if self.project_key!=key:
            self.project_key=key; self.refresh_cards()
        if self.project:
            if old_id!=self.project['id'] or self.open_id==self.project['id']:
                if self.page=='workspace' and old_id!=new_id and not self.active_form:
                    self.editor.grab_focus()
                self.open_id=None; self.navigate('workspace')
            self.breadcrumb.set_text(self.project.get('name',''))
            self.update_chat_header()
            self.update_send()
            activity=self.current_activity()
            self.update_activity_caption(activity)
            remote=data.get('remote',False)
            self.invite_button.set_visible(self.page=='workspace' and not remote)
            self.deploy_button.set_sensitive(self.project.get('appFormat')=='gtk4-v1' and (not remote or data.get('connected',False)) and not self.project.get('creationPending'))
            self.undo_button.set_sensitive(self.can_undo())
            participants=self.project.get('sharing',{}).get('participants',[])
            proposal=self.project.get('proposal') or {}
            conflict=proposal if proposal.get('conflict') else {}
            messages=json.dumps([self.project.get('id'),self.project.get('messages',[]),participants,conflict,
                                 self.project.get('deployJob'),self.project.get('releases'),
                                 data.get('participantId'),data.get('ownMemberships'),data.get('author'),data.get('connected'),
                                 activity.get('requestId'),activity.get('afterMessage'),[available_images(self,m) for m in self.project.get('messages',[]) if m.get('attachments')]],sort_keys=True)
            if messages!=self.message_key:
                self.message_key=messages; self.refresh_messages()
            imported=self.project.get('import') or {}; phase=imported.get('status')
            local=not data.get('remote',False)
            self.import_run.set_visible(local and phase=='readyToRun'); self.import_run.set_sensitive(not data.get('updateBlocked'))
            self.import_retry.set_visible(local and bool(imported) and not imported.get('previewReady') and phase in ('failed','interrupted') and not data.get('busy'))
            button_text(self.import_retry,'Retry import')
            self.import_actions.set_visible(any(w.get_visible() for w in (self.import_run,self.import_retry)))
            creating=bool(self.project.get('creationPending'))
            active=bool(activity or data.get('busy') or self.project.get('queueCount'))
            working=(bool(imported) and not imported.get('previewReady') and (active or phase in ('fetching','inspecting'))) or (creating and active)
            self.import_working.set_visible(working and not self.draft_canvas.active)
            self.empty_canvas.set_visible(creating and not working and not self.draft_canvas.active)
            self.import_working.update(phase,'create' if creating else 'import')
            self.working_mark.set_working(bool(activity))
            if self.page=='workspace': GLib.idle_add(self.start_preview)
            if self.pending_source_change==self.project['id']:
                expected=self.pending_source_change; self.pending_source_change=None
                def show_source_change():
                    if self.project.get('id')==expected and not self.data.get('remote'): show_import(self,retry=True)
                    return False
                GLib.idle_add(show_source_change)
        elif old_id:
            self.navigate('projects')
        self.ink.queue_draw()
        self.comment_overlay.queue_draw()
        invitation=data.get('invitation','')
        if invitation and invitation!=self.last_invite:
            self.last_invite=invitation
            self.invitation_dialog(invitation)
        if hasattr(self,'join_dialog') and self.join_dialog.get_visible():
            self.join_feedback.set_text(data.get('joinStatus','')); self.join_feedback.set_visible(bool(data.get('joining') and data.get('joinStatus')))
        if data.get('endedShares',[])!=getattr(self,'ended_shares',None):
            self.refresh_ended_shares(data.get('endedShares',[]))
        elif self.ended_shares and not self.active_form and any(n['id'] not in self.reviewed_shares for n in self.ended_shares):
            GLib.idle_add(self.show_next_sharing_notice)
        self.updates.restore()

    def update_chat_header(self):
        guest=self.data.get('remote',False)
        peer='Host' if guest else 'Guest'
        state=self.data.get('peerConnection','')
        self.chat_role.set_text(self.data.get('collaborationRole',''))
        self.chat_status.set_text(f'{peer} {state}' if state else '')
        self.peer_dot.set_visible(state in ('online','offline'))
        if state in ('online','offline'): self.peer_dot.set_visible_child_name(state)
        offline=guest and not self.data.get('connected')
        prompt='The project host is currently offline' if offline else 'Message, or ask @centaur'
        self.composer.set_prompt(prompt,offline)
        model=self.project.get('displayModel') or self.data.get('agentModel','')
        provider,separator,identifier=model.partition('/')
        names={'openai-codex':'OpenAI Codex','openai':'OpenAI','anthropic':'Anthropic','openrouter':'OpenRouter',
               'github-copilot':'GitHub Copilot','google-gemini-cli':'Gemini CLI','google':'Google','google-antigravity':'Google Antigravity'}
        if identifier.startswith('gpt-'): identifier='GPT '+identifier[4:].replace('-',' ').title()
        caption=f'{names.get(provider,provider)} • {identifier}' if separator else model or 'Model unavailable'
        self.model_caption.set_text(caption)
        accessible(self.model_badge,caption,'Open Model settings on this device')

    @staticmethod
    def edited_time(value):
        try:
            updated=datetime.fromisoformat(value.replace('Z','+00:00')).astimezone()
            seconds=max(0,(datetime.now().astimezone()-updated).total_seconds())
            if seconds<60: return 'Edited just now'
            if seconds<3600: return 'Edited '+str(int(seconds//60))+'m ago'
            if seconds<86400: return 'Edited '+str(int(seconds//3600))+'h ago'
            return 'Edited '+updated.strftime('%d %b')
        except (AttributeError,TypeError,ValueError): return 'Saved project'

    def thumbnail_path(self, project):
        # Screenshot caches belong to Centaur's own project metadata, including
        # guest caches. No imported originals or accepted app files are changed.
        return self.root/('shared' if project.get('remote') else 'projects')/project['id']/'.centaur/thumbnail.png'

    def capture_thumbnail(self):
        if self.draft_canvas.active or not self.backend or not self.viewport or self.preview_key==getattr(self,'thumbnail_key',None): return
        if not self.child_report.exists() or self.backend.process.poll() is not None: return
        try:
            width,height=self.viewport.model.app_width,self.viewport.model.app_height
            snapshot=Gtk.Snapshot.new(); rect=Graphene.Rect().init(0,0,width,height)
            snapshot.push_clip(rect); snapshot.translate(Graphene.Point().init(-96,-96))
            Gtk.WidgetPaintable.new(self.backend.widget).snapshot(snapshot,width+192,height+192)
            snapshot.pop(); node=snapshot.to_node()
            if not node: return
            texture=self.window.get_renderer().render_texture(node,rect)
            target=self.thumbnail_path(self.project); target.parent.mkdir(exist_ok=True)
            descriptor,name=tempfile.mkstemp(dir=target.parent,prefix='.thumbnail-',suffix='.png'); os.close(descriptor)
            temporary=Path(name)
            try:
                if texture.save_to_png(str(temporary)):
                    temporary.replace(target); self.thumbnail_key=self.preview_key
            finally: temporary.unlink(missing_ok=True)
        except (OSError,RuntimeError,AttributeError,TypeError):
            # Thumbnails are optional; a missing cache uses the supplied clay.
            self.thumbnail_key=self.preview_key

    def refresh_cards(self):
        self.cards.clear()
        for key in list(self.targets):
            if key.startswith(('open-','menu-','thumbnail-','collaborators-')): del self.targets[key]
        projects=self.data.get('projects',[])
        self.empty_limit.set_visible(not projects)
        for project in projects:
            card=Gtk.Overlay(); open_button=Gtk.Button(); open_button.add_css_class('project-card')
            open_button.connect('clicked',lambda b,p=project:self.open_project(p['id']))
            open_button.set_overflow(Gtk.Overflow.HIDDEN)
            content=box(True,0)
            thumbnail=Gtk.Overlay(css_classes=['project-thumbnail']); thumbnail.set_size_request(-1,208)
            thumbnail.set_child(box())
            path=self.thumbnail_path(project)
            if path.exists():
                image=picture(path,0,padding=24)
                thumbnail.add_overlay(image)
            else:
                image=picture(ASSETS/'v2/dc3c7.png',72); image.set_halign(Gtk.Align.CENTER); image.set_valign(Gtk.Align.CENTER)
                image.set_opacity(.2); thumbnail.add_overlay(image)
            content.append(thumbnail)
            self.targets['thumbnail-'+project['id']]=image
            text=box(True,5); text.set_size_request(-1,72); text.set_margin_start(16); text.set_margin_end(48)
            title=label(project['name'],'project-title'); title.set_ellipsize(Pango.EllipsizeMode.END); title.set_margin_top(16); text.append(title)
            app_type=project.get('appType') or {'gtk4-v1':'GTK4 App','qml-v1':'Qt App'}.get(project.get('appFormat'),'Native app')
            edited=self.edited_time(project.get('updated'))
            meta=label(app_type+' · '+edited,'project-meta muted'); meta.set_ellipsize(Pango.EllipsizeMode.END); text.append(meta)
            content.append(text); open_button.set_child(content); card.set_child(open_button)
            menu=Gtk.MenuButton(); menu.add_css_class('meatball'); accessible(menu,'Project options for '+project['name'])
            menu_icon=original('a7b49.svg',16); menu_icon.set_content_height(4)
            menu.set_child(menu_icon); menu.set_size_request(32,32); menu.set_halign(Gtk.Align.END); menu.set_valign(Gtk.Align.START)
            menu.set_margin_top(228); menu.set_margin_end(16)
            pop=Gtk.Popover(has_arrow=False,position=Gtk.PositionType.BOTTOM); pop.add_css_class('project-menu'); actions=box(True,0)
            def action(callback,popover=pop): popover.popdown(); callback()
            rename=button('Rename',lambda p=project,a=action:a(lambda:self.rename(p)),tone='plain',height=24)
            rename.get_child().set_halign(Gtk.Align.START); rename.set_sensitive(not project.get('remote',False)); actions.append(rename)
            imported=project.get('import') or {}
            if not project.get('remote') and imported.get('storage') and imported.get('framework'):
                inspect=button('Open source',
                    lambda p=project,a=action:a(lambda:self.open_imported(p)),tone='plain',height=24)
                inspect.get_child().set_halign(Gtk.Align.START); actions.append(inspect)
                self.targets['menu-source-'+project['id']]=inspect
                if imported.get('output'):
                    adaptation=button('Open adaptation',lambda p=project,a=action:a(lambda:self.open_imported(p,True)),tone='plain',height=24)
                    adaptation.get_child().set_halign(Gtk.Align.START); actions.append(adaptation)
                    self.targets['menu-adaptation-'+project['id']]=adaptation
            if imported.get('storage') and not project.get('remote'):
                change=button('Change source',lambda p=project,a=action:a(lambda:self.change_import_source(p)),tone='plain',height=24)
                change.get_child().set_halign(Gtk.Align.START); actions.append(change)
                self.targets['menu-change-source-'+project['id']]=change
            if project.get('hostingShare'):
                stop=button('Stop sharing',lambda p=project,a=action:a(lambda:self.stop_sharing(p)),tone='plain',height=24)
                stop.get_child().set_halign(Gtk.Align.START); actions.append(stop)
                self.targets['menu-stop-sharing-'+project['id']]=stop
            delete=button('Leave project' if project.get('remote') else 'Delete',lambda p=project,a=action:a(lambda:self.delete(p)),tone='plain',height=24)
            delete.get_child().set_halign(Gtk.Align.START); actions.append(delete)
            self.targets['menu-rename-'+project['id']]=rename; self.targets['menu-delete-'+project['id']]=delete
            pop.set_child(actions); menu.set_popover(pop); card.add_overlay(menu)
            people=project.get('collaborators',[])
            avatars=self.collaborator_avatars(people) if people else None
            if avatars:
                card.add_overlay(avatars)
                self.targets['collaborators-'+project['id']]=avatars
                accessible(open_button,project['name'],'Collaborators: '+', '.join(p.get('displayName') or p['name'] for p in people))
            hover=Gtk.EventControllerMotion()
            def enter(controller,x,y,card_button=open_button,strip=avatars):
                card_button.add_css_class('hovered')
                if strip: strip.set_visible(True)
            def leave(controller,card_button=open_button,strip=avatars):
                card_button.remove_css_class('hovered')
                if strip: strip.set_visible(False)
            hover.connect('enter',enter); hover.connect('leave',leave); card.add_controller(hover)
            self.targets['open-'+project['id']]=open_button
            self.targets['menu-'+project['id']]=menu
            self.cards.append(card)

    def collaborator_avatars(self,people):
        strip=Gtk.Fixed(halign=Gtk.Align.END,valign=Gtk.Align.START,can_target=False,
                        margin_end=16,margin_top=16,visible=False)
        captions=[((p.get('displayName') or p['name'])[0].upper(),self.person_avatar(p)) for p in people[:5]]
        if len(people)>5:
            captions=captions[:4]+[(f'+{len(people)-4}',None)]
        # Paint back to front so the current user is fully visible at the left.
        for index,(initial,path) in reversed(list(enumerate(captions))):
            chip=Gtk.Overlay(can_target=False,css_classes=['tile-avatar'])
            chip.set_size_request(24,24)
            chip.set_overflow(Gtk.Overflow.HIDDEN)
            photo=None
            if path:
                try: photo=picture(path,24,cover=True)
                except GLib.Error: pass
            face=photo or label(initial,'tile-avatar-initial')
            face.set_can_target(False)
            if not photo: face.set_xalign(.5)
            chip.set_child(face)
            strip.put(chip,16*index,0)
        return strip

    def person_avatar(self,person):
        if person.get('self') and self.settings.avatar_path.is_file(): return self.settings.avatar_path
        return shared_avatar(self.root,person.get('avatar'))

    def message_profile(self,message):
        return message_profile(message,self.project.get('sharing',{}).get('participants',[]),
                               self.data.get('participantId'),self.data.get('ownMemberships',[]),self.data.get('author'))

    def open_imported(self,project,adaptation=False):
        info=project.get('import') or {}
        base=(self.root/'projects'/project['id']/'.centaur/import').resolve()
        path=(base/info['storage']/(info.get('output') if adaptation else 'source')).resolve()
        if not path.is_relative_to(base) or not path.is_dir():
            self.notice('Source unavailable','The saved imported source could not be found.'); return
        Gio.AppInfo.launch_default_for_uri(path.as_uri(),None)

    def change_import_source(self,project):
        self.pending_source_change=project['id']; self.open_project(project['id'])

    def current_activity(self):
        if self.data.get('remote') and not self.data.get('connected'): return {}
        return self.project.get('agentActivity') or (self.pending_message or {}).get('activity') or {}

    def update_activity_caption(self,activity):
        key=activity.get('requestId')
        if self.stopping_request and key!=self.stopping_request:
            self.stopping_request=None
        self.stop_button.set_sensitive(bool(key and not self.stopping_request))
        if self.stopping_request:
            self.busy_text.set_text('Stopping…')
            return
        now=time.monotonic()
        text=activity_caption(activity)
        queued=self.project.get('queueCount',0)
        if queued: text+=f' · {queued} queued'
        if key!=self.caption_key or (text!=self.busy_text.get_text() and now-self.caption_since>=0.45):
            self.busy_text.set_text(text)
            self.caption_key=key
            self.caption_since=now

    def stop_request(self):
        if self.stopping_request: return
        if self.pending_message and self.pending_message.get('preparing'):
            self.clear_preparation()
            if not self.project.get('agentActivity'): return
        activity=self.current_activity()
        target=activity.get('requestId')
        if not target: return
        self.clear_canvas_draft()
        self.stopping_request=target
        self.update_activity_caption(activity)
        if not self.service.send('cancel',projectId=self.project['id'],requestId=target):
            self.stopping_request=None
            self.update_activity_caption(self.current_activity())

    def clear_preparation(self):
        self.pending_message=None
        self.message_key=None
        self.refresh_messages()
        self.working_mark.set_working(bool(self.current_activity()))
        self.update_send()

    def settle_chat_bottom(self,key,generation):
        if self.chat_follow and generation==self.chat_scroll_generation and key==self.message_key:
            adj=self.chat_scroll.get_vadjustment(); adj.set_value(max(0,adj.get_upper()-adj.get_page_size()))
        return False

    def refresh_messages(self):
        adj=self.chat_scroll.get_vadjustment()
        follow=(adj.get_value()>=max(0,adj.get_upper()-adj.get_page_size())-24 or
                (self.chat_follow and self.chat_follow_generation==self.chat_scroll_generation))
        generation=self.chat_scroll_generation
        self.chat_follow=follow; self.chat_follow_generation=generation
        for key in list(self.targets):
            if key.startswith(('agent-details-','inspect-image-')): del self.targets[key]
        activity=self.current_activity()
        self.busy.set_visible(bool(activity))
        try: avatar_stamp=self.settings.avatar_path.stat().st_mtime_ns
        except OSError: avatar_stamp=None
        previous_rows=getattr(self,'message_widgets',{}); rows=[]
        messages=list(self.project.get('messages',[]))
        proposal=self.project.get('proposal') or {}
        conflict_id=proposal.get('id') if proposal.get('conflict') else None
        if conflict_id and not any(m.get('conflictId')==conflict_id for m in messages):
            # An older host may already have an open conflict without a chat marker.
            index=next((i for i in reversed(range(len(messages))) if messages[i].get('kind')=='agent'
                        and messages[i].get('text')==proposal.get('message')),None)
            if index is None:
                messages.append({'kind':'agent','author':'centaur',
                                 'id':conflict_id,'conflictId':conflict_id})
            else: messages[index]=dict(messages[index],conflictId=conflict_id)
        for index,message in enumerate(messages):
            key=message.get('id') or 'legacy-'+str(index)
            profile=self.message_profile(message) if message.get('kind')=='human' else {}
            face=self.person_avatar(profile) if profile else None
            conflict=proposal if conflict_id and message.get('conflictId')==conflict_id else None
            vote_state=(conflict,self.project.get('sharing',{}).get('participants',[]),self.data.get('participantId'),self.data.get('connected')) if conflict else None
            deploy_state = (self.project.get('deployJob'),self.project.get('releases'), self.deployment.local) if message.get('kind')=='deploy' else None
            fingerprint=(repr(deploy_state),self.project.get('id'),available_images(self,message),avatar_stamp,face,profile.get('self'),profile.get('displayName'),vote_state,
                         hashlib.sha256(json.dumps(message,sort_keys=True).encode()).digest())
            old=previous_rows.get(key)
            rows.append((key,message,fingerprint,old if old and old[0]==fingerprint else None,profile,face,conflict))
        keep={old[1] for _,_,_,old,_,_,_ in rows if old}
        for key,widget in list(self.targets.items()):
            if key.startswith('approval-') and not any(widget.is_ancestor(row) for row in keep): del self.targets[key]
        child=self.messages.get_first_child()
        while child:
            following=child.get_next_sibling()
            if child not in keep and (child!=self.busy or not activity): self.messages.remove(child)
            child=following
        self.message_rows=[]; self.message_widgets={}
        def put_activity(after=None):
            # Reordering an existing child preserves its frame clock while
            # concurrent human messages arrive; progress never rebuilds it.
            if self.busy.get_parent() is None: self.messages.append(self.busy)
            self.messages.reorder_child_after(self.busy,after)
        inserted=False
        if activity and not activity.get('afterMessage'): put_activity(); inserted=True
        previous=self.busy if inserted else None
        self.empty_chat.set_visible(not self.project.get('messages') and not activity and not self.project.get('creationPending'))
        for key,message,fingerprint,old,profile,face,conflict in rows:
            if old:
                _,item,widgets,action,mark=old
            else:
                item,widgets,action,mark=self.message_row(message,profile,face,conflict)
                self.messages.append(item)
            # Keep unchanged labels parented: rebuilding a focused message
            # loses its selection and lets GTK scroll to a replacement focus.
            self.messages.reorder_child_after(item,previous); previous=item
            avatar,name,stamp,body=widgets
            self.chat_body=body; self.message_rows.append(widgets)
            self.message_widgets[key]=(fingerprint,item,widgets,action,mark)
            self.targets.update({'chat-avatar':avatar,'chat-name':name,'chat-body':body,'chat-time':stamp})
            if mark: self.targets.update({'chat-agent-avatar':avatar,'chat-agent-mark':mark})
            if action: self.targets['agent-details-'+message['id']]=action
            for index,view in enumerate(getattr(item,'image_buttons',[])):
                self.targets['inspect-image-'+key+'-'+str(index)]=view
            if activity and activity.get('afterMessage')==message.get('id'):
                put_activity(item); inserted=True; previous=self.busy
        if activity and not inserted: put_activity(previous)
        message_key=self.message_key
        def bottom():
            if follow and generation==self.chat_scroll_generation and message_key==self.message_key:
                self.settle_chat_bottom(message_key,generation)
            return False
        def after_layout(widget,clock):
            # Tick runs before GTK's layout phase; its queued idle runs after
            # that frame has updated the scroll adjustment's actual range.
            GLib.idle_add(bottom)
            return False
        self.messages.add_tick_callback(after_layout)

    def message_row(self,message,profile,face,conflict):
        item=box(spacing=8,css='chat-card'); column=box(True,2); column.set_hexpand(True); head=box(spacing=8)
        action=mark=None
        author=profile.get('displayName') or message.get('displayAuthor') or message.get('author','')
        agent=message.get('kind')!='human'
        if profile.get('self'): item.add_css_class('own-message')
        if message.get('conflictId'): item.add_css_class('chat-conflict')
        if agent:
            author=author.lstrip('@')
            if author.lower()=='centaur': author='Centaur'
        if agent:
            mark=original('2fe69.svg' if message.get('kind')=='system' else '144b3.svg',32)
            if message.get('kind')=='deploy':
                from deploy_ui import illustration
                job=self.project.get('deployJob') or {}
                mark=illustration('6413d.svg' if job.get('active') and job.get('id')==message.get('clientId') else '351fd.svg',32)
                item.add_css_class('deploy-card')
            avatar=mark; avatar.set_halign(Gtk.Align.START)
        else:
            avatar=None
            if face:
                try:
                    photo=picture(face,32,cover=True)
                    avatar=Gtk.Overlay(css_classes=['avatar']); avatar.set_overflow(Gtk.Overflow.HIDDEN); avatar.set_child(photo)
                except GLib.Error: pass
            if avatar is None:
                avatar=label(author[:1].upper(),'avatar'); avatar.set_xalign(.5)
        avatar.set_size_request(32,32); avatar.set_valign(Gtk.Align.START); item.append(avatar)
        name=label(author,'chat-name'); name.set_ellipsize(Pango.EllipsizeMode.END); name.set_valign(Gtk.Align.BASELINE); head.append(name)
        try: time=datetime.fromisoformat(message['time'].replace('Z','+00:00')).astimezone().strftime('%H:%M')
        except (KeyError,ValueError): time=''
        stamp=label(time,'chat-time muted'); stamp.set_valign(Gtk.Align.BASELINE); head.append(stamp); column.append(head)
        text=message.get('text','')
        if conflict and not conflict.get('resolving'):
            if len(conflict.get('voters',{}))==2 and 'host' in conflict['voters']:
                text='Guest and host have requested conflicting directions. Whose choice shall we go with?'
            else: text='Collaborators have requested conflicting directions. Whose choice shall we go with?'
        elif message.get('conflictId'):
            text=message.get('conflictOutcome') or ('Preparing the agreed change…' if conflict else
                                                   'This vote closed without applying a resolution.')
        if message.get('kind')=='agent' and re.fullmatch(r'Applied the (agreed )?change\. Revision \d+ is ready to try\.',text): text='Updated the app.'
        if agent: text=project_build_mentions(text,self.project.get('name',''))
        body=label(text,'chat-comment muted' if message.get('kind')=='system' else 'chat-comment',True); body.set_selectable(True); body.set_yalign(0)
        attributes=Pango.AttrList()
        for mention in re.finditer(r'(?<!\w)@[\w-]+',text):
            weight=Pango.attr_weight_new(Pango.Weight.SEMIBOLD)
            weight.start_index=len(text[:mention.start()].encode('utf-8'))
            weight.end_index=len(text[:mention.end()].encode('utf-8'))
            attributes.insert(weight)
        body.set_attributes(attributes)
        column.append(body); item.append(column)
        if message.get('kind')=='deploy': self.deployment.job_card(column,message,body,head)
        if conflict and not conflict.get('resolving'): self.add_conflict_choices(column,conflict)
        if message.get('agentDiagnostics'):
            details=message['agentDiagnostics']
            stamp.set_hexpand(True)
            action=Gtk.Button(label='Details',css_classes=['request-details'])
            accessible(action,'Request details')
            action.connect('clicked',lambda _:self.show_agent_details(details))
            head.append(action)
        if message.get('attachments'):
            item=conversation_references(self,message,author,item)
        return item,(avatar,name,stamp,body),action,mark

    def add_conflict_choices(self,column,proposal):
        voters=proposal.get('voters',{}); votes=proposal.get('votes',{})
        viewer=self.data.get('participantId')
        names={p.get('id'):p.get('displayName') or p.get('name') for p in self.project.get('sharing',{}).get('participants',[])}
        waiting=[names.get(key) or name for key,name in voters.items() if key not in votes]
        two_roles=len(voters)==2 and 'host' in voters
        options=[('compromise','Agent','agent',proposal.get('message',''))]
        originals=sorted(proposal.get('choices',{}).items(),key=lambda pair:pair[1].get('author')==voters.get('host'))
        for key,request in originals:
            name=request.get('author','')
            role='host' if name==voters.get('host') else 'guest'
            options.append((key,role.title() if two_roles else names.get(request.get('participant'),name),role if two_roles else key,request.get('text','')))
        if two_roles:
            for role in ('guest','host'):
                if not any(option[2]==role for option in options):
                    options.append((None,role.title(),role,'The original request is unavailable'))
            options.sort(key=lambda option:('agent','guest','host').index(option[2]))
        actions=box(spacing=8); actions.set_margin_top(8); column.append(actions)
        def decide(choice):
            self.service.send('accept',proposalId=proposal['id'],choice=choice)
        for choice,title,role,detail in options:
            control=button(title,lambda value=choice:decide(value),tone='dark' if choice and votes.get(viewer)==choice else 'soft')
            accessible(control,title,detail)
            control.set_sensitive(bool(choice and viewer in voters and viewer not in votes and self.data.get('connected')))
            actions.append(control); self.targets['approval-'+role]=control
        if votes:
            progress=f'{len(votes)} of {len(voters)} agreed'
            if waiting: progress+=' — waiting for '+', '.join(waiting)
            caption=label(progress,'small muted',True); column.append(caption)
            self.targets['approval-status']=caption

    def send(self):
        buffer=self.editor.get_buffer(); text=buffer.get_text(buffer.get_start_iter(),buffer.get_end_iter(),False)
        if self.send_button.get_sensitive() and (text.strip() or self.composer_input.refs):
            build_request = (mentions_agent(text,'centaur') or mentions_agent(text,'build'))
            if build_request and not mentions_agent(text,'deploy') and not self.data.get('remote') and not self.agent_setup.require():
                return
            fields={'text':text,'projectId':self.project['id'],'clientId':str(uuid4()),'attachments':list(self.composer_input.refs)}
            if self.comment.phase=='placed': fields['comment']=self.comment.target
            self.pending_message={'text':text,'clientId':fields['clientId'],'attachments':fields['attachments'],'seen':{m['id'] for m in self.project.get('messages',[])},'commentToken':self.comment.token,'comment':fields.get('comment')}
            self.update_send()
            if mentions_agent(text,'deploy'):
                if self.service.send('message',**fields):
                    self.deployment.form(instructions=re.sub(r'(?i)(?<![\w@])@deploy(?![\w-])','',text).strip())
                else: self.clear_preparation()
                return
            if not build_request:
                if not self.service.send('message',**fields): self.clear_preparation()
                return
            pending=self.pending_message
            messages=self.project.get('messages',[])
            pending.update(submitted=time.monotonic(),preparing=True,activity={
                'requestId':fields['clientId'],'phase':'starting',
                'startedAt':datetime.now().astimezone().isoformat(),
                'afterMessage':messages[-1]['id'] if messages else ''})
            self.update_activity_caption(self.current_activity())
            self.refresh_messages()
            self.working_mark.set_working(True)
            if self.reports: self.request_timing={'clientId':fields['clientId']}
            # Freeze the submit-time scene before allowing canvas navigation or edits.
            node=None
            try:
                if self.viewport: node=self.canvas_snapshot()
            except Exception:
                self.show_error('Could not attach the canvas image. Drawing coordinates are included.')
            if self.reports: self.request_timing['sceneReadyMs']=round((time.monotonic()-pending['submitted'])*1000)
            revision=self.project.get('revision')
            directory=Path(self.data['sourcePath']).parent/'.centaur'
            clock=self.window.get_frame_clock()
            painted=None
            def submit():
                nonlocal painted
                if painted is not None:
                    clock.disconnect(painted)
                    painted=None
                if self.closing or self.pending_message is not pending or not pending['preparing']: return False
                pending['preparing']=False
                started=time.monotonic()
                if node is not None:
                    try:
                        texture=self.window.get_renderer().render_texture(node,None)
                        target=directory/('context-'+uuid.uuid4().hex+'.png')
                        directory.mkdir(exist_ok=True)
                        if not texture.save_to_png(str(target)): raise RuntimeError('PNG export failed')
                        fields.update(image=str(target),imageRevision=revision)
                    except Exception:
                        self.show_error('Could not attach the canvas image. Drawing coordinates are included.')
                if self.reports:
                    self.request_timing['renderAndEncodeMs']=round((time.monotonic()-started)*1000)
                    self.request_timing['dispatchMs']=round((time.monotonic()-pending['submitted'])*1000)
                if not self.service.send('message',**fields): self.clear_preparation()
                return False
            def after_paint(frame):
                nonlocal painted
                clock.disconnect(painted)
                painted=None
                if self.reports and self.pending_message is pending:
                    self.request_timing['ackFrameMs']=round((time.monotonic()-pending['submitted'])*1000)
                GLib.idle_add(submit)
            if clock:
                painted=clock.connect('after-paint',after_paint)
                self.window.queue_draw()
            # Unmapped windows may have no frame clock. Never strand their draft.
            GLib.timeout_add(250 if clock else 0,submit)

    def canvas_snapshot(self):
        if self.draft_canvas.active: return None
        # Capture only the canvas, including aligned annotations;
        # the conversation and other application windows stay out.
        snapshot=Gtk.Snapshot.new()
        width,height=self.overlay.get_width(),self.overlay.get_height()
        snapshot.append_color(Gdk.RGBA(red=1,green=1,blue=1,alpha=1),Graphene.Rect().init(0,0,width,height))
        # Send the app and its annotations. The editor backdrop and controls
        # are presentation chrome and would add noise to the model's image.
        for layer in (self.preview_holder,self.ink):
            Gtk.WidgetPaintable.new(layer).snapshot(snapshot,width,height)
        if self.comment.phase=='placed':
            cr=snapshot.append_cairo(Graphene.Rect().init(0,0,width,height))
            cr.rectangle(0,0,width,height); cr.clip()
            bounds=self.ink.compute_bounds(self.root_overlay)[1]
            cr.translate(-bounds.get_x(),-bounds.get_y()); paint_arrow(cr,*self.comment_points(),self.draft_pointer_color()); del cr
        return snapshot.to_node()

    def observe_blocked_motion(self,widget,prop):
        if not widget.has_css_class('blocked-submit'): return
        parent=widget.get_parent()
        origin=widget.compute_bounds(parent)[1].get_x()
        self.blocked_travel=0
        def sample(widget,clock):
            x=widget.compute_bounds(parent)[1].get_x()
            self.blocked_travel=max(self.blocked_travel,abs(x-origin))
            return widget.has_css_class('blocked-submit')
        widget.add_tick_callback(sample)

    def editor_key(self,controller,keyval,keycode,state):
        if self.composer_input.key(keyval,state): return True
        if keyval in (Gdk.KEY_Return,Gdk.KEY_KP_Enter) and not state & Gdk.ModifierType.SHIFT_MASK:
            if self.composer.has_css_class('offline') and self.draft_ready():
                if not reduced_motion(self.composer): self.composer.shake()
            else: self.send()
            return True
        return False

    def dialog(self,title,width=424):
        if self.active_form: self.dismiss_dialog(self.active_form)
        dialog=Modal(self,title,width); self.active_form=dialog
        content=box(True,16,'dialog-card'); content.append(label(title,'dialog-title',True)); dialog.set_child(content)
        self.targets['dialog-card']=content
        key=Gtk.EventControllerKey(); key.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        def escape(c,keyval,keycode,state):
            if keyval==Gdk.KEY_Escape:
                if hasattr(dialog,'escape_handler') and dialog.escape_handler(): return True
                if dialog is getattr(self,'join_dialog',None) and self.join_submitted: return True
                self.dismiss_dialog(dialog); return True
            return False
        key.connect('key-pressed',escape); dialog.add_controller(key)
        return dialog,content

    def dismiss_dialog(self,dialog):
        dialog.destroy()
        if hasattr(self,'deployment') and not self.closing: GLib.idle_add(self.deployment.next_invitation)
        if self.active_form is dialog: self.active_form=None
        if getattr(dialog,'after_dismiss',None) and not self.closing: dialog.after_dismiss()
        if getattr(self,'ended_shares',None) and not self.closing:
            GLib.idle_add(self.show_next_sharing_notice)

    def form(self,title,fields,submit,action='Save',width=400):
        dialog,content=self.dialog(title,width); entries={}
        for key,caption,value in fields:
            content.append(label(caption)); entry=Gtk.Entry(text=value); entry.set_size_request(-1,40); entries[key]=entry; content.append(entry)
        def done():
            values={key:entry.get_text() for key,entry in entries.items()}
            if all(value.strip() for value in values.values()): submit(values); self.dismiss_dialog(dialog)
        row=box(spacing=8); row.set_halign(Gtk.Align.END)
        row.append(button('Cancel',lambda:self.dismiss_dialog(dialog),tone='plain'))
        save=button(action,done,tone='dark'); row.append(save); content.append(row)
        def valid(e): save.set_sensitive(all(e.get_text().strip() for e in entries.values()))
        for entry in entries.values(): entry.connect('activate',lambda e:done()); entry.connect('changed',valid)
        valid(None); dialog.present(); first=next(iter(entries.values())); first.grab_focus(); first.select_region(0,-1)

    def open_project(self,project_id):
        if self.project.get('id')==project_id and self.open_id is None:
            self.navigate('workspace')
            if self.pending_source_change==project_id:
                self.pending_source_change=None
                show_import(self,retry=True)
            return
        self.open_id=project_id; self.service.send('open',projectId=project_id)

    def new_project(self):
        from v2_ui import form_card,field,prompt_field,cancel_button
        if self.agent_setup.resume_form('create') or not self.agent_setup.require(): return
        dialog,content,footer=form_card(self,'Create a project')
        name=Gtk.Entry(placeholder_text='Give the project a name',max_length=100,width_chars=1,css_classes=['import-field'])
        name.set_size_request(-1,40); field(content,'Name',name)
        prompt,widget=prompt_field('What would you like to make?'); field(content,'Prompt',widget)
        cancel_button(self,dialog,footer)
        def done():
            if not name.get_text().strip(): return
            buf=prompt.get_buffer(); text=buf.get_text(buf.get_start_iter(),buf.get_end_iter(),False)
            if text.strip() and not self.agent_setup.require('create'): return
            if self.service.send('create',name=name.get_text().strip(),description=text,generate=bool(text.strip())): self.dismiss_dialog(dialog)
        create=button('Create project',done,tone='dark',width=104); footer.append(create)
        name.connect('changed',lambda e:create.set_sensitive(bool(e.get_text().strip())))
        name.connect('activate',lambda e:done()); create.set_sensitive(False)
        self.targets.update({'create-name':name,'create-prompt':prompt,'create-submit':create})
        dialog.present(); name.grab_focus()

    def rename(self,project):
        self.form('Rename project',[('name','Project name',project['name'])],lambda v:self.service.send('rename',projectId=project['id'],name=v['name']))

    def delete(self,project):
        leave=project.get('remote',False)
        def done():
            return self.service.send('leave' if leave else 'delete',projectId=project['id'])
        self.confirm_project_action('Leave project?' if leave else 'Delete project?',
            'Leave this project?' if leave else 'Please confirm delete',
            ('Leave '+project['name']+' on this device?') if leave else 'The app and conversation will move\nto the recovery folder.',
            'Leave' if leave else 'Yes, delete',done,'delete')

    def stop_sharing(self,project):
        self.confirm_project_action('Stop sharing?','Proceed to remove guests?',
            'Sharing will end and guests will\nlose access to this project.',
            'Yes, proceed',lambda:self.service.send('stopSharing',projectId=project['id']),'stop-sharing')

    def confirm_project_action(self,caption,heading,description,action,submit,target,
                               cancel_label='Cancel',on_cancel=None,destructive=True):
        dialog,card=self.dialog(caption,288)
        self.clear(card); card.add_css_class('delete-dialog'); card.set_spacing(0); card.set_overflow(Gtk.Overflow.HIDDEN)
        hero=Gtk.Overlay(css_classes=['delete-hero']); hero.set_size_request(-1,128); hero.set_child(box())
        if not destructive: hero.add_css_class('install-hero')
        clay=picture(ASSETS/'v2/dc3c7.png',72); clay.set_halign(Gtk.Align.CENTER); clay.set_valign(Gtk.Align.CENTER)
        hero.add_overlay(clay); card.append(hero)
        title=label(heading,'dialog-title',True)
        title.set_xalign(.5); title.set_justify(Gtk.Justification.CENTER)
        title.set_size_request(-1,24); title.set_margin_top(25); card.append(title)
        text=label(description,'delete-description',True)
        text.set_size_request(-1,60 if target=='stop-sharing' else 36)
        text.set_xalign(.5); text.set_justify(Gtk.Justification.CENTER); card.append(text)
        row=box(spacing=16); row.set_margin_top(19); row.set_margin_bottom(24); row.set_margin_start(24); row.set_margin_end(24); card.append(row)
        def dismiss():
            if on_cancel: on_cancel()
            self.dismiss_dialog(dialog)
        cancel=button(cancel_label,dismiss,tone='soft',width=112); row.append(cancel)
        def done():
            if submit(): self.dismiss_dialog(dialog)
        confirm=button(action,done,css='delete-confirm' if destructive else None,tone='dark',width=112); row.append(confirm)
        self.targets[target+'-cancel']=cancel; self.targets[target+'-confirm']=confirm
        if target == 'app':
            card.add_css_class('app-consent')
            title.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            text.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            text.set_margin_start(16); text.set_margin_end(16)
            text.set_margin_top(1); text.set_size_request(-1,44)
            row.set_margin_top(10)
            card.set_focusable(True)
            dialog.present(card)
        else:
            dialog.present(cancel)
        return dialog

    def refresh_ended_shares(self,notices):
        self.ended_shares=notices
        self.reviewed_shares.intersection_update(notice['id'] for notice in notices)
        self.clear(self.sharing_notices)
        for key in list(self.targets):
            if key.startswith('sharing-ended-'): del self.targets[key]
        for notice in notices:
            item=button('Sharing ended · '+(notice.get('name') or 'Shared project'),
                        lambda n=notice:self.show_sharing_notice(n),tone='soft')
            item.centaur_label.set_ellipsize(Pango.EllipsizeMode.END)
            self.sharing_notices.append(item); self.targets['sharing-ended-'+notice['id']]=item
        self.sharing_notices.set_visible(bool(notices))
        if self.ended_share_dialog and all(n['id']!=self.ended_share_dialog.project_id for n in notices):
            self.dismiss_dialog(self.ended_share_dialog)
        if notices: GLib.idle_add(self.show_next_sharing_notice)

    def show_next_sharing_notice(self):
        if not self.active_form and not self.closing and self.data.get('snapshotReady'):
            notice=next((item for item in self.ended_shares if item['id'] not in self.reviewed_shares),None)
            if notice: self.show_sharing_notice(notice)
        return GLib.SOURCE_REMOVE

    def show_sharing_notice(self,notice):
        dialog,content=self.dialog('Sharing ended',360)
        dialog.project_id=notice['id']
        self.ended_share_dialog=dialog; self.reviewed_shares.add(notice['id'])
        def closed():
            self.ended_share_dialog=None; self.resolving_share=False
        dialog.on_close=closed
        name=notice.get('name') or 'this project'
        hero=Gtk.Overlay(css_classes=['sharing-ended-hero']); hero.set_size_request(-1,128); hero.set_child(box())
        clay=picture(ASSETS/'v2/dc3c7.png',72); clay.set_halign(Gtk.Align.CENTER); clay.set_valign(Gtk.Align.CENTER)
        hero.add_overlay(clay); content.prepend(hero)
        explanation=('You can keep the last saved app and conversation as an independent project on this device.'
                     if notice.get('canKeep') else 'There is no saved app on this device to keep.')
        content.append(label(f'The host stopped sharing {name}. '+explanation,None,True))
        self.ended_share_feedback=label('','error small',True); self.ended_share_feedback.set_visible(False)
        content.append(self.ended_share_feedback)
        row=box(spacing=8); row.set_halign(Gtk.Align.END); content.append(row); self.ended_share_actions=row
        def resolve(retain):
            if self.service.send('resolveEndedShare',projectId=notice['id'],retain=retain):
                self.resolving_share=True; row.set_sensitive(False)
        dismiss=button('Don’t keep' if notice.get('canKeep') else 'Done',lambda:resolve(False),tone='soft')
        row.append(dismiss); self.targets['sharing-choice-decline']=dismiss
        if notice.get('canKeep'):
            keep=button('Keep a copy',lambda:resolve(True),tone='dark')
            row.append(keep); self.targets['sharing-choice-keep']=keep
        dialog.escape_handler=lambda:self.resolving_share
        dialog.present(dismiss)

    def notice(self,title,text,confirm=None,action='OK'):
        dialog,content=self.dialog(title)
        content.append(label(text,None,True)); row=box(spacing=8); row.set_halign(Gtk.Align.END)
        cancel=button('Cancel',lambda:self.dismiss_dialog(dialog),tone='plain')
        if confirm: row.append(cancel)
        def done():
            if confirm: confirm()
            self.dismiss_dialog(dialog)
        row.append(button(action,done,tone='dark')); content.append(row); dialog.present()
        if confirm: cancel.grab_focus()

    def show_agent_details(self,details):
        dialog,content=self.dialog('Agent request details',408)
        text=activity_details(details);body=label(text,'small',True);body.set_selectable(True);content.append(body)
        row=box(spacing=8);row.set_halign(Gtk.Align.END)
        copy=button('Copy details',lambda:self.window.get_clipboard().set(text),tone='plain')
        done=button('Done',lambda:self.dismiss_dialog(dialog),tone='dark')
        row.append(copy);row.append(done);content.append(row)
        self.targets.update({'agent-details-copy':copy,'agent-details-done':done})
        dialog.present()

    def join(self):
        from v2_ui import form_card,field,prompt_field,cancel_button
        if not self.data.get('author','').strip():
            self.navigate('settings'); self.name.grab_focus(); return
        dialog,content,footer=form_card(self,'Join a project'); self.join_dialog=dialog
        invitation,widget=prompt_field('Paste the invite code here'); self.join_code=invitation
        field(content,'Invite code',widget)
        self.join_feedback=label('','small muted',True); self.join_feedback.set_visible(False); content.append(self.join_feedback)
        from v2_ui import InlineFormError
        self.join_problem=InlineFormError(footer,widget)
        self.join_error=self.join_problem.row; self.join_error_text=self.join_problem.caption
        self.join_cancel=cancel_button(self,dialog,footer)
        self.join_invalid=False; self.join_submitted=False
        def done():
            if not self.join_submit.get_sensitive(): return
            buf=invitation.get_buffer(); code=buf.get_text(*buf.get_bounds(),False)
            self.join_problem.clear(); self.join_submitted=True; self.update_join()
            self.service.send('join',name=self.data['author'],code=code)
        def edited(_):
            self.join_invalid=False; self.join_problem.clear(); self.update_join()
        self.join_submit=button('Join project',done,tone='dark',width=94); footer.append(self.join_submit)
        invitation.get_buffer().connect('changed',edited); self.update_join()
        self.targets.update({'join-code':invitation,'join-submit':self.join_submit})
        key=Gtk.EventControllerKey(); key.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key.connect('key-pressed',lambda c,k,code,state:(done(),True)[1] if k in (Gdk.KEY_Return,Gdk.KEY_KP_Enter) and not state&Gdk.ModifierType.SHIFT_MASK else False)
        invitation.add_controller(key); dialog.present(); invitation.grab_focus()

    def invite(self):
        from v2_ui import InviteCode,form_card,field,cancel_button
        dialog,content,footer=form_card(self,'Invite someone to collaborate'); self.invite_dialog=dialog
        self.invite_code=InviteCode()
        field(content,'Invite code',self.invite_code)
        content.set_spacing(0)
        content.set_margin_bottom(0)
        hint=label('Send this code to one person. It can be used once and expires in 20 minutes.','small muted',True)
        hint.set_size_request(-1,48); content.append(hint)
        self.invite_result=box(True,8); content.append(self.invite_result)
        cancel_button(self,dialog,footer)
        self.invite_done=button('Done',lambda:self.dismiss_dialog(dialog),tone='dark',width=72)
        footer.append(self.invite_done)
        self.targets.update({'invite-code-field':self.invite_code,'invite-code':self.invite_code.caption,
                             'invite-copy':self.invite_code.copy_button})
        dialog.present(self.invite_done)
        # Each opening creates a fresh single-use invitation using the existing
        # coordinator; copying never generates a second invitation.
        self.service.send('invite',address='iroh')

    def update_join(self):
        joining=self.join_submitted; self.join_code.set_sensitive(not joining); self.join_cancel.set_sensitive(not joining)
        buffer=self.join_code.get_buffer(); text=buffer.get_text(buffer.get_start_iter(),buffer.get_end_iter(),False)
        self.join_submit.set_sensitive(not joining and not self.join_invalid and bool(self.data.get('author','').strip()) and bool(text.strip()))
        button_text(self.join_submit,'Connecting…' if joining else 'Join project')

    @staticmethod
    def text_field(view,placeholder,css='text-field'):
        field=Gtk.Overlay(); field.add_css_class(css); field.set_size_request(-1,104)
        scroll=Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER); scroll.set_child(view); field.set_child(scroll)
        hint=label(placeholder,'muted',True); hint.set_halign(Gtk.Align.START); hint.set_valign(Gtk.Align.START); hint.set_can_target(False)
        field.add_overlay(hint); view.get_buffer().connect('changed',lambda buffer:hint.set_visible(not buffer.get_char_count()))
        return field

    def invitation_dialog(self,code):
        if not hasattr(self,'invite_dialog') or not self.invite_dialog.get_visible(): return
        focus_copy=not self.invite_code.code and self.window.get_focus()==self.invite_done
        self.invite_code.set_code(code)
        if focus_copy and code: self.invite_code.copy_button.grab_focus()

    def send_grid(self,**fields):
        if getattr(self,'syncing_grid',False) or not hasattr(self,'service'): return
        values=dict(getattr(self,'requested_grid',None) or self.data.get('grid',{}))
        if all(values.get(k)==v or (k=='color' and str(values.get(k)).lower()==str(v).lower()) for k,v in fields.items()): return
        values.update(fields)
        self.requested_grid=values; self.settings.send('grid',**values)

    def toggle_grid(self): self.send_grid(enabled=not self.data.get('grid',{}).get('enabled',False))

    def grid_controls(self,content):
        controls={}
        def row(caption,widget):
            line=box(spacing=16); text=label(caption); text.set_hexpand(True); line.append(text); line.append(widget); content.append(line)
        controls['enabled']=Switch(False,lambda value:self.send_grid(enabled=value)); row('Show grid',controls['enabled'])
        from settings_ui import GridColour
        controls['colour']=GridColour(lambda value:self.send_grid(color=value))
        row('Grid colour',controls['colour'])
        controls['size']=Stepper(8,2,64,lambda value:self.send_grid(size=value)); size=box(spacing=8); size.append(controls['size']); size.append(label('pt','small muted')); row('Grid point size',size)
        opacity=Gtk.DropDown.new_from_strings([str(n)+'%' for n in range(0,101,10)]); opacity.set_size_request(128,40); opacity.set_selected(5)
        opacity.connect('notify::selected',lambda w,p:self.send_grid(opacity=w.get_selected()*10)); controls['opacity']=opacity; row('Grid opacity',opacity)
        content.append(label('Saved on this device. The grid is aligned with the native app.','small muted',True)); return controls

    def sync_grid(self):
        values=self.data.get('grid',{}); self.syncing_grid=True
        self.redraw_canvas_guides()
        selected(self.grid_button,values.get('enabled',False))
        for controls in (self.settings_grid,getattr(self,'popup_grid',{})):
            if not controls: continue
            if 'enabled' in controls: controls['enabled'].set_active(values.get('enabled',False))
            controls['size'].set_value(values.get('size',8))
            if hasattr(controls['opacity'],'set_selected'): controls['opacity'].set_selected(round(values.get('opacity',50)/10))
            else: controls['opacity'].set_value(values.get('opacity',50))
            colour=(getattr(self,'requested_grid',None) or values).get('color','#BAE6FF')
            controls['colour'].set_value(colour)
        self.syncing_grid=False

    def grid_settings(self):
        dialog,content=self.dialog('Canvas grid',400); self.popup_grid=self.grid_controls(content); self.sync_grid()
        done=button('Done',lambda:self.dismiss_dialog(dialog),tone='plain'); done.set_halign(Gtk.Align.END); content.append(done); dialog.present()

    def zoom_changed(self):
        if self.draft_canvas and self.draft_canvas.active: self.draft_canvas.viewport.set_zoom(ZOOM_MODES[self.zoom.get_selected()])
        if self.viewport: self.viewport.set_zoom(ZOOM_MODES[self.zoom.get_selected()])
        self.ink.queue_draw()

    def start_preview(self,force=False):
        if self.closing or self.page!='workspace' or not self.project: return False
        if self.project.get('import') and not self.project['import'].get('previewReady'):
            self.stop_preview()
            phase=self.project['import'].get('status')
            self.preview_status=('Use Run preview to continue.' if phase=='readyToRun' else
                'Import could not finish. See chat to retry.' if phase in ('failed','interrupted') else 'Reply in chat to continue the import.')
            return False
        if self.project.get('creationPending'):
            self.stop_preview(); self.preview_status=''; return False
        if self.project.get('appFormat')!='gtk4-v1':
            self.preview_status='This Qt project is preserved. Open it with Qt Centaur.'; return False
        key=(self.project['id'],self.project.get('revision'))
        if key==self.preview_key and not force: return False
        if not self.overlay.get_realized(): return False
        try:
            if self.reports: self.preview_timing={'started':time.monotonic(),'revision':key[1]}
            path=Path(self.data['sourcePath']); bundle=load_bundle(path)
            self.stop_preview()
            backend=self.backend=CasildaBackend()
            self.viewport=PreviewViewport(backend.widget,bundle['width'],bundle['height'],self.redraw_canvas_guides)
            self.preview_holder.append(self.viewport)
            self.preview_key=key
            runtime=Path(self.runtime.name)/self.project['id']; runtime.mkdir(exist_ok=True)
            self.child_report=runtime/'client.json'; self.child_report.unlink(missing_ok=True)
            def launch():
                if self.closing or self.backend is not backend: return False
                if not backend.widget.get_realized() or backend.widget.get_width()!=bundle['width']+192 or backend.widget.get_height()!=bundle['height']+192:
                    return True
                try:
                    self.viewport.set_zoom(ZOOM_MODES[self.zoom.get_selected()])
                    backend.start(AppSpec((os.environ['CENTAUR_GTK_RUNNER'],str(path)),bundle['width'],bundle['height']),runtime,self.child_report)
                    self.preview_status='Connecting native app…'
                except Exception as error:
                    if self.draft_canvas.ready_for(key): self.clear_canvas_draft()
                    self.preview_status='Could not launch app: '+str(error)
                return False
            GLib.timeout_add(16,launch)
        except Exception as error:
            if self.draft_canvas.ready_for(key): self.clear_canvas_draft()
            self.preview_status='Could not open app: '+str(error)
        return False

    def stop_preview(self):
        if self.backend: self.backend.stop()
        if self.viewport:
            self.viewport.release(); self.preview_holder.remove(self.viewport)
        self.backend=self.viewport=None; self.preview_key=None
        self.redraw_canvas_guides()

    def ink_begin(self,gesture,x,y):
        if self.draft_canvas.active or self.tool!='draw' or self.mode!='Build' or not self.data.get('connected') or not self.viewport:
            gesture.set_state(Gtk.EventSequenceState.DENIED); return
        self.stroke_space=AnnotationSpace.capture(self.viewport.describe(),self.ink.get_width(),self.ink.get_height())
        self.stroke_project=self.project.get('id')
        self.stroke_revision=self.project.get('revision')
        self.stroke_color=self.data.get('drawingColor','#138EF5')
        self.ink_origin=(x,y); self.points=[self.stroke_space.point(x,y)]; self.ink.queue_draw()

    def ink_point(self,x,y):
        point=self.stroke_space.point(x,y)
        if self.tool=='comment' and len(self.points)>1: self.points[-1]=point
        elif len(self.points)<4096 and (not self.points or point!=self.points[-1]): self.points.append(point)

    def ink_update(self,gesture,dx,dy):
        if self.points:
            self.ink_point(self.ink_origin[0]+dx,self.ink_origin[1]+dy); self.ink.queue_draw()

    def ink_end(self,gesture,dx,dy):
        if self.points:
            self.ink_point(self.ink_origin[0]+dx,self.ink_origin[1]+dy)
            if self.stroke_project==self.project.get('id') and self.stroke_revision==self.project.get('revision'):
                identity=str(uuid4())
                mark={'id':identity,'tool':self.tool,'points':self.points,'frame':self.stroke_space.frame}
                if not self.data.get('remote') or self.project.get('sharing',{}).get('annotationIds'):
                    self.pending_strokes[identity]=dict(mark,project=self.stroke_project,revision=self.stroke_revision,color=self.stroke_color)
                if not self.service.send('annotation',annotation=mark,baseRevision=self.stroke_revision):
                    self.pending_strokes.pop(identity,None)
            self.points=[]; self.ink.queue_draw()

    def canvas_transform(self):
        viewport=self.draft_canvas.viewport if self.draft_canvas.active else self.viewport
        return viewport.describe() if viewport else None

    def redraw_canvas_guides(self):
        self.canvas_dots.queue_draw()
        self.ink.queue_draw()

    def draw_ink(self,area,cr,width,height):
        g=self.canvas_transform()
        if not g: return
        grid=self.data.get('grid',{})
        if grid.get('enabled'):
            colour=Gdk.RGBA(); colour.parse(grid.get('color','#BAE6FF'))
            x,y,step=grid_lattice(g,grid.get('size',8)); cr.set_source_rgba(colour.red,colour.green,colour.blue,grid.get('opacity',50)/100); cr.set_line_width(.7)
            while x<width: cr.move_to(x,0); cr.line_to(x,height); x+=step
            while y<height: cr.move_to(0,y); cr.line_to(width,y); y+=step
            cr.stroke()
        if self.draft_canvas.active: return
        marks=[a for a in self.project.get('annotations',[]) if a.get('revision')==self.project.get('revision')]
        marks.extend(mark for mark in self.pending_strokes.values() if mark['project']==self.project.get('id') and mark['revision']==self.project.get('revision'))
        if self.points: marks.append({'points':self.points,'tool':self.tool,'frame':self.stroke_space.frame,'color':self.stroke_color})
        cr.set_line_width(2); cr.set_line_cap(1)
        for mark in marks:
            points=mark.get('points',[])
            if not points: continue
            colour=Gdk.RGBA()
            if not colour.parse(mark.get('color','#3366E6')): colour.parse('#3366E6')
            cr.set_source_rgba(colour.red,colour.green,colour.blue,colour.alpha)
            if mark.get('tool')=='comment': points=[points[0],points[-1]]
            try: positions=[annotation_position(p,mark.get('frame'),g) for p in points]
            except (ValueError,KeyError,TypeError): continue
            for i,(x,y) in enumerate(positions):
                (cr.move_to if i==0 else cr.line_to)(x,y)
            cr.stroke()
            if mark.get('tool')=='comment' and len(points)>1:
                import math
                a,b=positions[0],positions[-1]
                angle=math.atan2(b[1]-a[1],b[0]-a[0]); x,y=b
                for offset in (-.5,.5):
                    cr.move_to(x,y); cr.line_to(x-10*math.cos(angle+offset),y-10*math.sin(angle+offset))
                cr.stroke()

    def window_bounds(self,widget):
        ok,rect=widget.compute_bounds(self.window)
        if ok and isinstance(widget.get_native(),Gtk.Popover):
            # Pinned GTK includes the parent surface translation when crossing
            # the popover's native surface. Reports use visible window-widget
            # coordinates, just like normal child targets and native input.
            x,y=self.window.get_surface_transform()
            rect=Graphene.Rect().init(rect.get_x()-x,rect.get_y()-y,rect.get_width(),rect.get_height())
        return ok,rect

    def poll(self):
        if self.closing: return False
        self.agent_setup.refresh()
        self.updates.tick()
        activity=self.current_activity()
        self.working_mark.set_working(bool(activity))
        if activity: self.update_activity_caption(activity)
        comment_geometry=self.comment_points()
        shared_geometry=self.shared_comment_points()
        geometry_pair=(comment_geometry,shared_geometry,self.shared_pointer_color())
        if geometry_pair!=self.comment_geometry:
            self.comment_geometry=geometry_pair; self.comment_overlay.queue_draw()
        self.undo_button.set_sensitive(self.can_undo())
        # Preserve the reference breakpoints and the chat width on window resize.
        compact=self.window.get_width()<760
        self.sidebar.set_size_request(COMPACT_SIDEBAR if compact else SIDEBAR,-1)
        (self.sidebar.add_css_class if compact else self.sidebar.remove_css_class)('compact')
        for item in self.nav_labels: item.set_visible(not compact)
        self.links.set_margin_start(16 if compact else 24); self.links.set_margin_end(16 if compact else 24)
        for item in self.nav.values(): item.get_child().set_halign(Gtk.Align.CENTER if compact else Gtk.Align.START)
        self.name_button.set_visible(not compact)
        self.profile_bar.set_orientation(Gtk.Orientation.VERTICAL if compact else Gtk.Orientation.HORIZONTAL)
        self.profile_bar.set_spacing(2 if compact else 10)
        inset=24 if self.stack.get_width()<720 else 40
        margins(self.cards,inset)
        self.sharing_notices.set_margin_start(inset); self.sharing_notices.set_margin_end(inset)
        setting_margin=24 if self.stack.get_width()<648 else 72
        margins(self.settings_inner,setting_margin); self.settings_inner.set_margin_top(48)
        self.settings_limit.maximum=504+2*setting_margin
        if self.page=='workspace':
            self.layout_workspace()
        if hasattr(self,'invite_create'):
            self.invite_create.set_sensitive(not self.data.get('inviting',False)); button_text(self.invite_create,'Preparing invitation…' if self.data.get('inviting') else 'Create invitation')
        if self.backend and self.backend.process:
            if self.backend.process.poll() is not None:
                if self.draft_canvas.ready_for(self.preview_key): self.clear_canvas_draft()
                self.preview_status=('Preview closed · Use Reopen preview' if self.backend.process.returncode==0 else 'App stopped · Use Reopen preview')
            elif self.child_report.exists():
                if self.reports and 'started' in self.preview_timing and 'readyObservedMs' not in self.preview_timing:
                    self.preview_timing['readyObservedMs']=round((time.monotonic()-self.preview_timing['started'])*1000)
                if self.draft_canvas.ready_for(self.preview_key):
                    self.clear_canvas_draft()
                observed=self.creation_preview
                if observed and observed[:2]==self.preview_key and self.page=='workspace':
                    self.creation_preview=None
                    def accepted_painted():
                        if self.preview_key==observed[:2] and self.page=='workspace' and not self.draft_canvas.active:
                            self.creation_event(observed[2],'gtk_interactive_painted')
                    self.viewport.on_next_paint(accepted_painted)
                self.preview_status=''; self.capture_thumbnail()
        closed=bool(self.backend and self.backend.process and self.backend.process.poll()==0 and not self.draft_canvas.active)
        self.reopen_preview.set_visible(closed)
        self.preview_label.set_text('' if closed or self.import_working.get_visible() or self.draft_canvas.active else self.preview_status)
        if self.reports:
            self.reports.mkdir(parents=True,exist_ok=True)
            data={'pid':os.getpid(),'page':self.page,'windowSize':[self.window.get_width(),self.window.get_height()],
                  'surfaceOffset':list(self.window.get_surface_transform()),
                  'nativePointer':self.native_pointer,'nativePointerSerial':self.native_pointer_serial,
                  'windowChrome':{'decorated':self.window.get_decorated(),'headerHeight':self.top.get_height(),'closeAction':self.targets['window-close'].get_action_name() if 'window-close' in self.targets else None},
                  'workingAnimation':{'mapped':self.working_mark.get_mapped(),'running':self.working_mark.tick is not None,
                      'opacities':self.working_mark.frame_opacities,'motionProperty':self.working_mark.motion_property,
                      'preference':int(self.working_mark.settings.get_property(self.working_mark.motion_property))},
                  'settings':{'pending':bool(self.settings.pending or self.settings.name_timeout),'failed':self.settings.failed,'status':self.saved_caption.get_text(),
                              'badgeVisible':self.saved_status.get_visible(),'badgeOpacity':self.saved_status.get_opacity(),'savedUntil':self.settings.saved_until},
                  'waiting':{'visible':self.import_working.get_visible(),'operation':getattr(self.import_working,'operation','import'),
                             'title':self.import_working.title.get_text(),'support':self.import_working.status.get_text()},
                  'motion':{'workspace':self.workspace_motion.value,'workspaceRunning':self.workspace_motion.callback is not None,
                            'mode':self.mode_switch.motion.value,'modeRunning':self.mode_switch.motion.callback is not None},
                  'grid':self.data.get('grid',{}),'author':self.data.get('author',''),'busy':self.data.get('busy',False),
                  'role':self.data.get('collaborationRole',''),'endedShares':self.data.get('endedShares',[]),
                  'focus':self.window.get_focus().__gtype__.name if self.window.get_focus() else None,
                  'focusId':id(self.window.get_focus()) if self.window.get_focus() else None,
                  'form':self.active_form.get_title() if self.active_form and self.active_form.get_visible() else None,'project':self.project,'projects':self.data.get('projects',[]),'status':self.data.get('status'),
                  'previewStatus':self.preview_status,'viewport':self.viewport.describe() if self.viewport else None,
                  'error':(self.join_error_text.get_text() if getattr(self,'join_error',None) and self.join_error.get_mapped()
                           else self.error_label.get_text() if self.error_toast.get_visible() else ''),
                  'childPid':self.backend.process.pid if self.backend and self.backend.process else None,'mode':self.mode,'targets':{}}
            data['focusedTargets']=[name for name,widget in self.targets.items() if widget.has_focus()]
            data['imageChooser']=None
            for chooser in Gtk.Window.list_toplevels():
                if not (isinstance(chooser,Gtk.FileChooserDialog) and chooser.get_mapped() and chooser.get_title()=='Attach images'):
                    continue
                accept=chooser.get_widget_for_response(Gtk.ResponseType.ACCEPT) or chooser.get_default_widget()
                if accept:
                    ok,bounds=accept.compute_bounds(chooser)
                    if ok:
                        rows={}
                        pending=[chooser]
                        while pending:
                            widget=pending.pop()
                            child=widget.get_first_child()
                            while child:
                                if child.get_mapped(): pending.append(child)
                                child=child.get_next_sibling()
                            if not isinstance(widget,(Gtk.Inscription,Gtk.Label)): continue
                            name=widget.get_text() or ''
                            if not name.lower().endswith(('.png','.jpg','.jpeg','.webp')): continue
                            visible,rect=widget.compute_bounds(chooser)
                            if visible and rect.get_width()>0:
                                rows[hashlib.sha256(name.encode()).hexdigest()]=[rect.get_x()+rect.get_width()/2,rect.get_y()+rect.get_height()/2]
                        data['imageChooser']={'width':chooser.get_width(),'height':chooser.get_height(),
                            'canAccept':accept.is_sensitive(),'selected':chooser.get_files().get_n_items(),
                            'rows':rows,
                            'button':[bounds.get_x()+bounds.get_width()/2,bounds.get_y()+bounds.get_height()/2]}
            draft_buffer=self.editor.get_buffer()
            draft=draft_buffer.get_text(draft_buffer.get_start_iter(),draft_buffer.get_end_iter(),False).encode()
            data['draft']={'bytes':len(draft),'sha256':hashlib.sha256(draft).hexdigest(),
                           'imageError':self.composer_input.notice.caption.get_text(),
                           'suggestion':self.composer_input.suffix,'canSend':self.send_button.get_sensitive(),
                           'attachments':[r['type'] for r in self.composer_input.refs]}
            data['requestTiming']=self.request_timing
            data['previewTiming']={k:v for k,v in self.preview_timing.items() if k!='started'}
            data['bridgePid']=self.service.process.pid
            data['collaborationUI']={'role':self.chat_role.get_text(),'peer':self.chat_status.get_text(),
                'model':self.model_caption.get_text(),'offline':self.composer.has_css_class('offline'),
                'placeholder':self.composer.placeholder.get_text() if self.composer.placeholder.get_visible() else '',
                'blockedTravel':self.blocked_travel,
                'modelSectionOffset':self.settings.scroll.get_vadjustment().get_value()}
            data['stopSensitive']=self.stop_button.get_sensitive()
            data['activity']={'inConversation':self.busy.get_parent()==self.messages,
                'widget':id(self.busy),'caption':self.busy_text.get_text(),
                'animationEpoch':getattr(self.working_mark,'epoch',None),
                'requestId':self.current_activity().get('requestId'),'phase':self.current_activity().get('phase')}
            focus=self.window.get_focus()
            if focus!=getattr(self,'report_focus',None):
                self.report_focus=focus; self.report_focus_sequence=getattr(self,'report_focus_sequence',0)+1
            data['focusSequence']=getattr(self,'report_focus_sequence',0)
            data['tooltipWindows']=[type(w).__name__ for w in Gtk.Window.list_toplevels() if w.get_visible() and w.get_css_name()=='tooltip']
            data['layout']={'sidebarVisible':self.sidebar.get_visible(),'sidebarWidth':self.sidebar.get_width(),
                            'chatWidth':self.chat.get_width(),'tileColumns':__import__('ui').columns(self.cards.get_width()),'gridWidth':self.cards.get_width(),
                            'bodyFont':self.chat_body.get_pango_context().get_font_description().to_string() if hasattr(self,'chat_body') else None,
                            'statusFont':self.chat_status.get_pango_context().get_font_description().to_string(),
                            'headerText':self.chat_status.get_text()}
            data['chatRows']=[]
            data['assetSlots']=[]
            data['thumbnails']={}
            for key,widget in self.targets.items():
                if key.startswith('thumbnail-') and widget.get_mapped() and getattr(widget,'padding',0) and hasattr(widget,'content_rect'):
                    data['thumbnails'][key[len('thumbnail-'):]]={'contentRect':widget.content_rect,
                        'textureSize':[widget.texture.get_width(),widget.texture.get_height()]}
            data['tooltipWidgets']=[]
            def asset_slots(widget):
                if widget.get_has_tooltip(): data['tooltipWidgets'].append({'type':type(widget).__name__,'text':widget.get_tooltip_text()})
                filename=getattr(widget,'filename',None)
                if filename and widget.get_mapped() and Path(filename).is_relative_to(ASSETS):
                    ok,rect=self.window_bounds(widget)
                    if ok and rect.get_width()>0 and rect.get_height()>0: data['assetSlots'].append({'file':str(Path(filename).relative_to(ASSETS)),
                        'bounds':[rect.get_x(),rect.get_y(),rect.get_width(),rect.get_height()]})
                child=widget.get_first_child()
                while child:
                    asset_slots(child); child=child.get_next_sibling()
            asset_slots(self.window)
            # The integrated native header precedes the content overlay.
            # Report pointer geometry in the same window coordinates as all
            # other targets; painting and capture retain overlay coordinates.
            origin=self.root_overlay.compute_bounds(self.window)[1]
            reported_comment=[None if point is None else (point[0]+origin.get_x(),point[1]+origin.get_y()) for point in comment_geometry]
            reported_shared=[None if point is None else (point[0]+origin.get_x(),point[1]+origin.get_y()) for point in shared_geometry]
            color='#'+''.join(f'{round(channel*255):02X}' for channel in self.shared_pointer_color())
            data['sharedPointer']={'tail':reported_shared[0],'head':reported_shared[1],'color':color}
            pointer=self.project.get('humanPointer') or {}
            row=getattr(self,'message_widgets',{}).get(pointer.get('messageId'))
            if row:
                ok,rect=self.window_bounds(getattr(row[1],"pointer_anchor",row[1]))
                if ok: data['sharedPointer']['messageBounds']=[rect.get_x(),rect.get_y(),rect.get_width(),rect.get_height()]
            data['inkPending']=list(self.pending_strokes)
            data['drawingColor']=self.data.get('drawingColor')
            if 'approval-status' in self.targets:
                data['approvalStatus']=self.targets['approval-status'].get_text()
            data['commentPointer']={'phase':self.comment.phase,'tail':reported_comment[0],'head':reported_comment[1],
                                    'reference':self.comment.target,'token':self.comment.token,'color':self.draft_pointer_color()}
            adjustment=self.chat_scroll.get_vadjustment()
            data['chatScroll']={'upper':adjustment.get_upper(),'pageSize':adjustment.get_page_size(),
                                'value':adjustment.get_value(),'scrollable':self.chat_scrollbar.get_sensitive(),
                                'barOpacity':self.chat_scrollbar.get_opacity()}
            data['chatMessageAppearance']={
                key:{'author':row[2][1].get_text(),'image':isinstance(row[2][0],Gtk.Overlay),'own':row[1].has_css_class('own-message'),
                     'inConversation':row[1].get_parent()==self.messages}
                for key,row in getattr(self,'message_widgets',{}).items()}
            data['rosterImages']={
                key:sum(hasattr(chip.get_child(),'filename') for chip in widget)
                for key,widget in self.targets.items() if key.startswith('collaborators-')}
            for widgets in getattr(self,'message_rows',[])[:4]:
                row={}
                for key,widget in zip(('avatar','name','time','body'),widgets):
                    ok,rect=self.window_bounds(widget)
                    if not ok or rect.get_width()<=0 or rect.get_height()<=0: continue
                    entry={'bounds':[rect.get_x(),rect.get_y(),rect.get_width(),rect.get_height()]}
                    if key=='avatar': entry['image']=isinstance(widget,Gtk.Overlay)
                    if isinstance(widget,Gtk.Label):
                        iterator=widget.get_layout().get_iter(); baselines=[]
                        while True:
                            baselines.append(rect.get_y()+widget.get_layout_offsets()[1]+iterator.get_baseline()/Pango.SCALE)
                            if not iterator.next_line(): break
                        entry['baselines']=baselines
                    row[key]=entry
                if len(row)==4: data['chatRows'].append(row)
            data['updater']={'version':self.version(),'status':self.updates.status.get_text(),
                             'iconState':self.updates.icon.state,'fraction':self.updates.icon.fraction,
                             'versionChip':self.updates.version.get_text().replace('\n',' '),
                             'badge':self.updates.dot.get_visible(),'action':self.updates.button.get_label(),
                             'actionSensitive':self.updates.button.get_sensitive(),
                             'confirmationVisible':bool(self.updates.confirmation and self.updates.confirmation.get_visible()),
                             'available':bool(self.updates.manifest),'running':bool(self.updates.process),
                             'work':str(self.updates.work) if self.updates.work else None,
                             'package':os.environ.get('CENTAUR_GTK_PACKAGE')}
            theme=Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
            data['branding']={'appIcon':self.window.get_icon_name(),'fullIcon':theme.has_icon(APP_ID),
                              'symbolicIcon':theme.has_icon(APP_ID+'-symbolic')}
            if self.active_form and self.active_form.get_title()=='Import a project':
                data['importDialog']={'canImport':self.targets['import-submit'].get_sensitive(),
                    'failure':getattr(self,'import_discovery_failure',None),
                    'branchVisible':self.targets['import-branch'].get_mapped(),
                    'branchLabel':self.targets['import-branch-label'].get_text(),
                    'branches':[k[len('import-branch-option-'):] for k,v in self.targets.items() if k.startswith('import-branch-option-') and v.get_mapped()],
                    'nameFocused':bool(self.targets['import-name'].get_state_flags() & Gtk.StateFlags.FOCUS_WITHIN)}
            try: data['child']=json.loads(self.child_report.read_text()) if self.backend else None
            except (AttributeError,FileNotFoundError,ValueError): data['child']=None
            for name,widget in self.targets.items():
                if not widget.get_mapped(): continue
                ok,r=self.window_bounds(widget)
                if ok and r.get_width()>0 and r.get_height()>0: data['targets'][name]=[r.get_x(),r.get_y(),r.get_width(),r.get_height()]
            target=self.reports/'shell.json'; target.with_suffix('.tmp').write_text(json.dumps(data)); target.with_suffix('.tmp').replace(target)
        return True

    def close(self):
        if self.scrollbar_timeout is not None: GLib.source_remove(self.scrollbar_timeout); self.scrollbar_timeout=None
        if self.closing: return False
        if self.agent_setup.install.snapshot()['active']:
            self.settings.open_models()
            return True
        self.settings.close()
        self.closing=True; self.stop_preview()
        self.workspace_motion.stop()
        self.mode_switch.motion.stop()
        self.chat_layer.release()
        self.canvas_layer.release()
        if self.active_form: self.dismiss_dialog(self.active_form)
        self.agent_setup.close()
        if hasattr(self,'service'): self.service.close()
        self.composer_input.close(); self.composer.release(); self.cards.clear(); self.settings_limit.release(); self.empty_limit.release()
        self.runtime.cleanup()
        return False

    def do_shutdown(self):
        if not self.closing: self.close()
        Gtk.Application.do_shutdown(self)


def main():
    parser=argparse.ArgumentParser(description='Centaur GTK4 development preview')
    parser.add_argument('--data-dir',type=Path)
    parser.add_argument('--desktop-launch',action='store_true')
    parser.add_argument('--report-dir',type=Path)
    parser.add_argument('--update-session',type=Path)
    parser.add_argument('--runtime-preflight',action='store_true')
    parser.add_argument('--stop-host',action='store_true')
    parser.add_argument('--version',action='version',version='Centaur GTK4 '+running_build())
    args=parser.parse_args()
    desktop_root=launch_settings() if args.desktop_launch else None
    os.environ['PATH']=str(Path.home()/'.local/bin')+os.pathsep+os.environ.get('PATH','')
    root=(args.data_dir or desktop_root or Path.home()/'.local/share/Centaur/GTK4').expanduser().resolve(); root.mkdir(parents=True,exist_ok=True)
    if args.stop_host: return subprocess.call([os.environ['CENTAUR_GTK_HOST'],'--stop','--data-dir',str(root)])
    if args.runtime_preflight or os.environ.get('CENTAUR_REQUIRE_RUNTIME_MATCH')=='1':
        from runtime_preflight import check
        result=check(root)
        if args.runtime_preflight or not result['ready']:
            print(json.dumps(result,indent=2),flush=True)
            return 0 if result['ready'] else 3
    try: register_desktop(os.environ['CENTAUR_GTK_PACKAGE'],root)
    except OSError as error: print('Could not register the GTK4 desktop icon: '+str(error),file=sys.stderr)
    app=Centaur(root,args.report_dir,args.update_session)
    for signum in (signal.SIGINT,signal.SIGTERM): GLib.unix_signal_add(GLib.PRIORITY_DEFAULT,signum,lambda:(app.quit(),GLib.SOURCE_REMOVE)[1])
    return app.run([])


if __name__=='__main__': raise SystemExit(main())
