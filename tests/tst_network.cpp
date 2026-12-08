#include "ompfixture.h"
#include <QUuid>
#include "controller.h"
#include "attachments.h"
#include <QBuffer>
#include <QImage>
#include <QCryptographicHash>
#include "collaboration.h"
#include <QtTest>
#include <QTemporaryDir>
#include <QJsonDocument>
#include <QFile>
#include <QDir>
#include <QStandardPaths>
#include <QScopeGuard>
#include <QSslSocket>
#include <QTcpServer>
#include <memory>

static QJsonObject objectFile(const QString &path) {
    QFile file(path); if (!file.open(QIODevice::ReadOnly)) return {};
    return QJsonDocument::fromJson(file.readAll()).object();
}
static bool fakeAgent(const QString &path, const QJsonObject &reply) {
    const auto script = "#!" + QStandardPaths::findExecutable("sh").toUtf8() + ompVersionCheck + "\ncat >/dev/null\nsleep 0.2\ncat <<'CENTAUR_REPLY'\n"
        + QJsonDocument(reply).toJson(QJsonDocument::Compact) + "\nCENTAUR_REPLY\n";
    return Workspace::writeFile(path, script) && QFile::setPermissions(path, QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner);
}
struct AgentEnv {
    QByteArray previous = qgetenv("CENTAUR_AGENT");
    bool existed = qEnvironmentVariableIsSet("CENTAUR_AGENT");
    explicit AgentEnv(const QString &path) { qputenv("CENTAUR_AGENT", path.toUtf8()); }
    ~AgentEnv() { if (existed) qputenv("CENTAUR_AGENT", previous); else qunsetenv("CENTAUR_AGENT"); }
};
struct Probe {
    QSslSocket socket;
    QByteArray buffer;
    QList<QJsonObject> messages;
    Probe(const QJsonObject &connection, const QString &system = {}) {
        socket.setPeerVerifyMode(QSslSocket::VerifyNone);
        QObject::connect(&socket, &QSslSocket::encrypted, &socket, [this, connection, system] {
            QJsonObject hello{{"type", "hello"}, {"version", 1}, {"project", connection["project"]}, {"memberToken", connection["memberToken"]}};
            if (!system.isEmpty()) hello["system"] = system;
            send(hello);
        });
        QObject::connect(&socket, &QSslSocket::readyRead, &socket, [this] {
            buffer += socket.readAll();
            while (buffer.contains('\n')) { const auto n = buffer.indexOf('\n'); messages.append(QJsonDocument::fromJson(buffer.left(n)).object()); buffer.remove(0, n + 1); }
        });
        socket.connectToHostEncrypted(connection["host"].toString(), quint16(connection["port"].toInt()));
    }
    ~Probe() { QObject::disconnect(&socket, nullptr, &socket, nullptr); socket.abort(); }
    void send(const QJsonObject &data) { socket.write(QJsonDocument(data).toJson(QJsonDocument::Compact) + '\n'); }
    bool has(const QString &type) const { for (const auto &m : messages) if (m["type"] == type) return true; return false; }
};
class NetworkTests : public QObject {
    Q_OBJECT
private slots:
    void deploySystemsTravelInTheAuthenticatedRoster() {
        QTemporaryDir hostRoot, guestRoot;
        Controller host(hostRoot.path());
        host.start(); host.setAuthor("Host"); host.createProject("Deployment targets", "");
        host.invitePeople("127.0.0.1");
        auto connection = SharedProject::parseInvitation(host.invitationCode(), nullptr);
        connection["name"] = "Guest";
        QString localSystem;
#if defined(Q_OS_LINUX) && defined(Q_PROCESSOR_ARM_64)
        localSystem = "aarch64-linux";
#elif defined(Q_OS_LINUX) && defined(Q_PROCESSOR_X86_64)
        localSystem = "x86_64-linux";
#endif
        {
            SharedProject guest(guestRoot.path(), connection);
            QVERIFY(guest.save()); guest.start();
            QTRY_COMPARE(guest.state()["sharing"].toObject()["participants"].toArray().size(), 2);
            const auto people = guest.state()["sharing"].toObject()["participants"].toArray();
            QCOMPARE(people.first().toObject()["id"].toString(), QString("host"));
            for (const auto &person : people) QCOMPARE(person.toObject()["system"].toString(), localSystem);
            connection = objectFile(guest.path() + "/connection.json");
        }
        // One existing membership reconnects with a legacy spelling, an unknown
        // platform, a supported system and finally a client with no system field.
        const QList<QPair<QString,QString>> advertisements{
            {"arm64-linux","aarch64-linux"}, {"x86_64-darwin",""}, {"x86_64-linux","x86_64-linux"}, {"",""}};
        for (const auto &systems : advertisements) {
            Probe peer(connection, systems.first);
            QTRY_VERIFY(peer.has("project"));
            for (const auto &packet : std::as_const(peer.messages)) {
                if (packet["type"] != "project") continue;
                const auto people = packet["state"].toObject()["sharing"].toObject()["participants"].toArray();
                QCOMPARE(people.size(), 2);
                QCOMPARE(people.last().toObject()["system"].toString(), systems.second);
            }
        }
    }
    void agentRuntimeDetailsStayOnTheLocalDevice() {
        QTemporaryDir hostRoot, guestRoot;
        const auto path = hostRoot.filePath("private-runtime-location");
        QVERIFY(fakeAgent(path, {{"kind","question"},{"message","test"}}));
        AgentEnv explicitRuntime(path);
        Controller host(hostRoot.path());
        host.start(); host.createProject("Shared", ""); host.invitePeople("127.0.0.1");
        QCOMPARE(host.localAgentRuntime()["executable"].toString(), path);
        auto connection = SharedProject::parseInvitation(host.invitationCode(), nullptr);
        connection["name"] = "Guest";
        {
            SharedProject guest(guestRoot.path(), connection);
            QVERIFY(guest.save()); guest.start();
            QTRY_VERIFY(guest.connected());
            connection = objectFile(guest.path() + "/connection.json");
        }
        Probe peer(connection);
        QTRY_VERIFY(peer.has("project"));
        for (const auto &packet : std::as_const(peer.messages)) {
            if (packet["type"] != "project") continue;
            QVERIFY(packet["agentAvailable"].toBool());
            const auto wire = QJsonDocument(packet).toJson();
            QVERIFY(!wire.contains("localAgentRuntime"));
            QVERIFY(!wire.contains("agentExecutable"));
            QVERIFY(!wire.contains(path.toUtf8()));
        }
    }

