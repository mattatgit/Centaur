#include "session.h"
#include "runtimeidentity.h"
#include "activitytiming.h"
#include "attachments.h"
#include <QCoreApplication>
#include <QCryptographicHash>
#include <QJsonArray>
#include <QJsonDocument>
#include <QFileInfo>
#include <QFile>
#include <QDir>
#include <QUuid>
#include <QElapsedTimer>
#include <QThread>
#include <QPointer>
#include <QSettings>
#include <QScopeGuard>
#include <QDateTime>
#include <QRegularExpression>

static QString uid() { return QUuid::createUuid().toString(QUuid::WithoutBraces); }
static QJsonObject participantProfile(const QJsonObject &sharing, const QString &id) {
    for (const auto &entry : sharing["participants"].toArray()) {
        const auto person = entry.toObject();
        if (person["id"] == id) return person;
    }
    return {};
}
static QString runner(bool gtk = false) {
    if (gtk) return qEnvironmentVariable("CENTAUR_GTK_RUNNER", QCoreApplication::applicationDirPath() + "/centaur-gtk4-preview");
    return qEnvironmentVariable("CENTAUR_PREVIEW", QCoreApplication::applicationDirPath() + "/centaur-preview");
}

static QString proposalSource(const QJsonObject &proposal) {
    return proposal["gtk"].isObject() ? QString::fromUtf8(QJsonDocument(proposal["gtk"].toObject()).toJson(QJsonDocument::Compact)) : proposal["qml"].toString();
}
static void attachDiagnostics(QJsonObject &state, const QJsonObject &details, const QString &conflictId = {}) {
    auto rows=state["messages"].toArray();
    for (qsizetype i=rows.size(); i>0; --i) {
        auto row=rows[i-1].toObject();
        if (!conflictId.isEmpty() && row["conflictId"]!=conflictId) continue;
        row["agentDiagnostics"]=details; rows[i-1]=row; state["messages"]=rows;
        return;
    }
}

static bool isConflict(const QJsonObject &state) { return state["proposal"].toObject()["conflict"].isObject(); }

// Unfinished requests are authoritative. Completed questions, decisions and
// people who merely belong to the project are not outstanding instructions.
static QJsonArray activeDirections(const QJsonObject &state, const QJsonObject &active, const QJsonObject &sharing) {
    QJsonObject byParticipant;
    QSet<QString> participants;
    for (const auto &person : sharing["participants"].toArray())
        participants.insert(person.toObject()["id"].toString());
    auto add = [&](const QJsonObject &row) {
        const auto participant = row["participant"].toString();
        if (participant.isEmpty() || row["id"].toString().isEmpty() || row["text"].toString().isEmpty()) return;
        // A note written before sharing, or under a departed membership, is
        // still visible history. Its identity cannot vote in this session.
        if (sharing["enabled"].toBool() && !participants.contains(participant)) return;
        if (!sharing["enabled"].toBool() && !participant.startsWith("local:")) return;
        QJsonObject direction;
        for (const auto *key : {"id", "participant", "author", "displayAuthor", "text", "messageId"})
            if (row.contains(key)) direction[key] = row[key];
        byParticipant[participant] = direction;
    };
    for (const auto &direction : active["unresolvedDirections"].toArray()) add(direction.toObject());
    const auto history = state["messages"].toArray();
    const QRegularExpression mention("(?<![\\w@])@" + QRegularExpression::escape(state["agentName"].toString("centaur")) + "(?![\\w-])",
        QRegularExpression::CaseInsensitiveOption | QRegularExpression::UseUnicodePropertiesOption);
    // People can discuss opposing changes and then ask Centaur to mediate.
    // Only include the uninterrupted discussion leading into this request.
    for (qsizetype i = active.contains("unresolvedDirections") ? 0 : history.size(); i-- > 0;) {
        if (history.at(i).toObject()["id"] != active["messageId"]) continue;
        qsizetype first = i;
        while (first > 0) {
            const auto row = history.at(first-1).toObject();
            if (row["kind"] != "human" || row["revision"] != state["revision"] ||
                mention.match(row["text"].toString()).hasMatch()) break;
            --first;
        }
        for (; first < i; ++first) add(history.at(first).toObject());
        break;
    }
    add(active);
    for (const auto &entry : state["agentQueue"].toArray()) add(entry.toObject());
    QJsonArray directions;
    for (const auto &direction : byParticipant) directions.append(direction);
    return directions;
}

static void recordConflictOutcome(QJsonObject &state, const QJsonObject &proposal, const QString &outcome) {
    if (!proposal["conflict"].isObject()) return;
    auto messages = state["messages"].toArray();
    for (qsizetype i = messages.size(); i > 0; --i) {
        auto message = messages.at(i - 1).toObject();
        if (message["conflictId"] != proposal["id"]) continue;
        message["conflictOutcome"] = outcome;
        messages.replace(i - 1, message);
        state["messages"] = messages;
        return;
    }
}

static void removeConflictRequests(QJsonObject &state, const QJsonObject &proposal) {
    const auto choices = proposal["choices"].toObject();
    QJsonArray queue;
    for (const auto &value : state["agentQueue"].toArray()) {
        const auto request = value.toObject();
        if (!choices.contains(request["id"].toString()) && request["resolution"] != proposal["id"]) queue.append(value);
    }
    state["agentQueue"] = queue;
}

static const QString splitVoteOutcome = QStringLiteral("Neither side could agree, so no changes have been made to the app.");

static QJsonArray supersededDirections(const QJsonObject &state, const QJsonObject &vote, const QString &sender,
                                       const QJsonObject &sharing) {
    const auto choices = vote["choices"].toObject();
    QJsonArray directions;
    if (vote["verifiedDirections"].toBool()) {
        for (const auto &choice : choices) directions.append(choice);
    } else {
        // Older cards accepted roster names as evidence. Reconstruct what
        // was actually pending when the card opened, before removing its queue.
        const auto history = state["messages"].toArray();
        for (const auto &choice : choices) {
            auto original = choice.toObject();
            if (original["author"] != vote["requestedBy"]) continue;
            QString origin;
            for (const auto &entry : history) {
                const auto row = entry.toObject();
                if (row["conflictId"] == vote["id"]) break;
                if (row["kind"] == "human" && row["participant"] == original["participant"] &&
                    row["text"] == original["text"] && row["revision"] == state["revision"]) origin = row["id"].toString();
            }
            if (origin.isEmpty()) continue;
            original["messageId"] = origin;
            directions = activeDirections(state, original, sharing);
            break;
        }
    }
    const auto voters = vote["voters"].toObject();
    QJsonArray remaining;
    int matched = 0;
    for (const auto &value : directions) {
        const auto direction = value.toObject();
        const auto id = direction["participant"].toString();
        if (!voters.contains(id) || voters[id] != direction["author"]) continue;
        ++matched;
        if (id != sender) remaining.append(direction);
    }
    return matched >= 2 && matched == voters.size() ? remaining : QJsonArray();
}

static bool endSplitVote(QJsonObject &state, const QJsonObject &proposal) {
    QSet<QString> options;
    const auto votes = proposal["votes"].toObject();
    for (const auto &value : votes) options.insert(value.toString());
    if (options.size() < 2) return false;
    removeConflictRequests(state, proposal);
    state.remove("directions");
    state["epoch"] = state["epoch"].toInt() + 1;
    state["proposal"] = QJsonObject();
    recordConflictOutcome(state, proposal, splitVoteOutcome);
    return true;
}

