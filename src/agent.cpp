#include "agent.h"
#include "agentprompt.h"
#include "attachments.h"
#include <QBuffer>
#include <QImageReader>
#include <QJsonDocument>
#include <QJsonArray>
#include <QStandardPaths>
#include <QDir>
#include <QVersionNumber>
#include <QFileInfo>
#include <QFile>
#include <QTemporaryFile>
#include <QSet>
#include <QRegularExpression>
#include <QUuid>
#include <QDateTime>
#include <QScopeGuard>
#include <QCryptographicHash>
#include <algorithm>
#ifdef Q_OS_LINUX
#include <sys/prctl.h>
#endif
#ifdef Q_OS_UNIX
#include <signal.h>
#include <unistd.h>
#endif

Agent::Agent(QObject *parent, int deadlineMs, QString designSocket) : QObject(parent), m_designSocketPath(std::move(designSocket)), m_deadlineMs(std::clamp(deadlineMs,1,180000)), m_responseLimitMs(m_deadlineMs) {
    m_streamCaptionTimer.setSingleShot(true);
    connect(&m_streamCaptionTimer,&QTimer::timeout,this,[this] { observe(m_pendingStreamPhase,true); });
    m_timeout.setSingleShot(true);
    m_timeout.setTimerType(Qt::PreciseTimer);
#ifdef Q_OS_UNIX
    m_process.setUnixProcessParameters(QProcess::UnixProcessFlag::CreateNewSession);
#endif
    connect(&m_process, &QProcess::started, this, [this] {
        m_timings["processStarted"]=m_clock.elapsed();
        emit creationStage(m_runId,"omp_started");
        m_started=true; m_processGroup=m_process.processId(); observe("waiting",true);
        if (m_tools) writeToolFrame({{"id",m_runId+"/protocol"},{"type","negotiate_protocol"},{"protocolVersion",2}});
    });
    connect(&m_process, &QProcess::readyReadStandardOutput, this, &Agent::readOutput);
    connect(&m_process, &QProcess::readyReadStandardError, this, [this] {
        // Drain without retaining provider errors, credentials or raw logs.
        m_stderrBytes+=m_process.readAllStandardError().size();
    });
    connect(&m_timeout, &QTimer::timeout, this, [this] {
        readOutput();
        if (m_cancelled) return;
        failRun(m_agentEnded ? "agent_shutdown_deadline" : "agent_deadline",
            "Centaur stopped this agent response at its time limit. Try a smaller step, or open the request details.");
    });
    connect(&m_process, &QProcess::errorOccurred, this, [this](QProcess::ProcessError e) {
        if (e == QProcess::FailedToStart) {
            failRun("agent_start_failed","Could not start the configured agent. Check its installation, then try again.");
        }
    });
    connect(&m_process, qOverload<int, QProcess::ExitStatus>(&QProcess::finished), this,
        [this](int code, QProcess::ExitStatus status) {
            m_resolving=true;
            const auto idle=qScopeGuard([this] { m_resolving=false; emit this->idle(); });
            m_timeout.stop();
            stopProcess();
            if (!m_promptFile.isEmpty()) QFile::remove(m_promptFile);
            m_visualDir.reset();
            if (m_cancelled) return;
            readOutput();
            if (m_cancelled) return;
            if (m_tools && (!m_pendingOutput.isEmpty() || !m_tools->settled || !toolBaseCurrent(m_runId))) {
                failRun("tool_request_incomplete","The controlled request did not finish against its original revision."); return;
            }
            if (!m_pendingOutput.isEmpty()) { readLine(m_pendingOutput); m_pendingOutput.clear(); }
            if (code != 0 || status != QProcess::NormalExit || !m_providerOutcome.isEmpty()) {
                // Raw provider output can contain credentials. Keep it out of shared chat.
                m_failureCode=m_providerOutcome.isEmpty() ? "agent_process_exit" : "provider_error"; observe("failed",true);
                const auto message=QString("The agent could not finish. Open the request details before retrying.");
                emit failed(message); emit failureReady(m_runId,message,diagnostics());
                return;
            }
            QString error;
            const auto reply = m_tools ? m_tools->finish(m_replyOutput) :
                parseReply(m_structuredOutput ? m_replyOutput : m_textOutput, &error, &m_issue, &m_reportedConflict);
            if (m_tools && reply.contains("conflict")) m_reportedConflict=reply["conflict"];
            m_timings["replyParsed"]=m_clock.elapsed();
            if (m_tools && reply.isEmpty()) {
                m_issue={}; failRun("tool_response_invalid","The controlled request did not finish with a valid answer or checked submission."); return;
            }
            if (reply.isEmpty()) { m_failureCode="agent_response_invalid"; observe("failed",true); emit failed(error); emit failureReady(m_runId,error,diagnostics()); }
            else { observe("complete",true); emit completed(reply); emit resultReady(m_runId,reply); }
        });
}

QJsonObject Agent::diagnostics() const {
    return {{"schemaVersion",1},{"runId",m_runId},{"layer",m_failureCode=="provider_error" ? "omp" : "centaur.agent"},
        {"code",m_failureCode},{"phase",m_phase},{"lastActivePhase",m_lastActivePhase},{"deadlineMs",m_responseLimitMs},
        {"elapsedMs",m_clock.isValid() ? m_clock.elapsed() : 0},{"processStarted",m_started},
        {"stdoutBytes",m_stdoutBytes},{"stderrBytes",m_stderrBytes},{"promptBytes",m_promptBytes},
        {"events",m_eventCount},{"streamUpdates",m_deltaCount},{"retries",m_retryCount},
        {"textUpdates",m_textUpdates},{"thinkingUpdates",m_thinkingUpdates},{"responseTextBytes",m_responseTextBytes},
        {"turns",m_turnCount},{"ompToolExecutions",m_nativeToolStarts},{"controlledTools",m_tools ? m_tools->metrics() : QJsonObject()},
        {"rpcTransport",m_tools ? m_tools->transport.report(m_tools->deltaUpdates,m_stdoutBytes) : QJsonObject()},
        {"timingsMs",m_timings},{"lastEvent",m_lastEvent},{"lastEventMs",m_lastEventMs},{"lastProviderActivityMs",m_lastProviderMs},
        {"agentEndObserved",m_agentEnded},{"providerOutcome",m_providerOutcome},
        {"model",m_reportedModel.isEmpty() ? m_requestedModel : m_reportedModel}};
}

void Agent::observe(const QString &phase, bool force) {
    if (m_cancelled) return;
    const auto now=m_clock.isValid() ? m_clock.elapsed() : 0;
    const auto stream=[](const QString &p) { return p=="processing" || p=="responding" || p=="receiving_edit"; };
    // Diagnostics describe the latest observation even when its caption is coalesced.
    if (phase!="failed" && phase!="complete") m_lastActivePhase=phase;
    const auto since=now-m_lastPublishedMs;
    if (!force && phase!=m_phase && stream(phase) && stream(m_phase) && since<450) {
        m_pendingStreamPhase=phase;
        if (!m_streamCaptionTimer.isActive()) m_streamCaptionTimer.start(int(450-since));
        return;
    }
    m_streamCaptionTimer.stop();
    // Keep quiet-time feedback fresh without broadcasting the project for every second of deltas.
    if (!force && phase==m_phase && since<10000) return;
    m_phase=phase; m_lastPublishedMs=now;
    emit progress(diagnostics());
}

