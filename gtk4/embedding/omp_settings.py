"""OMP's documented settings RPC, isolated from the project/agent process.

Never prompts a model, registers tools, reads credential files, or forwards raw
RPC data to reports. Authentication changes require an explicit Settings action.
"""
import json
import os
import signal
import subprocess
import tempfile
import threading
import uuid


COMMANDS=frozenset(('get_login_providers','get_available_models','get_state',
                    'set_model','login','get_logout_accounts','logout'))


# OMP refuses to enter non-interactive RPC mode without a session model.
# This explicit selector is scoped to the settings process; it is never used for
# inference, persisted, or reported to the user as their configured model.
BOOTSTRAP_MODEL='openai/gpt-6.1-sol'
MISSING_DEFAULT='No default model selected.'
READ_CATALOG=frozenset(('get_login_providers','get_available_models','get_state'))


def local_model_ready(catalog,runtime_model,selected_model=''):
    # OMP filters get_available_models by locally configured credentials and its
    # enabled-model rules. It supports API-key and local providers that do not
    # appear in get_login_providers (which only enumerates OAuth mechanisms).
    model=selected_model or ('/'.join((runtime_model.get('provider',''),runtime_model.get('id','')))
                             if isinstance(runtime_model,dict) else '')
    return any(row.get('provider') and row.get('id') and
               row['provider']+'/'+row['id']==model for row in catalog)


class OmpSettings:
    def __init__(self, executable, deliver, dispatch, later=None):
        self.executable=executable; self.deliver=deliver; self.dispatch=dispatch
        self.process=None; self.work=None; self.pending={}; self.lock=threading.Lock(); self.closed=False
        self.state_lock=threading.RLock(); self.later=later
        self.bootstrap=False; self.bootstrap_selected=False; self.received_reply=False

    def start(self):
        process=self.process
        if process and (process.poll() is None or self.pending): return
        if process: self.failed(process)
        if self.work: self.work.cleanup()
        self.work=tempfile.TemporaryDirectory(prefix='centaur-omp-settings-')
        argv=[self.executable,'--mode','rpc','--no-session','--no-skills',
              '--no-rules','--no-tools','--no-extensions','--no-lsp','--no-title']
        if self.bootstrap: argv.extend(('--model',BOOTSTRAP_MODEL))
        self.process=subprocess.Popen(argv,cwd=self.work.name,
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            start_new_session=True,text=True,encoding='utf-8',errors='replace',bufsize=1)
        self.bootstrap_selected=False; self.received_reply=False
        threading.Thread(target=self.read,args=(self.process,),daemon=True).start()

    def request(self,kind,callback,**fields):
        if kind not in COMMANDS: raise ValueError('Unsupported settings operation')
        with self.state_lock:
            if self.closed:
                self.dispatch(callback,{'success':False}); return None
            try: self.start()
            except (OSError,ValueError):
                self.dispatch(callback,{'success':False}); return None
            ident=uuid.uuid4().hex
            command={'id':ident,'type':kind,**fields}
            self.pending[ident]=(command,callback)
            try: self.write(command)
            except (OSError,ValueError):
                # A failed startup can close stdin before the first write. EOF
                # on the reader determines whether bootstrap is appropriate.
                pass
        delay=180 if kind=='login' else 45
        if self.later: self.later(delay,lambda:self.expire(ident))
        else:
            timer=threading.Timer(delay,lambda:self.dispatch(self.expire,ident)); timer.daemon=True; timer.start()
        return ident

    def write(self,value):
        with self.lock:
            process=self.process
            if process is None: raise BrokenPipeError('Settings process stopped')
            process.stdin.write(json.dumps(value)+'\n'); process.stdin.flush()

    def read(self,process):
        missing=threading.Event()
        def classify_startup():
            # Retain only an exact diagnostic flag. Raw stderr is drained in
            # bounded chunks and never sent to the UI, logs or provider state.
            tail=''
            try:
                while chunk:=process.stderr.buffer.read1(4096):
                    text=tail+chunk.decode('ascii','replace')
                    if MISSING_DEFAULT in text: missing.set()
                    tail=text[-len(MISSING_DEFAULT):]
            except (OSError,ValueError): pass
        stderr=threading.Thread(target=classify_startup,daemon=True); stderr.start()
        try:
            while not self.closed:
                line=process.stdout.readline(4*1024*1024+1)
                if not line or len(line)>4*1024*1024: break
                try: value=json.loads(line)
                except ValueError: continue
                if value.get('type')=='response': self.dispatch(self.response,process,value)
                elif value.get('type')=='extension_ui_request': self.dispatch(self.auth_request,process,value)
        except (OSError,ValueError): pass
        finally:
            stderr.join(timeout=0.5)
            self.dispatch(self.failed,process,missing.is_set())

    def auth_request(self,process,value):
        with self.state_lock:
            active=(process is self.process and not self.closed and
                    any(command['type']=='login' for command,callback in self.pending.values()))
        if active: self.deliver(value)
        return False

    def response(self,process,value):
        with self.state_lock:
            if self.closed or process is not self.process: return False
            entry=self.pending.pop(value.get('id'),None)
            if entry:
                self.received_reply=True
                command,callback=entry
                if self.bootstrap and value.get('success'):
                    if command['type']=='set_model': self.bootstrap_selected=True
                    elif command['type']=='get_state' and not self.bootstrap_selected:
                        value={**value,'data':{**value.get('data',{}),'model':None}}
        if entry: callback(value)
        return False

    def failed(self,process=None,missing_default=False):
        with self.state_lock:
            if process is not None and process is not self.process: return False
            stopped=self.process; self.process=None
            if stopped: self.stop_process(stopped)
            if self.closed: return False
            if (missing_default and not self.bootstrap and not self.received_reply and self.pending and
                    all(command['type'] in READ_CATALOG for command,callback in self.pending.values())):
                self.bootstrap=True
                try:
                    self.start()
                    for command,callback in self.pending.values(): self.write(command)
                    return False
                except (OSError,ValueError):
                    if self.process: self.stop_process(self.process); self.process=None
            callbacks=[callback for command,callback in self.pending.values()]; self.pending.clear()
        for callback in callbacks: callback({'success':False})
        return False

    def expire(self,ident):
        with self.state_lock: entry=self.pending.pop(ident,None)
        if entry and not self.closed:
            self.failed(self.process); entry[1]({'success':False})
        return False

    def answer(self,ident,value=None,cancelled=False):
        try: self.write({'type':'extension_ui_response','id':ident,'value':value,'cancelled':cancelled})
        except (OSError,ValueError): pass

    def close(self):
        if self.closed: return
        with self.state_lock:
            self.closed=True; self.pending.clear(); process=self.process; self.process=None
        if process: self.stop_process(process)
        if self.work: self.work.cleanup()

    @staticmethod
    def stop_process(process):
        try:
            if process.poll() is None:
                os.killpg(process.pid,signal.SIGTERM); process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid,signal.SIGKILL); process.wait(timeout=2)
        except ProcessLookupError: process.wait(timeout=2)
        for stream in (process.stdin,process.stdout,process.stderr):
            try: stream.close()
            except (OSError,ValueError): pass
