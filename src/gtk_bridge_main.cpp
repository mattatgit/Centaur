// Temporary non-visual bridge: retain the existing coordinator/network/OMP
// implementation while the frontend and generated apps move to GTK4.
#include "controller.h"
#include "runtimeidentity.h"
#include "attachments.h"
#include "activitytiming.h"
#include <QCoreApplication>
#include <QCommandLineParser>
#include <QSocketNotifier>
#include <QJsonDocument>
#include <QJsonArray>
#include <QDir>
#include <unistd.h>

static void output(const QJsonObject &value) {
    const auto bytes = QJsonDocument(value).toJson(QJsonDocument::Compact) + '\n';
    const char *data = bytes.constData();
    qint64 remaining = bytes.size();
    while (remaining > 0) { const auto n = ::write(1, data, remaining); if (n <= 0) return; data += n; remaining -= n; }
}

// Use the real local session connection and Host discovery. Do not create a
// Controller, connect as a Guest, print snapshots or invoke a provider.
static int preflight(QCoreApplication &app, const QString &root) {
    if (qEnvironmentVariableIntValue("CENTAUR_REQUIRE_RUNTIME_MATCH") != 1) return 2;
    Session session(root);
    QJsonObject result{{"bridgeExe",RuntimeIdentity::image()},{"bridgePid",app.applicationPid()}};
    auto finish = [&](bool ready, const QString &message) {
        result["ready"] = ready;
        result["message"] = message;
        output(result);
        app.exit(ready ? 0 : 3);
    };
    QObject::connect(&session, &Session::error, &app, [&](const QString &message) { finish(false,message); });
    QObject::connect(&session, &Session::snapshot, &app, [&](const QJsonObject &event) {
        if (event["type"] == "snapshot" && !result.contains("host")) {
            result["host"] = event["localHostIdentity"];
            const auto discovered = event["localAgentRuntime"].toObject();
            QJsonObject omp;
            for (const auto *key : {"source","executable","version","status"}) omp[key] = discovered[key];
            result["omp"] = omp;
            session.send({{"type","probeCreationJournal"}});
        } else if (event["type"] == "journalProbe") {
            result["timingDirectory"] = event["directory"]; result["journalWritable"] = event["writable"];
            const auto host = result["host"].toObject();
            const auto mode = host["toolMode"].toString();
            const bool tools = mode.isEmpty() || mode=="draft" || mode=="hybrid" || mode=="iterative";
            const auto omp = result["omp"].toObject();
            if (event["writable"] != true) finish(false,"The Host could not write its creation timing journal.");
            else if (!tools) finish(false,"The Host's tool mode does not allow controlled creation.");
            else if (omp["status"] != "ready" || omp["version"] != "19.3.0")
                finish(false,"Controlled creation needs OMP 19.3.0. Check the Host discovery result.");
            else finish(true,"Component identities, creation prerequisites and journal write verified.");
        }
    });
    QTimer::singleShot(20000,&app,[&] { finish(false,"Timed out waiting for the Host preflight."); });
    QTimer::singleShot(0,&app,[&] { session.start(true); });
    return app.exec();
}