void Agent::stopProcess() {
    cancelToolCheck();
    if (auto *inspection=std::exchange(m_inspection,nullptr)) {
        inspection->stop();
    }
    closeDesignSocket();
#ifdef Q_OS_UNIX
    // A new session isolates this invocation from the host and the next one.
    // Kill its process group as well as the parent; no arbitrary shell is used.
    if (m_processGroup>0) ::kill(-pid_t(m_processGroup),SIGKILL);
#endif
    m_processGroup=0;
    if (m_process.state()!=QProcess::NotRunning) m_process.kill();
}

void Agent::failRun(const QString &code, const QString &message) {
    if (m_cancelled) return;
    const auto resolving=m_resolving; m_resolving=true;
    m_failureCode=code; observe("failed",true);
    m_cancelled=true; m_timeout.stop(); stopProcess(); m_visualDir.reset();
    if (!m_promptFile.isEmpty()) QFile::remove(m_promptFile);
    emit failed(message);
    emit failureReady(m_runId,message,diagnostics());
    m_resolving=resolving;
    if (!resolving && m_process.state()==QProcess::NotRunning) emit idle();
}

Agent::~Agent() {
    // QProcess may emit finished while waiting in its destructor. Disconnect
    // first, while the timeout and all other members are still alive.
    disconnect(&m_process, nullptr, this, nullptr);
    cancel();
    for (auto *review : findChildren<QProcess *>("centaur-vision-review", Qt::FindDirectChildrenOnly)) {
        disconnect(review, nullptr, review, nullptr);
        if (review->state() != QProcess::NotRunning) review->waitForFinished(1500);
    }
    for (auto *check : findChildren<QProcess *>("centaur-draft-check", Qt::FindDirectChildrenOnly)) {
        if (check->state() == QProcess::NotRunning) continue;
        check->closeWriteChannel();
        check->waitForFinished(9000);
    }
}

void Agent::readOutput() {
    if (m_cancelled) { m_process.readAllStandardOutput(); return; }
    const auto bytes=m_process.readAllStandardOutput(); m_stdoutBytes+=bytes.size();
    if (m_tools && m_stdoutBytes > 32 * 1024 * 1024) {
        failRun("tool_output_limit","The controlled request reached its output limit."); return;
    }
    m_pendingOutput += bytes;
    int newline;
    while ((newline = m_pendingOutput.indexOf('\n')) >= 0) {
        if (newline > 16 * 1024 * 1024) break;
        const auto line = m_pendingOutput.left(newline);
        m_pendingOutput.remove(0, newline + 1);
        readLine(line);
        if (m_cancelled) return;
    }
    // JSON events can contain image attachments. Keep only partial frames and
    // the final answer, not the full event transcript or provider diagnostics.
    if (m_pendingOutput.size() > 16 * 1024 * 1024 || m_textOutput.size() > 2 * 1024 * 1024
        || m_replyOutput.size() > 2 * 1024 * 1024) {
        failRun("agent_output_limit","The agent returned too much output. Try a smaller request.");
    }
}

void Agent::readLine(const QByteArray &line) {
    const auto event = QJsonDocument::fromJson(line).object();
    const auto type = event["type"].toString();
    if (m_tools) {
        m_tools->transport.add(event,line.size()+1); // Includes the JSONL delimiter.
        if (readToolEvent(event)) return;
    }
    if (type.isEmpty()) {
        if (!m_structuredOutput) m_textOutput += line + '\n';
        return;
    }
    m_structuredOutput = true;
    m_textOutput.clear();
    static const QSet<QString> known{"session","agent_start","turn_start","message_start","message_update",
        "message_end","turn_end","agent_end","agent_pause","auto_retry_start","auto_retry_end",
        "tool_execution_start","tool_execution_end"};
    ++m_eventCount;
    if (known.contains(type)) { m_lastEvent=type; m_lastEventMs=m_clock.elapsed(); }
    if (type=="session" && !m_timings.contains("ompSession")) m_timings["ompSession"]=m_clock.elapsed();
    if (type=="turn_start") ++m_turnCount;
    if (type=="tool_execution_start") ++m_nativeToolStarts;
    if (type=="agent_start" || type=="turn_start") observe("waiting");
    if (type=="message_update") {
        const auto subtype=event["assistantMessageEvent"].toObject()["type"].toString();
        if (subtype=="text_delta") {
            ++m_textUpdates;
            const auto delta=event["assistantMessageEvent"].toObject()["delta"].toString().toUtf8();
            m_responseTextBytes+=delta.size();
            if (m_responsePrefix.size()<256) m_responsePrefix+=delta.left(256-m_responsePrefix.size());
            // Only an anchored protocol header selects this caption. Never
            // display deltas, reasoning, model-authored status text or code.
            static const QRegularExpression patchHeader(R"json(\A\s*(?:```(?:json)?\s*)?\{\s*"kind"\s*:\s*"patch"\s*[,}])json");
            if (!m_streamIsPatch) m_streamIsPatch=patchHeader.match(QString::fromUtf8(m_responsePrefix)).hasMatch();
        } else if (subtype=="thinking_delta") {
            ++m_thinkingUpdates;
            const auto elapsed=m_clock.elapsed()-m_timings["promptReady"].toInteger();
            // A provider still processing in the second half of the response
            // window gets one bounded extension. Silence never shortens it.
            if (!m_agentEnded && m_timeout.isActive() && m_responseLimitMs==m_deadlineMs
                    && elapsed>=m_deadlineMs/2 && elapsed<m_deadlineMs) {
                m_responseLimitMs=2*m_deadlineMs;
                m_timeout.start(int(m_responseLimitMs-elapsed));
            }
        }
        if (subtype=="text_delta" || subtype=="thinking_delta" || subtype=="text_start" || subtype=="thinking_start") {
            if (subtype.endsWith("_delta")) ++m_deltaCount;
            m_lastProviderMs=m_clock.elapsed();
            if (!m_timings.contains("firstProvider")) m_timings["firstProvider"]=m_lastProviderMs;
            const auto milestone=subtype.startsWith("thinking_") ? "firstThinking" : "firstAnswer";
            if (!m_timings.contains(milestone)) {
                m_timings[milestone]=m_lastProviderMs;
                emit creationStage(m_runId,subtype.startsWith("thinking_") ? "first_processing_event" : "first_text_event");
            }
            observe(subtype.startsWith("thinking_") ? "processing" : m_streamIsPatch ? "receiving_edit" : "responding");
        }
    } else if (type=="auto_retry_start") { ++m_retryCount; observe("retrying",true); }
    else if (type=="auto_retry_end") observe("waiting",true);
    if (type == "message_start") readMessage(event["message"].toObject(), false);
    else if (type == "message_end" || type == "turn_end") readMessage(event["message"].toObject(), true);
    else if (type == "agent_end") {
        m_timings["agentEnded"]=m_clock.elapsed();
        m_agentEnded=true; observe("finishing",true);
        const auto messages = event["messages"].toArray();
        for (int i = messages.size() - 1; i >= 0; --i) {
            const auto message = messages[i].toObject();
            if (message["role"] != "assistant") continue;
            readMessage(message, true);
            break;
        }
    }
}