Session::Session(const QString &root, QObject *parent, int agentDeadlineMs, int recoveryLimitMs) : QObject(parent), m_recoveryBudgetMs(qBound(1,recoveryLimitMs,240000)), m_workspace(root), m_agent(nullptr,agentDeadlineMs) {
    m_updateToken = qEnvironmentVariable("CENTAUR_UPDATE_STARTING");
    m_socketName = "centaur-" + QString::fromLatin1(QCryptographicHash::hash(
        QFileInfo(root).absoluteFilePath().toUtf8(), QCryptographicHash::Sha256).toHex().left(24));
    connect(&m_server, &QLocalServer::newConnection, this, &Session::acceptConnection);
    connect(&m_client, &QLocalSocket::readyRead, this, [this] { read(&m_client); });
    m_identityTimeout.setSingleShot(true);
    connect(&m_identityTimeout, &QTimer::timeout, this, &Session::refuseRuntime);
    connect(&m_client, &QLocalSocket::connected, this, [this] {
        m_starting = false; m_reconnect.stop();
        if (m_requireIdentity) {
            if (!RuntimeIdentity::matchesPeer(m_client)) { refuseRuntime(); return; }
            m_identityTimeout.start(12000);
        } else emit connectionChanged();
    });
    connect(&m_client, &QLocalSocket::disconnected, this, [this] {
        m_identityTimeout.stop(); m_peerVerified = false; m_buffers.remove(&m_client);
        if (!m_starting && !m_runtimeRefused) { m_reconnect.start(); emit connectionChanged(); }
    });
    m_reconnect.setInterval(1000);
    connect(&m_reconnect, &QTimer::timeout, this, [this] {
        if (m_client.state() == QLocalSocket::UnconnectedState) m_client.connectToServer(m_socketName);
    });
    m_recoveryLimit.setSingleShot(true);
    m_recoveryLimit.setTimerType(Qt::PreciseTimer);
    connect(&m_recoveryLimit, &QTimer::timeout, this, [this] {
        const auto id=m_recoveryProject;
        if (id.isEmpty()) return;
        if (m_validatingProject==id) { m_validatingProject.clear(); stopValidator(); }
        m_agent.cancel();
        m_agentProject=id;
        agentError("I couldn't complete this change in time.", "recovery_deadline");
    });
    connect(&m_agent, &Agent::creationStage, this, [this](const QString &run, const char *stage, int draft) {
        const auto transport = qstrcmp(stage,"request_cancelled")==0 ? m_agent.diagnostics()["rpcTransport"].toObject() : QJsonObject();
        m_creationTrace.record(run,stage,draft,transport);
    });
    m_agent.toolBaseCurrent = [this](const QString &run) {
        if (m_agentProject.isEmpty() || run!=m_expectedAgentRun) return false;
        const auto state = m_workspace.load(m_agentProject);
        const auto active = state["activeRequest"].toObject();
        if (active["privateInspection"].toBool() && (!m_inspectionClient ||
            m_inspectionClient->state()!=QLocalSocket::ConnectedState || m_inspectionProject!=m_agentProject ||
            m_inspectionMessage!=active["messageId"].toString())) return false;
        return !active["id"].toString().isEmpty() && active["id"]==m_activeRequest["id"] &&
               (sameRecoveryBase(m_agentProject,state) ||
                (state["creationPending"].toBool() && qEnvironmentVariableIntValue("CENTAUR_LIVE_DRAFT_CANVAS")==1 &&
                 state["revision"].toInt()==m_requestRevision && state["epoch"].toInt()==m_agentEpoch &&
                 !m_requestDigest.isEmpty() && m_requestDigest==appDigest(m_agentProject)));
    };
    m_agent.canvasVisible = [this] {
        m_captureRecipients.clear();
        if (qEnvironmentVariableIntValue("CENTAUR_LIVE_DRAFT_CANVAS")!=1 || m_agentProject.isEmpty()) return false;
        for (auto *peer : m_canvasViews.keys(m_agentProject)) m_captureRecipients[peer]=m_canvasTokens.value(peer);
        return !m_captureRecipients.isEmpty();
    };
    connect(&m_agent, &Agent::localDraftFrame, this, [this](const QJsonObject &frame) {
        const auto run=frame["run"].toString();
        const auto draft=frame["draft"].toInt();
        if (!m_agent.toolBaseCurrent(frame["run"].toString()) || frame["project"]!=m_agentProject ||
            frame["request"]!=m_activities.value(m_agentProject)["requestId"]) {
            m_creationTrace.record(run,"delivery_stale",draft);
            return;
        }
        bool delivered=false;
        for (auto *peer : m_canvasViews.keys(m_agentProject))
            if (m_captureRecipients.contains(peer) && m_captureRecipients.value(peer)==m_canvasTokens.value(peer)
                    && peer->bytesToWrite()<512*1024) {
                auto local=frame;
                local["subscription"]=m_canvasTokens.value(peer);
                reply(peer,local);
                delivered=true;
            }
        m_creationTrace.record(run,delivered ? "frame_sent" : "delivery_skipped",draft);
    });
    m_agent.admitToolPrompt = [this](const QString &run) {
        if (!m_agent.toolBaseCurrent(run)) return false;
        const auto id=m_agentProject;
        auto state=m_workspace.load(id);
        auto active=state["activeRequest"].toObject();
        if (active.isEmpty() || active["id"]!=m_activeRequest["id"] || active["controlledStarted"].toBool()) return false;
        active["controlledStarted"]=true;
        state["activeRequest"]=active;
        if (!persist(id,state)) return false;
        m_activeRequest=active;
        return true;
    };
    connect(&m_agent, &Agent::resultReady, this, [this](const QString &run,const QJsonObject &reply) {
        if (run==m_expectedAgentRun && !m_agentProject.isEmpty()) finishAgent(reply);
    });
    connect(&m_agent, &Agent::failureReady, this, [this](const QString &run,const QString &message,const QJsonObject &) {
        if (run!=m_expectedAgentRun || m_agentProject.isEmpty()) return;
        const auto issue=m_agent.validationIssue();
        if (issue.category.isEmpty()) agentError(message);
        else validationFailed(issue, message, "agent_response_invalid");
    });
    connect(&m_agent, &Agent::progress, this, [this](const QJsonObject &event) {
        if (m_agentProject.isEmpty() || event["runId"]!=m_expectedAgentRun) return;
        const auto transport=event["rpcTransport"].toObject();
        if (!transport.isEmpty() && (event["phase"]=="complete" || event["phase"]=="failed"))
            m_creationTrace.record(m_expectedAgentRun,"rpc_finished",0,transport);
        advanceActivity(m_agentProject,m_corrections ? "correcting" : event["phase"].toString(),event);
    });
    connect(&m_agent, &Agent::idle, this, [this] { publish(); QTimer::singleShot(0, this, &Session::nextRequest); });
    connect(&m_agent, &Agent::modelReported, this, [this](const QString &model) {
        if (m_agentProject.isEmpty()) return;
        auto state = m_workspace.load(m_agentProject);
        if (state["agentModel"] == model) return;
        state["agentModel"] = model;
        if (persist(m_agentProject, state)) publish(m_agentProject);
    });
    connect(&m_validator, &QProcess::errorOccurred, this, [this](QProcess::ProcessError error) {
        if (error != QProcess::FailedToStart) return;
        if (m_corrections && m_recoveryProject==m_validatingProject) {
            m_agentProject=m_validatingProject; m_validatingProject.clear();
            agentError("I couldn't start the app check.","checker_unavailable"); return;
        }
        auto state = m_workspace.load(m_validatingProject);
        recordConflictOutcome(state, state["proposal"].toObject(), "The agreed change could not be checked. The app is unchanged.");
        state["proposal"] = QJsonObject();
        addMessage(state, state["agentName"].toString(), "Could not start the native app checker. Your app is unchanged.", "system");
        persist(m_validatingProject, state);
        m_validatingProject.clear();
        endActivity(state["id"].toString());
        state.remove("activeRequest"); persist(state["id"].toString(), state);
        publish();
        QTimer::singleShot(0, this, &Session::nextRequest);
    });
    connect(&m_validator, qOverload<int, QProcess::ExitStatus>(&QProcess::finished), this,
        [this](int code, QProcess::ExitStatus status) {
            const auto id = m_validatingProject;
            if (id.isEmpty()) { QTimer::singleShot(0, this, &Session::nextRequest); return; }
            if (m_validatorExpired) status=QProcess::CrashExit;
            activityTiming("validationEnd",m_activities.value(id)["runId"].toString());
            m_creationTrace.record(m_activities.value(id)["runId"].toString(),"final_validation_finished");
            m_validatingProject.clear();
            auto state = m_workspace.load(id);
            QString error;
            state.remove("activeRequest");
            const auto candidate=m_validatingProposal;
            m_validatingProposal={};
            const auto base=candidate["recoveryBase"].toString();
            bool committedHere=false;
            const bool recovered=!base.isEmpty();
            const bool baseMatched=recovered && base.toLatin1()==appDigest(id).toHex()
                && state["epoch"]==candidate["epoch"] && state["proposal"].toObject()["id"]==candidate["id"];
            const auto controlled=candidate["controlledBase"].toObject();
            const auto currentProposal=state["proposal"].toObject();
            const bool staleControlled=!controlled.isEmpty() && (controlled["revision"]!=state["revision"] ||
                controlled["sha256"].toString().toLatin1()!=appDigest(id).toHex() ||
                currentProposal["id"]!=candidate["id"] || currentProposal["controlledBase"]!=controlled ||
                currentProposal["gtk"]!=candidate["gtk"] || currentProposal["conflict"]!=candidate["conflict"] ||
                state["epoch"]!=candidate["epoch"]);
            if (staleControlled) {
                addMessage(state,state["agentName"].toString(),"The project changed before the checked draft could be saved.","system");
                if (state["proposal"].toObject()["id"]==candidate["id"]) state["proposal"]=QJsonObject();
            } else if (recovered && (!baseMatched
                || (m_recoveryLimit.isActive() && requestElapsedMs()>=m_recoveryBudgetMs))) {
                addMessage(state,state["agentName"].toString(),"I stopped before saving the change. The request expired or the project changed.","system");
                recordConflictOutcome(state,candidate,"The proposed change was stopped before saving.");
                if (state["proposal"].toObject()["id"]==candidate["id"]) state["proposal"]=QJsonObject();
            } else if (state["epoch"].toInt() != m_validatingEpoch) {
                retryRequest(state);
                addMessage(state, state["agentName"].toString(), "New directions arrived during the app check. I’m updating the request.", "system");
                state["proposal"] = QJsonObject();
            } else if (candidate["focused"].toBool() && !candidate["conflict"].isObject() && id==m_recoveryProject
                       && status==QProcess::NormalExit && code>=21 && code<=26) {
                static const QStringList categories{"python_syntax","builder_xml","bundle_schema","gtk_css","gtk_builder","permission_denied"};
                static const QStringList hints{"Check Python syntax in app.py.","Check the GtkBuilder XML in app.ui.",
                    "Check the GTK bundle and create_window entry point.","Check GTK CSS syntax and supported properties in style.css.",
                    "Check widget types, properties and object references in app.ui.","The app checker was denied access."};
                static const QStringList files{"app.py","app.ui","","style.css","app.ui",""};
                state["proposal"]=QJsonObject(); state["activeRequest"]=m_activeRequest;
                if (!persist(id,state)) { endActivity(id); publish(id); return; }
                m_agentProject=id; m_agentAuthor=m_activeRequest["author"].toString();
                validationFailed({categories[code-21],"native_check",hints[code-21],0,code!=26,files[code-21]},
                                 "The change did not pass its app check.",code==26 ? "permission_denied" : "native_check_failed");
                return;
            } else if (code != 0 || status != QProcess::NormalExit) {
                // QML diagnostics are local source errors, not provider credentials.
                auto stderrBytes=m_validator.readAllStandardError();
                auto detail = state["appFormat"]=="gtk4-v1" ? QString() : QString::fromUtf8(stderrBytes).right(1500);
                detail.replace(m_workspace.projectPath(id), "[project]");
                addMessage(state, state["agentName"].toString(), "The proposed app did not pass its native check. Your current app is still running.\n" + detail, "system");
                recordConflictOutcome(state, state["proposal"].toObject(), "The agreed change failed its app check. The app is unchanged.");
                state["proposal"] = QJsonObject();
            } else {
                const auto proposal = state["proposal"].toObject();
                activityTiming("saveStart",m_activities.value(id)["runId"].toString());
                advanceActivity(id,"saving");
                const auto archivePath = m_workspace.projectPath(id) + "/.centaur/annotations-v"
                    + QString::number(state["revision"].toInt()) + ".json";
                if (!Workspace::writeFile(archivePath, QJsonDocument(state["annotations"].toArray()).toJson(), &error)) {
                    addMessage(state, state["agentName"].toString(), "Could not preserve the current sketch: " + error, "system");
                    recordConflictOutcome(state, proposal, "The agreed change could not be saved. The app is unchanged.");
                    state["proposal"] = QJsonObject();
                } else if (m_workspace.applySource(id, proposalSource(proposal), proposal["message"].toString(), &error)) {
                    committedHere=true;
                    state["revision"] = state["revision"].toInt() + 1;
                    auto decisions = state["decisions"].toArray();
                    decisions.append(QJsonObject{{"summary", proposal["message"]}, {"authors", proposal["accepted"]},
                        {"requestedBy", proposal["requestedBy"]}, {"conflict", proposal["conflict"]},
                        {"restoredFrom", proposal["checkpoint"]},
                        {"revision", state["revision"]}, {"time", Workspace::now()}});
                    state["decisions"] = decisions;
                    state["contributors"] = QJsonArray();
                    state["annotations"] = QJsonArray();
                    state.remove("humanPointer");
                    state.remove("directions");
                    const auto original = proposal["choices"].toObject()[proposal["selected"].toString()].toObject();
                    const QString choice = original.isEmpty() ? QString("the Agent's suggestion")
                        : original["displayAuthor"].toString(original["author"].toString()) + "’s request";
                    const QString result = proposal["kind"] == "restore" ? " That version of the app was restored." : " The app was updated.";
                    recordConflictOutcome(state, proposal, "Agreed on " + choice + "." + result);
                    state["proposal"] = QJsonObject();
                    state.remove("creationPending");
                    auto imported=state.value("import").toObject();
                    if (!imported.isEmpty()) { imported["previewReady"]=true; imported["status"]="ready"; state["import"]=imported; }
                    if (!proposal["conflict"].isObject() || proposal["inlineConflict"] != true)
                        addMessage(state, state["agentName"].toString(), proposal["kind"] == "restore"
                            ? "Restored that version of the app." : "Updated the app.", "agent");
                    emit sourceChanged(id);
                } else {
                    addMessage(state, state["agentName"].toString(), "Could not save the change: " + error, "system");
                    recordConflictOutcome(state, proposal, "The agreed change could not be saved. The app is unchanged.");
                    state["proposal"] = QJsonObject();
                }
            }
            if (recovered) {
                auto details=candidate["recoveryDetails"].toObject();
                details["code"]=committedHere ? "recovered" : "recovery_stopped";
                details["recoveryOutcome"]=committedHere ? "committed" : "stopped";
                details["sourceUnchanged"]=base.toLatin1()==appDigest(id).toHex();
                details["revisionConsistent"]=baseMatched;
                if (id==m_recoveryProject) details["requestElapsedMs"]=requestElapsedMs();
                else {
                    const auto start=QDateTime::fromString(details["startedAt"].toString(),Qt::ISODateWithMs);
                    if (start.isValid()) details["requestElapsedMs"]=qMax<qint64>(0,start.msecsTo(QDateTime::currentDateTimeUtc()));
                }
                attachDiagnostics(state,details,candidate["inlineConflict"].toBool() && committedHere ? candidate["id"].toString() : QString());
            }
            const auto finishedRun=m_activities.value(id)["runId"].toString();
            endActivity(id);
            const bool persisted=persist(id,state);
            if (persisted && committedHere) m_creationTrace.record(finishedRun,"accepted_commit");
            if (persisted && committedHere && (candidate.contains("controlledBase") || m_creationTrace.tracks(finishedRun))) {
                const auto bytes=QJsonDocument(candidate["gtk"].toObject()).toJson(QJsonDocument::Compact);
                const QJsonObject event{{"type","localDraftCommitted"},{"creation",m_creationTrace.tracks(finishedRun)},{"run",finishedRun},{"project",id},
                    {"revision",state["revision"]},{"sourceSha256",QString::fromLatin1(
                        QCryptographicHash::hash(bytes,QCryptographicHash::Sha256).toHex())}};
                for (auto *peer : m_canvasViews.keys(id)) reply(peer,event);
            }
            activityTiming("validationSettled",finishedRun);
            publish(id);
            QTimer::singleShot(0, this, &Session::nextRequest);
        });
}

