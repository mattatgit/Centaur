"""Public activity presentation; never renders model deltas or provider logs."""
from datetime import datetime,timezone

PHASES={
    'deploy_provisioning':'Downloading the native application runtime…',
    'deploy_preparing':'Preparing application…', 'deploy_validating':'Validating application…',
    'deploy_packaging':'Packaging application…',
    'starting':'Preparing request…', 'waiting':'Waiting for response…',
    'reading_design':'Reading the referenced Figma design…', 'processing':'Thinking…', 'responding':'Responding…',
    'retrying':'Trying again…', 'finishing':'Finishing up…',
    'inspecting':'Inspecting project files…', 'searching':'Searching project files…',
    'acquiring':'Copying the selected source…', 'saving':'Saving changes…',
    'validating':'Testing changes…', 'complete':'Finishing up…',
    'runtime_version':'Checking the diagnostic runtime…', 'validate_manifest':'Checking a manifest…',
    'diagnostics':'Reviewing recorded diagnostics…', 'source_facts':'Reviewing recorded source facts…',
    'preparing_images':'Preparing attached images…', 'reading_stylesheet':'Reading style.css…',
    'reading_app.py':'Reading app.py…', 'reading_app.ui':'Reading app.ui…', 'reading_style.css':'Reading style.css…',
    'editing_draft':'Editing the application…', 'inspecting_draft':'Inspecting the private draft…',
    'reading_microphone_icon':'Reading the microphone artwork…',
    'receiving_edit':'Preparing changes…',
    'correcting':"Correcting changes…",
    'failed':'Finishing up…',
}


def age(value,now):
    try:return max(0,int(now-datetime.fromisoformat(value.replace('Z','+00:00')).timestamp()))
    except (TypeError,ValueError,AttributeError):return 0


def caption(activity,now=None):
    now=datetime.now(timezone.utc).timestamp() if now is None else now
    seconds=age(activity.get('startedAt'),now);phase=activity.get('phase','waiting')
    text=PHASES.get(phase,PHASES['waiting'])
    if seconds>=60:
        if phase in ('starting','waiting','processing','responding','receiving_edit') and age(activity.get('updatedAt'),now)>=60:
            text='Waiting for response…'
        text+=' · '+str(seconds//60)+'m '+str(seconds%60).zfill(2)+'s'
    return text


def details_text(details):
    lines=['This report contains lifecycle metadata, not provider output or private reasoning.']
    for key,title in [('code','Outcome'),('layer','Layer'),('lastActivePhase','Last observed phase'),
                      ('model','Model'),('requestId','Request'),('runId','Agent run')]:
        value=details.get(key)
        if isinstance(value,str) and value:lines.append(title+': '+value[:357])
    for key,title in [('elapsedMs','Agent response elapsed'),('requestElapsedMs','Whole request elapsed'),('deadlineMs','Per-response limit'),('requestLimitMs','Recovery time limit'),
                      ('lastEventMs','Last event'),('lastProviderActivityMs','Last provider activity')]:
        value=details.get(key)
        if isinstance(value,(int,float)) and value>=0:lines.append(title+': '+str(round(value/1000,1))+'s')
    for key,title in [('events','Events received'),('streamUpdates','Stream updates'),('retries','OMP retries'),
                      ('textUpdates','Answer updates'),('thinkingUpdates','Private-processing updates (content omitted)'),
                      ('responseTextBytes','Answer text bytes'),('turns','OMP turns'),('ompToolExecutions','OMP tool executions'),
                      ('stdoutBytes','JSON event-stream bytes'),('stderrBytes','Error-channel bytes'),('promptBytes','Request bytes')]:
        value=details.get(key)
        if isinstance(value,(int,float)) and value>=0:lines.append(title+': '+str(int(value)))
    if 'correctiveAttempts' in details:
        lines.append('Corrective attempts: '+str(details['correctiveAttempts']))
        lines.append('Recovery outcome: '+str(details.get('recoveryOutcome','unknown')))
        lines.append('Original revision and directions: '+('matched' if details.get('revisionConsistent') else 'changed'))
        for failure in details.get('validationFailures', [])[:3]:
            operation=failure.get('operation',0)
            lines.append('Validation: '+failure['stage']+' / '+failure['category']+
                         (' (edit '+str(operation)+')' if operation else '')+
                         (' / '+failure['file'] if failure.get('file') in ('app.py','app.ui','style.css') else ''))
    if details.get('recoveryOutcome') == 'committed':
        lines.append('Saved app source: corrected change committed')
    elif details.get('sourceComparisonAvailable'):
        lines.append('Saved app source: '+('verified unchanged' if details.get('sourceUnchanged') else 'changed during this request'))
    else:lines.append('Saved app source: unchanged state could not be verified')
    lines.append('A quiet process does not establish a stall or a lost connection. Last activity identifies only what Centaur observed.')
    return '\n'.join(lines)