void Agent::readMessage(const QJsonObject &message, bool complete) {
    if (message["role"] != "assistant") return;
    if (!complete) { m_responsePrefix.clear(); m_streamIsPatch=false; }
    if (complete) m_providerOutcome=(message["stopReason"]=="error" || message["stopReason"]=="aborted")
        ? message["stopReason"].toString() : QString();
    const auto id = message["model"].toString().trimmed().left(256);
    const auto provider = message["provider"].toString().trimmed().left(100);
    const auto model = provider.isEmpty() ? id : provider + "/" + id;
    static const QRegularExpression modelName("^[A-Za-z0-9._:/-]{1,357}$");
    if (!id.isEmpty() && modelName.match(model).hasMatch() && model != m_reportedModel) {
        m_reportedModel = model;
        emit modelReported(model);
    }
    // A new attempt (including provider/model fallback) replaces earlier output.
    m_replyOutput.clear();
    if (!complete || message["stopReason"] == "error" || message["stopReason"] == "aborted") return;
    for (const auto &value : message["content"].toArray()) {
        const auto block = value.toObject();
        if (block["type"] == "text") m_replyOutput += block["text"].toString().toUtf8();
    }
}

QString Agent::runtimeVersion(const QFileInfo &file) const {
    if (!file.isFile() || !file.isExecutable()) return {};
    const auto key = file.canonicalFilePath() + '\n' + QString::number(file.lastModified().toMSecsSinceEpoch())
                     + '\n' + QString::number(file.size());
    if (m_versionCache.contains(key)) return m_versionCache.value(key);
    QProcess probe;
    probe.setStandardInputFile(QProcess::nullDevice());
    probe.setStandardErrorFile(QProcess::nullDevice());
    probe.setWorkingDirectory(QDir::tempPath());
    probe.start(file.absoluteFilePath(), {"--version"});
    QString version;
    if (probe.waitForFinished(3500) && probe.exitStatus() == QProcess::NormalExit && probe.exitCode() == 0) {
        static const QRegularExpression format(R"(^omp/(\d+\.\d+\.\d+(?:[-+][\w.+-]+)?)$)");
        const auto match = format.match(QString::fromUtf8(probe.read(128)).trimmed());
        if (match.hasMatch() && QVersionNumber::fromString(match.captured(1)) >= QVersionNumber(18,12,3))
            version = match.captured(1);
    }
    if (probe.state() != QProcess::NotRunning) { probe.kill(); probe.waitForFinished(1000); }
    if (m_versionCache.size() >= 16) m_versionCache.clear();
    m_versionCache.insert(key, version);
    return version;
}

QJsonObject Agent::runtime() const {
    auto result = [](const QString &status, const QString &source, const QString &message = {},
                     const QString &path = {}, const QString &version = {}) {
        return QJsonObject{{"status",status},{"source",source},{"message",message},{"executable",path},{"version",version}};
    };
    const auto explicitPath = qEnvironmentVariable("CENTAUR_AGENT");
    if (!explicitPath.isEmpty()) {
        const QFileInfo file(explicitPath.contains('/') ? explicitPath : QStandardPaths::findExecutable(explicitPath));
        const auto version = runtimeVersion(file);
        if (version.isEmpty())
            return result("brokenExplicit","explicit","The OMP selected by CENTAUR_AGENT is unavailable or incompatible. Correct that path or remove the override, then refresh.");
        return result("ready","explicit",{},file.absoluteFilePath(),version);
    }
    const auto stateHome = qEnvironmentVariable("XDG_STATE_HOME", QDir::homePath() + "/.local/state");
    const QFileInfo managed(stateHome + "/nix/profiles/centaur-omp/bin/omp");
    auto dirs = qEnvironmentVariable("PATH").split(QDir::listSeparator(), Qt::SkipEmptyParts);
    dirs.append(QDir::homePath() + "/.local/bin"); // GNOME need not inherit a login shell's PATH.
    dirs.removeDuplicates();
    bool incompatible = false;
    for (const auto &dir : dirs) {
        if (!QDir::isAbsolutePath(dir)) continue;
        const QFileInfo file(QDir(dir).filePath("omp"));
        if (!file.isFile() || !file.isExecutable() || file.canonicalFilePath() == managed.canonicalFilePath()) continue;
        const auto version = runtimeVersion(file);
        if (!version.isEmpty()) return result("ready","external",{},file.absoluteFilePath(),version);
        incompatible = true;
    }
    const auto version = runtimeVersion(managed);
    if (!version.isEmpty()) return result("ready","managed",{},managed.absoluteFilePath(),version);
    if (managed.exists() || managed.isSymLink() || incompatible)
        return result("incompatible", managed.exists() ? "managed" : "external",
                      "A compatible OMP installation is required. Install the Centaur agent or repair your existing runtime.");
    return result("missing",{});
}

QString Agent::executable() const { return runtime()["executable"].toString(); }
bool Agent::available() const { return !executable().isEmpty(); }
bool Agent::busy() const { return m_resolving || m_designSocket || m_process.state() != QProcess::NotRunning; }
void Agent::cancel() {
    if (!m_cancelled && busy()) emit creationStage(m_runId,"request_cancelled",m_tools ? m_tools->draftNumber() : 0);
    closeDesignSocket();
    m_failureCode="cancelled"; m_phase="cancelled";
    m_cancelled = true; m_timeout.stop(); m_streamCaptionTimer.stop();
    if (m_process.state() != QProcess::NotRunning) {
        stopProcess(); m_process.waitForFinished(1000);
    }
    if (!m_promptFile.isEmpty()) QFile::remove(m_promptFile);
    m_visualDir.reset();
}