Session::~Session() {
    auto workers = m_imports.values();
    workers.append(m_deployments.values());
    for (auto *process : workers) {
        disconnect(process,nullptr,this,nullptr); process->terminate();
        if (!process->waitForFinished(2000)) { process->kill(); process->waitForFinished(1000); }
    }
    disconnect(&m_agent, nullptr, this, nullptr);
    disconnect(&m_validator, nullptr, this, nullptr);
    m_agent.cancel();
    if (m_validator.state() != QProcess::NotRunning) { stopValidator(); m_validator.waitForFinished(1000); }
    // Socket destruction emits disconnected. Tear these connections down while
    // the peer/buffer containers are still alive, before member destruction.
    disconnect(&m_client, nullptr, this, nullptr);
    m_client.abort();
    for (auto *peer : m_peers) {
        disconnect(peer, nullptr, this, nullptr);
        peer->abort();
        peer->deleteLater();
    }
    m_peers.clear();
    m_buffers.clear();
    disconnect(&m_server, nullptr, this, nullptr);
    if (m_host) m_server.close();
}

void Session::refuseRuntime() {
    m_runtimeRefused = true; m_peerVerified = false;
    m_reconnect.stop(); m_identityTimeout.stop(); m_client.abort();
    emit error("This profile is already served by an incompatible or unverified Centaur Host. "
               "Leave that session running and use the pinned candidate’s isolated profile.");
    emit connectionChanged();
}

void Session::start(bool background) {
    const QSettings preferences(m_workspace.root() + "/preferences.ini", QSettings::IniFormat);
    m_configuredModel=preferences.value("agent/model").toString();
    if (background) {
        m_client.connectToServer(m_socketName);
        if (m_client.waitForConnected(100) || m_runtimeRefused) return;
        m_client.abort();
        QProcess host;
        host.setProgram(qEnvironmentVariable("CENTAUR_HOST", QCoreApplication::applicationDirPath() + "/centaur-host"));
        host.setArguments({"--data-dir", m_workspace.root()});
        host.setStandardOutputFile(QProcess::nullDevice()); host.setStandardErrorFile(QProcess::nullDevice());
        if (!host.startDetached()) { emit error("Could not start the Centaur background host."); return; }
        QElapsedTimer timer; timer.start();
        while (timer.elapsed() < 5000) {
            m_client.connectToServer(m_socketName);
            if (m_client.waitForConnected(100) || m_runtimeRefused) return;
            m_client.abort(); QThread::msleep(50);
        }
        emit error("Could not connect to the Centaur background host. Check its installation.");
        return;
    }
    qunsetenv("CENTAUR_UPDATE_STARTING");
    m_lock = std::make_unique<QLockFile>(m_workspace.root() + "/session.lock");
    // QLockFile detects a dead host; never unlink a live host's socket.
    if (m_lock->tryLock(0)) {
        QLocalServer::removeServer(m_socketName);
        m_server.setSocketOptions(QLocalServer::UserAccessOption);
        if (!m_server.listen(m_socketName)) { emit error(m_server.errorString()); return; }
        m_host = true;
        m_starting = false;
        m_network = std::make_unique<CollaborationHost>(m_workspace.root());
        m_network->setUpdating(!m_updateToken.isEmpty());
        connect(m_network.get(), &CollaborationHost::membershipChanged, this, [this] { publish(); });
        connect(m_network.get(), &CollaborationHost::command, this, [this](const QJsonObject &command, QIODevice *sender) { handle(command, sender); });
        for (const auto &project : m_workspace.projects()) {
            const auto id = project.toMap()["id"].toString();
            auto state = m_workspace.load(id);
            auto job = state.value("deployJob").toObject();
            if (job["active"].toBool()) {
                job["active"] = false; job["phase"] = "interrupted";
                job["error"] = "Deployment was interrupted. Retry to publish this revision.";
                state["deployJob"] = job;
                persist(id, state);
            }
            auto imported = state.value("import").toObject();
            auto importLocal=state["importLocal"].toObject();
            if (!imported.isEmpty() && !importLocal.contains("sourceAvailable")) {
                const auto source=m_workspace.projectPath(id)+"/.centaur/import/"+imported["storage"].toString()+"/source";
                importLocal["sourceAvailable"]=QFileInfo(source).isDir() && !QFileInfo(source).isSymLink();
                state["importLocal"]=importLocal; persist(id,state);
            }
            if (imported["status"] == "fetching" || imported["status"] == "inspecting") {
                importLocal.remove("pending"); importLocal.remove("currentTool");
                auto diagnostics=importLocal["diagnostics"].toObject();
                diagnostics["failure"]=QJsonObject{{"schemaVersion",1},{"category","interrupted"},{"code","interrupted"},
                    {"retryable",false},{"sourceAvailable",importLocal["sourceAvailable"]}};
                importLocal["diagnostics"]=diagnostics; state["importLocal"]=importLocal;
                imported["status"] = "interrupted"; state["import"] = imported;
                addMessage(state,state["agentName"].toString(),"The source import was interrupted. Retry when you’re ready; the original is untouched.","system");
                persist(id,state);
            }
            if (!state["activeRequest"].toObject().isEmpty()) {
                if (state["activeRequest"].toObject()["recovering"].toBool() || state["activeRequest"].toObject()["controlledStarted"].toBool() ||
                    state["activeRequest"].toObject()["privateInspection"].toBool()) {
                    addMessage(state,state["agentName"].toString(),"Centaur restarted before the change could be completed.","system");
                } else {
                    auto queue=state["agentQueue"].toArray(); queue.prepend(state["activeRequest"]); state["agentQueue"]=queue;
                }
                state.remove("activeRequest"); persist(id,state);
            }
            auto proposal = state["proposal"].toObject();
            if (proposal.value("conflict").isObject() && !proposal.contains("voters") && !m_network->sharing(id)["enabled"].toBool()) {
                QJsonObject voters, votes;
                for (const auto &value : proposal["authors"].toArray()) {
                    const auto name = value.toString();
                    if (name.isEmpty()) continue;
                    const auto participant = "local:" + name;
                    voters[participant] = name;
                    if (proposal["accepted"].toArray().contains(value)) votes[participant] = "compromise";
                }
                proposal["voters"] = voters;
                proposal["votes"] = votes;
                state["proposal"] = proposal;
                persist(id, state);
            }
            // Do not auto-apply proposals made under the old everyone-agrees
            // policy, or resume an interrupted automatic check without context.
            if (!proposal.isEmpty() && (!proposal["conflict"].isObject()
                || proposal["voters"].toObject().size() < 2 || proposal["resolving"].toBool())) {
                if (proposal["conflict"].isObject()) removeConflictRequests(state, proposal);
                recordConflictOutcome(state, proposal, "The vote was interrupted. The app is unchanged.");
                state["proposal"] = QJsonObject();
                addMessage(state, state["agentName"].toString(), state["agentQueue"].toArray().isEmpty() ? "An unfinished change wasn't applied. Ask me again to continue." : "An interrupted change is queued to continue.", "system");
                persist(id, state);
            } else if (proposal["conflict"].isObject() && endSplitVote(state, proposal)) {
                if (proposal["inlineConflict"] != true) addMessage(state, state["agentName"].toString(), splitVoteOutcome, "system");
                persist(id, state);
            }
        }
        publish();
        QTimer::singleShot(0, this, &Session::nextRequest);
    } else {
        m_client.connectToServer(m_socketName);
        if (!m_client.waitForConnected(1500)) emit error("Could not join the local project host. Close and reopen Centaur.");
    }
}

void Session::acceptConnection() {
    while (m_server.hasPendingConnections()) {
        auto *peer = m_server.nextPendingConnection();
        m_peers.insert(peer);
        connect(peer, &QLocalSocket::readyRead, this, [this, peer] { read(peer); });
        connect(peer, &QLocalSocket::disconnected, this, [this, peer] {
            if (m_inspectionClient==peer) {
                m_inspectionClient.clear();
                if (!m_agentProject.isEmpty() && m_agentProject==m_inspectionProject &&
                    m_activeRequest["messageId"].toString()==m_inspectionMessage) {
                    m_agent.cancel();
                    agentError("The private inspection request ended when its author disconnected.", "inspection_disconnected");
                }
            }
            m_canvasViews.remove(peer); m_canvasTokens.remove(peer); m_captureRecipients.remove(peer);
            m_peers.remove(peer); m_buffers.remove(peer); peer->deleteLater();
            publish(); // Refresh the updater's other-window gate immediately.
        });
        publish();
    }
}

void Session::reply(QIODevice *socket, const QJsonObject &data) {
    if (socket) socket->write(QJsonDocument(data).toJson(QJsonDocument::Compact) + '\n');
    else if (data["type"] == "error") emit error(data["message"].toString());
    else if (data["type"] == "annotationRejected") emit annotationRejected(data["annotationId"].toString(), data["message"].toString());
    else emit snapshot(data);
}

void Session::read(QLocalSocket *socket) {
    m_buffers[socket] += socket->readAll();
    if (m_buffers[socket].size() > 8 * 1024 * 1024) { socket->abort(); return; }
    while (m_buffers[socket].contains('\n')) {
        const auto index = m_buffers[socket].indexOf('\n');
        const auto line = m_buffers[socket].left(index);
        m_buffers[socket].remove(0, index + 1);
        const auto data = QJsonDocument::fromJson(line).object();
        if (!m_host && m_requireIdentity && !m_peerVerified) {
            if (data["type"] != "snapshot" || !RuntimeIdentity::compatible(data["localHostIdentity"].toObject(), root())) {
                refuseRuntime(); return;
            }
            m_identityTimeout.stop(); m_peerVerified = true; emit connectionChanged();
        }
        if (m_host) handle(data, socket);
        else if (data["type"] == "error") emit error(data["message"].toString());
        else if (data["type"] == "annotationRejected") emit annotationRejected(data["annotationId"].toString(), data["message"].toString());
        else if (data["type"]=="localDraftFrame" || data["type"]=="localDraftCommitted") emit localCanvasEvent(data);
        else emit snapshot(data);
    }
}

void Session::send(QJsonObject command) {
    if (m_host) handle(command);
    else if (connected()) reply(&m_client, command);
    else emit error("The local project host is unavailable.");
}