int main(int argc, char **argv) {
    QCoreApplication app(argc, argv);
    qputenv("CENTAUR_GTK_CLIENT", "1");
    app.setApplicationName("centaur-gtk4-bridge");
    Q_INIT_RESOURCE(starter);
    QCommandLineParser parser; parser.addHelpOption();
    parser.addOption({"runtime-preflight","Check the experimental local runtime without a provider call"});
    parser.addOption({"data-dir", "Project data directory", "path"}); parser.addOption({"draft-dir", "Private composer staging directory", "path"}); parser.process(app);
    if (parser.value("data-dir").isEmpty()) return 2;
    if (parser.isSet("runtime-preflight"))
        return preflight(app,QDir(parser.value("data-dir")).absolutePath());
    Controller controller(QDir(parser.value("data-dir")).absolutePath());
    auto snapshot = [&] {
        const auto state = QJsonObject::fromVariantMap(controller.project());
        const auto path = controller.dataRoot() + (controller.remoteProject() ? "/shared/" : "/projects/") + controller.projectId();
        QJsonArray projects;
        for (const auto &entry : controller.projects()) {
            auto project = QJsonObject::fromVariantMap(entry.toMap());
            const auto collaborators = controller.projectCollaborators(project["id"].toString());
            if (!collaborators.isEmpty()) project["collaborators"] = collaborators;
            if (controller.hostsShare(project["id"].toString())) project["hostingShare"] = true;
            projects.append(project);
        }
        output({{"type", "snapshot"}, {"projects", projects},
            {"apps", controller.applicationOffers()}, {"project", state}, {"author", controller.author()}, {"remote", controller.remoteProject()},
            {"collaborationRole", controller.collaborationRole()}, {"endedShares", controller.endedShares()},
            {"participantId", controller.participantId()}, {"ownMemberships", controller.ownMemberships()}, {"drawingColor", controller.drawingColor()},
            {"connected", controller.canContribute()}, {"status", controller.connectionStatus()}, {"peerConnection",controller.peerConnection()},
            {"busy", controller.agentBusy()}, {"agentAvailable", controller.agentAvailable()},
            {"updateBlocked", controller.updateBlocked()}, {"updateHeld", controller.updateHeld()},
            {"snapshotReady", controller.snapshotReady()},
            {"agentModel", controller.agentModel()}, {"agentExecutable", controller.agentExecutable()}, {"localAgentRuntime", controller.localAgentRuntime()},
            {"selectedModel", controller.selectedModel()},
            {"preferencesSaved", controller.preferencesSaved()},
            {"importSource",controller.importSource()},
            {"invitation", controller.invitationCode()}, {"inviting", controller.inviting()}, {"localAddress", controller.localAddress()},
            {"joinStatus", controller.joinStatus()}, {"joining", controller.joining()},
            {"sourcePath", state.isEmpty() ? QString() : path + "/" + Workspace::sourceName(state)},
            {"grid", QJsonObject{{"enabled", controller.gridEnabled()}, {"size", controller.gridSize()}, {"opacity", controller.gridOpacity()}, {"color", controller.gridColor().name()}}}});
    };
    QObject::connect(&controller, &Controller::changed, &app, snapshot);
    QObject::connect(&controller, &Controller::preferencesChanged, &app, snapshot);
    QObject::connect(&controller, &Controller::localCanvasEvent, &app, output);
    QString reportedJoinError;
    QObject::connect(&controller, &Controller::error, &app, [&](const QString &error) {
        if (!reportedJoinError.isEmpty() && reportedJoinError == error) { reportedJoinError.clear(); return; }
        output({{"type", "error"}, {"message", error}});
    });
    QObject::connect(&controller, &Controller::joined, &app, [] { output({{"type","joined"}}); });
    QObject::connect(&controller, &Controller::joinFailed, &app, [&](const QString &code, const QString &message) {
        reportedJoinError = message;
        output({{"type","joinFailed"}, {"code",code}, {"message",message}});
    });
    const auto rejectAnnotation = [](const QString &id, const QString &message) {
        output({{"type", "annotationRejected"}, {"annotationId", id}, {"message", message}});
    };
    QObject::connect(&controller, &Controller::annotationRejected, &app, rejectAnnotation);
    QByteArray buffer;
    QSocketNotifier input(0, QSocketNotifier::Read);
    QObject::connect(&input, &QSocketNotifier::activated, &app, [&] {
        char bytes[65536]; const auto count = ::read(0, bytes, sizeof bytes);
        if (count <= 0) { app.quit(); return; }
        buffer.append(bytes, count);
        if (buffer.size() > 1024*1024) { app.quit(); return; }
        while (buffer.contains('\n')) {
            const auto end = buffer.indexOf('\n');
            const auto command = QJsonDocument::fromJson(buffer.left(end)).object(); buffer.remove(0, end+1);
            const auto type = command["type"].toString();
            const auto id = command["projectId"].toString();
            bool settingsValid = true;
            if (type == "create") controller.createGtkProject(command["name"].toString(), command["description"].toString(), command["generate"].toBool());
            else if (type == "importProject") controller.importGtkProject(command);
            else if (type == "retryImport" || type == "runImport") controller.importAction(type,command["source"].toObject());
            else if (type == "open") controller.openProject(id);
            else if (type == "watchDraftCanvas") controller.watchDraftCanvas(id,command["subscription"].toString());
            else if (type == "close") controller.closeProject();
            else if (type == "author") controller.setAuthor(command["name"].toString());
            else if (type == "agentDefaults") settingsValid = command["model"].isString() && controller.setSelectedModel(command["model"].toString());
            else if (type == "message") {
                activityTiming("bridgeReceived",command["clientId"].toString());
                QJsonArray attachments;
                QString reason;
                const auto path = controller.dataRoot() + (controller.remoteProject() ? "/shared/" : "/projects/") + controller.projectId();
                if (command.contains("attachments") && (id.isEmpty() || id != controller.projectId() ||
                    !Attachments::prepare(path, command["attachments"], attachments, reason, nullptr, nullptr, parser.value("draft-dir")))) {
                    output({{"type","error"}, {"message",reason.isEmpty() ? QString("The active project changed. Your draft was kept.") : reason}});
                } else if (command.contains("inspectionModel") && (id != controller.projectId() || controller.remoteProject() ||
                           command["inspectionModel"].toString().isEmpty())) {
                    output({{"type","error"},{"message","Private draft inspection requires the active local Host project and a selected model."}});
                } else if (controller.sendMessage(command["text"].toString(), command["image"].toString(),
                               command["imageRevision"].toInt(), command["comment"].toObject(), attachments, command["clientId"].toString(), command["inspectionModel"].toString())) {
                    activityTiming("bridgeDispatched",command["clientId"].toString());
                    output({{"type","sent"}, {"text",command["text"]}});
                }
            }
            else if (type == "deploy" || type == "stopDeploy" || type == "deployOutcome" || type == "getRelease") {
                if (!controller.deploymentAction(id,command)) output({{"type","error"},{"message","This deployment action is currently unavailable."}});
            }
            else if (type == "rename") controller.renameProject(id, command["name"].toString());
            else if (type == "delete") controller.deleteProject(id);
            else if (type == "archive") controller.archiveProject(id);
            else if (type == "invite") controller.invitePeople(command["address"].toString("iroh"));
            else if (type == "stopSharing") controller.stopSharingProject(id);
            else if (type == "resolveEndedShare") controller.resolveEndedShare(id, command["retain"].toBool());
            else if (type == "join") controller.joinProject(command["code"].toString(), command["name"].toString());
            else if (type == "cancelJoin") controller.cancelJoin();
            else if (type == "leave") controller.leaveProject(id);
            else if (type == "accept" || type == "rejectProposal") {
                if (command.contains("proposalId")) controller.voteOnProposal(command["proposalId"].toString(), command["choice"].toString(), type == "rejectProposal");
                else if (type == "accept") controller.acceptProposal();
            }
            else if (type == "refreshAvatar") controller.refreshAvatar();
            else if (type == "refreshAgentRuntime") controller.refreshAgentRuntime();
            else if (type == "refreshDisplayModel") controller.refreshDisplayModel(command["runtimeModel"].toString());
            else if (type == "cancel" && (id.isEmpty() || id == controller.projectId()))
                controller.cancelAgent(command["requestId"].toString());
            else if (type == "annotation") {
                const auto annotation = command["annotation"].toObject();
                if (!controller.submitAnnotation(annotation, command["baseRevision"].toInt()))
                    rejectAnnotation(annotation["id"].toString(), "Could not save the drawing. Please try again.");
            }
            else if (type == "undo") controller.undoAnnotation();
            else if (type == "grid") { controller.setGridEnabled(command["enabled"].toBool()); controller.setGridSize(command["size"].toInt(8)); controller.setGridOpacity(command["opacity"].toInt(50)); if (command.contains("color")) controller.setGridColor(QColor(command["color"].toString())); }
            else if (type == "snapshot") snapshot();
            else output({{"type", "error"}, {"message", "Unknown frontend command."}});
            if ((type == "author" || type == "agentDefaults" || type == "grid") && command.contains("requestId"))
                output({{"type", "settingsSaved"}, {"requestId", command["requestId"]}, {"success", settingsValid && controller.preferencesSaved()}});
        }
    });
    controller.start(true);
    return app.exec();
}