QJsonObject Agent::parseReply(const QByteArray &text, QString *error, EditIssue *issue, QJsonValue *conflict) {
    if (issue) *issue = {};
    const auto reject = [&](QString category, QString hint, int operation = 0, bool correctable = true) -> QJsonObject {
        if (issue) *issue = {category, "response", hint, operation, correctable};
        if (error) *error = "I couldn't complete this change.";
        return {};
    };
    QByteArray json = text.trimmed();
    // Accept a single Markdown JSON fence, but no prose wrapped around a response.
    if (json.startsWith("```json\n") || json.startsWith("```\n")) {
        json = json.mid(json.indexOf('\n') + 1);
        if (json.endsWith("```")) json.chop(3);
    }
    QJsonParseError parseError;
    const auto doc = QJsonDocument::fromJson(json, &parseError);
    const auto object = doc.object();
    const auto kind = object["kind"].toString();
    if (conflict && (kind=="patch" || kind=="proposal")) *conflict=object.value("conflict");
    if (parseError.error != QJsonParseError::NoError || !doc.isObject()
        || (kind != "question" && kind != "proposal" && kind != "restore" && kind != "inspect" && kind != "retry" && kind != "artifact" && kind != "patch") || object["message"].toString().trimmed().isEmpty()
        || (kind == "proposal" && object["qml"].toString().trimmed().isEmpty() && !object["gtk"].isObject())) {
        return reject("response_format", "Return one JSON response with the required kind and message.");
    }
    if (kind=="patch") {
        const auto dimensions = object["windowSize"].toObject();
        const auto edits = object["edits"].toArray();
        static const QRegularExpression digest("^[a-f0-9]{64}$");
        const QStringList fields{"kind","message","conflict","baseSha256","edits","windowSize"};
        // Inspect capabilities before correctable mistakes, including in later operations.
        for (const auto &key : object.keys())
            if (!fields.contains(key) && key!="width" && key!="height") return reject("unsupported_field", "Unsupported operation.", 0, false);
        for (qsizetype i=0; i<edits.size(); ++i) {
            const auto edit = edits[i].toObject();
            for (const auto &key : edit.keys())
                if (key!="file" && key!="find" && key!="replace")
                    return reject("unsupported_operation", "Unsupported operation.", i+1, false);
            const auto file = edit["file"].toString();
            if (file.contains('/') || file.contains('\\') || file.startsWith('.') || file.contains(':'))
                return reject("path_rejected", "File access outside the editable app files is unavailable.", i+1, false);
        }
        if (object.contains("width") || object.contains("height"))
            return reject("dimension_location", "Place width and height inside windowSize, not at the root.");
        if (!object.contains("conflict"))
            return reject("conflict_missing", "Include conflict explicitly, using the current directions.");
        if (!digest.match(object["baseSha256"].toString()).hasMatch())
            return reject("invalid_digest", "Copy baseSha256 exactly from the focused edit contract.");
        if (!object["edits"].isArray() || (edits.isEmpty() && dimensions.isEmpty()) || edits.size()>12 ||
            QJsonDocument(object).toJson(QJsonDocument::Compact).size()>64000)
            return reject("edit_bounds", "Use up to twelve focused edits and stay within the response size limit.");
        if (object.contains("windowSize")) {
            if (dimensions.isEmpty()) return reject("window_size", "Supply width or height in windowSize.");
            for (auto it=dimensions.begin(); it!=dimensions.end(); ++it)
                if ((it.key()!="width" && it.key()!="height") || it.value().toInt()<120 || it.value().toInt()>4096)
                    return reject("window_size", "windowSize accepts only width and height as whole logical pixels from 120 to 4096.");
        }
        for (qsizetype i=0; i<edits.size(); ++i) {
            const auto edit=edits[i].toObject();
            if (!QStringList{"app.py","app.ui","style.css"}.contains(edit["file"].toString()))
                return reject("unknown_file", "Use app.py, app.ui or style.css. Use windowSize for default dimensions.", i+1);
            if (edit.size()!=3 || !edit["find"].isString() || edit["find"].toString().isEmpty()
                || !edit["replace"].isString() || edit["find"]==edit["replace"]
                || edit["find"].toString().size()>16000 || edit["replace"].toString().size()>16000)
                return reject("invalid_edit", "Supply distinct find and replace strings, a nonempty anchor, and at most 16000 characters per string.", i+1);
        }
    }
    if (kind=="inspect" && !object["tool"].isObject() && (object["paths"].toArray().isEmpty() || object["paths"].toArray().size()>12)) {
        if (error) *error="Ask the agent to inspect up to 12 named source files at a time.";
        return {};
    }
    if ((kind=="inspect" && object["tool"].isObject()
         && QJsonDocument(object["tool"].toObject()).toJson(QJsonDocument::Compact).size()>16000)
        || (kind=="retry" && (object["operation"]!="acquire" || object.size()!=3))) {
        if (error) *error="That inspection request is unavailable. Ask for a smaller step.";
        return {};
    }
    if (kind=="artifact" && (object["target"].toString().trimmed().isEmpty() || object["files"].toObject().isEmpty()
        || object["files"].toObject().size()>48 || QJsonDocument(object).toJson(QJsonDocument::Compact).size()>300000)) {
        if (error) *error="That adaptation is invalid or too large. Ask for a smaller step.";
        return {};
    }
    if (object["qml"].toString().size() > 256000 || (object["gtk"].isObject() && QJsonDocument(object["gtk"].toObject()).toJson(QJsonDocument::Compact).size() > 256000)) {
        if (error) *error = "That change is too large for this prototype. Ask for a smaller step.";
        return {};
    }
    if (kind == "proposal" && object["gtk"].isObject()) {
        const auto bundle = object["gtk"].toObject();
        const auto files = bundle["files"].toObject();
        if (object.contains("qml") || bundle["format"] != "gtk4-v1" || files.size() != 3
            || !files["app.py"].isString() || !files["app.ui"].isString() || !files["style.css"].isString()
            || files["app.py"].toString().trimmed().isEmpty() || files["app.ui"].toString().trimmed().isEmpty()
            || bundle["width"].toInt() < 120 || bundle["width"].toInt() > 4096
            || bundle["height"].toInt() < 120 || bundle["height"].toInt() > 4096) {
            if (error) *error = "The agent returned an invalid GTK4 app bundle.";
            return {};
        }
    }
    if (kind == "restore") {
        static const QRegularExpression valid("^(?:[a-f0-9]{40}|[a-f0-9]{64})$");
        if (!valid.match(object["checkpoint"].toString()).hasMatch()) {
            if (error) *error = "The agent didn't identify a saved app to restore. Ask it to clarify which earlier version you mean.";
            return {};
        }
    }
    if (kind == "proposal" || kind == "restore" || kind == "patch") {
        const auto conflict = object["conflict"];
        bool valid = conflict.isNull();
        if (conflict.isObject()) {
            const auto detail = conflict.toObject();
            const auto authors = detail["authors"].toArray();
            valid = !detail["reason"].toString().trimmed().isEmpty()
                && authors.size() >= 2 && authors.size() <= 32;
            QSet<QString> seen;
            for (const auto &value : authors) {
                const auto author = value.toString();
                if (author.trimmed().isEmpty() || author.size() > 50 || seen.contains(author)) valid = false;
                seen.insert(author);
            }
        }
        // Require an explicit classification; an omitted/malformed conflict must
        // never accidentally turn a change requiring agreement into an auto-build.
        if (!valid) {
            return reject("conflict_invalid", "Classify the current directions explicitly. Preserve every required voter.");
        }
    }
    return object;
}