void Session::publish(const QString &id) {
    QJsonArray states;
    const auto projects=m_workspace.projects();
    for (const auto &project : projects) {
        auto state = m_workspace.load(project.toMap()["id"].toString());
        state["sharing"] = m_network ? m_network->sharing(state["id"].toString()) : QJsonObject();
        state["queueCount"] = state["agentQueue"].toArray().size();
        const auto configured=m_configuredModel.isEmpty() ? qEnvironmentVariable("CENTAUR_MODEL") : m_configuredModel;
        state["displayModel"]=configured.isEmpty() ? (m_runtimeModel.isEmpty() ? state["agentModel"].toString() : m_runtimeModel) : configured;
        state.remove("networkAcks"); state.remove("agentQueue"); state.remove("activeRequest");
        state.remove("importLocal");
        state.remove("directions");
        state.remove("agentActivity");
        if (m_activities.contains(state["id"].toString())) state["agentActivity"]=m_activities.value(state["id"].toString());
        states.append(state);
    }
    const auto runtime = m_agent.runtime();
    QJsonObject data{{"type", "snapshot"}, {"projects", QJsonArray::fromVariantList(projects)},
        {"states", states}, {"localAgentRuntime", runtime}, {"agentAvailable", runtime["status"] == "ready"}, {"agentExecutable", runtime["executable"]},
        {"busyProject", m_agent.busy() ? m_agentProject : m_validatingProject}, {"changedProject", id},
        {"updateBlocked", updateBlocked()}, {"updateHeld", !m_updateToken.isEmpty()}, {"localWindows", m_peers.size()}};
    emit snapshot(data);
    // Executable and checker paths identify the local installation. They are
    // never included in project state or published to collaborators.
    auto local = data;
    if (m_requireIdentity) local["localHostIdentity"] = RuntimeIdentity::host(root());
    for (auto *peer : m_peers) reply(peer, local);
    if (m_network) m_network->publish(data);
}

void Session::addMessage(QJsonObject &state, const QString &author, const QString &text, const QString &kind,
                         const QJsonObject &comment, const QString &participant, const QString &conflictId, const QJsonArray &attachments, const QString &clientId) {
    auto messages = state["messages"].toArray();
    QJsonObject message{{"id", uid()}, {"author", author}, {"text", text}, {"kind", kind},
        {"time", Workspace::now()}, {"revision", state["revision"]}};
    if (!QUuid(clientId).isNull()) message["clientId"]=QUuid(clientId).toString(QUuid::WithoutBraces);
    if (!attachments.isEmpty()) message["attachments"]=attachments;
    if (!comment.isEmpty()) message["comment"] = comment;
    if (!participant.isEmpty()) {
        message["participant"] = participant;
        const auto person = participantProfile(m_network->sharing(state["id"].toString()), participant);
        if (person.contains("displayName")) message["displayAuthor"] = person["displayName"];
        if (person.contains("profileId")) message["profileId"] = person["profileId"];
    }
    if (!conflictId.isEmpty()) message["conflictId"] = conflictId;
    messages.append(message);
    QFile history(m_workspace.projectPath(state["id"].toString()) + "/.centaur/conversation.jsonl");
    if (history.open(QIODevice::WriteOnly | QIODevice::Append))
        history.write(QJsonDocument(message).toJson(QJsonDocument::Compact) + '\n');
    // Bound live state and model context on modest hardware.
    const auto activeConflict = state["proposal"].toObject()["id"].toString();
    while (messages.size() > 250) {
        const auto first = messages.first().toObject();
        messages.removeAt(!activeConflict.isEmpty() && first["conflictId"] == activeConflict ? 1 : 0);
    }
    state["messages"] = messages;
}

bool Session::persist(const QString &id, QJsonObject state) {
    state["updated"] = Workspace::now();
    QString error;
    if (m_workspace.save(id, state, &error)) return true;
    emit this->error("Could not save the project: " + error);
    return false;
}

bool Session::updateBlocked() const {
    if (!m_deployments.isEmpty() || !m_imports.isEmpty() || m_agent.busy() || !m_validatingProject.isEmpty() || m_validator.state() != QProcess::NotRunning
        || (m_network && m_network->preparingInvitation())) return true;
    for (const auto &project : m_workspace.projects()) {
        const auto state = m_workspace.load(project.toMap()["id"].toString());
        if (!state["agentQueue"].toArray().isEmpty()) return true;
    }
    return false;
}

