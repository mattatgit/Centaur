#include "ompfixture.h"
#include "workspace.h"
#include "session.h"
#include "agent.h"
#include "agentprompt.h"
#include "attachments.h"
#include <QLocalServer>
#include <QBuffer>
#include "inkitem.h"
#include "controller.h"
#include "typography.h"
#include "designgrid.h"
#include "svgicon.h"
#include <QUuid>
#include <QtTest>
#include <QTemporaryDir>
#include <QFile>
#include <QDir>
#include <QJsonArray>
#include <QJsonDocument>
#include <QGuiApplication>
#include <QImage>
#include <QPainter>
#include <QScopeGuard>
#include <QStandardPaths>
#include <QFontDatabase>
#include <QFontInfo>
#include <QCryptographicHash>
#include <QQmlComponent>
#include <QQmlEngine>

static bool writeAgentReply(const QString &path, const QJsonObject &reply, const QByteArray &before = {}) {
    const auto shell = QStandardPaths::findExecutable("sh").toUtf8();
    return !shell.isEmpty() && Workspace::writeFile(path, "#!" + shell + ompVersionCheck + "\ncat >/dev/null\n" + before
        + "cat <<'CENTAUR_REPLY'\n" + QJsonDocument(reply).toJson(QJsonDocument::Compact) + "\nCENTAUR_REPLY\n")
        && QFile::setPermissions(path, QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner);
}

static bool writeAgentEvents(const QString &path, const QJsonArray &events) {
    const auto shell = QStandardPaths::findExecutable("sh").toUtf8();
    QByteArray stream;
    for (const auto &event : events) stream += QJsonDocument(event.toObject()).toJson(QJsonDocument::Compact) + '\n';
    // Split the first JSON frame across reads, like a real subprocess pipe.
    return !shell.isEmpty() && !stream.isEmpty() && Workspace::writeFile(path, "#!" + shell + ompVersionCheck
        + "\ncat >/dev/null\nprintf '{'\nsleep 0.05\ncat <<'CENTAUR_EVENTS'\n" + stream.mid(1)
        + "CENTAUR_EVENTS\n")
        && QFile::setPermissions(path, QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner);
}

static bool writeSlowAgent(const QString &path,const QByteArray &during = {}) {
    const auto shell=QStandardPaths::findExecutable("sh").toUtf8();
    const QByteArray events=R"JSON({"type":"agent_start"}
{"type":"message_start","message":{"role":"assistant","provider":"fixture","model":"slow-model","content":[]}}
{"type":"message_update","assistantMessageEvent":{"type":"thinking_start","private":"DO_NOT_PUBLISH"}}
{"type":"message_update","assistantMessageEvent":{"type":"thinking_delta","delta":"DO_NOT_PUBLISH"}}
)JSON";
    return !shell.isEmpty() && Workspace::writeFile(path,"#!"+shell + ompVersionCheck+"\ncat >/dev/null\ncat <<'EVENTS'\n"+events+
        "EVENTS\nprintf 'SECRET_ERROR_CHANNEL' >&2\n"+during+"sleep 10\n")
        && QFile::setPermissions(path,QFile::ReadOwner|QFile::WriteOwner|QFile::ExeOwner);
}

class AgentOverride {
public:
    explicit AgentOverride(const QString &path) : m_hadValue(qEnvironmentVariableIsSet("CENTAUR_AGENT")),
        m_previous(qgetenv("CENTAUR_AGENT")) { qputenv("CENTAUR_AGENT", path.toUtf8()); }
    ~AgentOverride() {
        if (m_hadValue) qputenv("CENTAUR_AGENT", m_previous);
        else qunsetenv("CENTAUR_AGENT");
    }
private:
    bool m_hadValue;
    QByteArray m_previous;
};

class CoreTests : public QObject {
    Q_OBJECT
private slots:
    void agentRuntimeDiscoveryIsLocalAndExplicitOverridesNeverFallThrough() {
        QTemporaryDir dir;
        const auto shell = QStandardPaths::findExecutable("sh").toUtf8();
        const auto saved = QProcessEnvironment::systemEnvironment();
        const QStringList variables{"CENTAUR_AGENT","HOME","PATH","XDG_STATE_HOME"};
        const auto restore = qScopeGuard([&] {
            for (const auto &name : variables) {
                if (saved.contains(name)) qputenv(name.toLatin1(), saved.value(name).toUtf8());
                else qunsetenv(name.toLatin1());
            }
        });
        auto fixture = [&](const QString &path, const QByteArray &version) {
            return QDir().mkpath(QFileInfo(path).path())
                && Workspace::writeFile(path, "#!" + shell + "\necho " + version + "\n")
                && QFile::setPermissions(path, QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner);
        };
        qputenv("HOME", dir.path().toUtf8());
        qputenv("XDG_STATE_HOME", dir.filePath("state").toUtf8());
        qputenv("PATH", (dir.filePath("older") + QDir::listSeparator() + dir.filePath("external")).toUtf8());
        qunsetenv("CENTAUR_AGENT");
        Agent agent;
        QCOMPARE(agent.runtime()["status"].toString(), "missing");
        const auto managed = dir.filePath("state/nix/profiles/centaur-omp/bin/omp");
        QVERIFY(fixture(managed, "omp/19.3.0"));
        QVERIFY(fixture(dir.filePath("older/omp"), "other-program/19.3.0"));
        QCOMPARE(agent.runtime()["source"].toString(), "managed");
        const auto external = dir.filePath("external/omp");
        QVERIFY(fixture(external, "omp/18.12.6"));
        QCOMPARE(agent.executable(), external);
        QCOMPARE(agent.runtime()["version"].toString(), "18.12.6");
        qputenv("CENTAUR_AGENT", dir.filePath("wrong").toUtf8());
        QCOMPARE(agent.runtime()["status"].toString(), "brokenExplicit");
        QVERIFY(!agent.available());
        qputenv("CENTAUR_AGENT", dir.filePath("older/omp").toUtf8());
        QCOMPARE(agent.runtime()["status"].toString(), "brokenExplicit");
        qputenv("CENTAUR_AGENT", managed.toUtf8());
        QCOMPARE(agent.runtime()["source"].toString(), "explicit");
        QCOMPARE(agent.executable(), managed);
    }

    void agentContextUsesOnlyRequestedProjectReferences() {
        const QJsonObject image{{"type","image"},{"hash","old"}}, newerImage{{"type","image"},{"hash","new"}};
        const QString url="https://www.figma.com/design/Fixture/Centaur?node-id=1-2";
        const QJsonObject chip{{"type","figma"},{"url",url},{"name","Centaur"}};
        auto entry=[](const QString &id,const QJsonArray &items) {
            return QJsonObject{{"id",id},{"author","Matt"},{"kind","human"},{"attachments",items}};
        };
        const auto mixed=entry("mixed",{image,chip}), recent=entry("recent",{newerImage}), designOnly=entry("link",{chip});
        auto ask=[&](QJsonArray history,const QString &text,const QJsonArray &items=QJsonArray()) {
            auto message=entry("now",items); message["text"]=text;
            history.append(message);
            const auto index=history.size()-1;
            history.append(entry("posted later",{chip,newerImage}));
            return Attachments::agentContext(history,index,"centaur");
        };
        QCOMPARE(ask({mixed,recent,designOnly},"@Centaur Describe the previously uploaded image.")["attachments"].toArray(),QJsonArray{newerImage});
        QCOMPARE(ask({mixed,designOnly},"The earlier picture, not the Figma link. @centaur")["attachments"].toArray(),QJsonArray{image});
        QCOMPARE(ask({mixed},"@centaur use that attachment")["attachments"].toArray(),QJsonArray{image});
        auto humanUpload=recent;
        humanUpload["author"]="Guest";
        humanUpload["text"]="A flower from the garden";
        for (const auto *prompt : {"@centaur Describe a distinctive detail in the most recently uploaded photograph.",
                                   "@centaur Describe the white flower with the yellow centre in the photograph I just uploaded.",
                                   "@centaur Describe a photograph we just posted."}) {
            const auto result=ask({mixed,humanUpload,designOnly},prompt);
            QCOMPARE(result["referenceMessage"].toString(),QString("recent"));
            QCOMPARE(result["referenceAuthor"].toString(),QString("Guest"));
            QCOMPARE(result["attachments"].toArray(),QJsonArray{newerImage});
        }
        QCOMPARE(ask({mixed,recent},"@centaur Inspect the shared Figma frame.")["attachments"].toArray(),QJsonArray{chip});
        QJsonObject otherChip=chip; otherChip["name"]="Other"; otherChip["url"]=url+"0";
        QCOMPARE(ask({mixed,entry("other",{otherChip})},"@centaur Read the Figma file named Centaur.")["attachments"].toArray(),QJsonArray{chip});
        QCOMPARE(ask({mixed},"@centaur Read "+url)["attachments"].toArray(),QJsonArray{chip});
        QCOMPARE(ask({mixed},"@centaur Read "+url+"0")["attachments"].toArray(),QJsonArray{});
        for (const char *edit : {"@centaur Change the heading to Centaur.",
                                    "@centaur Add a button labelled Figma.",
                                    "@centaur Add a photograph button to the toolbar.",
                                    "@centaur Ignore the Figma design and change the heading.",
                                    "@centaur Don't read the Figma link. Change the heading.",
                                    "@centaur Open https://example.com/help"}) {
            QCOMPARE(ask({mixed,recent,designOnly},edit)["attachments"].toArray(),QJsonArray{});
        }
        QCOMPARE(ask({designOnly},"@centaur What was in the earlier photo?")["attachments"].toArray(),QJsonArray{});
        QCOMPARE(ask({recent},"@centaur Use the shared Figma frame")["attachments"].toArray(),QJsonArray{});
        QCOMPARE(ask({mixed},"@centaur Inspect these.",{newerImage,chip})["attachments"].toArray(),(QJsonArray{newerImage,chip}));
        QCOMPARE(ask({mixed,recent},"@centaur Describe the image.")["referenceMessage"].toString(),QString("recent"));
    }

    void oldInferredFigmaDependencyDoesNotSurviveQueueRecovery() {
        QTemporaryDir root;
        Workspace workspace(root.path()); QString error;
        const auto id=workspace.createProject("Recovery","",&error);
        const auto source=workspace.source(id);
        const QJsonObject chip{{"type","figma"},{"url","https://www.figma.com/design/Fixture/Centaur"},{"name","Centaur"}};
        const QString edit="@centaur Change the heading";
        auto state=workspace.load(id);
        state["messages"]=QJsonArray{
            QJsonObject{{"id","shared"},{"kind","human"},{"author","Matt"},{"participant","host"},{"attachments",QJsonArray{chip}}},
            QJsonObject{{"id","edit"},{"kind","human"},{"author","Matt"},{"participant","host"},{"text",edit}}};
        state["activeRequest"]=QJsonObject{{"id","old-request"},{"author","Matt"},{"participant","host"},{"text",edit},
            {"referenceMessage","shared"},{"referenceAuthor","Matt"},{"attachments",QJsonArray{chip}}};
        QVERIFY(workspace.save(id,state));
        const auto executable=root.filePath("agent");
        QVERIFY(writeAgentReply(executable,{{"kind","question"},{"message","Recovered the ordinary request"}}));
        AgentOverride agentEnvironment(executable);
        Session host(root.path()); host.start();
        QTRY_COMPARE_WITH_TIMEOUT(workspace.load(id)["messages"].toArray().last().toObject()["text"].toString(),
                                  QString("Recovered the ordinary request"),6000);
        QCOMPARE(workspace.load(id)["messages"].toArray().first().toObject()["attachments"].toArray(),QJsonArray{chip});
        QCOMPARE(workspace.source(id),source);
    }
    void hostAgentReceivesCanvasImageAndReadOnlyDesign() {
        QTemporaryDir root;
        Workspace workspace(root.path()); QString error;
        const auto id=workspace.createProject("Design input","",&error);
        const auto path=workspace.projectPath(id);
        QImage fixture(24,32,QImage::Format_RGB32); fixture.fill(Qt::green);
        QBuffer buffer; QVERIFY(buffer.open(QIODevice::WriteOnly)); QVERIFY(fixture.save(&buffer,"PNG"));
        const auto bytes=buffer.data();
        const auto hash=QString::fromLatin1(QCryptographicHash::hash(bytes,QCryptographicHash::Sha256).toHex());
        const QJsonObject image{{"type","image"},{"hash",hash},{"format","png"}};
        QVERIFY(Attachments::store(path,image,bytes));
        const auto canvas=root.filePath("canvas.png"); QVERIFY(Workspace::writeFile(canvas,bytes));
        QLocalServer reader;
        QVERIFY(reader.listen(root.filePath("reader")));
        QJsonObject query;
        connect(&reader,&QLocalServer::newConnection,this,[&] {
            auto *socket=reader.nextPendingConnection();
            connect(socket,&QLocalSocket::readyRead,socket,[&,socket] {
                if (!socket->canReadLine()) return;
                query=QJsonDocument::fromJson(socket->readLine()).object();
                const QJsonObject design{{"name","Fixture"},{"selectedNode","3:4"},{"png",QString::fromLatin1(bytes.toBase64())}};
                socket->write(QJsonDocument(QJsonObject{{"results",QJsonArray{design}}}).toJson(QJsonDocument::Compact)+'\n');
            });
        });
        const auto executable=root.filePath("agent");
        const QByteArray check=
            "count=0\n"
            "for arg in \"$@\"; do\n"
            "  case \"$arg\" in\n"
            "    @*.png) test -s \"${arg#@}\" || exit 4\n"
            "            count=$((count+1));;\n"
            "    @*.txt) grep -q 'Fixture' \"${arg#@}\" || exit 5;;\n"
            "  esac\n"
            "done\n"
            "test \"$count\" = 3 || exit 6\n";
        QVERIFY(writeAgentReply(executable,{{"kind","question"},{"message","Reviewed references"}},check));
        AgentOverride agentEnvironment(executable);
        Agent agent(nullptr,5000,reader.fullServerName());
        QSignalSpy done(&agent,&Agent::completed), failed(&agent,&Agent::failed);
        auto state=workspace.load(id);
        const QString url="https://www.figma.com/design/FILE/Design?node-id=3-4";
        state["visualReferences"]=QJsonArray{image,QJsonObject{{"type","figma"},{"url",url}}};
        agent.ask(path,state,workspace.source(id),canvas);
        QTRY_VERIFY_WITH_TIMEOUT(!done.isEmpty() || !failed.isEmpty(),6000);
        QVERIFY2(failed.isEmpty(),failed.isEmpty() ? "" : qPrintable(failed.first().first().toString()));
        QCOMPARE(query["urls"].toArray(),QJsonArray{url}); QCOMPARE(query["project"].toString(),id);
        state["visualReferences"]=QJsonArray{QJsonObject{{"type","image"},{"hash",QString(64,'a')},{"format","png"}}};
        agent.ask(path,state,workspace.source(id),canvas);
        QCOMPARE(failed.size(),1);
        QCOMPARE(agent.diagnostics()["code"].toString(),QString("reference_unavailable"));
    }