QJsonObject Agent::resolvePatch(const QJsonObject &patch, const QString &source, QString *error, EditIssue *issue) {
    const auto reject = [&](QString category, QString hint, int operation = 0, const QString &file = {}) -> QJsonObject {
        if (issue) *issue = {category, "source", hint, operation, true, file};
        if (error) *error = "I couldn't complete this change.";
        return {};
    };
    if (patch["kind"]!="patch" || parseReply(QJsonDocument(patch).toJson(QJsonDocument::Compact),error,issue).isEmpty()) return {};
    const auto digest=QString::fromLatin1(QCryptographicHash::hash(source.toUtf8(),QCryptographicHash::Sha256).toHex());
    if (patch["baseSha256"]!=digest) {
        return reject("digest_mismatch", "Copy the exact baseSha256 supplied with the current source.");
    }
    auto bundle=QJsonDocument::fromJson(source.toUtf8()).object();
    auto files=bundle["files"].toObject();
    const auto original=bundle;
    if (bundle["format"]!="gtk4-v1" || files.size()!=3 || !files["app.py"].isString()
        || !files["app.ui"].isString() || !files["style.css"].isString()) {
        if (error) *error="A focused change needs an existing GTK app. Ask the agent to prepare the app first.";
        return {};
    }
    // Work on detached values only. Any failed edit discards the entire result;
    // paths, offsets, filesystem access and arbitrary commands are not accepted.
    int operation=0;
    for (const auto &value:patch["edits"].toArray()) {
        ++operation;
        const auto edit=value.toObject(); const auto name=edit["file"].toString();
        auto text=files[name].toString(); const auto find=edit["find"].toString();
        const auto at=text.indexOf(find);
        if (at<0) return reject("anchor_missing", "Copy the decoded text exactly from the current file.", operation,name);
        if (text.indexOf(find,at+1)>=0) return reject("anchor_ambiguous", "Include enough surrounding text to match only once.", operation,name);
        text.replace(at,find.size(),edit["replace"].toString()); files[name]=text;
    }
    bundle["files"]=files;
    const auto dimensions=patch["windowSize"].toObject();
    for (auto it=dimensions.begin(); it!=dimensions.end(); ++it) bundle[it.key()]=it.value();
    if (bundle==original) return reject("no_change", "The assembled app is identical to the current source.");
    if (QJsonDocument(bundle).toJson(QJsonDocument::Compact).size()>256000)
        return reject("bundle_limit", "Keep the assembled app within the 256000 byte limit.");
    const QJsonObject proposal{{"kind","proposal"},{"message",patch["message"]},{"conflict",patch["conflict"]},{"gtk",bundle}};
    return parseReply(QJsonDocument(proposal).toJson(QJsonDocument::Compact),error);
}

void Agent::ask(const QString &projectPath, const QJsonObject &state, const QString &source,
                const QString &imagePath, const QString &runId) {
    if (busy()) { emit failed("The agent is already working on this project."); return; }
    m_tools.reset(); m_promptFile.clear();
    m_cancelled=false; m_started=false; m_agentEnded=false; m_clock.start(); m_timings={};
    m_runId=runId.isEmpty() ? QUuid::createUuid().toString(QUuid::WithoutBraces) : runId;
    m_issue={}; m_reportedConflict=QJsonValue::Undefined; m_phase.clear(); m_lastActivePhase.clear(); m_failureCode.clear(); m_lastEvent.clear(); m_providerOutcome.clear();
    m_responseLimitMs=m_deadlineMs;
    m_lastEventMs=m_lastProviderMs=-1; m_lastPublishedMs=-1000;
    m_stdoutBytes=m_stderrBytes=m_promptBytes=m_responseTextBytes=0; m_eventCount=m_deltaCount=m_retryCount=0;
    m_textUpdates=m_thinkingUpdates=m_turnCount=m_nativeToolStarts=0;
    m_pendingOutput.clear(); m_textOutput.clear(); m_replyOutput.clear();
    m_responsePrefix.clear(); m_streamIsPatch=false;
    m_reportedModel.clear(); m_structuredOutput=false; m_processGroup=0;
    const auto model = m_selectedModel.isEmpty() ? qEnvironmentVariable("CENTAUR_MODEL") : m_selectedModel;
    static const QRegularExpression modelName("^[A-Za-z0-9._:/-]{1,357}$");
    m_requestedModel=modelName.match(model).hasMatch() ? model : QString();
    observe("starting",true);
    if (!available()) { failRun("agent_unavailable","The configured agent is unavailable. Check its installation before retrying."); return; }
    prepareVisuals(projectPath,state,source,imagePath);
}

void Agent::closeDesignSocket() {
    if (!m_designSocket) return;
    auto *socket=m_designSocket;
    m_designSocket=nullptr;
    socket->disconnect(this); socket->abort(); socket->deleteLater();
}

void Agent::prepareVisuals(const QString &project, QJsonObject state, const QString &source, const QString &canvas) {
    m_visualDir.reset();
    QStringList images;
    if (!canvas.isEmpty()) images.append(canvas);
    state["canvasAttached"]=!canvas.isEmpty();
    QJsonArray urls, references=state["visualReferences"].toArray();
    if (references.size()>8) { failRun("reference_limit","Too many visual references. Send up to eight at a time."); return; }
    if (!references.isEmpty()) {
        m_visualDir=std::make_unique<QTemporaryDir>();
        if (!m_visualDir->isValid()) { failRun("reference_storage","Could not prepare a private copy of the visual references."); return; }
    }
    for (qsizetype i=0; i<references.size(); ++i) {
        auto ref=references[i].toObject();
        if (ref["type"]=="figma") { urls.append(ref["url"]); continue; }
        if (!m_timings.contains("imageReadStart")) {
            m_timings["imageReadStart"]=m_clock.elapsed(); observe("preparing_images",true);
        }
        const auto bytes=Attachments::read(project,ref);
        QFile file(m_visualDir->filePath(QString::number(i)+"."+ref["format"].toString()));
        if (ref["type"]!="image" || bytes.isEmpty() || !file.open(QIODevice::WriteOnly) || file.write(bytes)!=bytes.size()) {
            failRun("reference_unavailable","A referenced image could not be read. Please attach it again."); return;
        }
        m_timings["imagesReady"]=m_clock.elapsed();
        images.append(file.fileName()); ref["imageNumber"]=images.size(); references[i]=ref;
    }
    state["visualReferences"]=references;
    if (urls.isEmpty()) { startPrepared(project,state,source,images); return; }

    m_timings["figmaStart"]=m_clock.elapsed();
    observe("reading_design",true);
    auto *socket=new QLocalSocket(this); m_designSocket=socket;
    constexpr int maxReply=5*1024*1024;
    socket->setReadBufferSize(maxReply+1);
    const auto request=QJsonDocument(QJsonObject{{"operation","design"},{"project",state["id"]},{"urls",urls}}).toJson(QJsonDocument::Compact)+'\n';
    connect(socket,&QLocalSocket::connected,this,[socket,request] { socket->write(request); });
    connect(socket,&QLocalSocket::errorOccurred,this,[this](QLocalSocket::LocalSocketError) {
        failRun("figma_unavailable","Could not retrieve the Figma design. Check the host’s private Figma reader and project access.");
    });
    QTimer::singleShot(60000,socket,[this,socket] {
        if (m_designSocket==socket) failRun("figma_deadline","Figma did not respond in time. Try again or select a smaller frame.");
    });
    connect(socket,&QLocalSocket::readyRead,this,[this,socket,project,state,source,images,references,urls,reply=QByteArray()]() mutable {
        reply+=socket->readAll();
        if (reply.size()>maxReply) { failRun("figma_limit","The design exceeded the reference size limit."); return; }
        if (!reply.contains('\n')) return;
        const auto answer=QJsonDocument::fromJson(reply).object();
        const auto results=answer["results"].toArray();
        if (results.size()!=urls.size()) {
            failRun("figma_read",answer["error"].toString("Figma could not return the requested design.").left(240)); return;
        }
        int index=0;
        for (qsizetype i=0; i<references.size(); ++i) {
            auto ref=references[i].toObject();
            if (ref["type"]!="figma") continue;
            auto result=results[index++].toObject();
            const auto image=QByteArray::fromBase64(result.take("png").toString().toLatin1(),QByteArray::AbortOnBase64DecodingErrors);
            QBuffer buffer; buffer.setData(image); buffer.open(QIODevice::ReadOnly);
            QImageReader reader(&buffer); const auto size=reader.size();
            QFile file(m_visualDir->filePath(QString::number(i)+".png"));
            if (image.isEmpty() || image.size()>1024*1024 || reader.format()!="png" || size.isEmpty() ||
                qint64(size.width())*size.height()>16000000 || reader.read().isNull() ||
                !file.open(QIODevice::WriteOnly) || file.write(image)!=image.size()) {
                failRun("figma_artwork","The selected Figma artwork could not be read. Select a smaller frame and try again."); return;
            }
            images.append(file.fileName());
            ref["imageNumber"]=images.size(); ref["figma"]=result; references[i]=ref;
        }
        state["visualReferences"]=references;
        m_timings["figmaReady"]=m_clock.elapsed();
        closeDesignSocket();
        startPrepared(project,state,source,images);
    });
    socket->connectToServer(m_designSocketPath);
}