void Session::handle(const QJsonObject &command, QIODevice *sender) {
    const auto type = command["type"].toString();
    const auto strokeId = type == "annotation" ? command["annotation"].toObject()["id"].toString().left(36) : QString();
    auto fail = [this, sender, strokeId](const QString &message) {
        reply(sender, {{"type", strokeId.isEmpty() ? "error" : "annotationRejected"}, {"message", message}, {"annotationId", strokeId}});
    };
    if (type=="message") activityTiming("hostReceived",command["clientId"].toString());
    if (type=="probeCreationJournal") {
        if (!m_peers.contains(qobject_cast<QLocalSocket *>(sender)) || !m_requireIdentity) return;
        const bool ok = CreationTrace::probe(root());
        reply(sender, {{"type","journalProbe"},{"writable",ok},
                       {"directory",root()+"/diagnostics/creations"}});
        return;
    }
    if (type=="watchDraftCanvas") {
        auto *peer=qobject_cast<QLocalSocket *>(sender);
        if (!peer || !m_peers.contains(peer) || qEnvironmentVariableIntValue("CENTAUR_LIVE_DRAFT_CANVAS")!=1) return;
        const auto id=command["projectId"].toString();
        m_canvasViews.remove(peer);
        const auto token=command["subscription"].toString();
        m_canvasTokens.remove(peer);
        if (!id.isEmpty() && !QUuid(token).isNull() && !m_workspace.load(id).isEmpty()) {
            m_canvasViews.insert(peer,id);
            m_canvasTokens.insert(peer,token);
        }
        return;
    }
    if (type=="refreshAgentRuntime") {
        if (sender && !m_peers.contains(qobject_cast<QLocalSocket *>(sender))) return;
        m_agent.refreshRuntime(); publish(); return;
    }
    if (type=="refreshDisplayModel") {
        if (sender && !m_peers.contains(qobject_cast<QLocalSocket *>(sender))) return;
        const QSettings preferences(m_workspace.root() + "/preferences.ini", QSettings::IniFormat);
        m_configuredModel=preferences.value("agent/model").toString();
        if (!command["runtimeModel"].toString().isEmpty()) m_runtimeModel=command["runtimeModel"].toString().left(300);
        publish(); return;
    }
    if (type == "ownerDisplayName") {
        const auto name = command["name"].toString().trimmed().left(50);
        if ((!sender || m_peers.contains(qobject_cast<QLocalSocket *>(sender))) && m_network && !name.isEmpty()
                && !m_network->setOwnerDisplayName(name)) fail("Could not save your shared profile name.");
        return;
    }
    if (type == "refreshAvatar") {
        if ((!sender || m_peers.contains(qobject_cast<QLocalSocket *>(sender))) && m_network) m_network->refreshAvatar();
        return;
    }
    if (type == "shutdownIfIdle" || type == "finishUpdate") {
        // Maintenance is restricted to the per-user LOCAL socket, never TLS peers.
        auto *local = qobject_cast<QLocalSocket *>(sender);
        if (!local || !m_peers.contains(local)) { fail("Updates require a local connection."); return; }
        if (!m_updateToken.isEmpty() && command["token"].toString() != m_updateToken) {
            fail("Another update is starting Centaur."); return;
        }
        if (type == "finishUpdate") {
            if (m_updateToken.isEmpty()) { fail("No update is waiting."); return; }
            m_updateToken.clear(); if (m_network) m_network->setUpdating(false);
            reply(sender, {{"type", "updateResumed"}}); publish();
            QTimer::singleShot(0, this, &Session::nextRequest); return;
        }
        if (updateBlocked() || (m_peers.size() > 1 && m_updateToken.isEmpty())) {
            fail("Centaur is busy or another window is open. Finish its work and try again."); return;
        }
        m_updateStopping = true;
        if (m_network) m_network->setUpdating(true);
        reply(sender, {{"type", "updateStopping"}});
        QTimer::singleShot(100, QCoreApplication::instance(), &QCoreApplication::quit); return;
    }
    if (m_updateStopping || !m_updateToken.isEmpty()) { fail("Centaur is restarting for an update. Try again shortly."); return; }
    if (importCommand(command,sender)) return;
    if (type == "shutdown") { QTimer::singleShot(100, QCoreApplication::instance(), &QCoreApplication::quit); return; }
    if (type == "resolveEndedShare") {
        if (sender && !m_peers.contains(qobject_cast<QLocalSocket *>(sender))) { fail("This choice requires a local connection."); return; }
        QString copyId, error;
        if (!m_workspace.resolveEndedShare(command["projectId"].toString(), command["retain"].toBool(), &copyId, &error)) {
            fail(error); return;
        }
        publish(copyId);
        if (!copyId.isEmpty()) reply(sender, {{"type", "created"}, {"projectId", copyId}});
        return;
    }
    if (type == "create" || type == "openStarter") {
        // Only the host has the authoritative list at startup. Resolve this in
        // one command so joining windows cannot each create a starter project.
        const bool starter = type == "openStarter";
        const bool emptyGtk = !starter && command["appFormat"] == "gtk4-v1";
        const auto projects = starter ? m_workspace.projects() : QVariantList();
        QString error;
        const auto id = !projects.isEmpty() ? projects.first().toMap()["id"].toString()
            : m_workspace.createProject(starter ? "Family board" : command["name"].toString(),
                starter ? "A little space for everyday things, made together." : command["description"].toString(), &error, command["appFormat"].toString(),
                emptyGtk ? Workspace::InitialSource::Empty : Workspace::InitialSource::Starter);
        if (id.isEmpty()) { fail(error); return; }
        const auto prompt=command["appFormat"]=="gtk4-v1" ? command["createPrompt"].toString().trimmed().left(12000) : QString();
        publish(id);
        reply(sender, {{"type", starter ? "opened" : "created"}, {"projectId", id}});
        if (!prompt.isEmpty()) {
            // Use the normal addressed-message path: persisted conversation,
            // bounded agent execution, validation, conflict policy and retries.
            handle({{"type","message"},{"projectId",id},{"author",command["author"]},
                {"text","@"+m_workspace.load(id)["agentName"].toString()+" "+prompt}},sender);
        }
        return;
    }
    const auto id = command["projectId"].toString();
    auto state = m_workspace.load(id);
    if (state.isEmpty()) { fail("That project is unavailable."); return; }
    const auto sharing = m_network->sharing(id);
    const auto localName = command["author"].toString().trimmed().left(50);
    const auto author = !qobject_cast<QSslSocket *>(sender) && sharing["enabled"].toBool()
        ? sharing["owner"].toString(localName) : localName;
    const bool shared = sharing["enabled"].toBool();
    const auto participant = qobject_cast<QSslSocket *>(sender) ? command["_memberId"].toString()
        : shared ? QString("host") : "local:" + author;
    const auto displayName = participantProfile(sharing, participant)["displayName"].toString(author);
    if (author.isEmpty()) { fail("Choose your name before contributing."); return; }
    if (!command["_memberId"].toString().isEmpty()) {
        auto acks = state["networkAcks"].toObject();
        acks[command["_memberId"].toString()] = command["sequence"]; state["networkAcks"] = acks;
    }
    if (type == "deploy" || type == "stopDeploy" || type == "deployOutcome") {
        deployCommand(state, command, qobject_cast<QSslSocket *>(sender) ? participant : "host", sender);
        return;
    }
    if (type == "invite" || type == "stopSharing") {
        QString error;
        if (type == "invite") {
            if (command["address"] == "iroh") {
                const QPointer<QIODevice> recipient(sender);
                const bool local = sender == nullptr;
                m_network->inviteInternet(id, author, [this, recipient, local, id](const QString &code, const QString &error) {
                    if (!local && !recipient) return;
                    reply(recipient, code.isEmpty() ? QJsonObject{{"type", "error"}, {"message", error}}
                                                   : QJsonObject{{"type", "invitation"}, {"projectId", id}, {"code", code}});
                    publish(id);
                });
                return;
            }
            const auto code = m_network->invite(id, author, command["address"].toString(), &error);
            if (code.isEmpty()) { fail(error); return; }
            reply(sender, {{"type", "invitation"}, {"projectId", id}, {"code", code}});
        } else if (!m_network->stopSharing(id, &error)) { fail(error); return; }
    } else if (type == "message") {
        const bool inspect=command.contains("inspectionModel");
        if (inspect && (!m_peers.contains(qobject_cast<QLocalSocket *>(sender)) ||
                !command["inspectionModel"].toString().contains('/') || m_inspectionClient ||
                !m_agentProject.isEmpty() || !m_validatingProject.isEmpty() ||
                !state["agentQueue"].toArray().isEmpty() || !state["proposal"].toObject().isEmpty())) {
            fail("Start private inspection from an idle local Host with a selected model."); return;
        }
        const auto text = command["text"].toString().trimmed().left(12000);
        QJsonArray attachments;
        QString attachmentError;
        if (!Attachments::prepare(m_workspace.projectPath(id),command.value("attachments"),attachments,attachmentError)) {
            fail(attachmentError); return;
        }
        if (text.isEmpty() && attachments.isEmpty()) return;
        auto comment = command["comment"].toObject();
        if (!comment.isEmpty()) {
            if (comment["revision"] != state["revision"]) { fail("The app changed before that comment arrived. Place its pointer again on the current app."); return; }
            const auto point = comment["point"].toObject(); const auto frame = comment["frame"].toObject();
            QJsonObject cleanPoint, cleanFrame;
            for (const auto &key : {"x", "y"})
                if (point[key].isDouble() && point[key].toDouble() >= 0 && point[key].toDouble() <= 1) cleanPoint[key] = point[key];
            for (const auto &key : {"x", "y", "width", "height"})
                if (frame[key].isDouble() && frame[key].toDouble() >= 0 && frame[key].toDouble() <= 1) cleanFrame[key] = frame[key];
            if (cleanPoint.size() != 2 || cleanFrame.size() != 4 || cleanFrame["width"].toDouble() <= 0 || cleanFrame["height"].toDouble() <= 0) {
                fail("That comment's canvas location is invalid. Place its pointer again."); return;
            }
            comment = {{"point", cleanPoint}, {"frame", cleanFrame}, {"revision", state["revision"]}};
        }
        addMessage(state, author, text, "human", comment, participant, {},attachments,command["clientId"].toString());
        auto contributors = state["contributors"].toArray();
        if (!contributors.contains(author)) contributors.append(author);
        state["contributors"] = contributors;
        static const QRegularExpression deployAddress("(?<![\\w@])@deploy(?![\\w-])",QRegularExpression::CaseInsensitiveOption);
        if (state["appFormat"]=="gtk4-v1" && deployAddress.match(text).hasMatch()) {
            if (persist(id,state)) publish(id);
            return;
        }
        if (correctImportBranch(id,state,text,author)) return;
        const auto imported = state.value("import").toObject();
        const bool importAnswer = !imported.isEmpty() && !imported["previewReady"].toBool()
            && (imported["status"] == "awaitingAnswer" || imported["status"] == "investigating"
                || imported["status"] == "failed" || imported["status"] == "interrupted");
        const QRegularExpression mention("(?<![\\w@])@" + QRegularExpression::escape(state["agentName"].toString("centaur")) + "(?![\\w-])",
            QRegularExpression::CaseInsensitiveOption | QRegularExpression::UseUnicodePropertiesOption);
        const bool addressed = importAnswer || mention.match(text).hasMatch() || (state["appFormat"] == "gtk4-v1" && QRegularExpression("(?<![\\w@])@build(?![\\w-])", QRegularExpression::CaseInsensitiveOption).match(text).hasMatch());
        if (!addressed && sharing["participants"].toArray().size() >= 2) {
            const auto pointer = state["humanPointer"].toObject();
            if (pointer.isEmpty() || pointer["participant"] != participant) {
                state.remove("humanPointer");
                if (!comment.isEmpty()) {
                    comment["messageId"] = state["messages"].toArray().last().toObject()["id"];
                    comment["participant"] = participant;
                    for (const auto &value : sharing["participants"].toArray()) {
                        const auto person = value.toObject();
                        if (person["id"] == participant) { comment["color"] = person["color"]; break; }
                    }
                    state["humanPointer"] = comment;
                }
            }
        }
        const bool supersedingVote = isConflict(state);
        QJsonArray unresolved;
        if (addressed || (!shared && isConflict(state))) {
            if (isConflict(state)) {
                const auto proposal = state["proposal"].toObject();
                if (addressed) unresolved = supersededDirections(state, proposal, participant, sharing);
                removeConflictRequests(state, proposal);
                recordConflictOutcome(state, proposal, "New directions superseded this vote. The app is unchanged.");
            }
            state["epoch"] = state["epoch"].toInt() + 1; state["proposal"] = QJsonObject();
        }
        if (addressed) {
            if (!imported.isEmpty()) {
                auto info=imported; info["inspectionRounds"]=0;
                auto local=state["importLocal"].toObject(); local.remove("seenTools"); local["failureRounds"]=0;
                local["toolCount"]=0; state["importLocal"]=local;
                if (importAnswer) info["status"]="investigating";
                state["import"]=info;
            }
            auto queue = state["agentQueue"].toArray();
            if (queue.size() >= 50) { fail("The request queue is full. Wait for the agent to catch up."); return; }
            QString image;
            const auto filename = command["image"].toString();
            const auto expected = m_workspace.projectPath(id) + "/.centaur/";
            const auto canonical = QFileInfo(filename).canonicalFilePath();
            if (canonical.startsWith(expected) && canonical.endsWith(".png") && command["imageRevision"] == state["revision"]) image = canonical;
            const auto messages = state["messages"].toArray();
            const auto context = Attachments::agentContext(messages, messages.size()-1, state["agentName"].toString("centaur"));
            const auto clientId = messages.last().toObject()["clientId"].toString();
            QJsonObject request{{"id", clientId.isEmpty() ? uid() : clientId}, {"author", author}, {"displayAuthor",displayName}, {"participant", participant}, {"text", text},
                {"messageId",messages.last().toObject()["id"]}, {"referenceMessage",context["referenceMessage"]},
                {"referenceAuthor",context["referenceAuthor"]}, {"attachments",context["attachments"]},
                {"image", image}, {"imageRevision", state["revision"]}, {"comment", comment}, {"import", importAnswer}};
            if (inspect) {
                request["privateInspection"]=true;
                m_inspectionClient=qobject_cast<QLocalSocket *>(sender);
                m_inspectionProject=id; m_inspectionMessage=request["messageId"].toString();
                m_inspectionModel=command["inspectionModel"].toString();
            }
            if (supersedingVote) request["unresolvedDirections"] = unresolved;
            queue.append(request);
            state["agentQueue"] = queue;
            state.remove("directions"); // Obsolete per-author cache on older projects.
        }
        if (!persist(id, state)) {
            if (inspect) { m_inspectionClient.clear(); m_inspectionMessage.clear(); m_inspectionProject.clear(); m_inspectionModel.clear(); }
            return;
        }
        nextRequest();
    } else if (type == "annotation") {
        if (command.contains("baseRevision") && command["baseRevision"] != state["revision"]) {
            fail("The app changed before that drawing arrived. Draw on the current app."); return;
        }
        const auto input = command["annotation"].toObject();
        const auto points = input["points"].toArray();
        if (points.isEmpty() || points.size() > 4096) { fail("That drawing is too large."); return; }
        if (input["tool"] != "draw" && input["tool"] != "comment") { fail("That drawing tool is unavailable."); return; }
        QJsonArray cleanPoints;
        for (const auto &value : points) {
            const auto point = value.toObject();
            if (!point["x"].isDouble() || !point["y"].isDouble()
                || point["x"].toDouble() < 0 || point["x"].toDouble() > 1
                || point["y"].toDouble() < 0 || point["y"].toDouble() > 1) { fail("That drawing has an invalid point."); return; }
            cleanPoints.append(QJsonObject{{"x", point["x"]}, {"y", point["y"]}});
        }
        QJsonObject annotation{{"tool", input["tool"]}, {"points", cleanPoints}};
        const auto frame = input["frame"].toObject(); QJsonObject cleanFrame;
        for (const auto &key : {"x", "y", "width", "height"}) if (frame[key].isDouble() && frame[key].toDouble() >= 0 && frame[key].toDouble() <= 1) cleanFrame[key] = frame[key];
        if (cleanFrame.size() == 4) annotation["frame"] = cleanFrame;
        auto annotations = state["annotations"].toArray();
        const bool suppliedId = !QUuid(strokeId).isNull() && strokeId.size() == 36;
        if (suppliedId) for (const auto &mark : annotations) {
            if (mark.toObject()["id"] != strokeId) continue;
            if (mark.toObject()["participant"] != participant) fail("That drawing identifier is already in use.");
            return;
        }
        int pointCount = points.size();
        for (const auto &mark : annotations) pointCount += mark.toObject()["points"].toArray().size();
        if (annotations.size() >= 100 || pointCount > 16384) { fail("This canvas is full. Undo some marks or build this change before adding more."); return; }
        annotation["id"] = suppliedId ? strokeId : uid(); annotation["author"] = author; annotation["participant"] = participant;
        auto colour = input["color"].toString();
        static const QRegularExpression hexColour("^#[0-9a-fA-F]{6}$");
        if (!hexColour.match(colour).hasMatch()) {
            colour = "#138EF5";
            for (const auto &value : sharing["participants"].toArray()) {
                const auto member = value.toObject();
                if (member["id"] == participant) colour = member["color"].toString(colour);
            }
        }
        annotation["color"] = colour;
        annotation["revision"] = state["revision"]; annotation["time"] = Workspace::now();
        annotations.append(annotation);
        state["annotations"] = annotations;
        if (!isConflict(state)) { state["epoch"] = state["epoch"].toInt() + 1; state["proposal"] = QJsonObject(); }
        auto contributors = state["contributors"].toArray();
        if (!contributors.contains(author)) contributors.append(author);
        state["contributors"] = contributors;
        if (!persist(id, state)) { fail("Could not save the drawing. Please try again."); return; }
    } else if (type == "undo") {
        auto annotations = state["annotations"].toArray();
        for (int i = annotations.size() - 1; i >= 0; --i) {
            const auto mark = annotations[i].toObject();
            const auto writer = mark["participant"].toString();
            bool own = writer == participant || (writer.isEmpty() && !shared && mark["author"] == author);
            if (participant == "host" && writer == "local:" + author) own = true;
            for (const auto &value : sharing["participants"].toArray()) {
                const auto person = value.toObject();
                if (person["id"] == participant && person["previousIds"].toArray().contains(writer)) own = true;
            }
            if (own && mark["revision"] == state["revision"]) {
                annotations.removeAt(i); break;
            }
        }
        state["annotations"] = annotations;
        if (!isConflict(state)) { state["epoch"] = state["epoch"].toInt() + 1; state["proposal"] = QJsonObject(); }
        persist(id, state);
    } else if (type == "accept" || type == "rejectProposal") {
        auto proposal = state["proposal"].toObject();
        if (proposal.isEmpty() || proposal["id"] != command["proposalId"]
            || proposal["epoch"] != state["epoch"]) { fail("That proposal has changed. Review the latest one."); return; }
        if (!proposal["conflict"].isObject()) { fail("Only conflicting requests need agreement. Ask the agent to prepare this change again."); return; }
        if (proposal["resolving"].toBool() || m_validatingProject == id) { fail("This resolution is already being prepared."); return; }
        const auto voters = proposal["voters"].toObject();
        if (voters.size() < 2 || !voters.contains(participant)) { fail("Only the people whose requests conflict can decide this proposal."); return; }
        if (type == "rejectProposal") {
            removeConflictRequests(state, proposal);
            state["epoch"] = state["epoch"].toInt() + 1;
            state["proposal"] = QJsonObject();
            recordConflictOutcome(state, proposal, displayName + " declined the proposed resolution. The app stays as it is.");
            addMessage(state, state["agentName"].toString(), displayName + " declined the proposed resolution. The app stays as it is.", "system");
            if (persist(id, state)) { publish(id); QTimer::singleShot(0, this, &Session::nextRequest); }
            return;
        }
        const auto choice = command["choice"].toString("compromise");
        const auto option = choice.isEmpty() ? QString("compromise") : choice;
        const auto original = proposal["choices"].toObject().value(option).toObject();
        if (option != "compromise" && original.isEmpty()) { fail("That resolution is unavailable."); return; }
        auto votes = proposal["votes"].toObject();
        if (votes.contains(participant)) return;
        votes[participant] = option;
        proposal["votes"] = votes;
        if (endSplitVote(state, proposal)) {
            if (proposal["inlineConflict"] != true) addMessage(state, state["agentName"].toString(), splitVoteOutcome, "system");
            if (persist(id, state)) { publish(id); QTimer::singleShot(0, this, &Session::nextRequest); }
            return;
        }
        QJsonArray accepted;
        for (const auto &key : voters.keys()) if (votes[key] == option) accepted.append(voters[key]);
        proposal["accepted"] = accepted;
        const bool unanimous = accepted.size() == voters.size();
        if (unanimous) {
            removeConflictRequests(state, proposal);
            proposal["resolving"] = true;
            proposal["selected"] = option;
        }
        state["proposal"] = proposal;
        if (!persist(id, state)) return;
        if (unanimous) QTimer::singleShot(0, this, &Session::nextRequest);
    } else if (type == "agentName") {
        if (state["appFormat"] == "gtk4-v1") { fail("Address the agent as @centaur."); return; }
        const auto name = command["name"].toString().trimmed().remove('@').left(30);
        if (name.isEmpty() || name.contains(' ')) { fail("Use a single name without spaces."); return; }
        state["agentName"] = name;
        persist(id, state);
    } else if (type == "rename") {
        const auto name = command["name"].toString().trimmed();
        if (name.isEmpty() || name.size() > 100) { fail("Give the project a name of up to 100 characters."); return; }
        state["name"] = name;
        if (!persist(id, state)) return;
    } else if (type == "delete") {
        if (m_imports.contains(id)) { fail("Wait for the source import to finish before deleting."); return; }
        if (m_agentProject == id && m_agent.busy()) { fail("Wait for the agent to finish before deleting."); return; }
        if (m_validatingProject == id) { fail("Wait for the app check to finish before deleting."); return; }
        QString error;
        if (!m_workspace.deleteProject(id, &error)) { fail(error); return; }
        if (m_network->sharing(id)["enabled"].toBool()) m_network->stopSharing(id, nullptr, true);
    } else if (type == "archive") {
        if (m_imports.contains(id)) { fail("Wait for the source import to finish before archiving."); return; }
        if (m_agentProject == id && m_agent.busy()) { fail("Wait for the agent to finish before archiving."); return; }
        if (m_validatingProject == id) { fail("Wait for the app check to finish before archiving."); return; }
        state["archived"] = true;
        if (persist(id, state) && m_network->sharing(id)["enabled"].toBool()) m_network->stopSharing(id, nullptr, true);
    } else if (type == "cancel") {
        const auto target = command["requestId"].toString();
        const auto queue = state["agentQueue"].toArray();
        const auto activity = m_activities.value(id);
        if (!target.isEmpty()) {
            bool matches = activity["requestId"] == target;
            for (const auto &pending : queue) matches |= pending.toObject()["id"] == target;
            if (!matches) return; // A delayed Stop cannot cancel a later request.
        } else if (activity.isEmpty() && queue.isEmpty() && state["activeRequest"].toObject().isEmpty()
                   && state["proposal"].toObject().isEmpty() && m_validatingProject != id && m_agentProject != id
                   && state["importLocal"].toObject()["pending"].toObject().isEmpty()) {
            return; // Includes an import worker still terminating after its work was cleared.
        }
        if (m_imports.contains(id)) {
            auto *process=m_imports.value(id); process->terminate();
            QTimer::singleShot(2000,process,[process] { if (process->state()!=QProcess::NotRunning) process->kill(); });
        }
        if (m_agentProject == id) {
            m_agent.cancel(); m_agentProject.clear(); m_agentAuthor.clear();
        }
        if (m_validatingProject == id) { m_validatingProject.clear(); stopValidator(); }
        const auto cancelled=recoveryDetails(id,state,"cancelled");
        endActivity(id);
        recordConflictOutcome(state, state["proposal"].toObject(), "The vote was cancelled. The app is unchanged.");
        state.remove("activeRequest"); state["agentQueue"] = QJsonArray(); state["proposal"] = QJsonObject();
        auto local=state["importLocal"].toObject(); local.remove("pending"); local.remove("currentTool"); state["importLocal"]=local;
        auto imported=state["import"].toObject();
        if (!imported.isEmpty() && !imported["previewReady"].toBool()) { imported["status"]="interrupted"; state["import"]=imported; }
        addMessage(state, state["agentName"].toString(), displayName + " stopped the agent. Pending requests were cleared.", "system");
        if (!cancelled.isEmpty()) attachDiagnostics(state,cancelled);
        persist(id, state);
        QTimer::singleShot(0, this, &Session::nextRequest);
    }
    publish(id);
}

