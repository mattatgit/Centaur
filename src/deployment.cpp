#include "session.h"
#include "deploysystem.h"
#include <QCryptographicHash>
#include <QDateTime>
#include <QFile>
#include <QJsonDocument>
#include <QPointer>
#include <QRegularExpression>
#include <QUuid>

namespace {
bool projectMember(const QString &member, const QJsonObject &sharing) {
    if (member == "host") return true;
    for (const auto &person : sharing["participants"].toArray())
        if (person.toObject()["id"] == member) return true;
    return false;
}

bool deployTarget(const QString &member, const QJsonObject &sharing) {
    if (member == "host") return !DeploySystem::local().isEmpty();
    for (const auto &value : sharing["participants"].toArray()) {
        const auto person = value.toObject();
        if (person["id"] == member) return !DeploySystem::canonical(person["system"].toString()).isEmpty();
    }
    return false;
}

void archiveJob(QJsonObject &state) {
    const auto job = state["deployJob"].toObject();
    if (job.isEmpty()) return;
    auto history = state["deployJobs"].toObject();
    history[job["id"].toString()] = job;
    state["deployJobs"] = history;
}
}

void Session::deployCommand(QJsonObject state, const QJsonObject &command, const QString &member, QIODevice *sender) {
    const auto id = state["id"].toString(), type = command["type"].toString();
    auto job = state["deployJob"].toObject();
    auto fail = [&](const QString &message) { reply(sender, {{"type","error"},{"message",message}}); };
    auto save = [&] { state["deployJob"] = job; if (!persist(id,state)) return false; publish(id); return true; };
    if (type == "deployOutcome") {
        const auto hash = command["digest"].toString(), outcome = command["outcome"].toString();
        auto releases = state["releases"].toObject();
        auto offer = releases[hash].toObject();
        if (!offer["targets"].toArray().contains(member) ||
            !QStringList{"deferred","installing","installed","failed","uninstalled","cancelled"}.contains(outcome)) {
            fail("This installation report does not match an offer to this computer."); return;
        }
        auto outcomes = offer["outcomes"].toObject();
        outcomes[member] = outcome; offer["outcomes"] = outcomes; releases[hash] = offer;
        state["releases"] = releases; save(); return;
    }
    const auto request = command["job"].toString();
    if (QUuid(request).isNull()) { fail("Invalid deployment request."); return; }
    if (type == "stopDeploy") {
        if (job["id"] != request || !job["active"].toBool()) return;
        if (member != "host" && member != job["origin"].toString()) { fail("Only the requester or Host can stop this deployment."); return; }
        job["active"] = false; job["phase"] = "cancelled";
        if (save() && m_deployments.contains(id)) m_deployments[id]->terminate();
        return;
    }
    const auto revision = command["baseRevision"].toInt(-1);
    const auto sharing = m_network->sharing(id);
    const bool approve = command["approve"].toBool();
    if (approve && (member != "host" || job["id"] != request || job["phase"] != "approval")) {
        fail("This deployment is no longer awaiting Host approval."); return;
    }
    if (state["archived"].toBool() || state["appFormat"] != "gtk4-v1" || !projectMember(member,sharing) ||
        (!approve && revision != state["revision"].toInt()) || !m_updateToken.isEmpty()) {
        fail("Reopen Deploy on the current saved application."); return;
    }
    if (m_deployments.contains(id) || (job["active"].toBool() && !approve)) {
        if (job["id"] != request) fail("A deployment is already in progress.");
        return;
    }
    if (state["deployJobs"].toObject().contains(request) || (job["id"] == request && !approve)) return;
    QString error;
    if (!approve) {
        const auto targets = command["targets"].toArray();
        const auto name = command["name"].toString().trimmed();
        const auto icon = command["icon"].toString();
        const auto instructions = command["instructions"].toString().trimmed();
        if (name.isEmpty() || name.size()>100 || name.contains(QRegularExpression("[\\x00-\\x1f\\x7f]")) ||
            targets.isEmpty() || targets.size()>64 || icon.size()>430000 || instructions.size()>2000) {
            fail("Check the application name, icon, instructions and selected computers."); return;
        }
        QSet<QString> seen;
        for (const auto &target : targets) {
            if (!target.isString() || seen.contains(target.toString()) || !deployTarget(target.toString(),sharing)) {
                fail("A selected computer is no longer an eligible deployment target. Check the project participants and their systems."); return;
            }
            seen.insert(target.toString());
        }
        const auto checkpoints = m_workspace.history(id,&error);
        if (checkpoints.isEmpty()) { fail("Deploy requires a saved application checkpoint."); return; }
        const auto checkpoint = checkpoints.first().toObject()["checkpoint"].toString();
        auto settings = state["deploySettings"].toObject();
        if (command.contains("icon")) settings["icon"] = icon;
        settings["origin"] = member; settings["name"] = name; settings["instructions"] = instructions; settings["targets"] = targets;
        const auto releases = state["releases"].toObject();
        int nextVersion = 1;
        for (const auto &offer : releases) nextVersion = qMax(nextVersion,offer.toObject()["version"].toInt()+1);
        archiveJob(state);
        job = {{"id",request},{"startedAt",Workspace::now()},{"origin",member},{"project",id},{"active",true},{"revision",checkpoint},
               {"version",nextVersion},{"name",name},{"targets",targets},{"phase",member=="host" ? "preparing" : "approval"}};
        state["deploySettings"] = settings;
        addMessage(state,"Deploy","Deployment requested.","deploy",{}, {}, {}, {},request);
        if (!save() || member != "host") return;
    }
    for (const auto &target : job["targets"].toArray()) {
        if (!deployTarget(target.toString(),sharing) || !projectMember(job["origin"].toString(),sharing)) {
            job["active"]=false; job["phase"]="failed"; job["error"]="The project participants or their systems changed. Choose the targets again.";
            save(); return;
        }
    }
    const auto source = m_workspace.sourceAt(id,job["revision"].toString(),&error);
    const auto broker = qEnvironmentVariable("CENTAUR_DEPLOY_BROKER");
    if (source.isEmpty() || broker.isEmpty() || !m_network->ensurePublisher(&error)) {
        job["active"]=false; job["phase"]="failed"; job["error"]="The saved application or deployment runtime is unavailable.";
        save(); return;
    }
    job["phase"]="preparing";
    if (!save()) return;
    auto *worker = new QProcess(this);
    m_deployments[id] = worker;
    auto result = std::make_shared<QJsonObject>();
    auto consume = [this,worker,result,id,request] {
        while (worker->canReadLine()) {
            const auto line = QJsonDocument::fromJson(worker->readLine()).object();
            if (line.contains("offer") || line.contains("error")) { *result = line; continue; }
            const auto phase = line["phase"].toString();
            if (phase!="provisioning" && phase!="validating" && phase!="packaging") continue;
            auto state = m_workspace.load(id), job=state["deployJob"].toObject();
            if (job["id"]!=request || !job["active"].toBool()) continue;
            job["phase"]=phase; state["deployJob"]=job;
            if (persist(id,state)) publish(id);
        }
    };
    connect(worker,&QProcess::readyReadStandardOutput,this,consume);
    auto finish = [this,worker,result,consume,id,request](bool success) {
        if (m_deployments.value(id)!=worker) return;
        consume(); m_deployments.remove(id); worker->deleteLater();
        auto state=m_workspace.load(id), job=state["deployJob"].toObject();
        if (job["id"]!=request || !job["active"].toBool()) { publish(id); return; }
        auto offer=(*result)["offer"].toObject();
        const auto sharing=m_network->sharing(id);
        for (const auto &target : job["targets"].toArray()) success &= deployTarget(target.toString(),sharing);
        success &= projectMember(job["origin"].toString(),sharing);
        success &= offer["project"]==id && offer["revision"]==job["revision"] && offer["version"]==job["version"]
            && QRegularExpression("^[a-f0-9]{64}$").match(offer["digest"].toString()).hasMatch();
        job["active"]=false;
        if (success) {
            auto releases=state["releases"].toObject();
            QJsonObject outcomes;
            for (const auto &target : job["targets"].toArray()) outcomes[target.toString()]="available";
            const auto repository=state["import"].toObject()["repository"].toString();
            if (QRegularExpression("^https://github\\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$").match(repository).hasMatch())
                offer["repo"]=repository;
            offer["outcomes"]=outcomes; offer["job"]=request; offer["origin"]=job["origin"];
            releases[offer["digest"].toString()]=offer; state["releases"]=releases;
            job["digest"]=offer["digest"]; job["phase"]="available";
        } else {
            job["phase"]="failed";
            job["error"]=result->value("error").toString("Deployment failed. Check the runtime and project membership, then retry.");
        }
        state["deployJob"]=job;
        if (persist(id,state)) publish(id);
    };
    connect(worker,&QProcess::finished,this,[finish](int code,QProcess::ExitStatus status){finish(status==QProcess::NormalExit && code==0);});
    connect(worker,&QProcess::errorOccurred,this,[finish](QProcess::ProcessError e){if(e==QProcess::FailedToStart) finish(false);});
    worker->start(broker,{"prepare",m_workspace.root(),id});
    worker->write(QJsonDocument(QJsonObject{{"source",source},{"job",request}}).toJson(QJsonDocument::Compact));
    worker->closeWriteChannel();
    QTimer::singleShot(240000,worker,[worker]{if(worker->state()!=QProcess::NotRunning) worker->kill();});
}