void Agent::startPrepared(const QString &projectPath,const QJsonObject &state,const QString &source,const QStringList &images) {
    const auto model=m_requestedModel;
    QString error;
    const auto selected = runtime();
    const auto mode=qEnvironmentVariable("CENTAUR_AGENT_TOOLS");
    m_checkerPath=qEnvironmentVariable("CENTAUR_AGENT_DRAFT_CHECKER");
    const QFileInfo checker(m_checkerPath);
    m_lastCanvasDigest.clear();
    const bool liveCreation=qEnvironmentVariableIntValue("CENTAUR_LIVE_DRAFT_CANVAS")==1 &&
        state["creationPending"].toBool() && source.isEmpty() &&
        (mode.isEmpty() || mode=="draft" || mode=="iterative" || mode=="hybrid");
    const bool hybrid=mode=="hybrid" && !liveCreation;
    const bool autoCheck=hybrid || mode=="iterative" || liveCreation;
    const bool editable=(mode=="draft" || autoCheck) && checker.isAbsolute() && checker.isFile() && checker.isExecutable();
    qint64 imageBytes=0;
    for (const auto &image:images) imageBytes+=QFileInfo(image).size();
    const auto directReason=[&]() -> const char * {
        if (state["creationPending"].toBool() && !liveCreation) {
            if (qEnvironmentVariableIntValue("CENTAUR_LIVE_DRAFT_CANVAS")!=1) return "direct_canvas_disabled";
            if (!source.isEmpty()) return "direct_existing_source";
            return "direct_tool_mode";
        }
        if (mode!="read-only" && !editable) return "direct_checker_or_mode";
        if (!toolBaseCurrent || !admitToolPrompt) return "direct_coordinator";
        if (selected["version"]!="19.3.0") return "direct_runtime_version";
        if (state["appFormat"]!="gtk4-v1") return "direct_format";
        if (!state["import"].toObject().isEmpty() || state.contains("editCorrection") || state.contains("approvedResolution"))
            return "direct_request_type";
        if (!images.isEmpty() && (!editable || imageBytes>200*1024)) return "direct_image_limit";
        if (!toolBaseCurrent(m_runId)) return "direct_base_changed";
        return nullptr;
    }();
    const bool controlled=!directReason;
    emit creationStage(m_runId,controlled ? "controlled_selected" : directReason);
    const bool inspect=state.contains("inspectionModel");
    if (inspect && (!controlled || !autoCheck || model.isEmpty() || state["inspectionModel"]!=model)) {
        failRun("inspection_unavailable","This request needs the authorised model and private app checker."); return;
    }
    QByteArray promptBytes;
    if (controlled) {
        const auto bundle=QJsonDocument::fromJson(source.toUtf8()).object();
        if (!liveCreation && (bundle["format"]!="gtk4-v1" || bundle["files"].toObject().size()!=3)) {
            failRun("tool_invalid_base","The current application revision could not be read."); return;
        }
        const bool inlineBundle=hybrid && AgentPrompt::canInlineBundle(source);
        const auto contract=inlineBundle ? AgentPrompt::Contract::Hybrid :
            autoCheck ? AgentPrompt::Contract::Iterative :
            editable ? AgentPrompt::Contract::Draft : AgentPrompt::Contract::ReadOnly;
        m_tools=std::make_unique<AgentTools>(m_runId,state,bundle,contract,inspect);
        promptBytes=AgentPrompt::assemble(state,source,&error,contract,inspect);
    } else promptBytes=AgentPrompt::assemble(state,source,&error);
    if (!error.isEmpty()) {
        failRun("agent_request_prepare", error);
        return;
    }
    QStringList args{"-p", "--mode", "json", "--no-session", "--no-skills", "--no-rules", "--no-tools", "--no-title", "--no-extensions", "--no-lsp"};
    if (controlled) {
        args = {"--mode","rpc","--no-session","--no-context-files","--no-skills","--no-rules","--no-tools","--no-title","--no-extensions","--no-lsp"};
        if (!m_visualDir) m_visualDir=std::make_unique<QTemporaryDir>();
        if (!m_visualDir->isValid() || promptBytes.size()>512*1024) {
            failRun("tool_request_limit","The controlled request could not be prepared within its limits."); return;
        }
        m_tools->prompt={{"id",m_tools->promptId()},{"type","prompt"},{"message",QString::fromUtf8(promptBytes)}};
    }
    if (controlled && !images.isEmpty()) {
        QJsonArray parts;
        for (const auto &image:images) {
            QFile file(image);
            QImageReader reader(image);
            const auto mime=reader.format().toLower();
            if ((mime!="png" && mime!="jpeg" && mime!="webp") || !file.open(QIODevice::ReadOnly)) {
                failRun("reference_unavailable","Could not prepare the image for this request."); return;
            }
            parts.append(QJsonObject{{"type","image"},{"mimeType","image/"+QString::fromLatin1(mime)},
                                     {"data",QString::fromLatin1(file.readAll().toBase64())}});
        }
        m_tools->prompt["images"]=parts;
    }
    if (inspect) {
        const QDir bin=QFileInfo(checker.canonicalFilePath()).absoluteDir();
        const QString config=bin.absoluteFilePath("../share/centaur/private-frame-settings.yml");
        if (!QFileInfo(config).isFile()) {
            failRun("inspection_policy_unavailable","The private image policy is unavailable."); return;
        }
        args << "--config" << config;
        m_inspectionBrief=state["requestText"].toString();
    }
    if (!model.isEmpty()) args << "--model" << model;
    if (!controlled) for (const auto &path : images) args << ("@" + path);
    // Large conversations/sketch geometry exceed Linux's per-argument limit.
    // omp expands text attachments, so transfer the snapshot as a file.
    m_promptBytes=promptBytes.size();
    if (!controlled) {
        QTemporaryFile request(projectPath + "/.centaur/request-XXXXXX.txt");
        request.setAutoRemove(false);
        if (!request.open() || request.write(promptBytes) != promptBytes.size() || !request.flush()) {
            request.setAutoRemove(true);
            failRun("agent_request_prepare","Could not prepare the conversation snapshot. Try again.");
            return;
        }
        m_promptFile = request.fileName();
        request.close();
        args << ("@" + m_promptFile) << "Follow the attached Centaur request. Return only the required JSON.";
    }
    m_process.setWorkingDirectory(controlled ? m_visualDir->path() : projectPath);
    // omp reads non-terminal stdin to EOF before processing the argv prompt.
    // All input is in args/attachments; an open QProcess pipe would stall startup.
    m_process.setStandardInputFile(controlled ? QString() : QProcess::nullDevice());
    auto environment=QProcessEnvironment::systemEnvironment();
    for (const auto &key:environment.keys())
        if (key.startsWith("FIGMA_") || key=="CREDENTIALS_DIRECTORY") environment.remove(key);
    if (inspect) {
        // OMP 19.3.0 can write rejected HTTP request bodies under its state logs.
        // Give this run a private state root and make its log directory unwritable.
        const auto privateState=m_visualDir->filePath("state");
        auto profile=environment.value("OMP_PROFILE",environment.value("PI_PROFILE")).trimmed();
        if (profile=="default") profile.clear();
        if ((!profile.isEmpty() && !QRegularExpression("^[a-z0-9][a-z0-9._-]{0,63}$").match(profile).hasMatch()) ||
            environment.contains("PI_CONFIG_DIR")) {
            failRun("inspection_profile","Private inspection cannot isolate this OMP profile."); return;
        }
        const auto suffix=profile.isEmpty() ? QString() : "/profiles/"+profile;
        auto denyLogs=[](const QString &root) {
            return QDir().mkpath(root) && QFile::link("/dev/null",root+"/logs");
        };
        if (!denyLogs(privateState+"/omp"+suffix)) {
            failRun("inspection_storage","Private inspection storage could not be prepared."); return;
        }
        environment.insert("XDG_STATE_HOME",privateState);
        if (!environment.value("PI_CODING_AGENT_DIR").isEmpty() && profile.isEmpty()) {
            if (!QFileInfo(environment.value("PI_CODING_AGENT_DIR")).isAbsolute() ||
                !denyLogs(m_visualDir->filePath("home/.omp"))) {
                failRun("inspection_profile","Private inspection requires an absolute OMP profile."); return;
            }
            environment.insert("HOME",m_visualDir->filePath("home"));
        }
        environment.remove("PI_REQ_DEBUG");
    }
#ifdef Q_OS_LINUX
    if (inspect) {
        const auto host=getpid();
        m_process.setChildProcessModifier([host] {
            if (prctl(PR_SET_PDEATHSIG,SIGKILL)<0 || getppid()!=host) _exit(125);
        });
    } else m_process.setChildProcessModifier({});
#endif
    m_process.setProcessEnvironment(environment);
    m_timings["promptReady"]=m_clock.elapsed();
    m_process.start(selected["executable"].toString(), args);
    m_timeout.start(m_responseLimitMs);
}