void Session::finishAgent(const QJsonObject &agentReply) {
    QTimer::singleShot(0, this, &Session::nextRequest);
    const auto id = m_agentProject;
    const auto settle=qScopeGuard([this,id] { settleActivity(id); });
    const auto requester = m_agentAuthor;
    auto state = m_workspace.load(id);
    auto reply=agentReply;
    if (m_corrections && !sameRecoveryBase(id,state)) {
        agentError("The project changed while I was working. I stopped to preserve the newer work.", "recovery_superseded");
        return;
    }
    if (m_corrections && m_correctionNeedsVote && reply["kind"]=="patch") {
        QSet<QString> authors;
        for (const auto &author:reply["conflict"].toObject()["authors"].toArray()) authors.insert(author.toString());
        if (!reply["conflict"].isObject() || !authors.contains(m_requiredAuthors)) {
            validationFailed({"conflict_dropped","response","Keep every previously affected collaborator in the conflict classification.",0,true},
                "I couldn't verify everyone's agreement.","recovery_conflict");
            return;
        }
    }
    if (m_corrections && reply["kind"]!="patch" && reply["kind"]!="question") {
        validationFailed({"unexpected_response","response","Return a focused patch or a genuine clarification question.",0,false},
                         "I couldn't safely apply this change.", "recovery_scope");
        return;
    }
    if (reply["kind"]=="patch" && state["epoch"].toInt()==m_agentEpoch) {
        QString error; EditIssue issue;
        reply=state["appFormat"]=="gtk4-v1" ? Agent::resolvePatch(reply,m_workspace.source(id),&error,&issue) : QJsonObject();
        if (reply.isEmpty()) {
            validationFailed(issue,error.isEmpty() ? "This app does not support that change." : error,"coordinator_patch_invalid");
            return;
        }
    }
    m_agentProject.clear();
    m_agentAuthor.clear();
    bool automatic = false;
    QString conflictId;
    state.remove("activeRequest");
    const auto agreement = state["proposal"].toObject();
    const auto resolution = m_activeRequest.value("resolution").toString();
    if (!resolution.isEmpty()) {
        if (state["epoch"].toInt() != m_agentEpoch || agreement["id"] != resolution) {
            persist(id, state); publish(id); return;
        }
        state["proposal"] = QJsonObject();
        if (reply["conflict"].isObject() || (reply["kind"] != "proposal" && reply["kind"] != "restore")) {
            recordConflictOutcome(state, agreement, "The agreed request did not produce an app change.");
            addMessage(state, state["agentName"].toString(), reply["message"].toString() +
                " The agreed request did not produce an app change.", "agent");
            persist(id, state); publish(id); return;
        }
    }
    const bool sourceTool=reply["kind"]=="inspect" || reply["kind"]=="retry" || reply["kind"]=="artifact";
    if (!state.value("import").toObject().isEmpty() && (sourceTool || !state.value("import").toObject()["previewReady"].toBool())
        && state["epoch"].toInt() == m_agentEpoch) {
        auto info=state["import"].toObject();
        const auto kind=reply["kind"].toString();
        if (reply["conflict"].isObject()) {
            info["status"]="awaitingAnswer"; state["import"]=info;
            addMessage(state,state["agentName"].toString(),reply["message"].toString()+" Please resolve these directions together before I prepare the adaptation.","agent");
            persist(id,state); publish(id); return;
        }
        if (kind=="inspect" || kind=="retry") { importTool(id,state,reply,requester); return; }
        info["status"]="awaitingAnswer"; state["import"]=info;
        addMessage(state,state["agentName"].toString(),reply["message"].toString(),"agent");
        persist(id,state); publish(id);
        if (kind=="artifact") importJob(id,"stage",{{"files",reply["files"]},{"target",reply["target"]}});
        else if (kind=="proposal" && reply["gtk"].isObject()) importJob(id,"bundle",{{"bundle",reply["gtk"]}});
        return;
    }
    if (state["epoch"].toInt() != m_agentEpoch) {
        retryRequest(state);
        addMessage(state, state["agentName"].toString(), "New directions arrived. I’m checking the request against the latest conversation.", "system");
    } else {
        if (reply["kind"] == "proposal" || reply["kind"] == "restore") {
            auto proposal = reply;
            proposal.remove("controlledBase");
            if (m_activeRequest["controlledStarted"].toBool())
                proposal["controlledBase"]=QJsonObject{{"revision",m_requestRevision},{"sha256",QString::fromLatin1(m_requestDigest.toHex())},
                                                        {"request",m_activeRequest["id"]}};
            proposal.remove("recoveryDetails"); proposal.remove("recoveryBase");
            proposal["focused"]=agentReply["kind"]=="patch";
            if (reply["kind"] == "proposal" && ((state["appFormat"] == "gtk4-v1") != reply["gtk"].isObject())) {
                addMessage(state, state["agentName"].toString(), "The agent returned the wrong app format. Your app is unchanged.", "system");
                persist(id, state); publish(id); return;
            }
            if (reply["kind"]=="proposal" && state["creationPending"].toBool() &&
                state["import"].toObject().isEmpty() && !m_activeRequest["controlledStarted"].toBool() &&
                proposal["gtk"].isObject() && m_workspace.source(id).isEmpty()) {
                proposal["gtk"]=AgentTools::scaffoldCreation(proposal["gtk"].toObject());
                QString error;
                if (Agent::parseReply(QJsonDocument(proposal).toJson(QJsonDocument::Compact),&error).isEmpty()) {
                    addMessage(state,state["agentName"].toString(),"Could not prepare the new application window. Please retry.","system");
                    persist(id,state);
                    publish(id);
                    return;
                }
            }
            if (reply["kind"] == "restore") {
                QString error;
                const auto source = m_workspace.sourceAt(id, reply["checkpoint"].toString(), &error);
                if (source.isEmpty()) {
                    addMessage(state, state["agentName"].toString(), "Could not restore that saved app. Your app is unchanged. " + error, "system");
                    persist(id, state);
                    publish(id);
                    return;
                }
                // Restore the exact checkpoint, never model-supplied replacement source.
                if (state["appFormat"] == "gtk4-v1") proposal["gtk"] = QJsonDocument::fromJson(source.toUtf8()).object();
                else proposal["qml"] = source;
            } else proposal.remove("checkpoint");
            const auto conflict = reply["conflict"];
            QJsonArray authors{requester};
            if (conflict.isObject()) {
                authors = conflict.toObject()["authors"].toArray();
                QJsonObject voters, choices;
                for (const auto &value : m_runDirections) {
                    const auto direction = value.toObject();
                    if (!authors.contains(direction["author"])) continue;
                    voters[direction["participant"].toString()] = direction["author"];
                    choices[direction["id"].toString()] = direction;
                }
                QSet<QString> identified;
                for (const auto &name : voters) identified.insert(name.toString());
                if (identified.size() != authors.size() || voters.size() != authors.size() || voters.size() < 2) {
                    // A model's compromise is never an approved ordinary edit.
                    // Discard the candidate and regenerate from the original brief.
                    if (m_corrections || m_activeRequest["controlledStarted"].toBool()) {
                        m_agentProject=id; m_agentAuthor=requester;
                        agentError("I couldn't verify whose agreement was needed for this change.","recovery_voters_unverified");
                        return;
                    }
                    if (!m_activeRequest["arbitrationCorrection"].toBool()) {
                        m_activeRequest["arbitrationCorrection"] = true;
                        retryRequest(state);
                    } else {
                        addMessage(state, state["agentName"].toString(), "I couldn't identify two current incompatible requests. The app is unchanged. Please clarify the change and try again.", "system");
                    }
                    persist(id, state);
                    publish(id);
                    return;
                }
                proposal["voters"] = voters;
                proposal["choices"] = choices;
                proposal["votes"] = QJsonObject();
                proposal["verifiedDirections"] = true;
            }
            if (m_corrections) {
                proposal["recoveryDetails"]=recoveryDetails(id,state,"validated");
                proposal["recoveryBase"]=QString::fromLatin1(m_requestDigest.toHex());
            }
            proposal["id"] = uid(); proposal["epoch"] = m_agentEpoch;
            proposal["requestedBy"] = requester;
            proposal["authors"] = authors;
            automatic = conflict.isNull();
            proposal["accepted"] = automatic ? QJsonArray{requester} : QJsonArray();
            if (!resolution.isEmpty()) {
                proposal["id"] = agreement["id"];
                proposal["authors"] = agreement["authors"];
                proposal["accepted"] = agreement["accepted"];
                proposal["conflict"] = agreement["conflict"];
                proposal["resolving"] = true;
                proposal["selected"] = agreement["selected"];
                proposal["choices"] = agreement["choices"];
                proposal["inlineConflict"] = agreement["inlineConflict"];
                proposal["voters"] = agreement["voters"];
                proposal["votes"] = agreement["votes"];
            } else if (conflict.isObject() && state["appFormat"] == "gtk4-v1") {
                conflictId = proposal["id"].toString();
                proposal["inlineConflict"] = true;
            }
            state["proposal"] = proposal;
        }
        if (resolution.isEmpty() && !(m_corrections && automatic)) addMessage(state, state["agentName"].toString(), reply["message"].toString(), "agent", {}, {}, conflictId);
    }
    if (m_corrections && reply["kind"]=="question" && resolution.isEmpty()) {
        auto details=recoveryDetails(id,state,"clarification"); details["code"]="clarification";
        attachDiagnostics(state,details);
    }
    if (automatic) state["activeRequest"] = m_activeRequest;
    if (persist(id, state) && automatic) applyProposal(id, state);
    publish(id);
    QTimer::singleShot(0, this, &Session::nextRequest);
}