    void mixedAttachmentsTravelBothWays() {
        QTemporaryDir hostRoot, guestRoot;
        Controller host(hostRoot.path());
        host.start(); host.setAuthor("Host"); host.createProject("Visual references", "");
        const auto id = host.projectId();
        host.invitePeople("127.0.0.1");
        Controller guest(guestRoot.path()); guest.start(); guest.joinProject(host.invitationCode(), "Guest");
        QTRY_COMPARE(guest.projectId(), id);
        const auto hostPath = hostRoot.filePath("projects/" + id);
        const auto guestPath = guestRoot.filePath("shared/" + id);
        const QJsonObject link{{"type","figma"},{"name","Design"},{"url","https://www.figma.com/design/abcd/branch/efgh/Design?node-id=1-2"}};
        auto sendImage = [&](Controller &sender, const QString &from, const QString &to, QColor color) {
            QImage image(32, 24, QImage::Format_ARGB32);
            image.fill(color);
            QBuffer encoded; QVERIFY(encoded.open(QIODevice::WriteOnly)); QVERIFY(image.save(&encoded, "PNG"));
            const auto bytes = encoded.data();
            const auto hash = QString::fromLatin1(QCryptographicHash::hash(bytes, QCryptographicHash::Sha256).toHex());
            const QJsonObject ref{{"type","image"},{"hash",hash},{"format","png"}};
            QVERIFY(Attachments::store(from, ref, bytes));
            QVERIFY(sender.sendMessage({}, {}, 0, {}, {ref,link}));
            QTRY_COMPARE_WITH_TIMEOUT(Attachments::read(to, ref), bytes, 5000);
            const auto messages = host.project()["messages"].toList();
            QCOMPARE(QJsonArray::fromVariantList(messages.last().toMap()["attachments"].toList()), (QJsonArray{ref,link}));
            QCOMPARE(messages.last().toMap()["kind"].toString(), QString("human"));
        };
        sendImage(host,hostPath,guestPath,Qt::red);
        sendImage(guest,guestPath,hostPath,Qt::blue);
        // A connected guest can fetch only references posted in its project.
        QImage privateImage(7,5,QImage::Format_RGB32); privateImage.fill(Qt::yellow);
        QBuffer privateData; QVERIFY(privateData.open(QIODevice::WriteOnly)); QVERIFY(privateImage.save(&privateData,"PNG"));
        const auto privateHash=QString::fromLatin1(QCryptographicHash::hash(privateData.data(),QCryptographicHash::Sha256).toHex());
        const QJsonObject privateRef{{"type","image"},{"hash",privateHash},{"format","png"}};
        QVERIFY(Attachments::store(hostPath,privateRef,privateData.data()));
        Probe peer(objectFile(guestPath+"/connection.json"));
        QTRY_VERIFY(peer.has("welcome"));
        peer.send({{"type","getAttachment"},{"hash",privateHash}});
        QTRY_VERIFY(peer.has("attachment"));
        for (const auto &packet:peer.messages)
            if (packet["type"]=="attachment") QVERIFY(packet["bytes"].toString().isEmpty());
        const auto cached = objectFile(guestPath + "/snapshot.json");
        QVERIFY(!QJsonDocument(cached).toJson().contains(hostRoot.path().toUtf8()));
        QJsonArray clean;
        QString reason;
        QVERIFY(!Attachments::prepare(hostPath, QJsonArray{QJsonObject{{"type","image"},{"hash","../other"},{"format","png"}}}, clean, reason));
        QVERIFY(!Attachments::prepare(hostPath, QJsonArray{QJsonObject{{"type","figma"},{"url","https://invalid.example/design/abcd"}}}, clean, reason));
        QVERIFY(!reason.isEmpty());
    }
    void pendingImportsCanBeSharedWithoutExposingLocalSourceOrMovingGuestPaths() {
        const auto oldClient=qgetenv("CENTAUR_GTK_CLIENT"); qputenv("CENTAUR_GTK_CLIENT","1");
        auto restoreClient=qScopeGuard([oldClient] { if (oldClient.isNull()) qunsetenv("CENTAUR_GTK_CLIENT"); else qputenv("CENTAUR_GTK_CLIENT",oldClient); });
        QTemporaryDir hostRoot,guestRoot;
        Workspace workspace(hostRoot.path()); QString error;
        const auto id=workspace.createProject("Imported iOS source","Imported project",&error,"gtk4-v1",Workspace::InitialSource::Import);
        QVERIFY2(!id.isEmpty(),qPrintable(error)); auto state=workspace.load(id);
        state["import"]=QJsonObject{{"status","awaitingAnswer"},{"previewReady",false},{"framework","iOS / Swift"}};
        state["importLocal"]=QJsonObject{{"source",QJsonObject{{"location","/private/host-source"}}},
            {"context",QJsonObject{{"files",QJsonObject{{"private.swift","HOST-ONLY-CONTEXT"}}}}}};
        QVERIFY(workspace.save(id,state));
        const auto agent=hostRoot.path()+"/agent";
        QVERIFY(fakeAgent(agent,{{"kind","question"},{"message","What would you like to work on?"}}));
        AgentEnv agentEnvironment(agent);
        Controller host(hostRoot.path()); host.start(); host.setAuthor("Matt"); host.openProject(id);
        host.invitePeople("127.0.0.1"); QVERIFY(!host.invitationCode().isEmpty());
        Controller guest(guestRoot.path()); guest.start(); guest.joinProject(host.invitationCode(),"Guest");
        QTRY_COMPARE_WITH_TIMEOUT(guest.projectId(),id,5000);
        QVERIFY(guest.remoteProject()); QVERIFY(!guest.project().contains("importLocal"));
        const auto cached=objectFile(guestRoot.path()+"/shared/"+id+"/snapshot.json");
        const auto bytes=QJsonDocument(cached).toJson();
        QVERIFY(!bytes.contains("HOST-ONLY-CONTEXT")); QVERIFY(!bytes.contains("/private/host-source"));
        QVERIFY(guest.sendMessage("Please inspect the home screen."));
        QTRY_COMPARE(host.project()["messages"].toList().size(),2);
        QTRY_COMPARE(guest.project()["messages"].toList().size(),2);
        QSignalSpy errors(&guest,&Controller::error);
        guest.importAction("runImport"); QCOMPARE(errors.size(),1);
        const auto oldHelper=qgetenv("CENTAUR_GTK_IMPORT_TOOL"); qputenv("CENTAUR_GTK_IMPORT_TOOL","/unavailable-import-test-helper");
        auto cleanup=qScopeGuard([oldHelper] { if (oldHelper.isNull()) qunsetenv("CENTAUR_GTK_IMPORT_TOOL"); else qputenv("CENTAUR_GTK_IMPORT_TOOL",oldHelper); });
        guest.importGtkProject({{"name","Guest local source"},{"source",QJsonObject{{"type","folder"},{"location",guestRoot.path()}}}});
        QTRY_VERIFY(guest.projectId()!=id); QVERIFY(!guest.remoteProject());
        QCOMPARE(host.projects().size(),1); QCOMPARE(guest.projects().size(),2);
        QVERIFY(!QJsonDocument(QJsonObject::fromVariantMap(host.project())).toJson().contains(guestRoot.path().toUtf8()));
    }
    void emptyGtkProjectSharesConversationAndCanBeRetainedBeforeFirstBuild() {
        const auto oldClient=qgetenv("CENTAUR_GTK_CLIENT");
        qputenv("CENTAUR_GTK_CLIENT","1");
        const auto restoreClient=qScopeGuard([oldClient] { if (oldClient.isNull()) qunsetenv("CENTAUR_GTK_CLIENT"); else qputenv("CENTAUR_GTK_CLIENT",oldClient); });
        QTemporaryDir hostRoot,guestRoot;
        Controller host(hostRoot.path()); host.start(); host.setAuthor("Host");
        host.createGtkProject("Blank project","");
        const auto id=host.projectId(); QVERIFY(!id.isEmpty());
        host.invitePeople("127.0.0.1"); QVERIFY(!host.invitationCode().isEmpty());
        Controller guest(guestRoot.path()); guest.start(); guest.joinProject(host.invitationCode(),"Guest");
        QTRY_COMPARE(guest.projectId(),id);
        QVERIFY(guest.project()["creationPending"].toBool());
        QVERIFY(guest.project()["messages"].toList().isEmpty());
        QVERIFY(guest.sendMessage("Keep these planning notes."));
        QTRY_COMPARE(host.project()["messages"].toList().size(),1);
        QTRY_COMPARE(guest.project()["messages"].toList().size(),1);
        host.stopSharing();
        QTRY_COMPARE(guest.endedShares().size(),1);
        QVERIFY(guest.endedShares().first().toObject()["canKeep"].toBool());
        guest.resolveEndedShare(id,true);
        QTRY_VERIFY(!guest.projectId().isEmpty() && guest.projectId()!=id);
        Workspace workspace(guestRoot.path()); const auto copy=guest.projectId();
        const auto state=workspace.load(copy);
        QVERIFY(state["creationPending"].toBool());
        QCOMPARE(state["messages"].toArray().first().toObject()["text"].toString(),QString("Keep these planning notes."));
        QVERIFY(!QFileInfo::exists(workspace.projectPath(copy)+"/App.gtk.json"));
        QVERIFY(workspace.history(copy).isEmpty());
    }
    void sameChosenNamesRemainDistinctAndEditable() {
        QTemporaryDir hostRoot, guestRoot;
        Controller host(hostRoot.path()); host.start(); host.setAuthor("Morgan");
        host.createProject("Profiles", ""); const auto id = host.projectId();
        host.invitePeople("127.0.0.1");
        Controller guest(guestRoot.path()); guest.start(); guest.joinProject(host.invitationCode(), "Morgan");
        QTRY_COMPARE(guest.projectId(), id);
        QCOMPARE(guest.author(), QString("Morgan"));
        auto last = [&] {
            const auto messages = host.project()["messages"].toList();
            return messages.value(messages.size()-1).toMap();
        };
        guest.sendMessage("First membership");
        QTRY_COMPARE(last()["text"].toString(), QString("First membership"));
        const auto first = last()["participant"].toString();
        QVERIFY(!QUuid(first).isNull());
        QCOMPARE(last()["displayAuthor"].toString(), QString("Morgan"));
        QCOMPARE(last()["profileId"].toString(), first);
        host.setAuthor("Chosen (2)");
        host.sendMessage("Host rename");
        QTRY_COMPARE(last()["text"].toString(), QString("Host rename"));
        QCOMPARE(last()["participant"].toString(), QString("host"));
        QCOMPARE(last()["displayAuthor"].toString(), QString("Chosen (2)"));
        guest.setAuthor("Chosen (2)");
        guest.sendMessage("Guest rename");
        QTRY_COMPARE(last()["text"].toString(), QString("Guest rename"));
        QCOMPARE(last()["displayAuthor"].toString(), QString("Chosen (2)"));
        QCOMPARE(last()["participant"].toString(), first);
        guest.leaveProject(id);
        QTRY_VERIFY(host.projectCollaborators(id).isEmpty());
        QTRY_VERIFY(!QFile::exists(guestRoot.path()+"/shared/"+id+"/connection.json"));
        host.invitePeople("127.0.0.1");
        guest.joinProject(host.invitationCode(), "Chosen (2)");
        QTRY_VERIFY(guest.canContribute() && guest.remoteProject());
        guest.sendMessage("Fresh membership");
        QTRY_COMPARE(last()["text"].toString(), QString("Fresh membership"));
        QVERIFY(last()["participant"].toString()!=first);
        QCOMPARE(last()["profileId"].toString(), first);
        QCOMPARE(last()["displayAuthor"].toString(), QString("Chosen (2)"));
    }
    void commentTargetsTravelWithMessagesAndRejectStaleOrInvalidLocations() {
        QTemporaryDir hostRoot, guestRoot;
        Controller host(hostRoot.path()); host.start(); host.setAuthor("Matt");
        host.createProject("Comments", "Point at the shared app"); const auto id = host.projectId();
        host.invitePeople("127.0.0.1"); QVERIFY(!host.invitationCode().isEmpty());
        Controller guest(guestRoot.path()); guest.start(); guest.joinProject(host.invitationCode(), "Guest");
        QTRY_COMPARE_WITH_TIMEOUT(guest.projectId(), id, 5000);
        const QJsonObject comment{{"point", QJsonObject{{"x", .1}, {"y", .3}}},
            {"frame", QJsonObject{{"x", .2}, {"y", .1}, {"width", .6}, {"height", .8}}},
            {"revision", host.project().value("revision").toInt()}};
        guest.sendMessage("This is the location", {}, 0, comment);
        QTRY_COMPARE(host.project().value("messages").toList().size(), 1);
        QTRY_COMPARE(guest.project().value("messages").toList().size(), 1);
        QCOMPARE(QJsonObject::fromVariantMap(host.project().value("messages").toList().last().toMap()["comment"].toMap()), comment);
        QCOMPARE(QJsonObject::fromVariantMap(guest.project().value("messages").toList().last().toMap()["comment"].toMap()), comment);
        QVERIFY(host.project().value("annotations").toList().isEmpty());
        QSignalSpy errors(&host, &Controller::error);
        auto stale = comment; stale["revision"] = comment["revision"].toInt() + 1;
        host.sendMessage("Stale location", {}, 0, stale); QTRY_COMPARE(errors.size(), 1);
        auto invalid = comment; invalid["frame"] = QJsonObject{{"x", 0}, {"y", 0}, {"width", 0}, {"height", 1}};
        host.sendMessage("Invalid location", {}, 0, invalid); QTRY_COMPARE(errors.size(), 2);
        QCOMPARE(host.project().value("messages").toList().size(), 1);
    }
    void initTestCase() {
        Q_INIT_RESOURCE(starter);
        QVERIFY(QSslSocket::supportsSsl());
        QTcpServer port; QVERIFY(port.listen(QHostAddress::LocalHost, 0));
        qputenv("CENTAUR_PORT", QByteArray::number(port.serverPort()));
    }
    void restartDoesNotReplayPrivateInspection() {
        QTemporaryDir root;
        Workspace workspace(root.path());
        QString error;
        const auto id=workspace.createProject("Private notebook","",&error,"gtk4-v1");
        QVERIFY(!id.isEmpty());
        const auto before=workspace.source(id);
        auto state=workspace.load(id);
        state["activeRequest"]=QJsonObject{{"id","interrupted"},{"messageId","grant"},{"privateInspection",true}};
        QVERIFY(workspace.save(id,state,&error));
        Session session(root.path());
        session.start();
        QTRY_VERIFY(!workspace.load(id).contains("activeRequest"));
        const auto recovered=workspace.load(id);
        QVERIFY(recovered["agentQueue"].toArray().isEmpty());
        QCOMPARE(workspace.source(id),before);
        QVERIFY(recovered["messages"].toArray().last().toObject()["text"].toString().contains("restarted"));
    }
    void guestControlledDraft_data() {
        QTest::addColumn<QString>("mode");
        for (auto mode : {"draft-vote", "draft-stop-edit", "draft-stop-check", "draft-crash"})
            QTest::newRow(mode) << QString(mode);
    }
    void guestControlledDraft() {
        QFETCH(QString, mode);
        QTemporaryDir hostRoot, guestRoot;
        Workspace workspace(hostRoot.path());
        QString error;
        const auto id = workspace.createProject("Shared editor", "", &error, "gtk4-v1");
        QVERIFY2(!id.isEmpty(), qPrintable(error));
        const auto baseline = workspace.source(id);
        const auto history = workspace.history(id);
        QFile fixture(":/fixtures/tool-rpc.py");
        QVERIFY(fixture.open(QIODevice::ReadOnly));
        fixture.readLine();
        const auto agent = hostRoot.filePath("omp"), checker = hostRoot.filePath("checker");
        QVERIFY(Workspace::writeFile(agent, "#!" + QStandardPaths::findExecutable("python3").toUtf8() + "\n" + fixture.readAll()));
        const QByteArray check = mode == "draft-stop-check" ? "read ignored\nexit 1\n" : "exit 0\n";
        QVERIFY(Workspace::writeFile(checker, "#!" + QStandardPaths::findExecutable("sh").toUtf8() + "\n" + check));
        for (const auto &path : {agent, checker})
            QVERIFY(QFile::setPermissions(path, QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner));
        const AgentEnv runtime(agent);
        QMap<QByteArray,QByteArray> previous;
        for (const auto key : {"CENTAUR_GTK_CLIENT","CENTAUR_AGENT_TOOLS","CENTAUR_RPC_FIXTURE","CENTAUR_AGENT_DRAFT_CHECKER"})
            previous.insert(key, qgetenv(key));
        const auto restore = qScopeGuard([&] {
            for (auto i=previous.cbegin(); i!=previous.cend(); ++i)
                if (i.value().isNull()) qunsetenv(i.key().constData()); else qputenv(i.key().constData(), i.value());
        });
        qputenv("CENTAUR_GTK_CLIENT","1");
        qputenv("CENTAUR_AGENT_TOOLS","draft");
        qputenv("CENTAUR_AGENT_DRAFT_CHECKER",checker.toUtf8());
        qputenv("CENTAUR_RPC_FIXTURE",mode.toUtf8());
        Controller host(hostRoot.path()); host.start(); host.setAuthor("Matt"); host.openProject(id);
        host.invitePeople("127.0.0.1");
        Controller guest(guestRoot.path()); guest.start(); guest.joinProject(host.invitationCode(),"Saori");
        QTRY_VERIFY_WITH_TIMEOUT(guest.canContribute() && guest.projectId()==id,6000);
        QVERIFY(!guest.sendMessage("@centaur Inspect the private draft",{},0,{},{},"guest-request","fixture/notebook"));
        if (mode=="draft-vote") {
            QVERIFY(host.sendMessage("Use a width of 610."));
            QVERIFY(guest.sendMessage("Use a width of 614."));
            QTRY_COMPARE(host.project()["messages"].toList().size(),2);
        }
        QVERIFY(guest.sendMessage("@centaur Adjust the width."));
        if (mode.startsWith("draft-stop")) {
            const QString phase=mode=="draft-stop-edit" ? "editing_draft" : "validating";
            QTRY_COMPARE_WITH_TIMEOUT(guest.project()["agentActivity"].toMap()["phase"].toString(),phase,5000);
            guest.cancelAgent(guest.project()["agentActivity"].toMap()["requestId"].toString());
        }
        if (mode=="draft-vote") {
            QTRY_COMPARE_WITH_TIMEOUT(guest.project()["proposal"].toMap()["voters"].toMap().size(),2,8000);
            host.acceptProposal();
            QTRY_COMPARE(guest.project()["proposal"].toMap()["accepted"].toList().size(),1);
            QCOMPARE(workspace.source(id),baseline);
            QCOMPARE(workspace.history(id),history);
            guest.acceptProposal();
            QTRY_COMPARE_WITH_TIMEOUT(guest.project()["revision"].toInt(),2,8000);
            QCOMPARE(workspace.history(id).size(),history.size()+1);
            QCOMPARE(guest.project()["decisions"].toList().size(),1);
            QCOMPARE(QJsonDocument::fromJson(workspace.source(id).toUtf8()).object()["width"].toInt(),612);
        } else {
            QTRY_VERIFY_WITH_TIMEOUT(guest.project()["messages"].toList().size()>=2 &&
                                     guest.project()["agentActivity"].toMap().isEmpty(),8000);
            QCOMPARE(guest.project()["revision"].toInt(),1);
            QCOMPARE(workspace.source(id),baseline);
            QCOMPARE(workspace.history(id),history);
            QVERIFY(guest.project()["proposal"].toMap().isEmpty());
            QVERIFY(guest.project()["decisions"].toList().isEmpty());
        }
    }
    void guestRequestRecoversOnceOnBothPeers() {
        const auto client=qgetenv("CENTAUR_GTK_CLIENT"); qputenv("CENTAUR_GTK_CLIENT","1");
        const auto restoreClient=qScopeGuard([client]{ if(client.isNull()) qunsetenv("CENTAUR_GTK_CLIENT"); else qputenv("CENTAUR_GTK_CLIENT",client); });
        QTemporaryDir hostRoot,guestRoot;
        Workspace workspace(hostRoot.path()); QString error;
        const auto id=workspace.createProject("Shared editor","",&error,"gtk4-v1");
        QVERIFY(!id.isEmpty());
        const auto agent=hostRoot.path()+"/agent",checker=hostRoot.path()+"/checker";
        const auto shell=QStandardPaths::findExecutable("sh").toUtf8();
        const QJsonObject patch{{"kind","patch"},{"message","Resize the editor"},{"conflict",QJsonValue::Null},
            {"baseSha256",QString::fromLatin1(QCryptographicHash::hash(workspace.source(id).toUtf8(),QCryptographicHash::Sha256).toHex())},
            {"windowSize",QJsonObject{{"width",600},{"height",842}}},{"edits",QJsonArray{}}};
        QVERIFY(Workspace::writeFile(agent,"#!"+shell + ompVersionCheck+"\nif [ ! -f .centaur/tried ]; then touch .centaur/tried; echo invalid; exit; fi\nsleep 1\ncat <<'REPLY'\n"
                                     +QJsonDocument(patch).toJson(QJsonDocument::Compact)+"\nREPLY\n"));
        QVERIFY(Workspace::writeFile(checker,"#!"+shell+"\nexit 0\n"));
        for (const auto &path:{agent,checker}) QVERIFY(QFile::setPermissions(path,QFile::ReadOwner|QFile::WriteOwner|QFile::ExeOwner));
        AgentEnv env(agent);
        const auto previous=qgetenv("CENTAUR_GTK_RUNNER"); qputenv("CENTAUR_GTK_RUNNER",checker.toUtf8());
        const auto restore=qScopeGuard([previous]{ if(previous.isNull()) qunsetenv("CENTAUR_GTK_RUNNER"); else qputenv("CENTAUR_GTK_RUNNER",previous); });
        Controller host(hostRoot.path()); host.start(); host.openProject(id); host.invitePeople("127.0.0.1");
        Controller guest(guestRoot.path()); guest.start(); guest.joinProject(host.invitationCode(),"Guest");
        QTRY_VERIFY_WITH_TIMEOUT(guest.canContribute() && guest.projectId()==id,6000);
        QString hostRequest,guestRequest;
        auto observe=[](Controller &peer,QString &seen) {
            const auto activity=peer.project()["agentActivity"].toMap();
            if (activity["phase"]=="correcting") seen=activity["requestId"].toString();
        };
        connect(&host,&Controller::changed,this,[&]{ observe(host,hostRequest); });
        connect(&guest,&Controller::changed,this,[&]{ observe(guest,guestRequest); });
        QVERIFY(guest.sendMessage("@centaur Resize the editor"));
        QTRY_COMPARE_WITH_TIMEOUT(guest.project()["revision"].toInt(),2,20000);
        QVERIFY(!hostRequest.isEmpty()); QCOMPARE(guestRequest,hostRequest);
        const auto messages=host.project()["messages"].toList();
        QCOMPARE(guest.project()["messages"].toList(),messages);
        QCOMPARE(messages.size(),3);
        QCOMPARE(messages.last().toMap()["agentDiagnostics"].toMap()["recoveryOutcome"].toString(),"committed");
        QCOMPARE(host.project()["decisions"].toList().size(),1);
    }
    void differentDataDirectoriesShareOnlyInvitedProjectAndAcceptedApp() {
        QTemporaryDir hostRoot, guestRoot;
        const auto fake = hostRoot.path() + "/agent";
        const QString source = "import QtQuick\nRectangle { width: 520; height: 640; color: \"green\" }\n";
        QVERIFY(fakeAgent(fake, {{"kind", "proposal"}, {"message", "Make it green"}, {"conflict", QJsonValue::Null}, {"qml", source}}));
        const AgentEnv env(fake);
        Controller host(hostRoot.path()); host.start(); host.setAuthor("Matt");
        host.createProject("PRIVATE OTHER PROJECT", "Must stay on host");
        const auto privateId = host.projectId();
        host.createProject("Family board", "Shared app"); const auto id = host.projectId();
        host.invitePeople("127.0.0.1"); QVERIFY(!host.invitationCode().isEmpty());
        Controller guest(guestRoot.path()); guest.start(); guest.joinProject(host.invitationCode(), "Saori");
        QTRY_COMPARE_WITH_TIMEOUT(guest.projectId(), id, 5000);
        QVERIFY(guest.remoteProject()); QVERIFY(guest.canContribute());
        QCOMPARE(host.connectionStatus(), QString("Host online"));
        QCOMPARE(guest.connectionStatus(), QString("Guest connected"));
        QCOMPARE(guest.projects().size(), 1); QCOMPARE(guest.author(), QString("Saori"));
        guest.sendMessage("Hello from another machine");
        QTRY_COMPARE(host.project().value("messages").toList().size(), 1);
        QCOMPARE(host.project().value("messages").toList().last().toMap()["author"].toString(), QString("Saori"));
        guest.addAnnotation({{"tool", "draw"}, {"points", QVariantList{QVariantMap{{"x", .2}, {"y", .3}}}}});
        QTRY_COMPARE(host.project().value("annotations").toList().size(), 1);
        guest.sendMessage("@centaur make it green");
        host.sendMessage("How was your day?"); // Ordinary chat must not starve an in-flight request.
        QTRY_COMPARE_WITH_TIMEOUT(host.project().value("revision").toInt(), 2, 15000);
        QTRY_COMPARE(guest.project().value("revision").toInt(), 2);
        QFile app(guestRoot.path() + "/shared/" + id + "/App.qml"); QVERIFY(app.open(QIODevice::ReadOnly)); QCOMPARE(QString::fromUtf8(app.readAll()), source);
        QFile snapshot(guestRoot.path() + "/shared/" + id + "/snapshot.json"); QVERIFY(snapshot.open(QIODevice::ReadOnly)); const auto bytes = snapshot.readAll();
        QVERIFY(!bytes.contains(privateId.toUtf8())); QVERIFY(!bytes.contains("PRIVATE OTHER PROJECT"));
        QVERIFY(!bytes.contains("networkAcks")); QVERIFY(!bytes.contains("memberToken")); QVERIFY(!bytes.contains(hostRoot.path().toUtf8()));
        QVERIFY(!QFileInfo::exists(guestRoot.path() + "/projects/" + id));
        const auto credential = guestRoot.path() + "/shared/" + id + "/connection.json";
        QVERIFY(!(QFileInfo(credential).permissions() & QFile::ReadOther));
        host.stopSharing();
        QTRY_VERIFY(guest.projectId().isEmpty());
        QTRY_VERIFY(objectFile(credential).contains("ended"));
        QVERIFY(!objectFile(credential).contains("memberToken"));
        QVERIFY(QFileInfo::exists(hostRoot.path() + "/projects/" + id + "/App.qml"));
    }
    void credentialsCannotImpersonateVoteManageOtherProjectsOrReplayCommands() {
        QTemporaryDir hostRoot, guestRoot;
        const auto fake = hostRoot.path() + "/agent";
        QVERIFY(fakeAgent(fake, {{"kind", "proposal"}, {"message", "Try a compromise"},
            {"conflict", QJsonObject{{"reason", "Blue and green conflict"}, {"authors", QJsonArray{"Matt", "Saori"}}}},
            {"qml", "import QtQuick\nRectangle { color: \"cyan\" }"}}));
        const AgentEnv env(fake);
        Controller host(hostRoot.path()); host.start(); host.setAuthor("Matt");
        host.createProject("Private", ""); const auto privateId = host.projectId();
        host.createProject("Shared", ""); const auto id = host.projectId();
        host.sendMessage("A note before this project was shared");
        host.invitePeople("127.0.0.1"); const auto invitation = host.invitationCode();
        Controller guest(guestRoot.path()); guest.start(); guest.joinProject(invitation, "Saori");
        QTRY_COMPARE(guest.projectId(), id);
        guest.sendMessage("Green please"); host.sendMessage("Blue please");
        guest.sendMessage("@centaur reconcile our choices");
        QTRY_VERIFY_WITH_TIMEOUT(!host.project().value("proposal").toMap().isEmpty(), 10000);
        const auto vote=host.project().value("proposal").toMap();
        QCOMPARE(vote.value("voters").toMap().size(),2);
        QVERIFY(!vote.value("voters").toMap().contains("local:Matt"));
        QCOMPARE(vote.value("choices").toMap().size(),2);
        const auto connection = objectFile(guestRoot.path() + "/shared/" + id + "/connection.json");
        Probe probe(connection); QTRY_VERIFY(probe.has("welcome"));
        const auto next = connection["sequence"].toInt() + 1;
        probe.send({{"type", "accept"}, {"sequence", next}, {"projectId", id}, {"author", "Matt"}, {"baseRevision", 1}, {"proposalId", host.project().value("proposal").toMap()["id"].toString()}});
        QTRY_VERIFY(probe.has("ack"));
        QTRY_COMPARE(host.project().value("proposal").toMap()["accepted"].toList(), QVariantList{"Saori"});
        QCOMPARE(host.project().value("revision").toInt(), 1); // Cannot cast Matt's vote.
        host.acceptProposal(); QTRY_COMPARE_WITH_TIMEOUT(host.project().value("revision").toInt(), 2, 15000);
        probe.send({{"type", "message"}, {"sequence", next + 1}, {"projectId", id}, {"author", "Matt"}, {"text", "Exactly once"}});
        Workspace workspace(hostRoot.path());
        QTRY_COMPARE(workspace.load(id)["messages"].toArray().last().toObject()["text"].toString(), QString("Exactly once"));
        QCOMPARE(workspace.load(id)["messages"].toArray().last().toObject()["author"].toString(), QString("Saori"));
        const auto count = workspace.load(id)["messages"].toArray().size();
        probe.send({{"type", "message"}, {"sequence", next + 1}, {"projectId", id}, {"text", "Duplicate"}});
        probe.send({{"type", "delete"}, {"sequence", next + 2}, {"projectId", privateId}});
        QTRY_VERIFY(probe.has("error"));
        QCOMPARE(workspace.load(id)["messages"].toArray().size(), count);
        QVERIFY(!workspace.load(privateId).isEmpty());
        QTemporaryDir intruderRoot;
        QString error;
        auto used = SharedProject::parseInvitation(invitation, &error); used["name"] = "Intruder";
        SharedProject intruder(intruderRoot.path(), used); QVERIFY(intruder.save()); intruder.start();
        QTRY_VERIFY(intruder.failed()); QVERIFY(intruder.state().isEmpty());
        QCOMPARE(intruder.joinErrorCode(),QString("used"));
        QTemporaryDir unknownRoot;
        auto unknown=SharedProject::parseInvitation(invitation,&error);
        unknown["invite"]=QString(43,'z'); unknown["name"]="Guest";
        SharedProject invalid(unknownRoot.path(),unknown); QVERIFY(invalid.save()); invalid.start();
        QTRY_VERIFY(invalid.failed()); QCOMPARE(invalid.joinErrorCode(),QString("invalid"));
        host.stopSharing();
    }
    void expiredInvitationRemainsRecognisableAfterTheHostIssuesAnother() {
        QTemporaryDir hostRoot, guestRoot;
        QString projectId, oldCode;
        {
            Controller host(hostRoot.path());
            host.start();
            host.createProject("Invitation expiry", "");
            projectId = host.projectId();
            host.invitePeople("127.0.0.1");
            oldCode = host.invitationCode();
            QVERIFY(!oldCode.isEmpty());
        }

        // Move the actual invitation past its deadline in this stopped, disposable host.
        const auto sharesFile = hostRoot.filePath("network/shares.json");
        auto shares = objectFile(sharesFile);
        auto project = shares[projectId].toObject();
        auto invites = project["invites"].toObject();
        QCOMPARE(invites.size(), 1);
        invites[invites.keys().first()] = 1;
        project["invites"] = invites;
        shares[projectId] = project;
        QVERIFY(Workspace::writeFile(sharesFile, QJsonDocument(shares).toJson()));

        Controller host(hostRoot.path());
        host.start();
        host.openProject(projectId);
        QString error;
        auto tryExpired = [&] {
            QTemporaryDir rejectedRoot;
            auto connection = SharedProject::parseInvitation(oldCode, &error);
            connection["name"] = "Guest";
            SharedProject rejected(rejectedRoot.path(), connection);
            QVERIFY(rejected.save());
            rejected.start();
            QTRY_VERIFY(rejected.failed());
            QCOMPARE(rejected.joinErrorCode(), QString("expired"));
            QVERIFY(rejected.state().isEmpty());
        };
        tryExpired();
        host.invitePeople("127.0.0.1");
        const auto freshCode = host.invitationCode();
        QVERIFY(!freshCode.isEmpty() && freshCode != oldCode);
        tryExpired();
        Controller guest(guestRoot.path());
        guest.start();
        guest.joinProject(freshCode, "Guest");
        QTRY_COMPARE(guest.projectId(), projectId);
    }
    void pinnedHostIdentityAndReconnectPreserveTheSameMembership() {
        QTemporaryDir hostRoot, guestRoot, wrongRoot;
        auto host = std::make_unique<Controller>(hostRoot.path()); host->start(); host->setAuthor("Matt"); host->createProject("Shared", "");
        const auto id = host->projectId(); host->invitePeople("127.0.0.1");
        QString error;
        auto wrong = SharedProject::parseInvitation(host->invitationCode(), &error); wrong["pin"] = QString(64, '0'); wrong["name"] = "Wrong";
        SharedProject pinned(wrongRoot.path(), wrong); QVERIFY(pinned.save()); pinned.start(); QTRY_VERIFY(pinned.failed()); QVERIFY(pinned.state().isEmpty());
        auto connection = SharedProject::parseInvitation(host->invitationCode(), &error); connection["name"] = "Saori";
        SharedProject guest(guestRoot.path(), connection); QVERIFY(guest.save()); guest.start(); QTRY_VERIFY(guest.connected());
        const auto membership = objectFile(guest.path() + "/connection.json")["memberToken"].toString();
        host.reset(); QTRY_VERIFY(!guest.connected());
        host = std::make_unique<Controller>(hostRoot.path()); host->start();
        QTRY_VERIFY_WITH_TIMEOUT(guest.connected(), 10000);
        QCOMPARE(objectFile(guest.path() + "/connection.json")["memberToken"].toString(), membership);
        guest.send({{"type", "message"}, {"text", "After reconnect"}});
        Workspace workspace(hostRoot.path()); QTRY_COMPARE(workspace.load(id)["messages"].toArray().size(), 1);
        QCOMPARE(workspace.load(id)["messages"].toArray().first().toObject()["author"].toString(), QString("Saori"));
    }
    void reopenedGuestCanWriteAfterPreviousWindowClosesDuringSnapshotTraffic() {
        QTemporaryDir hostRoot, guestRoot;
        Controller host(hostRoot.path()); host.start(); host.createProject("Reopened guest", "");
        const auto id=host.projectId(); host.invitePeople("127.0.0.1");
        QString error;
        auto connection=SharedProject::parseInvitation(host.invitationCode(),&error);
        connection["name"]="Guest";
        auto original=std::make_unique<SharedProject>(guestRoot.path(),connection);
        QVERIFY(original->save()); original->start(); QTRY_VERIFY(original->writable());
        SharedProject reopened(guestRoot.path(),objectFile(original->path()+"/connection.json"));
        reopened.start(); QTRY_VERIFY(reopened.connected()); QVERIFY(!reopened.writable());
        // Project updates can arrive more frequently than the guest's lock check.
        QTimer updates;
        int sequence=0;
        connect(&updates,&QTimer::timeout,&host,[&]{host.renameProject(id,QString("Project %1").arg(++sequence));});
        updates.start(300);
        original.reset();
        QTRY_VERIFY_WITH_TIMEOUT(reopened.writable(),7500);
        updates.stop();
        QVERIFY(reopened.send({{"type","message"},{"text","First post after reopening"}}));
        Workspace saved(hostRoot.path());
        QTRY_COMPARE(saved.load(id)["messages"].toArray().size(),1);
        QCOMPARE(saved.load(id)["messages"].toArray().first().toObject()["text"].toString(),QString("First post after reopening"));
    }
    void lostAcknowledgementReplaysWithoutDuplicatingTheMessage() {
        QTemporaryDir hostRoot, guestRoot;
        Controller host(hostRoot.path()); host.start(); host.setAuthor("Matt"); host.createProject("Replay", "");
        const auto id = host.projectId(); host.invitePeople("127.0.0.1");
        QString error; auto connection = SharedProject::parseInvitation(host.invitationCode(), &error); connection["name"] = "Saori";
        auto guest = std::make_unique<SharedProject>(guestRoot.path(), connection); QVERIFY(guest->save()); guest->start(); QTRY_VERIFY(guest->connected());
        QVERIFY(guest->send({{"type", "message"}, {"text", "One message"}}));
        const auto file = guest->path() + "/connection.json";
        const auto unacknowledged = objectFile(file);
        QCOMPARE(unacknowledged["outbox"].toArray().size(), 1);
        Workspace workspace(hostRoot.path()); QTRY_COMPARE(workspace.load(id)["messages"].toArray().size(), 1);
        guest.reset();
        // Model a process stopping after the host committed, before the client
        // durably removed its acknowledged action from the outgoing queue.
        QVERIFY(Workspace::writeFile(file, QJsonDocument(unacknowledged).toJson()));
        guest = std::make_unique<SharedProject>(guestRoot.path(), objectFile(file)); guest->start();
        QTRY_VERIFY(guest->connected()); QTRY_VERIFY(objectFile(file)["outbox"].toArray().isEmpty());
        QCOMPARE(workspace.load(id)["messages"].toArray().size(), 1);
    }
    void delayedViewOnlyWindowCannotRollBackTheSavedApp() {
        QTemporaryDir home, guest;
        const QString source = "import QtQuick\nRectangle { width: 520; height: 640; color: \"green\" }\n";
        const auto fake = home.filePath("agent");
        QVERIFY(fakeAgent(fake, {{"kind","proposal"},{"message","Make it green"},{"conflict",QJsonValue::Null},{"qml",source}}));
        const AgentEnv env(fake);
        Controller host(home.path()); host.start(); host.createProject("Shared editor", "");
        host.invitePeople("127.0.0.1");
        auto member = SharedProject::parseInvitation(host.invitationCode(), nullptr);
        member["name"] = "Guest";
        SharedProject editor(guest.path(), member); QVERIFY(editor.save()); editor.start();
        QTRY_VERIFY(editor.writable());

        // Delay only the second window's incoming bytes. Its real authenticated
        // connection will receive revision one after the editor commits two.
        QTcpServer gate;
        QTcpSocket upstream;
        QByteArray queued;
        bool hold = false;
        QTcpSocket *downstream = nullptr;
        QVERIFY(gate.listen(QHostAddress::LocalHost));
        connect(&gate, &QTcpServer::newConnection, this, [&] {
            downstream = gate.nextPendingConnection();
            connect(downstream, &QTcpSocket::readyRead, &upstream, [&] { upstream.write(downstream->readAll()); });
            upstream.connectToHost(QHostAddress::LocalHost, quint16(member["port"].toInt()));
        });
        connect(&upstream, &QTcpSocket::readyRead, &gate, [&] {
            const auto bytes = upstream.readAll();
            if (hold) queued += bytes;
            else downstream->write(bytes);
        });
        auto second = objectFile(editor.path() + "/connection.json");
        second["port"] = int(gate.serverPort());
        SharedProject viewer(guest.path(), second); viewer.start();
        QTRY_VERIFY(viewer.connected()); QVERIFY(!viewer.writable());
        hold = true;
        QVERIFY(host.sendMessage("Message at revision one"));
        QTRY_VERIFY(!queued.isEmpty());
        QVERIFY(host.sendMessage("@centaur make it green"));
        QTRY_COMPARE_WITH_TIMEOUT(editor.state()["revision"].toInt(), 2, 15000);
        const auto sourceFile = editor.path() + "/App.qml";
        const auto snapshotFile = editor.path() + "/snapshot.json";
        auto savedIsCurrent = [&] {
            QFile file(sourceFile);
            return file.open(QIODevice::ReadOnly) && file.readAll() == source.toUtf8()
                && objectFile(snapshotFile)["state"].toObject()["revision"].toInt() == 2;
        };
        QVERIFY(savedIsCurrent());
        bool rolledBack = false;
        QSignalSpy delivered(&viewer, &SharedProject::changed);
        connect(&viewer, &SharedProject::changed, &gate, [&] { if (!savedIsCurrent()) rolledBack = true; });
        hold = false; downstream->write(queued);
        QTRY_VERIFY(!delivered.isEmpty());
        QTRY_COMPARE(viewer.state()["revision"].toInt(), 2);
        QVERIFY2(!rolledBack, "The delayed view-only window overwrote the editing window's committed app");
    }
    void twoGuestWindowsDoNotRaceTheDevicesOutgoingQueue() {
        QTemporaryDir hostRoot, guestRoot;
        Controller host(hostRoot.path()); host.start(); host.setAuthor("Matt"); host.createProject("Two windows", "");
        host.invitePeople("127.0.0.1");
        QString error; auto connection = SharedProject::parseInvitation(host.invitationCode(), &error); connection["name"] = "Saori";
        auto first = std::make_unique<SharedProject>(guestRoot.path(), connection); QVERIFY(first->save()); first->start(); QTRY_VERIFY(first->connected());
        const auto file = first->path() + "/connection.json";
        SharedProject second(guestRoot.path(), objectFile(file)); second.start(); QTRY_VERIFY(second.connected());
        QVERIFY(first->writable()); QVERIFY(!second.writable());
        QVERIFY(!second.send({{"type", "message"}, {"text", "Must retain draft"}}));
        QVERIFY(first->send({{"type", "message"}, {"text", "First window"}}));
        QTRY_VERIFY(objectFile(file)["outbox"].toArray().isEmpty());
        first.reset(); QTRY_VERIFY_WITH_TIMEOUT(second.writable(), 7000);
        QVERIFY(second.send({{"type", "message"}, {"text", "Second window"}}));
        Workspace workspace(hostRoot.path()); QTRY_COMPARE(workspace.load(host.projectId())["messages"].toArray().size(), 2);
    }
    void backgroundHostSurvivesItsOpeningWindow() {
        QTemporaryDir hostRoot, guestRoot;
        const auto fake = hostRoot.path() + "/agent";
        QVERIFY(fakeAgent(fake, {{"kind", "proposal"}, {"message", "Update while the window is closed"}, {"conflict", QJsonValue::Null}, {"qml", "import QtQuick\nRectangle { color: \"green\" }"}}));
        const AgentEnv env(fake);
        const auto stop = qScopeGuard([&] {
            QProcess::execute(QCoreApplication::applicationDirPath() + "/centaur-host", {"--stop", "--data-dir", hostRoot.path()});
        });
        QString id;
        auto owner = std::make_unique<Controller>(hostRoot.path()); owner->start(true); owner->setAuthor("Matt"); owner->createProject("Persistent host", "");
        QTRY_VERIFY_WITH_TIMEOUT(!owner->projectId().isEmpty(), 5000); id = owner->projectId();
        owner->invitePeople("127.0.0.1"); QTRY_VERIFY(!owner->invitationCode().isEmpty());
        QString error; auto connection = SharedProject::parseInvitation(owner->invitationCode(), &error); connection["name"] = "Saori";
        SharedProject guest(guestRoot.path(), connection); QVERIFY(guest.save()); guest.start(); QTRY_VERIFY(guest.connected());
        owner.reset();
        guest.send({{"type", "message"}, {"text", "The host window is closed"}});
        Workspace workspace(hostRoot.path()); QTRY_COMPARE(workspace.load(id)["messages"].toArray().size(), 1);
        QVERIFY(guest.connected());
        guest.send({{"type", "message"}, {"text", "@centaur make it green"}});
        QTRY_COMPARE_WITH_TIMEOUT(workspace.load(id)["revision"].toInt(), 2, 15000);
        QTRY_COMPARE(guest.state()["revision"].toInt(), 2);
        Controller reopened(hostRoot.path()); reopened.start(true); QTRY_COMPARE(reopened.projects().size(), 1); reopened.openProject(id);
        QCOMPARE(reopened.project().value("messages").toList().size(), 4);
        reopened.stopSharing(); QTRY_VERIFY(guest.removed());
    }
};
QTEST_GUILESS_MAIN(NetworkTests)
#include "tst_network.moc"