void Agent::writeToolFrame(const QJsonObject &frame) {
    const auto bytes=QJsonDocument(frame).toJson(QJsonDocument::Compact)+'\n';
    if (!m_cancelled && m_process.write(bytes)!=bytes.size())
        failRun("tool_pipe_closed","The controlled request lost its connection to OMP.");
}

bool Agent::readToolEvent(const QJsonObject &event) {
    const auto type=event["type"].toString();
    auto invalid=[this]() {
        failRun("tool_protocol","The controlled request stopped because its activity could not be verified.");
        return true;
    };
    if (type.isEmpty() || type=="rpc_chunk" || type=="rpc_frame_error" || event["truncated"].toBool()) return invalid();
    if (m_tools->ended && (type.startsWith("message_") || type.startsWith("turn_"))) return invalid();
    if (type=="message_update") {
        const auto message=event["message"].toObject();
        const auto update=event["assistantMessageEvent"].toObject();
        if (!m_tools->prompted || !m_tools->deltaUpdates || message.size()!=1 || !message.contains("role") ||
            !update["type"].isString() || update.contains("partial")) return invalid();
    }
    if (type=="message_end") {
        ++m_tools->streamedMessages;
        const auto message=event["message"].toObject();
        m_tools->lastAssistantStopped=message["role"]=="assistant" && message["stopReason"]=="stop";
    }
    if (type=="response") {
        if (event["id"]==m_runId+"/protocol") {
            if (m_tools->negotiated || event["command"]!="negotiate_protocol" || event["success"]!=true ||
                event["data"].toObject()["protocolVersion"]!=2) return invalid();
            m_tools->negotiated=true;
            writeToolFrame(RpcStream::request(m_runId+"/stream"));
        } else if (event["id"]==m_runId+"/stream" || event["command"]=="set_event_filter") {
            if (!m_tools->negotiated || m_tools->deltaUpdates ||
                !RpcStream::acknowledged(event,m_runId+"/stream")) return invalid();
            m_tools->deltaUpdates=true;
            writeToolFrame({{"id",m_tools->registrationId()},{"type","set_host_tools"},{"tools",m_tools->definitions()}});
        } else if (event["id"]==m_tools->registrationId()) {
            if (!m_tools->deltaUpdates || m_tools->registered || event["command"]!="set_host_tools" || event["success"]!=true ||
                event["data"].toObject()["toolNames"].toArray()!=QJsonArray::fromStringList(m_tools->names())) return invalid();
            m_tools->registered=true;
            if (m_tools->inspectionAllowed()) {
                writeToolFrame({{"id",m_runId+"/vision"},{"type","get_state"}});
                return true;
            }
            if (!admitToolPrompt(m_runId)) return invalid();
            m_tools->prompted=true;
            writeToolFrame(m_tools->prompt);
            m_tools->prompt={};
        } else if (event["id"]==m_runId+"/vision") {
            const auto selected=event["data"].toObject()["model"].toObject();
            if (!m_tools->inspectionAllowed() || !m_tools->registered || m_tools->prompted ||
                event["command"]!="get_state" || event["success"]!=true ||
                selected["provider"].toString()+"/"+selected["id"].toString()!=m_requestedModel ||
                !selected["input"].toArray().contains("image") || !admitToolPrompt(m_runId)) return invalid();
            m_tools->prompted=true;
            writeToolFrame(m_tools->prompt);
            m_tools->prompt={};
        } else if (event["id"]==m_tools->promptId()) {
            if (!m_tools->prompted || m_tools->admitted || event["command"]!="prompt" || event["success"]!=true ||
                event["data"].toObject()["agentInvoked"]==false) return invalid();
            m_tools->admitted=true;
        }
        return true;
    }
    if (type=="host_tool_call") {
        if (m_inspection || !toolBaseCurrent(m_runId)) return invalid();
        if (event["toolName"]=="see_app" && m_reportedModel!=m_requestedModel) return invalid();
        const bool wasChecking=m_tools->checking() || m_tools->capturing();
        if (event["toolName"]=="create_app") emit creationStage(m_runId,"create_app_received",m_tools->draftNumber()+1);
        const auto result=m_tools->dispatch(event,m_runId);
        if (!m_tools->caption.isEmpty()) observe(m_tools->caption,true);
        if (m_cancelled) return true;
        if (result.isEmpty()) {
            if (wasChecking || (!m_tools->checking() && !m_tools->capturing())) return invalid();
            startToolCheck();
        } else writeToolFrame(result);
        return true;
    }
    if (type=="agent_end") {
        if (!m_tools->prompted || m_tools->ended || event["yielded"]==false) return invalid();
        const auto messages=event["messages"].toArray();
        if (!m_tools->lastAssistantStopped) return invalid();
        if (messages.isEmpty()) {
            // Version 2 omits copies of previously delivered message_end events.
            if (event["messageCount"].toInt(-1)!=m_tools->streamedMessages) return invalid();
        } else {
            const auto last=messages.last().toObject();
            if (last["role"]!="assistant" || last["stopReason"]!="stop") return invalid();
        }
        m_tools->ended=true;
    }
    if (type=="prompt_result" && event["id"]==m_tools->promptId()) {
        if (!m_tools->admitted || !m_tools->ended || m_tools->settled || event["status"]!="completed" ||
            event["agentInvoked"]!=true || event["sessionSettled"]!=true) return invalid();
        m_tools->settled=true;
        m_process.closeWriteChannel();
        return true;
    }
    return false;
}