qint64 Session::requestElapsedMs() const {
    return m_activeRequest.value("priorExecutionMs").toInteger() + m_requestClock.elapsed();
}

bool Session::sameRecoveryBase(const QString &id, const QJsonObject &state) const {
    return id==m_recoveryProject && state["epoch"].toInt()==m_agentEpoch
        && state["revision"].toInt()==m_requestRevision && !m_requestDigest.isEmpty()
        && m_requestDigest==appDigest(id);
}

QJsonObject Session::recoveryDetails(const QString &id, const QJsonObject &state, const QString &outcome) const {
    if (id!=m_recoveryProject || m_validationTrace.isEmpty()) return {};
    auto details=m_agent.diagnostics();
    details["requestId"]=m_activities.value(id)["requestId"];
    details["startedAt"]=m_activities.value(id)["startedAt"];
    details["validationFailures"]=m_validationTrace;
    details["correctiveAttempts"]=m_corrections;
    details["requestElapsedMs"]=requestElapsedMs();
    details["requestLimitMs"]=m_recoveryBudgetMs;
    details["recoveryOutcome"]=outcome;
    details["revisionConsistent"]=sameRecoveryBase(id,state);
    const auto current=appDigest(id);
    details["sourceComparisonAvailable"]=!current.isEmpty() && !m_requestDigest.isEmpty();
    if (details["sourceComparisonAvailable"].toBool()) details["sourceUnchanged"]=current==m_requestDigest;
    return details;
}

void Session::validationFailed(const EditIssue &issue, const QString &fallback, const QString &code) {
    const auto id=m_agentProject;
    if (id!=m_recoveryProject || issue.category.isEmpty()) { agentError(fallback,code); return; }
    auto state=m_workspace.load(id);
    // A repair cannot retract an earlier conflict or drop one of its authors.
    // Participation and the actual directions are still verified by finishAgent.
    const auto conflict=m_agent.reportedConflict();
    if (!conflict.isNull() && !conflict.isUndefined()) {
        m_correctionNeedsVote=true;
        for (const auto &author:conflict.toObject()["authors"].toArray())
            if (author.isString() && author.toString().size()<=50 && m_requiredAuthors.size()<32)
                m_requiredAuthors.insert(author.toString());
    }
    QJsonObject record{{"category",issue.category},{"stage",issue.stage},{"operation",issue.operation}};
    if (!issue.file.isEmpty()) record["file"]=issue.file;
    m_validationTrace.append(record);
    if (!issue.correctable) { agentError("I couldn't safely apply this change.",code); return; }
    if (!sameRecoveryBase(id,state)) {
        agentError("The project changed while I was working. I stopped to preserve the newer work.","recovery_superseded"); return;
    }
    if (m_corrections>=2) { agentError("I couldn't complete this change.","recovery_exhausted"); return; }
    const auto remaining=m_recoveryBudgetMs-requestElapsedMs();
    if (remaining<=0) { agentError("I couldn't complete this change in time.","recovery_deadline"); return; }
    ++m_corrections;
    m_recoveryLimit.start(int(remaining));
    record["instruction"]=issue.hint;
    if (m_correctionNeedsVote) {
        record["requiresConflict"]=true;
        record["requiredAuthors"]=QJsonArray::fromStringList(m_requiredAuthors.values());
    }
    m_requestContext["editCorrection"]=record;
    m_activeRequest["recovering"]=true;
    state["activeRequest"]=m_activeRequest;
    if (m_corrections==1) {
        addMessage(state,state["agentName"].toString(),"The change couldn't be applied. I'm checking the code and trying again.","system");
        if (!persist(id,state)) { agentError("I couldn't save the request status.","recovery_storage"); return; }
    }
    m_expectedAgentRun=uid();
    auto &activity=m_activities[id]; activity["runId"]=m_expectedAgentRun;
    activityTiming("correctionStart",m_expectedAgentRun);
    advanceActivity(id,"correcting");
    // The previous process must finish emitting its signals before starting another.
    const auto run=m_expectedAgentRun;
    QTimer::singleShot(0,this,[this,id,run] {
        if (m_agentProject!=id || m_expectedAgentRun!=run) return;
        if (!sameRecoveryBase(id,m_workspace.load(id))) {
            agentError("The project changed while I was working. I stopped to preserve the newer work.","recovery_superseded"); return;
        }
        m_agent.ask(m_workspace.projectPath(id),m_requestContext,m_workspace.source(id),m_requestImage,run);
    });
}

void Session::agentError(const QString &message, const QString &code) {
    const auto id = m_agentProject;
    m_agentProject.clear();
    m_agentAuthor.clear();
    if (id.isEmpty()) { emit error(message); return; }
    auto state = m_workspace.load(id);
    if (m_activeRequest.contains("resolution") && state["proposal"].toObject()["id"] == m_activeRequest["resolution"]) {
        recordConflictOutcome(state, state["proposal"].toObject(), "The agreed request stopped before the app could be changed.");
        state["proposal"] = QJsonObject();
    }
    auto details=m_agent.diagnostics();
    const auto recovered=recoveryDetails(id,state,code.isEmpty() ? "interrupted" : code);
    if (!recovered.isEmpty()) details=recovered;
    if (!code.isEmpty()) { details["code"]=code; details["layer"]=code=="agent_response_invalid" ? "centaur.agent" : "centaur.coordinator"; }
    details["requestId"]=m_activities.value(id)["requestId"];
    const auto started=QDateTime::fromString(m_activities.value(id)["startedAt"].toString(),Qt::ISODateWithMs);
    if (recovered.isEmpty() && started.isValid()) details["requestElapsedMs"]=qMax<qint64>(0,started.msecsTo(QDateTime::currentDateTimeUtc()));
    const auto before=m_activitySources.value(id); const auto after=appDigest(id);
    const bool verified=!before.isEmpty() && !after.isEmpty();
    details["sourceComparisonAvailable"]=verified;
    if (verified) details["sourceUnchanged"]=before==after;
    if (m_corrections && state["proposal"].toObject().contains("recoveryBase") && state["proposal"].toObject()["epoch"].toInt()==m_agentEpoch) state["proposal"]=QJsonObject();
    state.remove("activeRequest");
    auto imported=state.value("import").toObject();
    if (!imported.isEmpty() && !imported["previewReady"].toBool()) { imported["status"]="awaitingAnswer"; state["import"]=imported; }
    addMessage(state, state["agentName"].toString(), message+(verified && before==after ? " Your saved app is unchanged." : ""), "system");
    attachDiagnostics(state,details);
    endActivity(id);
    persist(id, state);
    publish(id);
    QTimer::singleShot(0, this, &Session::nextRequest);
}

void Session::stopValidator() {
    if (m_validatingProposal.contains("controlledBase")) m_validator.closeWriteChannel();
    else m_validator.kill();
}

void Session::applyProposal(const QString &id, QJsonObject state) {
    const auto path = m_workspace.projectPath(id);
    const bool gtk = state["appFormat"] == "gtk4-v1";
    const auto candidate = path + (gtk ? "/.centaur/candidate.gtk.json" : "/.centaur/candidate.qml");
    QString error;
    if (!Workspace::writeFile(candidate, proposalSource(state["proposal"].toObject()).toUtf8(), &error)) {
        if (m_corrections && m_recoveryProject==id) {
            m_agentProject=id; agentError("I couldn't save the temporary copy for checking.","staging_unavailable");
        } else emit this->error(error);
        return;
    }
    m_validatingProject = id;
    m_validatingProposal=state["proposal"].toObject();
    m_validatingEpoch = state["epoch"].toInt();
    m_validatorExpired=false;
    auto env = QProcessEnvironment::systemEnvironment();
    if (!gtk) { env.insert("QT_QPA_PLATFORM", "offscreen"); env.insert("QT_QUICK_BACKEND", "software"); }
    m_validator.setProcessEnvironment(env);
    activityTiming("validationStart",m_activities.value(id)["runId"].toString());
    m_creationTrace.record(m_activities.value(id)["runId"].toString(),"final_validation_started");
    if (m_validatingProposal.contains("controlledBase"))
        m_validator.start(qEnvironmentVariable("CENTAUR_AGENT_DRAFT_CHECKER"),{candidate});
    else m_validator.start(runner(gtk), {"--check", candidate});
    advanceActivity(id,"validating");
    const auto proposalId=m_validatingProposal["id"];
    QTimer::singleShot(10000, &m_validator, [this, id, proposalId] {
        if (m_validatingProject == id && m_validatingProposal["id"] == proposalId && m_validator.state() != QProcess::NotRunning) {
            m_validatorExpired=true;
            stopValidator();
        }
    });
}