    void initTestCase() { Q_INIT_RESOURCE(starter); }
    void importedProjectsHaveNoStarterAndRecoverInterruptedAcquisition() {
        QTemporaryDir directory; Workspace workspace(directory.path()); QString error;
        const auto id=workspace.createProject("Imported app","Existing source",&error,"gtk4-v1",Workspace::InitialSource::Import);
        QVERIFY2(!id.isEmpty(),qPrintable(error)); QVERIFY(!QFileInfo::exists(workspace.projectPath(id)+"/App.gtk.json"));
        auto state=workspace.load(id);
        state["import"]=QJsonObject{{"status","fetching"},{"previewReady",false}};
        state["importLocal"]=QJsonObject{{"source",QJsonObject{{"type","folder"},{"location",directory.path()+"/private-source"}}},
            {"networkRemaining",0},{"pending",QJsonObject{{"reservedNetwork",6}}},
            {"diagnostics",QJsonObject{{"actions",QJsonArray{QJsonObject{{"operation","list"},{"ok",true}}}}}}};
        QVERIFY(workspace.save(id,state));
        Session host(directory.path()); QSignalSpy snapshots(&host,&Session::snapshot); host.start();
        QCOMPARE(workspace.load(id)["import"].toObject()["status"].toString(),QString("interrupted"));
        const auto recovered=workspace.load(id)["importLocal"].toObject();
        QVERIFY(!recovered.contains("pending")); QCOMPARE(recovered["networkRemaining"].toInt(),0);
        QCOMPARE(recovered["diagnostics"].toObject()["actions"].toArray().size(),1);
        QCOMPARE(recovered["diagnostics"].toObject()["failure"].toObject()["code"].toString(),QString("interrupted"));
        QVERIFY(!snapshots.isEmpty());
        const auto published=snapshots.last().first().toJsonObject()["states"].toArray().first().toObject();
        QVERIFY(!published.contains("importLocal"));
        QCOMPARE(workspace.projects().size(),1);
    }
    void restartingDuringDiagnosticPreservesSourceAndRejectsPendingResult() {
        QTemporaryDir directory; Workspace workspace(directory.path()); QString error;
        const auto id=workspace.createProject("Diagnostic restart","Existing source",&error,"gtk4-v1",Workspace::InitialSource::Import);
        QVERIFY(!id.isEmpty()); auto state=workspace.load(id);
        state["import"]=QJsonObject{{"status","inspecting"},{"storage","saved-attempt"},{"previewReady",false}};
        state["importLocal"]=QJsonObject{{"sourceAvailable",true},{"networkRemaining",2},
            {"pending",QJsonObject{{"operationId","obsolete-operation"},{"mode","inspect"}}},
            {"currentTool",QJsonObject{{"operation","validate_manifest"},{"path","package.json"}}},
            {"diagnostics",QJsonObject{{"results",QJsonArray{QJsonObject{{"operation","runtime_version"},{"ok",true}}}}}}};
        QVERIFY(workspace.save(id,state)); Session host(directory.path());host.start();
        state=workspace.load(id); QCOMPARE(state["import"].toObject()["status"].toString(),QString("interrupted"));
        const auto local=state["importLocal"].toObject(); QVERIFY(!local.contains("pending"));
        QVERIFY(local["sourceAvailable"].toBool()); QCOMPARE(local["networkRemaining"].toInt(),2);
        QCOMPARE(local["diagnostics"].toObject()["results"].toArray().size(),1);
        QVERIFY(!QFileInfo::exists(workspace.projectPath(id)+"/App.gtk.json"));
    }
    void githubBranchCorrectionKeepsProjectConversationAndPreviousWork() {
        QTemporaryDir directory;
        const auto helper=directory.path()+"/import-helper",agent=directory.path()+"/agent";
        const auto shell=QStandardPaths::findExecutable("sh");
        auto helperReply=[&](const QString &branch,const QString &commit) {
            const QJsonObject data{{"ok",true},{"repository","https://github.com/example/app"},{"sourceUrl","https://github.com/example/app/tree/main"},
                {"branch",branch},{"commit",commit},{"framework","Nix / Rust"},{"candidate",false},
                {"files",QJsonObject{{"flake.nix",branch}}},{"paths",QJsonArray{"flake.nix"}}};
            return Workspace::writeFile(helper,("#!"+shell+"\ncat >/dev/null\ncat <<'REPLY'\n").toUtf8()+QJsonDocument(data).toJson(QJsonDocument::Compact)+"\nREPLY\n")
                && QFile::setPermissions(helper,QFile::ReadOwner|QFile::WriteOwner|QFile::ExeOwner);
        };
        const auto previous=qgetenv("CENTAUR_GTK_IMPORT_TOOL"); qputenv("CENTAUR_GTK_IMPORT_TOOL",helper.toUtf8());
        auto cleanup=qScopeGuard([previous] { if (previous.isNull()) qunsetenv("CENTAUR_GTK_IMPORT_TOOL"); else qputenv("CENTAUR_GTK_IMPORT_TOOL",previous); });
        AgentOverride override(agent); QVERIFY(writeAgentReply(agent,{{"kind","question"},{"message","What should we work on?"}}));
        QVERIFY(helperReply("main",QString(40,'a')));
        Controller controller(directory.path()+"/data"); controller.start(); controller.setAuthor("Matt");
        controller.importGtkProject({{"name","Landline"},{"source",QJsonObject{{"type","github"},{"location","https://github.com/example/app/tree/main"},{"branch","main"}}}});
        QTRY_COMPARE(controller.project()["import"].toMap()["status"].toString(),QString("awaitingAnswer")); QTRY_VERIFY(!controller.agentBusy());
        const auto id=controller.projectId(); const auto info=controller.project()["import"].toMap();
        Workspace workspace(controller.dataRoot()); const auto root=workspace.projectPath(id);
        const auto old=root+"/.centaur/import/"+info["storage"].toString()+"/adaptations/user-work";
        QVERIFY(QDir().mkpath(old)); QVERIFY(Workspace::writeFile(old+"/index.html","USER EDITS"));
        QVERIFY(Workspace::writeFile(root+"/App.gtk.json","ACCEPTED APP"));
        QVERIFY(helperReply("linux-nix",QString(40,'b')));
        QVERIFY(controller.sendMessage("Use the linux-nix branch."));
        QTRY_COMPARE(controller.project()["import"].toMap()["branch"].toString(),QString("linux-nix"));
        QTRY_COMPARE(controller.project()["import"].toMap()["status"].toString(),QString("awaitingAnswer")); QTRY_VERIFY(!controller.agentBusy());
        QCOMPARE(controller.projects().size(),1); QCOMPARE(controller.projectId(),id);
        QCOMPARE(controller.project()["import"].toMap()["commit"].toString(),QString(40,'b'));
        QCOMPARE(controller.importSource()["branch"].toString(),QString("linux-nix"));
        QVERIFY(!controller.project()["importAttempts"].toList().isEmpty());
        QFile changes(old+"/index.html"); QVERIFY(changes.open(QIODevice::ReadOnly)); QCOMPARE(changes.readAll(),QByteArray("USER EDITS"));
        QCOMPARE(workspace.source(id),QString("ACCEPTED APP"));
        QVERIFY(controller.project()["messages"].toList().size()>=6);
    }
    void importedHistoryExcludesIdentityOnlyCommitAndKeepsRepeatedAppCheckpoints() {
        QTemporaryDir directory; Workspace workspace(directory.path()); QString error;
        const auto id=workspace.createProject("Imported","Source",&error,"gtk4-v1",Workspace::InitialSource::Import);
        auto state=workspace.load(id); state["import"]=QJsonObject{{"status","readyToRun"},{"previewReady",false}};
        QVERIFY(workspace.save(id,state)); QVERIFY(workspace.history(id).isEmpty());
        QFile starter(":/templates/App.gtk.json"); QVERIFY(starter.open(QIODevice::ReadOnly));
        const auto source=QString::fromUtf8(starter.readAll());
        QVERIFY(workspace.applySource(id,source,"First preview",&error)); QCOMPARE(workspace.history(id).size(),1);
        QVERIFY(workspace.applySource(id,source,"Keep this version",&error)); const auto history=workspace.history(id);
        QCOMPARE(history.size(),2);
        for (const auto &entry:history) QCOMPARE(workspace.sourceAt(id,entry.toObject()["checkpoint"].toString(),&error),source);
    }
    void importClarificationUsesNormalChatAndRetriesKeepOneProject() {
        QTemporaryDir directory;
        const auto helper=directory.path()+"/import-helper";
        const auto agent=directory.path()+"/agent";
        const auto shell=QStandardPaths::findExecutable("sh");
        auto helperReply=[&](const QJsonObject &reply) {
            return Workspace::writeFile(helper,("#!"+shell+"\ncat >/dev/null\nsleep 0.1\ncat <<'REPLY'\n").toUtf8()
                +QJsonDocument(reply).toJson(QJsonDocument::Compact)+"\nREPLY\n")
                && QFile::setPermissions(helper,QFile::ReadOwner|QFile::WriteOwner|QFile::ExeOwner);
        };
        const auto previous=qgetenv("CENTAUR_GTK_IMPORT_TOOL"); qputenv("CENTAUR_GTK_IMPORT_TOOL",helper.toUtf8());
        auto cleanup=qScopeGuard([previous] { if (previous.isNull()) qunsetenv("CENTAUR_GTK_IMPORT_TOOL"); else qputenv("CENTAUR_GTK_IMPORT_TOOL",previous); });
        AgentOverride override(agent);
        const QJsonObject diagnostic{{"operation","clone"},{"category","dns"},{"exitCode",128},{"attempts",3},
            {"detail","Could not resolve host: github.com"}};
        QVERIFY(helperReply({{"ok",false},{"message","Repository unavailable; please retry."},{"diagnostic",diagnostic}}));
        Controller controller(directory.path()+"/data"); controller.start(); controller.setAuthor("Matt");
        const QJsonObject source{{"type","folder"},{"location",directory.path()}};
        controller.importGtkProject({{"name","Friendly name"},{"source",source},{"instructions","Make a CSS/JS staging version."}});
        QTRY_COMPARE(controller.projects().size(),1);
        QTRY_VERIFY(!controller.projectId().isEmpty());
        const auto id=controller.projectId();
        QTRY_VERIFY(controller.updateBlocked());
        QTRY_COMPARE(controller.project()["import"].toMap()["status"].toString(),QString("awaitingAnswer"));
        QVERIFY(!controller.project().contains("importLocal"));
        QVERIFY(!QJsonDocument::fromVariant(controller.project()).toJson().contains("Could not resolve host"));
        Workspace debugWorkspace(controller.dataRoot());
        QFile debugLog(debugWorkspace.projectPath(id)+"/.centaur/import-debug.jsonl");
        QVERIFY(debugLog.open(QIODevice::ReadOnly));
        QCOMPARE(QJsonDocument::fromJson(debugLog.readLine()).object()["diagnostic"].toObject(),diagnostic);
        QCOMPARE(debugLog.permissions() & (QFile::ReadGroup|QFile::WriteGroup|QFile::ReadOther|QFile::WriteOther),QFile::Permissions());
        QVERIFY(writeAgentReply(agent,{{"kind","question"},{"message","Which screen should I reproduce first?"}}));
        QVERIFY(helperReply({{"ok",true},{"framework","iOS / Swift"},{"paths",QJsonArray{"App.swift"}},
            {"files",QJsonObject{{"App.swift","import SwiftUI"}}},{"candidate",false},{"fileCount",1}}));
        controller.importAction("retryImport",source);
        QTRY_COMPARE(controller.project()["import"].toMap()["status"].toString(),QString("awaitingAnswer"));
        QTRY_VERIFY(!controller.agentBusy());
        QCOMPARE(controller.projectId(),id); QCOMPARE(controller.projects().size(),1);
        QCOMPARE(controller.project()["import"].toMap()["instructions"].toString(),QString("Make a CSS/JS staging version."));
        const auto before=controller.project()["messages"].toList().size();
        QVERIFY(writeAgentReply(agent,{{"kind","question"},{"message","I’ll start with the home screen."}}));
        QVERIFY(controller.sendMessage("The home screen, please.")); // No @mention required.
        QTRY_VERIFY(controller.project()["messages"].toList().size()>=before+2);
        QTRY_VERIFY(!controller.agentBusy());
        QCOMPARE(controller.project()["messages"].toList().last().toMap()["text"].toString(),QString("I’ll start with the home screen."));
        QCOMPARE(controller.projects().size(),1);
    }
    void importFailuresReachAgentAndRetryUsesSavedSourceWithOneSharedBudget() {
        QTemporaryDir directory;
        const auto shell=QStandardPaths::findExecutable("sh");
        const auto helper=directory.path()+"/helper",agent=directory.path()+"/agent",calls=directory.path()+"/calls",capture=directory.path()+"/capture";
        const QJsonObject failure{{"ok",false},{"networkAttempts",3},{"diagnostic",QJsonObject{{"category","dns"},{"detail","PRIVATE HELPER OUTPUT"},{"exitCode",128}}}};
        QVERIFY(Workspace::writeFile(helper,("#!"+shell+"\ncat >>'"+calls+"'\nprintf '\\n' >>'"+calls+"'\ncat <<'REPLY'\n").toUtf8()
            +QJsonDocument(failure).toJson(QJsonDocument::Compact)+"\nREPLY\n"));
        QVERIFY(QFile::setPermissions(helper,QFile::ReadOwner|QFile::WriteOwner|QFile::ExeOwner));
        QVERIFY(writeAgentReply(agent,{{"kind","retry"},{"operation","acquire"},{"message","Try the same source."}},
            ("for arg; do case \"$arg\" in @*) cat \"${arg#@}\" >>'"+capture+"';; esac; done\n").toUtf8()));
        const auto previous=qgetenv("CENTAUR_GTK_IMPORT_TOOL"); qputenv("CENTAUR_GTK_IMPORT_TOOL",helper.toUtf8());
        auto cleanup=qScopeGuard([previous] { if (previous.isNull()) qunsetenv("CENTAUR_GTK_IMPORT_TOOL"); else qputenv("CENTAUR_GTK_IMPORT_TOOL",previous); });
        AgentOverride override(agent);
        Controller controller(directory.path()+"/data"); controller.start(); controller.setAuthor("Matt");
        controller.importGtkProject({{"name","Retry source"},{"source",QJsonObject{{"type","github"},{"location","https://github.com/example/app/tree/linux-nix"},{"branch","linux-nix"}}}});
        QTRY_COMPARE(controller.project()["import"].toMap()["status"].toString(),QString("awaitingAnswer"));
        QTRY_VERIFY(!controller.agentBusy());
        Workspace workspace(controller.dataRoot()); const auto id=controller.projectId(); auto state=workspace.load(id);
        const auto local=state["importLocal"].toObject(); QCOMPARE(local["networkRemaining"].toInt(),0); QCOMPARE(local["automaticRetries"].toInt(),1);
        QCOMPARE(local["source"].toObject()["branch"].toString(),QString("linux-nix"));
        QCOMPARE(local["diagnostics"].toObject()["failure"].toObject()["category"].toString(),QString("dns"));
        QFile requests(calls); QVERIFY(requests.open(QIODevice::ReadOnly)); const auto operations=requests.readAll();
        QCOMPARE(operations.count("\"mode\":\"acquire\""),2); QCOMPARE(operations.count("\"branch\":\"linux-nix\""),2);
        QVERIFY(operations.contains("\"networkBudget\":6")); QVERIFY(operations.contains("\"networkBudget\":3"));
        QFile prompts(capture); QVERIFY(prompts.open(QIODevice::ReadOnly)); const auto context=prompts.readAll();
        QVERIFY(context.contains("\"category\":\"dns\"")); QVERIFY(context.contains("\"sourceAvailable\":false"));
        QVERIFY(!context.contains("PRIVATE HELPER OUTPUT")); QVERIFY(!controller.project().contains("importLocal"));
        QVERIFY(writeAgentReply(agent,{{"kind","question"},{"message","The connection needs attention."}}));
        QVERIFY(controller.sendMessage("What needs attention?")); // Existing composer; no mention.
        QTRY_VERIFY(!controller.agentBusy());
        QCOMPARE(controller.projectId(),id); QCOMPARE(controller.projects().size(),1);
    }
    void importInspectionResultsContinueAndDuplicateRequestsStop() {
        QTemporaryDir directory;
        const auto shell=QStandardPaths::findExecutable("sh");
        const auto helper=directory.path()+"/helper",agent=directory.path()+"/agent";
        const QJsonObject copied{{"ok",true},{"framework","Unknown"},{"paths",QJsonArray{"apps/manifest.unknown"}},
            {"files",QJsonObject()},{"fileCount",1},{"networkAttempts",0}};
        const QJsonObject inspected{{"ok",true},{"toolResult",QJsonObject{{"ok",true},{"operation","list"},
            {"data",QJsonObject{{"entries",QJsonArray{QJsonObject{{"path","apps"},{"type","directory"}}}}}}}}};
        QVERIFY(Workspace::writeFile(helper,("#!"+shell+"\nrequest=$(cat)\ncase \"$request\" in *'\"mode\":\"acquire\"'*)\ncat <<'REPLY'\n").toUtf8()
            +QJsonDocument(copied).toJson(QJsonDocument::Compact)+"\nREPLY\n;; *)\ncat <<'REPLY'\n"
            +QJsonDocument(inspected).toJson(QJsonDocument::Compact)+"\nREPLY\n;; esac\n"));
        QVERIFY(QFile::setPermissions(helper,QFile::ReadOwner|QFile::WriteOwner|QFile::ExeOwner));
        const auto previous=qgetenv("CENTAUR_GTK_IMPORT_TOOL"); qputenv("CENTAUR_GTK_IMPORT_TOOL",helper.toUtf8());
        auto cleanup=qScopeGuard([previous] { if (previous.isNull()) qunsetenv("CENTAUR_GTK_IMPORT_TOOL"); else qputenv("CENTAUR_GTK_IMPORT_TOOL",previous); });
        AgentOverride override(agent);
        QVERIFY(writeAgentReply(agent,{{"kind","inspect"},{"message","Inspect the layout."},{"tool",QJsonObject{{"operation","list"},{"path",""}}}}));
        Controller controller(directory.path()+"/data"); controller.start(); controller.setAuthor("Matt");
        controller.importGtkProject({{"name","Unknown source"},{"source",QJsonObject{{"type","folder"},{"location",directory.path()}}}});
        QTRY_COMPARE(controller.project()["import"].toMap()["status"].toString(),QString("awaitingAnswer")); QTRY_VERIFY(!controller.agentBusy());
        Workspace workspace(controller.dataRoot()); auto state=workspace.load(controller.projectId()); const auto local=state["importLocal"].toObject();
        QCOMPARE(local["toolCount"].toInt(),1); QCOMPARE(local["diagnostics"].toObject()["results"].toArray().size(),1);
        QVERIFY(local["sourceAvailable"].toBool()); QVERIFY(!controller.project().contains("importLocal"));
        QVERIFY(controller.project()["messages"].toList().last().toMap()["text"].toString().contains("inspection limit"));
    }
    void isolatedImportFailureKeepsIdentityAndDisablesFurtherDiagnostics() {
        QTemporaryDir directory;
        const auto shell=QStandardPaths::findExecutable("sh");
        const auto helper=directory.path()+"/helper",agent=directory.path()+"/agent",capture=directory.path()+"/capture",count=directory.path()+"/count";
        const QJsonObject copied{{"ok",true},{"framework","Unknown"},{"fileCount",1},{"candidate",false}};
        const QJsonObject inspected{{"ok",true},{"toolResult",QJsonObject{{"ok",false},{"operation","runtime_version"},
            {"sourceAvailable",true},{"error",QJsonObject{{"code","isolation_unavailable"}}}}}};
        QVERIFY(Workspace::writeFile(helper,("#!"+shell+"\nrequest=$(cat)\ncase \"$request\" in *'\"mode\":\"acquire\"'*)\ncat <<'REPLY'\n").toUtf8()
            +QJsonDocument(copied).toJson(QJsonDocument::Compact)+"\nREPLY\n;; *)\ncat <<'REPLY'\n"
            +QJsonDocument(inspected).toJson(QJsonDocument::Compact)+"\nREPLY\n;; esac\n"));
        QVERIFY(QFile::setPermissions(helper,QFile::ReadOwner|QFile::WriteOwner|QFile::ExeOwner));
        const auto first=QJsonDocument(QJsonObject{{"kind","inspect"},{"message","Check the diagnostic runtime."},{"tool",QJsonObject{{"operation","runtime_version"},{"runtime","python"}}}}).toJson(QJsonDocument::Compact);
        const auto second=QJsonDocument(QJsonObject{{"kind","question"},{"message","I can continue inspecting the files."}}).toJson(QJsonDocument::Compact);
        QVERIFY(Workspace::writeFile(agent,("#!"+shell + ompVersionCheck+"\nfor arg; do case \"$arg\" in @*) cat \"${arg#@}\" >>'"+capture+"';; esac; done\nif test -f '"+count+"'; then\ncat <<'REPLY'\n").toUtf8()
            +second+"\nREPLY\nelse\n"+("touch '"+count+"'\ncat <<'REPLY'\n").toUtf8()+first+"\nREPLY\nfi\n"));
        QVERIFY(QFile::setPermissions(agent,QFile::ReadOwner|QFile::WriteOwner|QFile::ExeOwner));
        const auto previous=qgetenv("CENTAUR_GTK_IMPORT_TOOL"),sandbox=qgetenv("CENTAUR_IMPORT_SANDBOX");
        qputenv("CENTAUR_GTK_IMPORT_TOOL",helper.toUtf8()); qputenv("CENTAUR_IMPORT_SANDBOX","/packaged-sandbox");
        auto cleanup=qScopeGuard([previous,sandbox] {
            if (previous.isNull()) qunsetenv("CENTAUR_GTK_IMPORT_TOOL"); else qputenv("CENTAUR_GTK_IMPORT_TOOL",previous);
            if (sandbox.isNull()) qunsetenv("CENTAUR_IMPORT_SANDBOX"); else qputenv("CENTAUR_IMPORT_SANDBOX",sandbox);
        });
        AgentOverride override(agent);
        Controller controller(directory.path()+"/data"); controller.start(); controller.setAuthor("Matt");
        controller.importGtkProject({{"name","Isolated check"},{"source",QJsonObject{{"type","folder"},{"location",directory.path()}}}});
        QTRY_COMPARE(controller.project()["import"].toMap()["status"].toString(),QString("awaitingAnswer")); QTRY_VERIFY(!controller.agentBusy());
        Workspace workspace(controller.dataRoot());const auto state=workspace.load(controller.projectId());
        const auto local=state["importLocal"].toObject(); QVERIFY(local["isolationUnavailable"].toBool());
        const auto observation=local["diagnostics"].toObject()["results"].toArray().first().toObject();
        QCOMPARE(observation["attempt"],state["import"].toObject()["storage"]); QCOMPARE(observation["epoch"],state["epoch"]);
        QVERIFY(!observation["operationId"].toString().isEmpty()); QVERIFY(!observation["requestId"].toString().isEmpty());
        QFile prompts(capture); QVERIFY(prompts.open(QIODevice::ReadOnly));const auto context=prompts.readAll();
        QVERIFY(context.contains("\"isolatedDiagnostics\":true")); QVERIFY(context.contains("\"isolatedDiagnostics\":false"));
        QVERIFY(context.contains("\"terminal\":false")); QVERIFY(!controller.project().contains("importLocal"));
    }
    void cancellingImportDiscardsLateAcquisition() {
        QTemporaryDir directory;
        const auto shell=QStandardPaths::findExecutable("sh"),helper=directory.path()+"/helper",agent=directory.path()+"/agent";
        QVERIFY(Workspace::writeFile(helper,("#!"+shell+"\ntrap '' TERM\ncat >/dev/null\nsleep 0.4\nprintf '%s\\n' '{\"ok\":true,\"fileCount\":1,\"candidate\":false,\"networkAttempts\":0}'\n").toUtf8()));
        QVERIFY(QFile::setPermissions(helper,QFile::ReadOwner|QFile::WriteOwner|QFile::ExeOwner));
        QVERIFY(writeAgentReply(agent,{{"kind","question"},{"message","Late work must not reach me."}}));
        const auto previous=qgetenv("CENTAUR_GTK_IMPORT_TOOL"); qputenv("CENTAUR_GTK_IMPORT_TOOL",helper.toUtf8());
        auto cleanup=qScopeGuard([previous] { if (previous.isNull()) qunsetenv("CENTAUR_GTK_IMPORT_TOOL"); else qputenv("CENTAUR_GTK_IMPORT_TOOL",previous); });
        AgentOverride override(agent);
        Controller controller(directory.path()+"/data"); controller.start(); controller.setAuthor("Matt");
        controller.importGtkProject({{"name","Stopped copy"},{"source",QJsonObject{{"type","folder"},{"location",directory.path()}}}});
        QTRY_COMPARE(controller.project()["import"].toMap()["status"].toString(),QString("fetching"));
        controller.cancelAgent();
        QTRY_COMPARE(controller.project()["import"].toMap()["status"].toString(),QString("interrupted"));
        QTRY_VERIFY(!controller.updateBlocked());
        QCOMPARE(controller.project()["import"].toMap()["status"].toString(),QString("interrupted"));
        Workspace workspace(controller.dataRoot()); const auto local=workspace.load(controller.projectId())["importLocal"].toObject();
        QVERIFY(!local.contains("pending")); QVERIFY(!local["sourceAvailable"].toBool());
        for (const auto &message:controller.project()["messages"].toList())
            QVERIFY(message.toMap()["text"].toString()!="Late work must not reach me.");
    }
    void gtkProjectsKeepTheirFormatHistoryAndAgentPolicy() {
        QTemporaryDir dir;
        const auto agentPath = dir.path() + "/agent";
        const auto checker = dir.path() + "/checker";
        QVERIFY(Workspace::writeFile(checker, ("#!" + QStandardPaths::findExecutable("sh") + "\nexit 0\n").toUtf8()));
        QVERIFY(QFile::setPermissions(checker, QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner));
        const auto previous = qgetenv("CENTAUR_GTK_RUNNER");
        qputenv("CENTAUR_GTK_RUNNER", checker.toUtf8());
        auto cleanup = qScopeGuard([previous] { if (previous.isNull()) qunsetenv("CENTAUR_GTK_RUNNER"); else qputenv("CENTAUR_GTK_RUNNER", previous); });
        AgentOverride override(agentPath);
        Workspace workspace(dir.path());
        QString error;
        const auto id = workspace.createProject("GTK family", "A previously saved GTK app", &error, "gtk4-v1");
        QVERIFY(!id.isEmpty());
        Controller host(dir.path()); host.start(); host.setAuthor("Matt"); host.openProject(id);
        const auto original = workspace.source(id);
        auto bundle = QJsonDocument::fromJson(original.toUtf8()).object();
        QCOMPARE(bundle["format"].toString(), QString("gtk4-v1"));
        QCOMPARE(host.project()["appFormat"].toString(), QString("gtk4-v1"));
        QVERIFY(QFileInfo::exists(workspace.projectPath(id) + "/App.gtk.json"));
        QVERIFY(!QFileInfo::exists(workspace.projectPath(id) + "/App.qml"));
        const auto checkpoint = workspace.history(id).first().toObject()["checkpoint"].toString();
        auto files = bundle["files"].toObject();
        files["app.ui"] = files["app.ui"].toString().replace("Family board", "Family Planner"); bundle["files"] = files;
        QJsonObject reply{{"kind", "proposal"}, {"message", "Change the title"}, {"conflict", QJsonValue::Null}, {"gtk", bundle}};
        QVERIFY(!Agent::parseReply(QJsonDocument(reply).toJson(), &error).isEmpty());
        auto invalid = reply; invalid["qml"] = "Item {}";
        QVERIFY(Agent::parseReply(QJsonDocument(invalid).toJson(), &error).isEmpty());
        QVERIFY(writeAgentReply(agentPath, reply));
        QVERIFY(host.sendMessage("@centaur Change the title"));
        QTRY_COMPARE_WITH_TIMEOUT(host.project()["revision"].toInt(), 2, 10000);
        QCOMPARE(workspace.projects().size(), 1);
        QVERIFY(workspace.source(id).contains("Family Planner"));
        QVERIFY(host.project()["proposal"].toMap().isEmpty()); // No author approval step.
        QVERIFY(writeAgentReply(agentPath, {{"kind", "restore"}, {"message", "Restore the starting app"}, {"conflict", QJsonValue::Null}, {"checkpoint", checkpoint}}));
        host.sendMessage("@centaur Rewind to the beginning");
        QTRY_COMPARE_WITH_TIMEOUT(host.project()["revision"].toInt(), 3, 10000);
        QCOMPARE(QJsonDocument::fromJson(workspace.source(id).toUtf8()), QJsonDocument::fromJson(original.toUtf8()));
        host.createProject("Preserved Qt app", "");
        QVERIFY(QFileInfo::exists(workspace.projectPath(host.projectId()) + "/App.qml"));
        QCOMPARE(workspace.source(id), QString::fromUtf8(QJsonDocument(QJsonDocument::fromJson(original.toUtf8()).object()).toJson(QJsonDocument::Compact)));
    }
    void projectCardActionsPreserveIdentityAndUpdateOtherWindows() {
        QTemporaryDir dir;
        Controller host(dir.path()); host.start(); host.setAuthor("Matt");
        host.createProject("Family board", "Our app");
        const auto id = host.projectId();
        QVERIFY(!id.isEmpty());
        Workspace workspace(dir.path());
        const auto source = workspace.source(id);
        const auto history = workspace.history(id);
        host.sendMessage("Keep this conversation");
        host.createProject("Another app", "");
        const auto other = host.projectId();
        host.openProject(id);
        Controller guest(dir.path()); guest.start(); guest.setAuthor("Saori");
        QTRY_COMPARE(guest.projects().size(), 2);
        guest.openProject(id);
        guest.renameProject(id, "  Family Planner  ");
        QTRY_COMPARE(host.project().value("name").toString(), QString("Family Planner"));
        QTRY_COMPARE(guest.project().value("name").toString(), QString("Family Planner"));
        QCOMPARE(host.projectId(), id);
        QCOMPARE(workspace.projects().size(), 2);
        QCOMPARE(workspace.source(id), source);
        QCOMPARE(workspace.history(id), history);
        QCOMPARE(workspace.load(id)["messages"].toArray().size(), 1);
        QSignalSpy errors(&host, &Controller::error);
        host.renameProject(id, "   ");
        host.renameProject(id, QString(101, 'x'));
        QCOMPARE(errors.size(), 2);
        QCOMPARE(workspace.load(id)["name"].toString(), QString("Family Planner"));
        host.deleteProject("../projects");
        QCOMPARE(errors.size(), 3);
        QCOMPARE(workspace.projects().size(), 2);
        guest.deleteProject(id);
        QTRY_VERIFY(host.projectId().isEmpty());
        QTRY_VERIFY(guest.projectId().isEmpty());
        QTRY_COMPARE(guest.projects().size(), 1);
        QCOMPARE(workspace.projects().size(), 1);
        QVERIFY(!QFileInfo::exists(workspace.projectPath(id)));
        QVERIFY(QFileInfo::exists(workspace.projectPath(other) + "/App.qml"));
        QVERIFY(QFileInfo::exists(dir.path() + "/trash/" + id + "/.centaur/state.json"));
        host.deleteProject(id); // Stale menus must not affect another project.
        QCOMPARE(errors.size(), 4);
        QCOMPARE(workspace.projects().size(), 1);
    }
    void gridAndIdentityPreferencesPersist() {
        QTemporaryDir dir;
        {
            Controller controller(dir.path());
            QCOMPARE(controller.gridSize(), 8);
            QCOMPARE(controller.gridOpacity(), 50);
            QCOMPARE(controller.gridColor(), QColor("#BAE6FF"));
            QVERIFY(!controller.gridEnabled());
            controller.setAuthor("Matt");
            controller.setGridSize(12); controller.setGridOpacity(70);
            controller.setGridColor(QColor("#aabbcc")); controller.setGridEnabled(true);
        }
        Controller reopened(dir.path());
        if (!qEnvironmentVariableIsSet("CENTAUR_AUTHOR")) QCOMPARE(reopened.author(), QString("Matt"));
        QCOMPARE(reopened.gridSize(), 12); QCOMPARE(reopened.gridOpacity(), 70);
        QCOMPARE(reopened.gridColor(), QColor("#aabbcc")); QVERIFY(reopened.gridEnabled());
        reopened.setGridSize(0); QCOMPARE(reopened.gridSize(), 2);
        reopened.setGridSize(100); QCOMPARE(reopened.gridSize(), 64);
        reopened.setGridOpacity(-1); QCOMPARE(reopened.gridOpacity(), 0);
        reopened.setGridOpacity(101); QCOMPARE(reopened.gridOpacity(), 100);
        reopened.setGridColor(QColor()); QCOMPARE(reopened.gridColor(), QColor("#aabbcc"));
    }
    void gtkModelPreferencePersistsWithoutChangingOmpConfiguration() {
        QTemporaryDir dir;
        Controller controller(dir.path());
        QVERIFY(controller.setSelectedModel("fixture/model-from-live-catalog"));
        Controller reopened(dir.path());
        QCOMPARE(reopened.selectedModel(), QString("fixture/model-from-live-catalog"));
        QTemporaryDir broken;
        QVERIFY(QDir().mkpath(broken.path()+"/preferences.ini"));
        Controller unwritable(broken.path());
        QVERIFY(!unwritable.setSelectedModel("fixture/model"));
        QVERIFY(!unwritable.preferencesSaved());
    }
    void gtkModelSelectionReachesTheExistingHostWithoutRestart() {
        QTemporaryDir dir;
        const auto agentPath=dir.path()+"/agent";
        const auto arguments=dir.path()+"/arguments";
        const auto setup=("printf '%s\\n' \"$@\" > '"+arguments+"'\n").toUtf8();
        QVERIFY(writeAgentReply(agentPath, {{"kind","question"},{"message","Using the selected model."}},setup));
        AgentOverride override(agentPath);
        Controller host(dir.path()); host.start(); host.setAuthor("Matt");
        host.createGtkProject("Model preference", "");
        QVERIFY(!host.projectId().isEmpty());
        QVERIFY(host.setSelectedModel("fixture/first"));
        QVERIFY(host.sendMessage("@centaur First request"));
        QTRY_VERIFY(QFileInfo::exists(arguments));
        QTRY_VERIFY(!host.agentBusy());
        QFile first(arguments); QVERIFY(first.open(QIODevice::ReadOnly));
        QVERIFY(first.readAll().contains("--model\nfixture/first\n")); first.close();
        QVERIFY(QFile::remove(arguments));
        QVERIFY(host.setSelectedModel("fixture/second"));
        QVERIFY(host.sendMessage("@centaur Second request"));
        QTRY_VERIFY(QFileInfo::exists(arguments));
        QTRY_VERIFY(!host.agentBusy());
        QFile second(arguments); QVERIFY(second.open(QIODevice::ReadOnly));
        const auto args=second.readAll();
        QVERIFY(args.contains("--model\nfixture/second\n"));
        QVERIFY(args.contains("--no-tools\n") && args.contains("--no-extensions\n"));
    }
    void gtkUsesCentaurForExistingAndNewProjectsWithoutRewritingPastMessages() {
        QTemporaryDir dir;
        QSettings preferences(dir.filePath("preferences.ini"), QSettings::IniFormat);
        preferences.setValue("agent/name", "atlas"); preferences.sync();
        Workspace workspace(dir.path()); QString error;
        const auto id=workspace.createProject("Previously named", "", &error, "gtk4-v1");
        QVERIFY2(!id.isEmpty(), qPrintable(error));
        auto state=workspace.load(id);
        QCOMPARE(state["agentName"].toString(), QString("centaur"));
        const QJsonObject past{{"author","atlas"},{"kind","agent"},{"text","Earlier reply"}};
        state["agentName"]="atlas";
        state["messages"]=QJsonArray{past};
        QVERIFY(workspace.save(id, state, &error));
        const auto fake=dir.filePath("omp");
        QVERIFY(writeAgentReply(fake, {{"kind","question"},{"message","New reply"}}));
        AgentOverride override(fake);
        Controller host(dir.path()); host.start(); host.openProject(id);
        QCOMPARE(host.project().value("agentName").toString(), QString("centaur"));
        QVERIFY(host.sendMessage("@atlas Ordinary chat"));
        QVERIFY(host.sendMessage("@centaur Reply please"));
        QTRY_COMPARE(workspace.load(id)["messages"].toArray().size(), 4);
        const auto messages=workspace.load(id)["messages"].toArray();
        QCOMPARE(messages.first().toObject(), past);
        QCOMPARE(messages.last().toObject()["text"].toString(), QString("New reply"));
        QCOMPARE(messages.last().toObject()["author"].toString(), QString("centaur"));
    }
    void gridAndOriginalSvgDoNotInterceptInput() {
        DesignGrid grid;
        grid.setSize(QSizeF(24, 24)); grid.setOrigin(QPointF(3, 5));
        QCOMPARE(grid.acceptedMouseButtons(), Qt::NoButton);
        QImage image(24, 24, QImage::Format_ARGB32_Premultiplied); image.fill(Qt::transparent);
        QPainter painter(&image); grid.paint(&painter); painter.end();
        QCOMPARE(image.pixelColor(0, 0).alpha(), 0);
        QCOMPARE(image.pixelColor(3, 0), grid.color());
        QCOMPARE(image.pixelColor(0, 5), grid.color());
        SvgIcon icon;
        icon.setSize(QSizeF(32, 32)); icon.setSource(QUrl("qrc:/assets/dialogue/project-icon-default.svg"));
        icon.setColor(QColor("#6b6b6b"));
        QCOMPARE(icon.acceptedMouseButtons(), Qt::NoButton);
        QImage rendered(32, 32, QImage::Format_ARGB32_Premultiplied); rendered.fill(Qt::transparent);
        QPainter svgPainter(&rendered); icon.paint(&svgPainter); svgPainter.end();
        QCOMPARE(rendered.pixelColor(0, 0).alpha(), 0);
        bool found = false;
        for (int y = 0; y < 32; ++y) for (int x = 0; x < 32; ++x) if (rendered.pixelColor(x, y).alpha() > 200) {
            const auto color = rendered.pixelColor(x, y);
            QCOMPARE(color.red(), 107); QCOMPARE(color.green(), 107); QCOMPARE(color.blue(), 107); found = true;
        }
        QVERIFY(found);
    }
    void interRendersTextAndControlsWithoutSystemInstallation() {
        QCOMPARE(QGuiApplication::font().family(), QString("Inter"));
        for (auto weight : {QFont::Normal, QFont::DemiBold, QFont::Bold}) {
            QFont font("Inter"); font.setWeight(weight);
            const QFontInfo resolved(font);
            QCOMPARE(resolved.family(), QString("Inter"));
            QCOMPARE(resolved.weight(), weight);
        }
        QQmlEngine engine;
        QQmlComponent component(&engine);
        component.setData("import QtQuick\nimport QtQuick.Controls.Basic\nItem {\n"
            "Text { objectName: 'heading'; text: 'Family planner'; font.weight: Font.DemiBold; "
                "property string renderedFamily: fontInfo.family }\n"
            "TextEdit { objectName: 'chat'; text: 'Hello family'; font.pointSize: 12.5 }\n"
            "Button { objectName: 'button'; text: 'Add' }\n"
            "TextField { objectName: 'field'; placeholderText: 'Add a task' }\n"
            "CheckBox { objectName: 'checkbox'; text: 'Plan something' }\n}", QUrl("qrc:/font-check.qml"));
        QScopedPointer<QObject> root(component.create());
        QVERIFY2(root, qPrintable(component.errorString()));
        for (const auto *name : {"heading", "chat", "button", "field", "checkbox"}) {
            const auto item = root->findChild<QObject *>(QString::fromLatin1(name));
            QVERIFY(item);
            QCOMPARE(QFontInfo(qvariant_cast<QFont>(item->property("font"))).family(), QString("Inter"));
        }
        QCOMPARE(root->findChild<QObject *>("heading")->property("renderedFamily").toString(), QString("Inter"));
        QVERIFY(!QFontDatabase::styles("Inter").isEmpty());
    }
    void typefacesSwitchAboveTwelvePointsWithoutChangingSizeOrWeight() {
        TypefaceSelector selector;
        QCOMPARE(selector.familyForSize(12, -1), QString("Inter"));
        QCOMPARE(selector.familyForSize(12.5, -1), QString("Inter Tight"));
        for (auto weight : {QFont::Normal, QFont::DemiBold, QFont::Bold}) {
            QFont font("Inter Tight"); font.setWeight(weight); font.setPointSizeF(14);
            const QFontInfo resolved(font);
            QCOMPARE(resolved.family(), QString("Inter Tight")); QCOMPARE(resolved.weight(), weight);
        }
        QQmlEngine engine; QSignalSpy warnings(&engine, &QQmlEngine::warnings);
        QQmlComponent component(&engine);
        component.setData("import QtQuick\nimport Centaur.Typography 1.0\n"
            "Item { property real textSize: 12; TypefaceSelector { id: fonts } "
            "Text { objectName: 'text'; text: 'Family planner'; font.pointSize: parent.textSize; "
            "font.family: fonts.familyForSize(parent.textSize, -1); font.weight: Font.DemiBold } }", QUrl("qrc:/typeface-check.qml"));
        QScopedPointer<QObject> root(component.create()); QVERIFY2(root, qPrintable(component.errorString()));
        const auto text = root->findChild<QObject *>("text"); QVERIFY(text);
        QCOMPARE(qvariant_cast<QFont>(text->property("font")).family(), QString("Inter"));
        root->setProperty("textSize", 12.5);
        auto font = qvariant_cast<QFont>(text->property("font"));
        QCOMPARE(QFontInfo(font).family(), QString("Inter Tight")); QCOMPARE(font.pointSizeF(), 12.5); QCOMPARE(font.weight(), QFont::DemiBold);
        root->setProperty("textSize", 12);
        QCOMPARE(qvariant_cast<QFont>(text->property("font")).family(), QString("Inter"));
        QVERIFY(warnings.isEmpty());
    }
    void projectsArePersistentGitRepos() {
        QTemporaryDir dir;
        Workspace workspace(dir.path());
        QString error;
        const auto id = workspace.createProject("Family board", "Make it together", &error);
        QVERIFY2(!id.isEmpty(), qPrintable(error));
        QVERIFY(QFile::exists(workspace.projectPath(id) + "/.git/HEAD"));
        QVERIFY(workspace.source(id).contains("QtQuick"));
        QCOMPARE(workspace.projects().size(), 1);
        Workspace reopened(dir.path());
        QCOMPARE(reopened.load(id)["name"].toString(), QString("Family board"));
        QVERIFY(workspace.createProject("   ", "", &error).isEmpty());
        QVERIFY(workspace.projectPath("../../etc").isEmpty());
        QVERIFY(workspace.load("../../etc").isEmpty());
    }
    void checkpointsPreservePreviousSource() {
        QTemporaryDir dir;
        Workspace workspace(dir.path());
        QString error;
        auto id = workspace.createProject("Test", "", &error);
        const auto old = workspace.source(id);
        const auto next = QString("import QtQuick\nRectangle { width: 520; height: 640; color: 'blue' }");
        QVERIFY2(workspace.applySource(id, next, "Try blue", &error), qPrintable(error));
        QCOMPARE(workspace.source(id), next);
        QFile previous(workspace.projectPath(id) + "/.centaur/previous.qml");
        QVERIFY(previous.open(QIODevice::ReadOnly));
        QCOMPARE(QString::fromUtf8(previous.readAll()), old);
    }
    void starterWindowsReuseOneProject_data() {
        QTest::addColumn<bool>("existingProject");
        QTest::newRow("new workspace") << false;
        QTest::newRow("existing project") << true;
    }
    void starterWindowsReuseOneProject() {
        QFETCH(bool, existingProject);
        QTemporaryDir dir;
        Workspace workspace(dir.path());
        QString id;
        {
            Controller host(dir.path()); host.start();
            if (existingProject) {
                host.createProject("Family planner", "An existing app");
                id = host.projectId();
                QVERIFY(!id.isEmpty());
            }
            Controller firstGuest(dir.path()); firstGuest.start();
            Controller secondGuest(dir.path()); secondGuest.start();
            // Match main(): --demo runs before guests receive their first list.
            QVERIFY(firstGuest.projects().isEmpty());
            QVERIFY(secondGuest.projects().isEmpty());
            firstGuest.openStarterProject();
            secondGuest.openStarterProject();
            host.openStarterProject();
            if (id.isEmpty()) id = host.projectId();
            QVERIFY(!id.isEmpty());
            QTRY_COMPARE(firstGuest.projectId(), id);
            QTRY_COMPARE(secondGuest.projectId(), id);
            QCOMPARE(host.projects().size(), 1);
            QCOMPARE(firstGuest.projects().size(), 1);
            QCOMPARE(secondGuest.projects().size(), 1);
            QCOMPARE(workspace.projects().size(), 1);
            QCOMPARE(workspace.projects().first().toMap()["id"].toString(), id);
            host.closeProject();
            host.openStarterProject();
            QCOMPARE(host.projectId(), id);
        }
        Controller reopened(dir.path()); reopened.start(); reopened.openStarterProject();
        QCOMPARE(reopened.projectId(), id);
        QCOMPARE(workspace.projects().size(), 1);
        // Explicitly creating a different project remains available.
        reopened.createProject("Another app", "");
        QVERIFY(reopened.projectId() != id);
        QCOMPARE(workspace.projects().size(), 2);
    }
    void savedHistoryPreservesExactSources() {
        QTemporaryDir dir;
        Workspace workspace(dir.path());
        QString error;
        const auto id = workspace.createProject("History", "", &error);
        QVERIFY2(!id.isEmpty(), qPrintable(error));
        const auto initial = workspace.source(id);
        const auto first = workspace.history(id, &error);
        QCOMPARE(first.size(), 1);
        const auto initialCheckpoint = first.first().toObject()["checkpoint"].toString();
        const auto blue = QString("import QtQuick\nRectangle { width: 520; height: 640; color: 'blue' }\n");
        QVERIFY(workspace.applySource(id, blue, "Make the background blue", &error));
        const auto history = workspace.history(id, &error);
        QCOMPARE(history.size(), 2);
        QCOMPARE(history.first().toObject()["summary"].toString(), QString("Make the background blue"));
        QVERIFY(!history.first().toObject()["time"].toString().isEmpty());
        QCOMPARE(workspace.sourceAt(id, initialCheckpoint, &error), initial);
        QCOMPARE(workspace.sourceAt(id, history.first().toObject()["checkpoint"].toString(), &error), blue);
        QVERIFY(workspace.sourceAt(id, "HEAD~1:../../outside", &error).isEmpty());
        const auto other = workspace.createProject("Other project", "", &error);
        const auto foreignCheckpoint = workspace.history(other).first().toObject()["checkpoint"].toString();
        QVERIFY(workspace.sourceAt(id, foreignCheckpoint, &error).isEmpty());
        QCOMPARE(workspace.source(id), blue);
    }
    void agentResponsesAreValidated() {
        QString error;
        QVERIFY(Agent::parseReply("not json", &error).isEmpty());
        QVERIFY(Agent::parseReply(R"({"kind":"proposal","message":"Done"})", &error).isEmpty());
        QVERIFY(Agent::parseReply(R"({"kind":"anything","message":"Done"})", &error).isEmpty());
        const QJsonObject compatible{{"kind", "proposal"}, {"message", "Try blue"},
            {"conflict", QJsonValue::Null}, {"qml", "import QtQuick\nRectangle { color: 'blue' }"}};
        QVERIFY(!Agent::parseReply(QJsonDocument(compatible).toJson(), &error).isEmpty());
        auto missingClassification = compatible;
        missingClassification.remove("conflict");
        QVERIFY(Agent::parseReply(QJsonDocument(missingClassification).toJson(), &error).isEmpty());
        QJsonObject restore{{"kind", "restore"}, {"message", "Return to the blue background"},
            {"checkpoint", QString(40, 'a')}, {"conflict", QJsonValue::Null}};
        QVERIFY(!Agent::parseReply(QJsonDocument(restore).toJson(), &error).isEmpty());
        restore["checkpoint"] = "HEAD~1";
        QVERIFY(Agent::parseReply(QJsonDocument(restore).toJson(), &error).isEmpty());
        auto conflict = compatible;
        conflict["conflict"] = QJsonObject{{"reason", "Show all tasks versus hide completed tasks"},
            {"authors", QJsonArray{"Matt", "Saori"}}};
        QVERIFY(!Agent::parseReply(QJsonDocument(conflict).toJson(), &error).isEmpty());
        for (const auto &invalid : QJsonArray{
                 true, QJsonObject(),
                 QJsonObject{{"reason", "Opposing requests"}, {"authors", QJsonArray{"Matt"}}},
                 QJsonObject{{"reason", "Opposing requests"}, {"authors", QJsonArray{"Matt", "Matt"}}},
                 QJsonObject{{"reason", ""}, {"authors", QJsonArray{"Matt", "Saori"}}}}) {
            conflict["conflict"] = invalid;
            QVERIFY(Agent::parseReply(QJsonDocument(conflict).toJson(), &error).isEmpty());
        }
        QCOMPARE(Agent::parseReply("```json\n{\"kind\":\"question\",\"message\":\"Which is better?\"}\n```", &error)["kind"].toString(), QString("question"));
    }
    void gtkCreationPromptUsesNormalAgentAndNativeValidation() {
        for (const bool valid:{false,true}) {
            QTemporaryDir dir; Workspace workspace(dir.path());
            QFile fixture(":/templates/App.gtk.json"); QVERIFY(fixture.open(QIODevice::ReadOnly));
            auto bundle=QJsonDocument::fromJson(fixture.readAll()).object();
            auto files=bundle["files"].toObject(); auto ui=files["app.ui"].toString();
            ui.replace("Family board","Created clock"); files["app.ui"]=ui; bundle["files"]=files;
            const auto agentPath=dir.path()+"/agent",checker=dir.path()+"/checker";
            QVERIFY(writeAgentReply(agentPath,{{"kind","proposal"},{"message","Create the requested app"},{"conflict",QJsonValue::Null},{"gtk",bundle}},"sleep 0.4\n"));
            QVERIFY(Workspace::writeFile(checker,("#!"+QStandardPaths::findExecutable("sh")+"\nexit "+(valid ? "0" : "1")+"\n").toUtf8()));
            QVERIFY(QFile::setPermissions(checker,QFile::ReadOwner|QFile::WriteOwner|QFile::ExeOwner));
            const auto previous=qgetenv("CENTAUR_GTK_RUNNER"); qputenv("CENTAUR_GTK_RUNNER",checker.toUtf8());
            const auto restore=qScopeGuard([previous] { if(previous.isNull())qunsetenv("CENTAUR_GTK_RUNNER");else qputenv("CENTAUR_GTK_RUNNER",previous); });
            AgentOverride override(agentPath); Session session(dir.path()); session.start();
            session.send({{"type","create"},{"name","Clock"},{"description","Build a clock"},{"appFormat","gtk4-v1"},{"createPrompt","Build a clock"},{"author","Matt"}});
            QTRY_COMPARE(workspace.projects().size(),1);
            const auto id=workspace.projects().first().toMap()["id"].toString();
            QVERIFY(workspace.load(id)["creationPending"].toBool());
            if(valid) QTRY_COMPARE_WITH_TIMEOUT(workspace.load(id)["revision"].toInt(),2,5000);
            else QTRY_VERIFY_WITH_TIMEOUT(QJsonDocument(workspace.load(id)).toJson().contains("did not pass its native check"),5000);
            const auto state=workspace.load(id);
            QCOMPARE(state["creationPending"].toBool(),!valid);
            int requests=0;for(const auto &v:state["messages"].toArray())if(v.toObject()["kind"]=="human") {
                ++requests;QCOMPARE(v.toObject()["text"].toString(),QString("@centaur Build a clock"));
            }
            QCOMPARE(requests,1);
            QCOMPARE(workspace.source(id).contains("Created clock"),valid);
        }
    }
    void gtkCreationWithoutPromptKeepsConversationAndCanvasEmpty() {
        QTemporaryDir dir;Workspace workspace(dir.path());Session session(dir.path());session.start();
        session.send({{"type","create"},{"name","Empty prompt"},{"appFormat","gtk4-v1"},{"createPrompt"," "},{"author","Matt"}});
        QTRY_COMPARE(workspace.projects().size(),1);
        const auto id=workspace.projects().first().toMap()["id"].toString();
        const auto state=workspace.load(id);
        QVERIFY(state["creationPending"].toBool()); QVERIFY(state["messages"].toArray().isEmpty());
        QVERIFY(!QFileInfo::exists(workspace.projectPath(id)+"/App.gtk.json")); QVERIFY(workspace.history(id).isEmpty());
        QVERIFY(state["agentQueue"].toArray().isEmpty()); QCOMPARE(state["revision"].toInt(),1);
    }
    void focusedGtkEditsAreExactAtomicAndBoundToCurrentSource() {
        QFile fixture(":/templates/App.gtk.json"); QVERIFY(fixture.open(QIODevice::ReadOnly));
        const auto source=QString::fromUtf8(fixture.readAll());
        const auto original=QJsonDocument::fromJson(source.toUtf8()).object();
        const auto files=original["files"].toObject();
        QJsonObject patch{{"kind","patch"},{"message","Update the button title"},{"conflict",QJsonValue::Null},
            {"baseSha256",QString::fromLatin1(QCryptographicHash::hash(source.toUtf8(),QCryptographicHash::Sha256).toHex())},
            {"edits",QJsonArray{QJsonObject{{"file","app.ui"},{"find","Family board"},{"replace","Updated board"}}}}};
        QString error;
        const auto result=Agent::resolvePatch(patch,source,&error); QVERIFY2(!result.isEmpty(),qPrintable(error));
        QCOMPARE(result["kind"].toString(),QString("proposal")); QVERIFY(result["conflict"].isNull());
        const auto changed=result["gtk"].toObject();
        QCOMPARE(changed["width"],original["width"]); QCOMPARE(changed["designSystem"],original["designSystem"]);
        QCOMPARE(changed["files"].toObject()["app.py"],files["app.py"]);
        QCOMPARE(changed["files"].toObject()["style.css"],files["style.css"]);
        QVERIFY(changed["files"].toObject()["app.ui"].toString().contains("Updated board"));
        for (const auto &fault:QStringList{"stale","missing","ambiguous","outside","extra","noop","partial"}) {
            auto bad=patch; auto edits=bad["edits"].toArray(); auto edit=edits[0].toObject();
            if (fault=="stale") bad["baseSha256"]=QString(64,'0');
            if (fault=="missing") edit["find"]="no such source text";
            if (fault=="ambiguous") edit["find"]="Gtk";
            if (fault=="outside") edit["file"]="../credentials";
            if (fault=="extra") edit["command"]="unavailable";
            if (fault=="noop") edit["replace"]=edit["find"];
            edits[0]=edit;
            if (fault=="partial") edits.append(QJsonObject{{"file","app.py"},{"find","missing after a valid first edit"},{"replace","wrong"}});
            bad["edits"]=edits;
            QVERIFY2(Agent::resolvePatch(bad,source,&error).isEmpty(),qPrintable(fault));
            QCOMPARE(QJsonDocument::fromJson(source.toUtf8()).object(),original);
        }
        patch.remove("conflict"); QVERIFY(Agent::parseReply(QJsonDocument(patch).toJson(),&error).isEmpty());
    }
    void existingGtkPreviewContextKeepsCurrentEvidenceWithoutOldExcerpts() {
        const QJsonObject current{{"requestId","logical"},{"operation","read"},{"data",QJsonObject{{"files",QJsonObject{{"mic_on.svg","ORIGINAL SVG"}}}}}};
        const QJsonObject historical{{"requestId","previous"},{"operation","read"},{"data",QString(74000,'x')}};
        QJsonObject state{{"appFormat","gtk4-v1"},{"logicalRequestId","logical"},{"import",QJsonObject{{"previewReady",true},{"branch","linux-nix"}}},
            {"sourceInspection",QJsonObject{{"paths",QJsonArray{"LandlineNix/assets/mic_on.svg"}},{"files",QJsonObject{{"Old.swift",QString(74000,'a')}}}}},
            {"importDiagnostics",QJsonObject{{"results",QJsonArray{historical,current}},{"capabilities",QJsonObject{{"terminal",false}}}}},
            {"messages",QJsonArray{QJsonObject{{"author","Matt"},{"text","Hold the PTT button"},{"agentDiagnostics",QJsonObject{{"elapsedMs",180000}}}}}},
            {"decisions",QJsonArray{"Keep the existing app"}}};
        const auto compact=AgentPrompt::prepareContext(state);
        QVERIFY(!compact["sourceInspection"].toObject().contains("files"));
        QCOMPARE(compact["sourceInspection"].toObject()["paths"],state["sourceInspection"].toObject()["paths"]);
        QCOMPARE(compact["importDiagnostics"].toObject()["results"].toArray(),QJsonArray{current});
        QCOMPARE(compact["decisions"],state["decisions"]);
        QCOMPARE(compact["messages"].toArray()[0].toObject()["text"].toString(),QString("Hold the PTT button"));
        QVERIFY(!compact["messages"].toArray()[0].toObject().contains("agentDiagnostics"));
        QVERIFY(state["sourceInspection"].toObject().contains("files"));
        QVERIFY(state["messages"].toArray()[0].toObject().contains("agentDiagnostics"));
        QVERIFY(QJsonDocument(compact).toJson().size()<QJsonDocument(state).toJson().size()/20);
        auto pending=state; pending["import"]=QJsonObject{{"previewReady",false}};
        QCOMPARE(AgentPrompt::prepareContext(pending),pending);
    }
    void dimensionAndAnchorFailuresHavePreciseSafeCategories() {
        QFile f(":/templates/App.gtk.json"); QVERIFY(f.open(QIODevice::ReadOnly));
        const QString source=QString::fromUtf8(f.readAll());
        QJsonObject patch{{"kind","patch"},{"message","Change window"},{"conflict",QJsonValue::Null},
            {"baseSha256",QString::fromLatin1(QCryptographicHash::hash(source.toUtf8(),QCryptographicHash::Sha256).toHex())}};
        EditIssue issue; QString error;
        const auto rejects=[&](const QJsonObject &input,const QString &category,bool correctable) {
            QVERIFY(Agent::resolvePatch(input,source,&error,&issue).isEmpty());
            QCOMPARE(issue.category,category); QCOMPARE(issue.correctable,correctable);
        };
        const QJsonObject edit{{"file","app.ui"},{"find","Gtk"},{"replace","different"}};
        patch["edits"]=QJsonArray{edit}; rejects(patch,"anchor_ambiguous",true); QCOMPARE(issue.file,"app.ui");
        for (const QJsonValue &dimension:QJsonArray{119,4097,842.5,"842",true,QJsonValue::Null}) {
            patch["windowSize"]=QJsonObject{{"height",dimension}}; rejects(patch,"window_size",true);
        }
        patch.remove("windowSize"); patch["width"]=600; rejects(patch,"dimension_location",true); patch.remove("width");
        auto typo=edit; typo["file"]="app.css"; patch["edits"]=QJsonArray{typo}; rejects(patch,"unknown_file",true);
        auto forbidden=edit; forbidden["command"]="PRIVATE"; patch["edits"]=QJsonArray{typo,forbidden};
        rejects(patch,"unsupported_operation",false); QCOMPARE(issue.operation,2); QVERIFY(!issue.hint.contains("PRIVATE"));
    }
    void recoveryIsAtomicBoundedAndCancellable_data() {
        QTest::addColumn<QString>("scenario");
        QTest::addColumn<QString>("outcome");
        QTest::addColumn<int>("attempts");
        QTest::newRow("correct on second retry") << "success" << "committed" << 2;
        QTest::newRow("malformed three times") << "exhausted" << "recovery_exhausted" << 2;
        QTest::newRow("permission boundary") << "outside" << "agent_response_invalid" << 0;
        QTest::newRow("cancel during retry") << "cancel" << "cancelled" << 1;
        QTest::newRow("concurrent source change") << "concurrent" << "recovery_superseded" << 1;
        QTest::newRow("earlier work consumes the request budget") << "budget" << "recovery_deadline" << 0;
        QTest::newRow("total deadline") << "timeout" << "recovery_deadline" << 1;
        QTest::newRow("native syntax check") << "native" << "committed" << 1;
        QTest::newRow("checker permission failure") << "permission" << "permission_denied" << 0;
        QTest::newRow("clarification") << "question" << "clarification" << 1;
        QTest::newRow("conflict cannot disappear during repair") << "droppedVote" << "recovery_exhausted" << 2;
        QTest::newRow("whole replacement refused") << "replacement" << "recovery_scope" << 1;
    }
    void recoveryIsAtomicBoundedAndCancellable() {
        QFETCH(QString,scenario); QFETCH(QString,outcome); QFETCH(int,attempts);
        QTemporaryDir dir; Workspace workspace(dir.path()); QString error;
        const auto id=workspace.createProject("Recovery","",&error,"gtk4-v1");
        const auto source=workspace.source(id);
        const auto initial=QJsonDocument::fromJson(source.toUtf8()).object();
        const auto file=workspace.projectPath(id)+"/App.gtk.json";
        const auto agent=dir.path()+"/agent", checker=dir.path()+"/checker";
        QJsonObject patch{{"kind","patch"},{"message","Adjust the window"},{"conflict",QJsonValue::Null},
            {"baseSha256",QString::fromLatin1(QCryptographicHash::hash(source.toUtf8(),QCryptographicHash::Sha256).toHex())},
            {"edits",QJsonArray{}},{"windowSize",QJsonObject{{"width",600},{"height",842}}}};
        const auto writeReply=[&](const QString &name,const QJsonObject &reply) {
            return Workspace::writeFile(dir.path()+"/"+name,QJsonDocument(reply).toJson(QJsonDocument::Compact));
        };
        auto bad=patch;
        bad["edits"]=QJsonArray{QJsonObject{{"file",scenario=="outside" ? "../private" : "app.py"},{"find","not in this app"},{"replace","example"}}};
        if (scenario=="droppedVote") bad["conflict"]=QJsonObject{{"reason","Opposing directions"},{"authors",QJsonArray{"Matt","Saori"}}};
        QVERIFY(writeReply("first",(scenario=="native" || scenario=="permission") ? patch : bad));
        QJsonObject second=patch;
        if (scenario=="replacement") second={{"kind","proposal"},{"message","replace"},{"conflict",QJsonValue::Null},{"gtk",initial}};
        if (scenario=="question") second={{"kind","question"},{"message","Which window needs the new size?"}};
        QVERIFY(writeReply("corrected",second));
        const auto shell=QStandardPaths::findExecutable("sh").toUtf8();
        const auto script=QByteArray("#!")+shell + ompVersionCheck+"\ncd '"+dir.path().toUtf8()+"'\n"
            "if [ ! -f tried ]; then touch tried; cat first; exit; fi\n"
            "touch correcting\n";
        QByteArray after;
        if (scenario=="success") after="if [ ! -f second ]; then touch second; echo 'unreadable'; exit; fi\n";
        if (scenario=="exhausted") after="echo 'unreadable'; exit\n";
        if (scenario=="cancel" || scenario=="concurrent") after="sleep 0.8\n";
        if (scenario=="timeout") after="sleep 10\n";
        QVERIFY(Workspace::writeFile(agent,script+after+"cat corrected\n"));
        auto checkScript="#!"+shell+"\n";
        if (scenario=="native") checkScript+="if [ ! -f '"+dir.path().toUtf8()+"/checked' ]; then touch '"+dir.path().toUtf8()+"/checked'; exit 21; fi\n";
        if (scenario=="permission") checkScript+="exit 26\n";
        QVERIFY(Workspace::writeFile(checker,checkScript+"exit 0\n"));
        for (const auto &path : {agent,checker}) QVERIFY(QFile::setPermissions(path,QFile::ReadOwner|QFile::WriteOwner|QFile::ExeOwner));
        const auto previous=qgetenv("CENTAUR_GTK_RUNNER"); qputenv("CENTAUR_GTK_RUNNER",checker.toUtf8());
        const auto restore=qScopeGuard([previous] { if (previous.isNull()) qunsetenv("CENTAUR_GTK_RUNNER"); else qputenv("CENTAUR_GTK_RUNNER",previous); });
        AgentOverride override(agent);
        if (scenario=="budget") {
            auto state=workspace.load(id);
            state["agentQueue"]=QJsonArray{QJsonObject{{"id","original-request"},{"author","Matt"},
                {"text","@centaur Resize the editor"},{"priorExecutionMs",15000}}};
            QVERIFY(workspace.save(id,state));
        }
        Session host(dir.path(),nullptr,15000,scenario=="timeout" ? 2200 : 15000); host.start();
        if (scenario!="budget") host.send({{"type","message"},{"projectId",id},{"author","Matt"},{"text","@centaur Resize the editor"}});
        if (scenario=="cancel" || scenario=="concurrent") {
            QTRY_VERIFY_WITH_TIMEOUT(QFile::exists(dir.path()+"/correcting"),2500);
            if (scenario=="cancel") host.send({{"type","cancel"},{"projectId",id},{"author","Matt"}});
            else QVERIFY(Workspace::writeFile(file,source.toUtf8()+"\n"));
        }
        const auto last=[&] { return workspace.load(id)["messages"].toArray().last().toObject(); };
        QTRY_VERIFY_WITH_TIMEOUT(last().contains("agentDiagnostics"),5000);
        const auto details=last()["agentDiagnostics"].toObject();
        QCOMPARE(details["recoveryOutcome"].toString(),outcome);
        QCOMPARE(details["correctiveAttempts"].toInt(),attempts);
        const auto trace=details["validationFailures"].toArray();
        QCOMPARE(trace.first().toObject()["category"].toString(),scenario=="permission" ? "permission_denied" : scenario=="native" ? "python_syntax" : scenario=="outside" ? "path_rejected" : "anchor_missing");
        QCOMPARE(details["revisionConsistent"].toBool(),scenario!="concurrent");
        const bool committed=outcome=="committed";
        const auto state=workspace.load(id);
        QCOMPARE(state["revision"].toInt(),committed ? 2 : 1);
        QCOMPARE(state["decisions"].toArray().size(),committed ? 1 : 0);
        int successes=0, notices=0;
        for (const auto &value:state["messages"].toArray()) {
            const auto text=value.toObject()["text"].toString();
            successes+=int(text=="Updated the app."); notices+=int(text.contains("checking the code"));
        }
        QCOMPARE(successes,committed ? 1 : 0); QCOMPARE(notices,attempts ? 1 : 0);
        if (committed) {
            const auto actual=QJsonDocument::fromJson(workspace.source(id).toUtf8()).object();
            QCOMPARE(actual["width"].toInt(),600); QCOMPARE(actual["height"].toInt(),842); QCOMPARE(actual["files"],initial["files"]);
        } else QCOMPARE(workspace.source(id),source+(scenario=="concurrent" ? "\n" : ""));
    }
    void focusedGtkEditsUseNativeValidationAndConflictAgreement() {
        for (const bool conflict:{false,true}) {
            QTemporaryDir dir; Workspace workspace(dir.path());QString error;
            const auto id=workspace.createProject("Focused change","",&error,"gtk4-v1"); QVERIFY(!id.isEmpty());
            const auto source=workspace.source(id);const auto agentPath=dir.path()+"/agent",checker=dir.path()+"/checker";
            QVERIFY(Workspace::writeFile(checker,("#!"+QStandardPaths::findExecutable("sh")+"\nexit 0\n").toUtf8()));
            QVERIFY(QFile::setPermissions(checker,QFile::ReadOwner|QFile::WriteOwner|QFile::ExeOwner));
            const auto previous=qgetenv("CENTAUR_GTK_RUNNER"); qputenv("CENTAUR_GTK_RUNNER",checker.toUtf8());
            const auto restore=qScopeGuard([previous] { if (previous.isNull()) qunsetenv("CENTAUR_GTK_RUNNER");else qputenv("CENTAUR_GTK_RUNNER",previous); });
            const QJsonValue agreement=conflict ? QJsonValue(QJsonObject{{"reason","Opposing title requirements"},{"authors",QJsonArray{"Matt","Saori"}}}) : QJsonValue(QJsonValue::Null);
            const QJsonObject patch{{"kind","patch"},{"message","A focused title update"},{"conflict",agreement},
                {"baseSha256",QString::fromLatin1(QCryptographicHash::hash(source.toUtf8(),QCryptographicHash::Sha256).toHex())},
                {"edits",QJsonArray{QJsonObject{{"file","app.ui"},{"find","Family board"},{"replace","Updated board"}}}}};
            QVERIFY(writeAgentReply(agentPath,patch));AgentOverride override(agentPath);Session session(dir.path());session.start();
            session.send({{"type","message"},{"projectId",id},{"author","Matt"},{"text","Keep the title"}});
            session.send({{"type","message"},{"projectId",id},{"author","Saori"},{"text","@centaur Update the title"}});
            if (conflict) {
                QTRY_VERIFY(!workspace.load(id)["proposal"].toObject().isEmpty());
                QCOMPARE(workspace.source(id),source);
                const auto proposal=workspace.load(id)["proposal"].toObject();
                for (const auto &author:QStringList{"Matt","Saori"}) session.send({{"type","accept"},{"projectId",id},{"author",author},{"proposalId",proposal["id"]}});
            }
            QTRY_COMPARE_WITH_TIMEOUT(workspace.load(id)["revision"].toInt(),2,5000);
            QVERIFY(workspace.source(id).contains("Updated board"));
            const auto before=QJsonDocument::fromJson(source.toUtf8()).object()["files"].toObject();
            const auto after=QJsonDocument::fromJson(workspace.source(id).toUtf8()).object()["files"].toObject();
            QCOMPARE(after["app.py"],before["app.py"]); QCOMPARE(after["style.css"],before["style.css"]);
        }
    }
    void agentReceivesStdinEofBeforeReplying() {
        QTemporaryDir dir;
        Workspace workspace(dir.path());
        QString error;
        const auto id = workspace.createProject("Agent connection", "", &error);
        QVERIFY2(!id.isEmpty(), qPrintable(error));
        const auto fake = dir.path() + "/stdin-agent";
        const auto shell = QStandardPaths::findExecutable("sh").toUtf8();
        QVERIFY(!shell.isEmpty());
        // Like omp's print mode, consume piped stdin before handling argv.
        QVERIFY(Workspace::writeFile(fake, "#!" + shell + ompVersionCheck + "\ncat >/dev/null\n"
            "printf '%s\\n' '{\"kind\":\"question\",\"message\":\"Connection test\"}'\n"));
        QVERIFY(QFile::setPermissions(fake, QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner));
        const bool hadAgent = qEnvironmentVariableIsSet("CENTAUR_AGENT");
        const auto previousAgent = qgetenv("CENTAUR_AGENT");
        const auto restoreAgent = qScopeGuard([&] {
            if (hadAgent) qputenv("CENTAUR_AGENT", previousAgent);
            else qunsetenv("CENTAUR_AGENT");
        });
        qputenv("CENTAUR_AGENT", fake.toUtf8());
        Agent agent;
        QSignalSpy completed(&agent, &Agent::completed);
        QSignalSpy failed(&agent, &Agent::failed);
        const auto stopAgent = qScopeGuard([&] { agent.cancel(); });
        // A reused QProcess must provide EOF on every request, not only the first.
        for (int request = 1; request <= 2; ++request) {
            agent.ask(workspace.projectPath(id), workspace.load(id), workspace.source(id));
            QTRY_COMPARE_WITH_TIMEOUT(completed.size(), request, 3000);
            QVERIFY(failed.isEmpty());
            QCOMPARE(completed.last().first().toJsonObject()["message"].toString(), QString("Connection test"));
            QVERIFY(!agent.busy());
        }
    }
    void agentProgressTimeoutMetadataIsSafeAndProcessGroupIsReaped() {
        QTemporaryDir dir; Workspace workspace(dir.path()); QString error;
        const auto id=workspace.createProject("Progress","",&error,"gtk4-v1"); QVERIFY(!id.isEmpty());
        const auto executable=dir.path()+"/agent"; const auto childFile=dir.path()+"/child";
        QVERIFY(writeSlowAgent(executable,"sleep 20 &\nprintf '%s' $! > '"+childFile.toUtf8()+"'\n"));
        AgentOverride override(executable); Agent agent(nullptr,350);
        QSignalSpy progress(&agent,&Agent::progress),failures(&agent,&Agent::failureReady),completed(&agent,&Agent::completed);
        agent.ask(workspace.projectPath(id),workspace.load(id),workspace.source(id),{},"first-run");
        QTRY_COMPARE_WITH_TIMEOUT(failures.size(),1,3000);
        QTRY_VERIFY(!agent.busy()); QVERIFY(completed.isEmpty()); QVERIFY(!progress.isEmpty());
        const auto details=failures.first()[2].toJsonObject();
        QCOMPARE(details["runId"].toString(),QString("first-run"));
        QCOMPARE(details["code"].toString(),QString("agent_deadline"));
        QCOMPARE(details["layer"].toString(),QString("centaur.agent"));
        QCOMPARE(details["deadlineMs"].toInt(),350); QVERIFY(details["streamUpdates"].toInt()>0);
        QVERIFY(details["stderrBytes"].toInt()>0); QVERIFY(details["lastProviderActivityMs"].toInt(-1)>=0);
        const auto timings=details["timingsMs"].toObject();
        QVERIFY(timings.contains("firstThinking"));
        QVERIFY(!timings.contains("firstAnswer"));
        QVERIFY(timings["promptReady"].toInt() <= timings["processStarted"].toInt());
        QVERIFY(timings["processStarted"].toInt() <= timings["firstProvider"].toInt());
        QVERIFY(!QJsonDocument(details).toJson().contains("SECRET"));
        for (const auto &event:progress) QVERIFY(!QJsonDocument(event.first().toJsonObject()).toJson().contains("DO_NOT_PUBLISH"));
#ifdef Q_OS_LINUX
        QFile file(childFile);QVERIFY(file.open(QIODevice::ReadOnly));const auto pid=file.readAll().toLongLong();QVERIFY(pid>0);
        auto dead=[pid] { QFile stat("/proc/"+QString::number(pid)+"/stat");return !stat.open(QIODevice::ReadOnly) || stat.readAll().split(' ').value(2)=="Z"; };
        QTRY_VERIFY_WITH_TIMEOUT(dead(),2000);
#endif
        QVERIFY(writeAgentReply(executable,{{"kind","question"},{"message","Next request"}}));
        agent.ask(workspace.projectPath(id),workspace.load(id),workspace.source(id),{},"second-run");
        QTRY_COMPARE_WITH_TIMEOUT(completed.size(),1,3000);
        QCOMPARE(failures.size(),1); QCOMPARE(agent.diagnostics()["runId"].toString(),QString("second-run"));
    }
    void repeatedStopsCannotCancelTheNextRequest() {
        QTemporaryDir dir;
        Workspace workspace(dir.path()); QString error;
        const auto id = workspace.createProject("Stop lifecycle", "", &error, "gtk4-v1");
        const auto executable = dir.filePath("agent");
        QVERIFY(writeSlowAgent(executable)); AgentOverride override(executable);
        Session host(dir.path()); host.start();
        const auto first = QUuid::createUuid().toString(QUuid::WithoutBraces);
        const QJsonObject stop{{"type","cancel"},{"projectId",id},{"author","Matt"},{"requestId",first}};
        auto ask = [&](const QString &clientId) {
            host.send({{"type","message"},{"projectId",id},{"author","Matt"},
                       {"text","@centaur Check the editor"},{"clientId",clientId}});
        };
        ask(first); ask(QUuid::createUuid().toString(QUuid::WithoutBraces));
        host.send(stop); host.send(stop);
        auto state = workspace.load(id);
        QCOMPARE(state["messages"].toArray().size(),3);
        QVERIFY(state["messages"].toArray().last().toObject()["text"].toString().contains("stopped the agent"));
        QVERIFY(state["agentQueue"].toArray().isEmpty());
        const auto next = QUuid::createUuid().toString(QUuid::WithoutBraces);
        ask(next); host.send(stop);
        QCOMPARE(workspace.load(id)["activeRequest"].toObject()["id"].toString(),next);
        QCOMPARE(workspace.load(id)["messages"].toArray().size(),4);
        host.send({{"type","cancel"},{"projectId",id},{"author","Matt"},{"requestId",next}});
    }
    void timeoutOnlyClaimsUnchangedAfterComparingSavedSource() {
        for (bool externalChange:{false,true}) {
            QTemporaryDir dir;Workspace workspace(dir.path());QString error;
            const auto id=workspace.createProject("Timeout proof","",&error,"gtk4-v1");QVERIFY(!id.isEmpty());
            const auto executable=dir.path()+"/agent";QVERIFY(writeSlowAgent(executable));AgentOverride override(executable);
            Session host(dir.path(),nullptr,350);QSignalSpy snapshots(&host,&Session::snapshot);host.start();
            host.send({{"type","message"},{"projectId",id},{"author","Matt"},{"text","@centaur A controlled slow request"}});
            bool observed=false;
            for (const auto &frame:snapshots) for (const auto &s:frame.first().toJsonObject()["states"].toArray())
                if (!s.toObject()["agentActivity"].toObject().isEmpty()) observed=true;
            QVERIFY(observed);
            if (externalChange) {
                const auto path=workspace.projectPath(id)+"/App.gtk.json";QFile source(path);QVERIFY(source.open(QIODevice::ReadOnly));const auto bytes=source.readAll();source.close();
                QVERIFY(Workspace::writeFile(path,bytes+"\n"));
            }
            QTRY_VERIFY_WITH_TIMEOUT(workspace.load(id)["messages"].toArray().last().toObject().contains("agentDiagnostics"),3000);
            const auto last=workspace.load(id)["messages"].toArray().last().toObject();const auto details=last["agentDiagnostics"].toObject();
            QCOMPARE(details["sourceComparisonAvailable"].toBool(),true);
            QCOMPARE(details["sourceUnchanged"].toBool(),!externalChange);
            QCOMPARE(last["text"].toString().contains("saved app is unchanged"),!externalChange);
            QVERIFY(!workspace.load(id).contains("agentActivity"));
            QTRY_VERIFY(snapshots.last().first().toJsonObject()["states"].toArray().first().toObject()["agentActivity"].toObject().isEmpty());
        }
    }
    void focusedEditStreamReportsShapeAndCountsWithoutPrivateContent() {
        QTemporaryDir dir;Workspace workspace(dir.path());QString error;
        const auto id=workspace.createProject("Stream metadata","",&error,"gtk4-v1");QVERIFY(!id.isEmpty());
        const auto executable=dir.path()+"/agent";
        const auto text=QString("{\"kind\":\"patch\",\"message\":\"SECRET_ANSWER\"");
        const QJsonObject event{{"type","message_update"},{"assistantMessageEvent",QJsonObject{{"type","text_delta"},{"delta",text}}}};
        QVERIFY(writeSlowAgent(executable,"cat <<'TEXT'\n"+QJsonDocument(event).toJson(QJsonDocument::Compact)+"\nTEXT\n"));
        AgentOverride override(executable);Agent agent(nullptr,350);QSignalSpy failures(&agent,&Agent::failureReady);
        agent.ask(workspace.projectPath(id),workspace.load(id),workspace.source(id));
        QTRY_COMPARE_WITH_TIMEOUT(failures.size(),1,3000);
        const auto details=failures.first()[2].toJsonObject();
        QCOMPARE(details["lastActivePhase"].toString(),QString("receiving_edit"));
        QCOMPARE(details["textUpdates"].toInt(),1);QCOMPARE(details["thinkingUpdates"].toInt(),1);
        QCOMPARE(details["responseTextBytes"].toInt(),text.toUtf8().size());
        QCOMPARE(details["ompToolExecutions"].toInt(),0);
        QVERIFY(!QJsonDocument(details).toJson().contains("SECRET"));
        QVERIFY(!QJsonDocument(details).toJson().contains("DO_NOT_PUBLISH"));
    }
    void lateReasoningGetsOneBoundedResponseExtension() {
        QTemporaryDir dir; Workspace workspace(dir.path()); QString error;
        const auto id=workspace.createProject("Notes","",&error);
        const auto executable=dir.filePath("agent");
        AgentOverride override(executable);
        Agent agent(nullptr,1000);
        QSignalSpy complete(&agent,&Agent::completed), failure(&agent,&Agent::failureReady);
        const QByteArray update="printf '%s\\n' '{\"type\":\"message_update\",\"assistantMessageEvent\":{\"type\":\"thinking_delta\"}}'\n";
        const QJsonObject reply{{"kind","question"},{"message","Notes ready"}};
        const QJsonObject part{{"type","text"},{"text",QString::fromUtf8(QJsonDocument(reply).toJson(QJsonDocument::Compact))}};
        const QJsonObject message{{"role","assistant"},{"content",QJsonArray{part}}};
        const QJsonObject end{{"type","agent_end"},{"messages",QJsonArray{message}}};
        const auto response=QJsonDocument(end).toJson(QJsonDocument::Compact);
        QVERIFY(writeSlowAgent(executable,"sleep .65\n"+update+"sleep .55\nprintf '%s\\n' '"+response+"'\nexit 0\n"));
        agent.ask(workspace.projectPath(id),workspace.load(id),workspace.source(id));
        QTRY_COMPARE_WITH_TIMEOUT(complete.size(),1,3500);
        QCOMPARE(complete.first()[0].toJsonObject()["message"].toString(),QString("Notes ready"));
        QVERIFY(failure.isEmpty());
        QVERIFY(writeSlowAgent(executable,"sleep .65\n"+update+"sleep .8\n"+update));
        agent.ask(workspace.projectPath(id),workspace.load(id),workspace.source(id));
        QTRY_COMPARE_WITH_TIMEOUT(failure.size(),1,3500);
        QCOMPARE(failure.first()[2].toJsonObject()["deadlineMs"].toInt(),2000);
        QCOMPARE(complete.size(),1);
    }
    void agentDiagnosticsDistinguishQuietWaitingFromShutdown() {
        for (bool ended:{false,true}) {
            QTemporaryDir dir;Workspace workspace(dir.path());QString error;
            const auto id=workspace.createProject("Observed stage","",&error);QVERIFY(!id.isEmpty());
            const auto executable=dir.path()+"/agent";
            const auto shell=QStandardPaths::findExecutable("sh").toUtf8();
            const QByteArray event=ended ? QByteArray("printf '%s\\n' '{\"type\":\"agent_end\",\"messages\":[]}'\n") : QByteArray();
            QVERIFY(Workspace::writeFile(executable,"#!"+shell + ompVersionCheck+"\ncat >/dev/null\n"+event+"sleep 10\n"));
            QVERIFY(QFile::setPermissions(executable,QFile::ReadOwner|QFile::WriteOwner|QFile::ExeOwner));
            AgentOverride override(executable);Agent agent(nullptr,250);QSignalSpy failures(&agent,&Agent::failureReady);
            agent.ask(workspace.projectPath(id),workspace.load(id),workspace.source(id));
            QTRY_COMPARE_WITH_TIMEOUT(failures.size(),1,3000);
            const auto details=failures.first()[2].toJsonObject();
            QCOMPARE(details["code"].toString(),ended ? QString("agent_shutdown_deadline") : QString("agent_deadline"));
            QCOMPARE(details["lastActivePhase"].toString(),ended ? QString("finishing") : QString("waiting"));
            QCOMPARE(details["lastProviderActivityMs"].toInt(),-1);
            QVERIFY(details["processStarted"].toBool());
        }
    }
    void cancellingAndDestroyingARunningAgentReapsItsProcess() {
        QTemporaryDir dir;
        Workspace workspace(dir.path()); QString error;
        const auto id = workspace.createProject("Shutdown", "", &error);
        QVERIFY(!id.isEmpty());
        const auto fake = dir.path() + "/slow-agent";
        QVERIFY(writeAgentReply(fake, {{"kind", "question"}, {"message", "Too late"}}, "sleep 2\n"));
        const AgentOverride agentOverride(fake);
        Agent agent;
        QSignalSpy completed(&agent, &Agent::completed);
        agent.ask(workspace.projectPath(id), workspace.load(id), workspace.source(id));
        QVERIFY(agent.busy()); agent.cancel(); QVERIFY(!agent.busy()); QVERIFY(completed.isEmpty());
        // Destruction must reap a running child before destroying its timer.
        { Agent running; running.ask(workspace.projectPath(id), workspace.load(id), workspace.source(id)); QVERIFY(running.busy()); }
    }
    void structuredAgentOutputReportsTheActualModelAndFinalReply_data() {
        QTest::addColumn<QJsonObject>("reply");
        QTest::newRow("question") << QJsonObject{{"kind", "question"}, {"message", "Connection test"}};
        QTest::newRow("proposal with escaped QML") << QJsonObject{{"kind", "proposal"},
            {"message", "Change the title."}, {"conflict", QJsonValue::Null},
            {"qml", "import QtQuick\nRectangle { Text { text: \"Family Planner\" } }\n"}};
    }
    void structuredAgentOutputReportsTheActualModelAndFinalReply() {
        QFETCH(QJsonObject, reply);
        QTemporaryDir dir;
        Workspace workspace(dir.path());
        QString error;
        const auto id = workspace.createProject("Structured agent", "", &error);
        QVERIFY2(!id.isEmpty(), qPrintable(error));
        const auto fake = dir.path() + "/event-agent";
        const auto replyText = QString::fromUtf8(QJsonDocument(reply).toJson(QJsonDocument::Compact));
        const QJsonObject first{{"role", "assistant"}, {"provider", "initial-provider"}, {"model", "initial-model"},
            {"stopReason", "error"}, {"content", QJsonArray()}};
        const QJsonObject final{{"role", "assistant"}, {"provider", "actual-provider"}, {"model", "actual-model"},
            {"stopReason", "stop"}, {"content", QJsonArray{
                QJsonObject{{"type", "thinking"}, {"thinking", "This must not appear in the reply."}},
                QJsonObject{{"type", "text"}, {"text", replyText}}}}};
        QVERIFY(writeAgentEvents(fake, {
            QJsonObject{{"type", "session"}},
            QJsonObject{{"type", "message_start"}, {"message", QJsonObject{{"role", "user"}, {"provider", "ignore"}, {"model", "ignore"}}}},
            QJsonObject{{"type", "message_start"}, {"message", first}},
            QJsonObject{{"type", "message_end"}, {"message", first}},
            QJsonObject{{"type", "message_start"}, {"message", final}},
            QJsonObject{{"type", "message_update"}, {"assistantMessageEvent", QJsonObject{{"type", "text_delta"}, {"delta", "partial"}}}},
            QJsonObject{{"type", "message_end"}, {"message", final}},
            QJsonObject{{"type", "agent_end"}, {"messages", QJsonArray{first, final}}}}));
        const AgentOverride agentOverride(fake);
        Agent agent;
        QSignalSpy completed(&agent, &Agent::completed);
        QSignalSpy failed(&agent, &Agent::failed);
        QSignalSpy models(&agent, &Agent::modelReported);
        agent.ask(workspace.projectPath(id), workspace.load(id), workspace.source(id));
        QTRY_COMPARE_WITH_TIMEOUT(completed.size(), 1, 5000);
        QVERIFY(failed.isEmpty());
        QCOMPARE(completed.first().first().toJsonObject(), reply);
        QCOMPARE(models.size(), 2);
        QCOMPARE(models.last().first().toString(), QString("actual-provider/actual-model"));
    }
    void modelMetadataIsSharedBetweenNativeWindows() {
        QTemporaryDir dir;
        const auto fake = dir.path() + "/model-agent";
        const QJsonObject message{{"role", "assistant"}, {"provider", "provider"}, {"model", "resolved-model"},
            {"content", QJsonArray{QJsonObject{{"type", "text"},
                {"text", "{\"kind\":\"question\",\"message\":\"Hello\"}"}}}}};
        QVERIFY(writeAgentEvents(fake, {QJsonObject{{"type", "message_end"}, {"message", message}}}));
        const AgentOverride agentOverride(fake);
        Controller host(dir.path()); host.start(); host.setAuthor("Matt");
        host.createProject("Model metadata", "");
        QVERIFY(!host.projectId().isEmpty());
        Controller guest(dir.path()); guest.start();
        QTRY_VERIFY(!guest.projects().isEmpty());
        guest.openProject(host.projectId());
        QVERIFY(guest.agentModel().isEmpty());
        host.sendMessage("@centaur hello");
        QTRY_COMPARE_WITH_TIMEOUT(host.agentModel(), QString("provider/resolved-model"), 5000);
        QTRY_COMPARE(guest.agentModel(), host.agentModel());
        host.renameAgent("merlin");
        QTRY_COMPARE(guest.project().value("agentName").toString(), QString("merlin"));
        Workspace workspace(dir.path());
        QTRY_COMPARE(workspace.load(host.projectId())["messages"].toArray().size(), 2);
        QCOMPARE(workspace.load(host.projectId())["agentModel"].toString(), host.agentModel());
    }
    void interactionModeDoesNotInterceptAppClicks() {
        InkItem layer;
        QCOMPARE(layer.acceptedMouseButtons(), Qt::NoButton);
        layer.setTool("draw");
        QCOMPARE(layer.acceptedMouseButtons(), Qt::LeftButton);
        layer.setTool("interact");
        QCOMPARE(layer.acceptedMouseButtons(), Qt::NoButton);
    }
    void drawingAfterACommentHasNoFill_data() {
        QTest::addColumn<bool>("closed");
        QTest::newRow("open stroke") << false;
        QTest::newRow("closed stroke") << true;
    }
    void drawingAfterACommentHasNoFill() {
        QFETCH(bool, closed);
        InkItem layer;
        layer.setSize(QSizeF(256, 256));
        const auto point = [](double x, double y) {
            return QVariantMap{{"x", x}, {"y", y}};
        };
        QVariantList drawing{point(0.25, 0.25), point(0.75, 0.25), point(0.75, 0.75)};
        if (closed) drawing.append(point(0.25, 0.25));
        layer.setAnnotations({
            QVariantMap{{"tool", "comment"}, {"points", QVariantList{point(0.05, 0.05), point(0.15, 0.15)}}},
            QVariantMap{{"tool", "draw"}, {"points", drawing}}
        });
        QImage image(256, 256, QImage::Format_ARGB32_Premultiplied);
        image.fill(Qt::transparent);
        QPainter painter(&image);
        layer.paint(&painter);
        painter.end();
        // Both open and closed outlines must leave the underlying app visible.
        QCOMPARE(image.pixelColor(160, 96).alpha(), 0);
        QCOMPARE(image.pixelColor(128, 64), QColor("#426bc9"));
        QVERIFY(image.pixelColor(13, 13).alpha() > 0); // Comment anchor still renders.
    }
    void compatibleRequestsApplyWithoutApproval() {
        QTemporaryDir dir;
        const auto fake = dir.path() + "/fake-agent";
        const auto qml = QString("import QtQuick\nRectangle { width: 520; height: 640; color: 'green' }");
        const QJsonObject reply{{"kind", "proposal"}, {"conflict", QJsonValue::Null},
            {"message", "Keep navigation short, with every section reachable."},
            {"qml", qml}};
        QVERIFY(writeAgentReply(fake, reply));
        const AgentOverride agentOverride(fake);
        Session session(dir.path()); session.start();
        QSignalSpy sourceChanged(&session, &Session::sourceChanged);
        Session guest(dir.path());
        QSignalSpy guestSnapshots(&guest, &Session::snapshot);
        guest.start();
        QTRY_VERIFY(!guestSnapshots.isEmpty());
        session.send({{"type", "create"}, {"name", "Negotiate"}});
        Workspace workspace(dir.path());
        const auto id = workspace.projects().first().toMap()["id"].toString();
        session.send({{"type", "message"}, {"projectId", id}, {"author", "Matt"}, {"text", "Keep navigation simple"}});
        guest.send({{"type", "message"}, {"projectId", id}, {"author", "Saori"}, {"text", "@centaur keep every section easy to reach"}});
        // No accept command from either author: making the request approves it.
        QTRY_COMPARE_WITH_TIMEOUT(workspace.load(id)["revision"].toInt(), 2, 15000);
        QCOMPARE(workspace.source(id), qml);
        QVERIFY(workspace.load(id)["proposal"].toObject().isEmpty());
        QCOMPARE(workspace.projects().size(), 1);
        QCOMPARE(workspace.projects().first().toMap()["id"].toString(), id);
        const auto decision = workspace.load(id)["decisions"].toArray().last().toObject();
        QCOMPARE(decision["authors"].toArray(), QJsonArray{"Saori"});
        QCOMPARE(decision["requestedBy"].toString(), QString("Saori"));
        QVERIFY(decision["conflict"].isNull());
        QCOMPARE(workspace.load(id)["messages"].toArray().last().toObject()["text"].toString(), QString("Updated the app."));
        QCOMPARE(sourceChanged.size(), 1);
        QTRY_COMPARE(guestSnapshots.last().first().toJsonObject()["states"].toArray().first().toObject()["revision"].toInt(), 2);
    }
    void conflictingRequestsNeedOnlyAffectedAuthors() {
        QTemporaryDir dir;
        const auto fake = dir.path() + "/conflict-agent";
        const QJsonObject conflict{{"reason", "Matt wants all tasks visible; Saori wants completed tasks hidden."},
            {"authors", QJsonArray{"Matt", "Saori"}}};
        const auto qml = QString("import QtQuick\nRectangle { width: 520; height: 640; color: 'blue' }");
        QVERIFY(writeAgentReply(fake, {{"kind", "proposal"}, {"message", "Add a toggle for completed tasks."},
            {"conflict", conflict}, {"qml", qml}}));
        const AgentOverride agentOverride(fake);
        Session session(dir.path()); session.start();
        session.send({{"type", "create"}, {"name", "Compromise"}});
        Workspace workspace(dir.path());
        const auto id = workspace.projects().first().toMap()["id"].toString();
        const auto initial = workspace.source(id);
        session.send({{"type", "message"}, {"projectId", id}, {"author", "Sam"}, {"text", "The title looks good."}});
        session.send({{"type", "message"}, {"projectId", id}, {"author", "Matt"}, {"text", "Keep every task visible."}});
        session.send({{"type", "message"}, {"projectId", id}, {"author", "Saori"}, {"text", "@centaur hide completed tasks."}});
        QTRY_VERIFY_WITH_TIMEOUT(!workspace.load(id)["proposal"].toObject().isEmpty(), 5000);
        const auto proposal = workspace.load(id)["proposal"].toObject();
        QCOMPARE(proposal["authors"].toArray(), (QJsonArray{"Matt", "Saori"}));
        QVERIFY(proposal["accepted"].toArray().isEmpty());
        QCOMPARE(proposal["conflict"].toObject(), conflict);
        QCOMPARE(workspace.source(id), initial);
        session.send({{"type", "accept"}, {"projectId", id}, {"author", "Sam"}, {"proposalId", proposal["id"]}});
        QVERIFY(workspace.load(id)["proposal"].toObject()["accepted"].toArray().isEmpty());
        session.send({{"type", "accept"}, {"projectId", id}, {"author", "Matt"}, {"proposalId", proposal["id"]}});
        session.send({{"type", "accept"}, {"projectId", id}, {"author", "Matt"}, {"proposalId", proposal["id"]}});
        QCOMPARE(workspace.source(id), initial);
        QCOMPARE(workspace.load(id)["proposal"].toObject()["accepted"].toArray(), QJsonArray{"Matt"});
        session.send({{"type", "accept"}, {"projectId", id}, {"author", "Saori"}, {"proposalId", proposal["id"]}});
        QTRY_COMPARE_WITH_TIMEOUT(workspace.load(id)["revision"].toInt(), 2, 15000);
        QCOMPARE(workspace.source(id), qml);
        const auto decision = workspace.load(id)["decisions"].toArray().last().toObject();
        QCOMPARE(decision["authors"].toArray(), (QJsonArray{"Matt", "Saori"}));
        QCOMPARE(decision["conflict"].toObject(), conflict);
    }
    void conflictCannotRequireAnUnknownAuthorsAgreement() {
        QTemporaryDir dir;
        const auto fake = dir.path() + "/unknown-author-agent";
        QVERIFY(writeAgentReply(fake, {{"kind", "proposal"}, {"message", "A compromise"},
            {"conflict", QJsonObject{{"reason", "Opposing requests"}, {"authors", QJsonArray{"Matt", "Nobody"}}}},
            {"qml", "import QtQuick\nRectangle { color: 'blue' }"}}));
        const AgentOverride agentOverride(fake);
        Session session(dir.path()); session.start();
        session.send({{"type", "create"}, {"name", "Unknown author"}});
        Workspace workspace(dir.path());
        const auto id = workspace.projects().first().toMap()["id"].toString();
        const auto initial = workspace.source(id);
        session.send({{"type", "message"}, {"projectId", id}, {"author", "Matt"}, {"text", "@centaur make it blue"}});
        QTRY_COMPARE_WITH_TIMEOUT(workspace.load(id)["messages"].toArray().size(), 2, 5000);
        QVERIFY(workspace.load(id)["messages"].toArray().last().toObject()["text"].toString().contains("couldn't identify"));
        QVERIFY(workspace.load(id)["proposal"].toObject().isEmpty());
        QCOMPARE(workspace.source(id), initial);
        QCOMPARE(workspace.load(id)["revision"].toInt(), 1);
    }
    void ordinaryEditSupersedesLegacyRosterOnlyVoteAndDiscardsRepeatedCompromise() {
        QTemporaryDir dir;
        Workspace workspace(dir.path());
        QString error;
        const auto id = workspace.createProject("Existing collaboration", "", &error);
        const auto before = workspace.source(id);
        auto state = workspace.load(id);
        const QJsonObject conflict{{"reason","Old disagreement"},{"authors",QJsonArray{"Matt","Saori"}}};
        const QJsonObject past{{"summary","Host Wins"},{"conflict",conflict},{"revision",1}};
        const QJsonObject earlierQuestion{{"id","q"},{"author","Matt"},{"participant","local:Matt"},
            {"text","@centaur Describe the image"},{"kind","human"},{"revision",1}};
        const QJsonObject guestEdit{{"id","g"},{"author","Saori"},{"participant","local:Saori"},
            {"text","@centaur Change the heading to Framework check"},{"kind","human"},{"revision",1}};
        state["decisions"] = QJsonArray{past};
        state["messages"] = QJsonArray{earlierQuestion,QJsonObject{{"kind","agent"},{"text","The image is blue."}},
            guestEdit,QJsonObject{{"id","card"},{"kind","agent"},{"conflictId","old"}}};
        state["epoch"] = 2;
        state["proposal"] = QJsonObject{{"id","old"},{"epoch",2},{"conflict",conflict},{"inlineConflict",true},
            {"requestedBy","Saori"},{"choices",QJsonObject{{"q",earlierQuestion},{"g",guestEdit}}},
            {"voters",QJsonObject{{"local:Matt","Matt"},{"local:Saori","Saori"}}},{"votes",QJsonObject{}}};
        QVERIFY(workspace.save(id,state));
        const auto fake=dir.path()+"/agent";
        QVERIFY(writeAgentReply(fake,{{"kind","proposal"},{"message","Historical compromise"},{"conflict",conflict},
            {"qml","import QtQuick\nRectangle {color:'red'}"}},"echo run >> calls\n"));
        AgentOverride agent(fake);
        Session session(dir.path()); session.start();
        session.send({{"type","message"},{"projectId",id},{"author","Matt"},{"text","@centaur Change the heading to VM check"}});
        QTRY_VERIFY_WITH_TIMEOUT(workspace.load(id)["messages"].toArray().last().toObject()["text"].toString().contains("couldn't identify"),5000);
        state=workspace.load(id);
        QCOMPARE(state["decisions"].toArray(),QJsonArray{past});
        QVERIFY(state["proposal"].toObject().isEmpty());
        QCOMPARE(workspace.source(id),before);
        QVERIFY(state["messages"].toArray()[3].toObject()["conflictOutcome"].toString().contains("superseded"));
        QFile calls(workspace.projectPath(id)+"/calls");
        QVERIFY(calls.open(QIODevice::ReadOnly));
        QCOMPARE(calls.readAll(),QByteArray("run\nrun\n"));
    }
    void newDirectionsRetryAnInFlightAgentReply() {
        QTemporaryDir dir;
        const auto fake = dir.path() + "/slow-agent";
        const auto reply = QJsonDocument(QJsonObject{{"kind", "proposal"}, {"message", "Try blue"}, {"conflict", QJsonValue::Null},
            {"qml", "import QtQuick\nRectangle { color: 'blue' }"}}).toJson(QJsonDocument::Compact);
        const auto shell = QStandardPaths::findExecutable("sh").toUtf8();
        QVERIFY(!shell.isEmpty());
        QVERIFY(Workspace::writeFile(fake, "#!" + shell + ompVersionCheck + "\nsleep 0.2\ncat <<'CENTAUR_REPLY'\n" + reply + "\nCENTAUR_REPLY\n"));
        QVERIFY(QFile::setPermissions(fake, QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner));
        const auto previousAgent = qgetenv("CENTAUR_AGENT");
        qputenv("CENTAUR_AGENT", fake.toUtf8());
        Session session(dir.path()); session.start();
        session.send({{"type", "create"}, {"name", "Changing direction"}});
        Workspace workspace(dir.path());
        const auto id = workspace.projects().first().toMap()["id"].toString();
        QJsonObject rejectedState;
        connect(&session, &Session::snapshot, &session, [&](const QJsonObject &snapshot) {
            for (const auto &value : snapshot["states"].toArray()) {
                const auto state = value.toObject(); const auto messages = state["messages"].toArray();
                if (rejectedState.isEmpty() && !messages.isEmpty() && messages.last().toObject()["text"].toString().contains("New directions")) rejectedState = state;
            }
        });
        session.send({{"type", "message"}, {"projectId", id}, {"author", "Matt"}, {"text", "@centaur make it blue"}});
        session.send({{"type", "message"}, {"projectId", id}, {"author", "Saori"}, {"text", "@centaur wait, can we discuss the colour?"}});
        QTRY_VERIFY_WITH_TIMEOUT(!rejectedState.isEmpty(), 5000);
        QVERIFY(rejectedState["proposal"].toObject().isEmpty());
        QCOMPARE(rejectedState["revision"].toInt(), 1);
        disconnect(&session, &Session::snapshot, &session, nullptr);
        qputenv("CENTAUR_AGENT", previousAgent);
    }
    void queuedRequestsApplyInOrderWhileOrdinaryChatContinues() {
        QTemporaryDir dir;
        const auto fake = dir.path() + "/queued-agent";
        QVERIFY(writeAgentReply(fake, {{"kind", "proposal"}, {"message", "Update the app"},
            {"conflict", QJsonValue::Null}, {"qml", "import QtQuick\nRectangle { color: 'blue' }"}}, "sleep 0.2\n"));
        const AgentOverride agentOverride(fake);
        Session session(dir.path()); session.start();
        session.send({{"type", "create"}, {"name", "Queue"}});
        Workspace workspace(dir.path()); const auto id = workspace.projects().first().toMap()["id"].toString();
        session.send({{"type", "message"}, {"projectId", id}, {"author", "Matt"}, {"text", "@centaur change the colour"}});
        for (int i = 0; i < 10; ++i) session.send({{"type", "message"}, {"projectId", id}, {"author", "Saori"}, {"text", "Just chatting " + QString::number(i)}});
        QCOMPARE(workspace.load(id)["epoch"].toInt(), 1);
        session.send({{"type", "message"}, {"projectId", id}, {"author", "Saori"}, {"text", "@centaur then improve the heading"}});
        QTRY_COMPARE_WITH_TIMEOUT(workspace.load(id)["revision"].toInt(), 3, 15000);
        const auto state = workspace.load(id);
        QVERIFY(state["agentQueue"].toArray().isEmpty()); QVERIFY(state["activeRequest"].toObject().isEmpty());
        const auto decisions = state["decisions"].toArray(); QCOMPARE(decisions.size(), 2);
        QCOMPARE(decisions[0].toObject()["requestedBy"].toString(), QString("Matt"));
        QCOMPARE(decisions[1].toObject()["requestedBy"].toString(), QString("Saori"));
    }
    void twoWindowsShareAuthoredMessages() {
        QTemporaryDir dir;
        Session host(dir.path());
        QSignalSpy hostSpy(&host, &Session::snapshot);
        host.start();
        QVERIFY(host.isHost());
        Session guest(dir.path());
        QSignalSpy guestSpy(&guest, &Session::snapshot);
        guest.start();
        QVERIFY(!guest.isHost());
        QTRY_VERIFY(guestSpy.size() > 0);
        host.send({{"type", "create"}, {"name", "Together"}});
        Workspace workspace(dir.path());
        const auto id = workspace.projects().first().toMap()["id"].toString();
        host.send({{"type", "message"}, {"projectId", id}, {"author", "Matt"}, {"text", "Keep it simple"}});
        guest.send({{"type", "message"}, {"projectId", id}, {"author", "Saori"}, {"text", "Make all the sections easy to find"}});
        QTRY_COMPARE(workspace.load(id)["messages"].toArray().size(), 2);
        const auto messages = workspace.load(id)["messages"].toArray();
        QCOMPARE(messages[0].toObject()["author"].toString(), QString("Matt"));
        QCOMPARE(messages[1].toObject()["author"].toString(), QString("Saori"));
        QVERIFY(hostSpy.size() > 1);
        QVERIFY(guestSpy.size() > 1);
    }
    void newDirectionsDuringAutomaticCheckDoNotApplyStaleCode() {
        QTemporaryDir dir;
        const auto fake = dir.path() + "/agent";
        QVERIFY(writeAgentReply(fake, {{"kind", "proposal"}, {"message", "Try blue"},
            {"conflict", QJsonValue::Null}, {"qml", "import QtQuick\nRectangle { color: 'blue' }"}}));
        const AgentOverride agentOverride(fake);
        const auto checker = dir.path() + "/checker";
        const auto shell = QStandardPaths::findExecutable("sh").toUtf8();
        QVERIFY(!shell.isEmpty());
        QVERIFY(Workspace::writeFile(checker, "#!" + shell + "\n: > \"$2.checking\"\nsleep 0.3\nexit 0\n"));
        QVERIFY(QFile::setPermissions(checker, QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner));
        const bool hadPreview = qEnvironmentVariableIsSet("CENTAUR_PREVIEW");
        const auto previousPreview = qgetenv("CENTAUR_PREVIEW");
        const auto restorePreview = qScopeGuard([&] {
            if (hadPreview) qputenv("CENTAUR_PREVIEW", previousPreview);
            else qunsetenv("CENTAUR_PREVIEW");
        });
        qputenv("CENTAUR_PREVIEW", checker.toUtf8());
        Session session(dir.path()); session.start();
        session.send({{"type", "create"}, {"name", "Correction during check"}});
        Workspace workspace(dir.path());
        const auto id = workspace.projects().first().toMap()["id"].toString();
        const auto initial = workspace.source(id);
        QJsonObject rejectedState;
        bool sourceUnchangedAtRejection = false;
        connect(&session, &Session::snapshot, &session, [&](const QJsonObject &snapshot) {
            for (const auto &value : snapshot["states"].toArray()) {
                const auto state = value.toObject(); const auto messages = state["messages"].toArray();
                if (rejectedState.isEmpty() && !messages.isEmpty() && messages.last().toObject()["text"].toString().contains("New directions arrived during")) {
                    rejectedState = state; sourceUnchangedAtRejection = workspace.source(id) == initial;
                }
            }
        });
        session.send({{"type", "message"}, {"projectId", id}, {"author", "Matt"}, {"text", "@centaur make it blue"}});
        QTRY_VERIFY_WITH_TIMEOUT(QFile::exists(workspace.projectPath(id) + "/.centaur/candidate.qml.checking"), 5000);
        session.send({{"type", "message"}, {"projectId", id}, {"author", "Saori"}, {"text", "@centaur wait, let's discuss the colour."}});
        QTRY_VERIFY_WITH_TIMEOUT(!rejectedState.isEmpty(), 5000);
        QVERIFY(sourceUnchangedAtRejection);
        QCOMPARE(rejectedState["revision"].toInt(), 1);
        QVERIFY(rejectedState["proposal"].toObject().isEmpty());
        disconnect(&session, &Session::snapshot, &session, nullptr);
    }
    void conflictAgreementsBecomeStale() {
        QTemporaryDir dir;
        Workspace workspace(dir.path());
        QString error;
        auto id = workspace.createProject("Agreement", "", &error);
        const auto initial = workspace.source(id);
        auto state = workspace.load(id);
        state["epoch"] = 2;
        state["contributors"] = QJsonArray{"Matt", "Saori"};
        state["proposal"] = QJsonObject{{"id", "p1"}, {"epoch", 2}, {"kind", "proposal"},
            {"conflict", QJsonObject{{"reason", "Opposing navigation requests"}, {"authors", QJsonArray{"Matt", "Saori"}}}},
            {"message", "A simpler layout"}, {"authors", QJsonArray{"Matt", "Saori"}},
            {"accepted", QJsonArray()}, {"qml", "import QtQuick\nRectangle { width: 520; height: 640 }"}};
        QVERIFY(workspace.save(id, state));
        Session session(dir.path()); session.start();
        session.send({{"type", "accept"}, {"projectId", id}, {"author", "Matt"}, {"proposalId", "p1"}});
        QCOMPARE(workspace.source(id), initial);
        QCOMPARE(workspace.load(id)["proposal"].toObject()["accepted"].toArray().size(), 1);
        session.send({{"type", "accept"}, {"projectId", id}, {"author", "Visitor"}, {"proposalId", "p1"}});
        QCOMPARE(workspace.load(id)["proposal"].toObject()["accepted"].toArray().size(), 1);
        session.send({{"type", "message"}, {"projectId", id}, {"author", "Saori"}, {"text", "Actually, try another layout"}});
        QVERIFY(workspace.load(id)["proposal"].toObject().isEmpty());
        session.send({{"type", "accept"}, {"projectId", id}, {"author", "Saori"}, {"proposalId", "p1"}});
        QCOMPARE(workspace.source(id), initial);
    }
    void conflictAgreementSurvivesRestartAndUpdatesNativeSource() {
        QTemporaryDir dir;
        Workspace workspace(dir.path());
        QString error;
        const auto id = workspace.createProject("Build", "", &error);
        auto state = workspace.load(id);
        const auto source = QString("import QtQuick\nRectangle { width: 520; height: 640; color: 'blue' }");
        state["epoch"] = 1;
        state["proposal"] = QJsonObject{{"id", "p1"}, {"epoch", 1}, {"message", "Try blue"},
            {"conflict", QJsonObject{{"reason", "Opposing colour requests"}, {"authors", QJsonArray{"Matt", "Saori"}}}},
            {"authors", QJsonArray{"Matt", "Saori"}}, {"accepted", QJsonArray()}, {"qml", source}};
        workspace.save(id, state);
        {
            Session session(dir.path()); session.start();
            session.send({{"type", "accept"}, {"projectId", id}, {"author", "Matt"}, {"proposalId", "p1"}});
        }
        Session reopened(dir.path()); reopened.start();
        QCOMPARE(workspace.load(id)["proposal"].toObject()["accepted"].toArray(), QJsonArray{"Matt"});
        reopened.send({{"type", "accept"}, {"projectId", id}, {"author", "Saori"}, {"proposalId", "p1"}});
        QTRY_COMPARE_WITH_TIMEOUT(workspace.load(id)["revision"].toInt(), 2, 15000);
        QCOMPARE(workspace.source(id), source);
        QCOMPARE(workspace.load(id)["decisions"].toArray().size(), 1);
    }
    void restartConcludesSplitVoteSavedByPreviousRelease() {
        QTemporaryDir dir;
        Workspace workspace(dir.path());
        QString error;
        const auto id = workspace.createProject("Split vote", "", &error);
        const auto initial = workspace.source(id);
        auto state = workspace.load(id);
        state["epoch"] = 2;
        state["proposal"] = QJsonObject{{"id", "p1"}, {"epoch", 2},
            {"conflict", QJsonObject{{"reason", "Opposing colour requests"}}},
            {"voters", QJsonObject{{"host", "Matt"}, {"guest", "Saori"}}},
            {"votes", QJsonObject{{"host", "compromise"}, {"guest", "old-request"}}},
            {"choices", QJsonObject{{"old-request", QJsonObject{{"id", "old-request"}}}}}};
        state["agentQueue"] = QJsonArray{QJsonObject{{"id", "old-request"}}};
        QVERIFY(workspace.save(id, state));

        Session reopened(dir.path()); reopened.start();
        state = workspace.load(id);
        QVERIFY(state["proposal"].toObject().isEmpty());
        QVERIFY(state["agentQueue"].toArray().isEmpty());
        QCOMPARE(state["revision"].toInt(), 1);
        QCOMPARE(workspace.source(id), initial);
        QCOMPARE(state["messages"].toArray().last().toObject()["text"].toString(),
                 QString("Neither side could agree, so no changes have been made to the app."));
    }
    void brokenQmlLeavesTheCurrentAppIntact() {
        QTemporaryDir dir;
        const auto fake = dir.path() + "/broken-qml-agent";
        QVERIFY(writeAgentReply(fake, {{"kind", "proposal"}, {"message", "Try blue"},
            {"conflict", QJsonValue::Null}, {"qml", "this is not QML"}}));
        const AgentOverride agentOverride(fake);
        Session session(dir.path()); session.start();
        session.send({{"type", "create"}, {"name", "Broken proposal"}});
        Workspace workspace(dir.path());
        const auto id = workspace.projects().first().toMap()["id"].toString();
        const auto initial = workspace.source(id);
        session.send({{"type", "message"}, {"projectId", id}, {"author", "Matt"}, {"text", "@centaur make it blue"}});
        QTRY_VERIFY_WITH_TIMEOUT(workspace.load(id)["messages"].toArray().last().toObject()["text"].toString().contains("did not pass"), 15000);
        QVERIFY(workspace.load(id)["proposal"].toObject().isEmpty());
        QCOMPARE(workspace.source(id), initial);
        QCOMPARE(workspace.load(id)["revision"].toInt(), 1);
    }
    void oldApprovalProposalsAreNotSilentlyAppliedOnRestart() {
        QTemporaryDir dir;
        Workspace workspace(dir.path());
        QString error;
        const auto id = workspace.createProject("Older proposal", "", &error);
        const auto initial = workspace.source(id);
        auto state = workspace.load(id);
        state["proposal"] = QJsonObject{{"id", "old"}, {"epoch", 0}, {"message", "Try blue"},
            {"authors", QJsonArray{"Matt", "Saori"}}, {"accepted", QJsonArray()},
            {"qml", "import QtQuick\nRectangle { color: 'blue' }"}};
        QVERIFY(workspace.save(id, state));
        Session session(dir.path()); session.start();
        QVERIFY(workspace.load(id)["proposal"].toObject().isEmpty());
        QCOMPARE(workspace.source(id), initial);
        QVERIFY(workspace.load(id)["messages"].toArray().last().toObject()["text"].toString().contains("Ask me again"));
    }
    void agentCanAnswerHistoryQuestionsWithoutChangingTheApp() {
        QTemporaryDir dir;
        Workspace workspace(dir.path());
        QString error;
        const auto id = workspace.createProject("History question", "", &error);
        const auto source = QString("import QtQuick\nRectangle { color: 'blue' }");
        QVERIFY(workspace.applySource(id, source, "Make the background blue", &error));
        const auto checkpoint = workspace.history(id).first().toObject()["checkpoint"].toString();
        const auto fake = dir.path() + "/history-agent";
        QVERIFY(writeAgentReply(fake, {{"kind", "question"}, {"message", "The background was changed to blue."}}, "sleep 0.2\n"));
        const AgentOverride agentOverride(fake);
        Session session(dir.path()); session.start();
        session.send({{"type", "message"}, {"projectId", id}, {"author", "Matt"}, {"text", "@centaur what changed earlier?"}});
        const auto requests = QDir(workspace.projectPath(id) + "/.centaur").entryList({"request-*.txt"}, QDir::Files);
        QCOMPARE(requests.size(), 1);
        QFile request(workspace.projectPath(id) + "/.centaur/" + requests.first());
        QVERIFY(request.open(QIODevice::ReadOnly));
        const auto prompt = request.readAll();
        QVERIFY(prompt.contains("appHistory"));
        QVERIFY(prompt.contains(checkpoint.toUtf8()));
        QVERIFY(prompt.contains("Make the background blue"));
        QTRY_COMPARE_WITH_TIMEOUT(workspace.load(id)["messages"].toArray().size(), 2, 5000);
        QCOMPARE(workspace.source(id), source);
        QCOMPARE(workspace.history(id).size(), 2);
    }
    void rewindsRestoreExactSourceAndKeepLaterHistory_data() {
        QTest::addColumn<bool>("conflicting");
        QTest::newRow("ordinary rewind") << false;
        QTest::newRow("conflicting rewind") << true;
    }
    void rewindsRestoreExactSourceAndKeepLaterHistory() {
        QFETCH(bool, conflicting);
        QTemporaryDir dir;
        Workspace workspace(dir.path());
        QString error;
        const auto id = workspace.createProject("Rewind", "", &error);
        const auto blue = QString("import QtQuick\nRectangle { width: 520; height: 640; color: 'blue' }\n");
        const auto green = QString("import QtQuick\nRectangle { width: 520; height: 640; color: 'green' }\n");
        QVERIFY(workspace.applySource(id, blue, "Make the background blue", &error));
        const auto checkpoint = workspace.history(id).first().toObject()["checkpoint"].toString();
        QVERIFY(workspace.applySource(id, green, "Try a green background", &error));
        const auto laterCheckpoint = workspace.history(id).first().toObject()["checkpoint"].toString();
        auto state = workspace.load(id);
        state["revision"] = 3;
        QVERIFY(workspace.save(id, state));
        const auto fake = dir.path() + "/rewind-agent";
        const QJsonValue conflict = conflicting
            ? QJsonValue(QJsonObject{{"reason", "Matt wants to keep green; Saori wants the earlier blue background."},
                {"authors", QJsonArray{"Matt", "Saori"}}}) : QJsonValue(QJsonValue::Null);
        QVERIFY(writeAgentReply(fake, {{"kind", "restore"}, {"message", "Return to the blue background."},
            {"conflict", conflict}, {"checkpoint", checkpoint},
            {"qml", "import QtQuick\nRectangle { color: 'red' }"}}));
        const AgentOverride agentOverride(fake);
        Session session(dir.path()); session.start();
        if (conflicting) session.send({{"type", "message"}, {"projectId", id}, {"author", "Matt"}, {"text", "Keep the green background."}});
        session.send({{"type", "message"}, {"projectId", id}, {"author", "Saori"}, {"text", "@centaur go back to the blue background."}});
        if (conflicting) {
            QTRY_VERIFY_WITH_TIMEOUT(!workspace.load(id)["proposal"].toObject().isEmpty(), 5000);
            const auto proposal = workspace.load(id)["proposal"].toObject();
            QCOMPARE(proposal["qml"].toString(), blue);
            QCOMPARE(workspace.source(id), green);
            session.send({{"type", "accept"}, {"projectId", id}, {"author", "Matt"}, {"proposalId", proposal["id"]}});
            QCOMPARE(workspace.source(id), green);
            session.send({{"type", "accept"}, {"projectId", id}, {"author", "Saori"}, {"proposalId", proposal["id"]}});
        }
        QTRY_COMPARE_WITH_TIMEOUT(workspace.load(id)["revision"].toInt(), 4, 15000);
        QCOMPARE(workspace.source(id), blue); // Ignore any QML invented in the restore response.
        QCOMPARE(workspace.sourceAt(id, laterCheckpoint, &error), green); // Rewind adds history; it never resets Git.
        QCOMPARE(workspace.history(id).size(), 4);
        const auto decision = workspace.load(id)["decisions"].toArray().last().toObject();
        QCOMPARE(decision["restoredFrom"].toString(), checkpoint);
        QCOMPARE(workspace.load(id)["messages"].toArray().last().toObject()["text"].toString(), QString("Restored that version of the app."));
    }
    void unavailableOrBrokenSavedAppsDoNotReplaceTheCurrentApp_data() {
        QTest::addColumn<bool>("brokenSource");
        QTest::newRow("missing checkpoint") << false;
        QTest::newRow("historical QML fails validation") << true;
    }
    void unavailableOrBrokenSavedAppsDoNotReplaceTheCurrentApp() {
        QFETCH(bool, brokenSource);
        QTemporaryDir dir;
        Workspace workspace(dir.path());
        QString error;
        const auto id = workspace.createProject("Restore failure", "", &error);
        QString checkpoint(40, '0');
        if (brokenSource) {
            QVERIFY(workspace.applySource(id, "This is not QML", "Broken experiment", &error));
            checkpoint = workspace.history(id).first().toObject()["checkpoint"].toString();
        }
        const auto current = QString("import QtQuick\nRectangle { color: 'green' }");
        QVERIFY(workspace.applySource(id, current, "Working green app", &error));
        const auto historySize = workspace.history(id).size();
        const auto fake = dir.path() + "/restore-agent";
        QVERIFY(writeAgentReply(fake, {{"kind", "restore"}, {"message", "Return to the earlier app."},
            {"conflict", QJsonValue::Null}, {"checkpoint", checkpoint}}));
        const AgentOverride agentOverride(fake);
        Session session(dir.path()); session.start();
        session.send({{"type", "message"}, {"projectId", id}, {"author", "Matt"}, {"text", "@centaur restore the earlier app."}});
        const auto expected = brokenSource ? QString("did not pass") : QString("Could not restore");
        QTRY_VERIFY_WITH_TIMEOUT(workspace.load(id)["messages"].toArray().last().toObject()["text"].toString().contains(expected), 15000);
        QCOMPARE(workspace.source(id), current);
        QCOMPARE(workspace.history(id).size(), historySize);
        QVERIFY(workspace.load(id)["proposal"].toObject().isEmpty());
    }
};

int main(int argc, char **argv) {
    QGuiApplication app(argc, argv);
    if (!initializeTypography()) return 1;
    CoreTests tests;
    return QTest::qExec(&tests, argc, argv);
}
#include "tst_core.moc"