void Agent::cancelToolCheck() {
    if (!m_checker) return;
    // EOF is the trusted worker's cancellation signal, including on Host death.
    // It kills its transient systemd scope before removing the private input.
    m_checker->closeWriteChannel();
    m_checker=nullptr;
}

void Agent::startToolCheck(const QJsonObject &validatedReply) {
    auto directory=std::make_shared<QTemporaryDir>();
    QFile candidate(directory->filePath("App.gtk.json"));
    const auto bytes=QJsonDocument(m_tools->draft()).toJson(QJsonDocument::Compact);
    if (!directory->isValid() || !candidate.open(QIODevice::WriteOnly|QIODevice::NewOnly) ||
            candidate.write(bytes)!=bytes.size() || !candidate.flush()) {
        if (!validatedReply.isEmpty()) { emit creationStage(m_runId,"capture_prepare_failed",m_tools->draftNumber()); m_tools->displayingCanvas=false; writeToolFrame(validatedReply); return; }
        failRun("tool_check_prepare","Could not prepare the private draft for testing."); return;
    }
    candidate.close();
    auto *process=new QProcess(this);
    process->setObjectName("centaur-draft-check");
    m_checker=process;
    const auto run=m_runId;
    const bool capture=m_tools->capturing();
    const bool local=!validatedReply.isEmpty();
    emit creationStage(run,local ? "capture_started" : capture ? "inspection_started" : "validation_started",m_tools->draftNumber());
    if (!capture && !local) process->setStandardOutputFile(QProcess::nullDevice());
    process->setStandardErrorFile(QProcess::nullDevice());
    const auto digest=QCryptographicHash::hash(bytes,QCryptographicHash::Sha256);
    auto done=[this,process,run,directory,capture,local,digest,validatedReply](int code) {
        process->deleteLater();
        if (m_checker!=process || !m_tools || m_cancelled || run!=m_runId) return;
        m_checker=nullptr;
        if (!toolBaseCurrent(run)) {
            failRun("tool_stale_base","The project changed during validation. The draft was discarded."); return;
        }
        QByteArray png;
        if ((capture || local) && code==0) png=process->read(AgentTools::maxPngBytes+1);
        if (local) {
            m_tools->displayingCanvas=false;
            const auto frame=m_tools->canvasFrame(png,digest);
            emit creationStage(run,frame.isEmpty() ? "capture_rejected" : "capture_ready",m_tools->draftNumber());
            if (!frame.isEmpty()) emit localDraftFrame(frame);
            writeToolFrame(validatedReply);
            return;
        }
        if (!capture) emit creationStage(run,code==0 ? "validation_passed" : "validation_rejected",m_tools->draftNumber());
        const auto response=capture ? m_tools->captured(png,digest) : m_tools->checked(code);
        if (response.isEmpty()) failRun("tool_check_limit","The controlled request exceeded its result limit.");
        else if (capture && response["result"].toObject()["content"].toArray().size()==2) inspectFrame(response);
        else if (!capture && code==0 && canvasVisible && canvasVisible() && digest!=m_lastCanvasDigest) {
            m_tools->displayingCanvas=true;
            m_lastCanvasDigest=digest;
            startToolCheck(response);
        } else {
            if (!capture && code==0) emit creationStage(run,digest==m_lastCanvasDigest ? "capture_duplicate" : "capture_no_view",m_tools->draftNumber());
            writeToolFrame(response);
        }
    };
    connect(process,&QProcess::errorOccurred,this,[done](QProcess::ProcessError error) {
        if (error==QProcess::FailedToStart) done(1);
    });
    connect(process,qOverload<int,QProcess::ExitStatus>(&QProcess::finished),this,
            [done](int code,QProcess::ExitStatus status) { done(status==QProcess::NormalExit ? code : 1); });
    process->setWorkingDirectory(directory->path());
    QStringList arguments{candidate.fileName()};
    if (capture || local) arguments << "--capture";
    process->start(m_checkerPath,arguments);
    QTimer::singleShot(10000,process,[this,process,run,local,validatedReply] {
        if (m_checker==process && run==m_runId) {
            emit creationStage(run,local ? "capture_timeout" : "check_timeout",m_tools->draftNumber());
            cancelToolCheck();
            if (local) { m_tools->displayingCanvas=false; writeToolFrame(validatedReply); return; }
            failRun("tool_check_deadline","The private app check exceeded its time limit.");
        }
    });
}

void Agent::inspectFrame(QJsonObject frame) {
    const auto run=m_runId;
    auto content=frame["result"].toObject()["content"].toArray();
    const auto image=content.last().toObject();
    const auto receipt=QJsonDocument::fromJson(content.first().toObject()["text"].toString().toUtf8()).object();
    frame.remove("result");
    auto *inspection=new DraftInspection(this);
    m_inspection=inspection;
    inspection->setWorkingDirectory(m_process.workingDirectory());
    inspection->setProcessEnvironment(m_process.processEnvironment());
    auto authorised=[this,inspection,run] {
        return m_inspection==inspection && !m_cancelled && run==m_runId && toolBaseCurrent(run);
    };
    inspection->review(m_process.program(),m_process.arguments(),m_requestedModel,m_inspectionBrief,receipt,image,
        authorised,[this,inspection,authorised,frame,receipt](const QString &note) mutable {
            inspection->deleteLater();
            if (m_inspection!=inspection) return;
            const bool current=authorised();
            m_inspection=nullptr;
            if (!current || note.isEmpty()) {
                failRun("inspection_unavailable","The private draft could not be inspected by the authorised model."); return;
            }
            QJsonObject observation=receipt;
            observation["visualObservations"]=note;
            const auto text=QString::fromUtf8(QJsonDocument(observation).toJson(QJsonDocument::Compact));
            frame["result"]=QJsonObject{{"content",QJsonArray{QJsonObject{{"type","text"},{"text",text}}}}};
            writeToolFrame(frame);
        });
}