void Session::retryRequest(QJsonObject &state) {
    if (m_activeRequest.isEmpty() || m_activeRequest.contains("resolution") || m_activeRequest["controlledStarted"].toBool()) return;
    auto request=m_activeRequest;
    if (state["id"]==m_recoveryProject && m_requestClock.isValid()) request["priorExecutionMs"]=requestElapsedMs();
    auto queue = state["agentQueue"].toArray(); queue.prepend(request); state["agentQueue"] = queue;
}

QByteArray Session::appDigest(const QString &id) const {
    const auto state=m_workspace.load(id);
    if (state.isEmpty()) return {};
    QFile file(m_workspace.projectPath(id)+"/"+Workspace::sourceName(state));
    if (!file.exists()) return QByteArray("absent");
    if (!file.open(QIODevice::ReadOnly)) return {};
    const auto bytes=file.readAll();
    if (file.error()!=QFile::NoError) return {};
    return QCryptographicHash::hash(bytes,QCryptographicHash::Sha256);
}

void Session::beginActivity(const QString &id,const QJsonObject &request) {
    auto activity=m_activities.value(id);
    if (activity.isEmpty() || (request["continuationOf"]!=activity["requestId"] && request["id"]!=activity["requestId"])) {
        const auto messages=m_workspace.load(id)["messages"].toArray();
        activity=QJsonObject{{"requestId",request["id"]},{"startedAt",Workspace::now()},
            {"afterMessage",messages.isEmpty() ? QJsonValue("") : messages.last().toObject()["id"]}};
        m_activitySources[id]=appDigest(id);
    }
    m_expectedAgentRun=uid(); activity["runId"]=m_expectedAgentRun;
    activity["phase"]="starting"; activity["updatedAt"]=Workspace::now(); activity.remove("diagnostics");
    m_activities[id]=activity;
}

void Session::advanceActivity(const QString &id,const QString &phase,const QJsonObject &details) {
    if (!m_activities.contains(id)) return;
    auto activity=m_activities.value(id);
    activity["phase"]=phase; activity["updatedAt"]=Workspace::now();
    if (!details.isEmpty()) activity["diagnostics"]=details;
    m_activities[id]=activity;
    publish(id);
}

void Session::endActivity(const QString &id) {
    if (id==m_recoveryProject) {
        m_recoveryLimit.stop(); m_recoveryProject.clear(); m_requestContext={};
        m_requestImage.clear(); m_validationTrace={}; m_corrections=0;
    }
    if (m_inspectionProject==id) {
        m_inspectionClient.clear(); m_inspectionModel.clear(); m_inspectionProject.clear(); m_inspectionMessage.clear();
    }
    m_activities.remove(id); m_activitySources.remove(id);
}

void Session::settleActivity(const QString &id) {
    if (!m_activities.contains(id) || m_imports.contains(id) || m_validatingProject==id || m_agentProject==id) return;
    const QJsonValue requestId=m_activities.value(id).value("requestId");
    for (const auto &value:m_workspace.load(id)["agentQueue"].toArray())
        if (value.toObject()["continuationOf"]==requestId) return;
    endActivity(id); publish(id);
}

// 4df7f20 saved inferred references in the queue without identifying the
// requesting message. Rebind only against history present at that turn.
static void recoverQueuedReferences(QJsonObject &request, const QJsonObject &state) {
    if (request.contains("messageId") || request["attachments"].toArray().isEmpty()) return;
    const auto history = state["messages"].toArray();
    const auto origin = request["referenceMessage"].toString();
    qsizetype match = -1;
    bool foundOrigin = false;
    for (qsizetype i = 0; i < history.size(); ++i) {
        const auto row = history.at(i).toObject();
        if (row["id"] == origin) foundOrigin = true;
        if (!foundOrigin || row["kind"] != "human" || row["author"] != request["author"] ||
            row["text"] != request["text"] || row["participant"] != request["participant"]) continue;
        if (match >= 0) { match = -1; break; }
        match = i;
    }
    if (match < 0) {
        // A trimmed or ambiguous history cannot establish which file the user
        // requested. Never fetch an unrelated file on a resumed request.
        request["attachments"] = QJsonArray();
        request["referenceNote"] = "The originating message for this queued request could not be identified. If the task requires an attachment, ask the collaborator to attach it again.";
        request.remove("referenceMessage");
        request.remove("referenceAuthor");
        return;
    }
    const auto context = Attachments::agentContext(history, match, state["agentName"].toString("centaur"));
    for (auto it = context.begin(); it != context.end(); ++it) request[it.key()] = it.value();
    request["messageId"] = history.at(match).toObject()["id"];
}

void Session::nextRequest() {
    if (!m_host || m_updateStopping || !m_updateToken.isEmpty() || !m_agentProject.isEmpty() || m_agent.busy() || !m_validatingProject.isEmpty() || m_validator.state() != QProcess::NotRunning) return;
    for (const auto &project : m_workspace.projects()) {
        const auto id = project.toMap()["id"].toString();
        auto state = m_workspace.load(id); auto queue = state["agentQueue"].toArray();
        if (m_imports.contains(id)) continue;
        const auto proposal = state["proposal"].toObject();
        if (isConflict(state)) {
            if (!proposal["resolving"].toBool()) continue;
            if (proposal["selected"] == "compromise") {
                m_activeRequest = {};
                applyProposal(id, state);
                publish(id);
                return;
            }
            m_activeRequest = proposal["choices"].toObject().value(proposal["selected"].toString()).toObject();
            m_activeRequest["resolution"] = proposal["id"];
        } else {
            if (queue.isEmpty()) continue;
            m_activeRequest = queue.first().toObject(); queue.removeFirst(); state["agentQueue"] = queue;
        }
        recoverQueuedReferences(m_activeRequest, state);
        state["activeRequest"] = m_activeRequest;
        if (!persist(id, state)) return;
        m_agentProject = id; m_agentAuthor = m_activeRequest["author"].toString(); m_agentEpoch = state["epoch"].toInt();
        beginActivity(id,m_activeRequest);
        if (state["creationPending"].toBool() && state["appFormat"]=="gtk4-v1")
            m_creationTrace.begin(m_workspace.root(),m_expectedAgentRun);
        activityTiming("contextStart",m_expectedAgentRun);
        auto request = state; request.remove("networkAcks"); request.remove("agentQueue"); request.remove("activeRequest");
        request.remove("directions");
        request.remove("inspectionModel");
        if (m_activeRequest["privateInspection"].toBool()) {
            if (!m_inspectionClient || m_inspectionProject!=id || m_inspectionMessage!=m_activeRequest["messageId"].toString()) {
                agentError("Private inspection permission expired. Submit a fresh request.", "inspection_expired"); return;
            }
            request["inspectionModel"]=m_inspectionModel;
        }
        m_runDirections = activeDirections(state, m_activeRequest, m_network->sharing(id));
        request["activeDirections"] = m_runDirections;
        if (m_activeRequest["arbitrationCorrection"].toBool())
            request["arbitrationCorrection"] = "Your previous compromise referred to a person without a current direction. Discard it. Prepare the original request from the current saved app, using only activeDirections for arbitration.";
        if (m_activeRequest.contains("resolution")) {
            request["approvedResolution"] = m_activeRequest["text"];
            request.remove("proposal");
        }
        request["logicalRequestId"]=m_activities.value(id).value("requestId");
        request.remove("importLocal");
        if (!state.value("import").toObject().isEmpty()) request["sourceInspection"] = state.value("importLocal").toObject()["context"];
        if (!state.value("import").toObject().isEmpty()) request["adaptationInspection"] = state.value("importLocal").toObject()["adaptation"];
        if (!state.value("import").toObject().isEmpty()) {
            const auto local=state["importLocal"].toObject(); auto diagnostics=local["diagnostics"].toObject();
            const auto failure=diagnostics["failure"].toObject();
            diagnostics["sourceAvailable"]=local["sourceAvailable"].toBool();
            diagnostics["capabilities"]=QJsonObject{{"terminal",false},{"inspection",true},
                {"isolatedDiagnostics",!qEnvironmentVariable("CENTAUR_IMPORT_SANDBOX").isEmpty() && !local["isolationUnavailable"].toBool()},
                {"retryAcquire",state["import"].toObject()["sourceType"]=="github" && !local["sourceAvailable"].toBool() && failure["retryable"].toBool()
                    && local["networkRemaining"].toInt()>0 && local["automaticRetries"].toInt()<1
                    && !state["import"].toObject()["previewReady"].toBool()}};
            request["importDiagnostics"]=diagnostics;
        }
        request["requestAuthor"] = m_agentAuthor; request["requestText"] = m_activeRequest["text"];
        request["requestComment"] = m_activeRequest["comment"];
        request["visualReferences"] = m_activeRequest["attachments"];
        request["referenceMessage"] = m_activeRequest["referenceMessage"];
        request["referenceAuthor"] = m_activeRequest["referenceAuthor"];
        if (m_activeRequest.contains("referenceNote")) request["referenceNote"] = m_activeRequest["referenceNote"];
        request["appHistory"] = !state.value("import").toObject().isEmpty() && !state.value("import").toObject()["previewReady"].toBool() ? QJsonArray() : m_workspace.history(id);
        const auto image = m_activeRequest["imageRevision"] == state["revision"] ? m_activeRequest["image"].toString() : QString();
        const bool pendingImport=!state.value("import").toObject().isEmpty() && !state.value("import").toObject()["previewReady"].toBool();
        // Select through OMP's supported --model option. Centaur's choice is
        // persisted in its own preferences; OMP credentials/config stay owned
        // by OMP. Read per request so an already-running host sees UI changes.
        const QSettings preferences(m_workspace.root() + "/preferences.ini", QSettings::IniFormat);
        m_agent.setModel(preferences.value("agent/model").toString());
        const QString source=pendingImport ? QString() : m_workspace.source(id);
        const bool newDraft=qEnvironmentVariableIntValue("CENTAUR_LIVE_DRAFT_CANVAS")==1 &&
            state["creationPending"].toBool() && source.isEmpty() && state["appFormat"]=="gtk4-v1";
        if (newDraft) {
            m_requestRevision=state["revision"].toInt();
            m_requestDigest=appDigest(id); // Missing file and an existing empty file are distinct bases.
        }
        if (!source.isEmpty() && state["appFormat"]=="gtk4-v1" && !state["creationPending"].toBool()) {
            m_requestClock.start(); m_requiredAuthors.clear(); m_correctionNeedsVote=false; m_recoveryProject=id; m_corrections=0; m_validationTrace={};
            m_requestContext=request; m_requestImage=image; m_requestRevision=state["revision"].toInt();
            m_requestDigest=QCryptographicHash::hash(source.toUtf8(),QCryptographicHash::Sha256);
        }
        activityTiming("contextReady",m_expectedAgentRun);
        m_agent.ask(m_workspace.projectPath(id),request,source,image,m_expectedAgentRun);
        publish(id); return;
    }
}
