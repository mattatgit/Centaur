#include "agent.h"
#include <QBuffer>
#include <QCryptographicHash>
#include <QFile>
#include <QImage>
#include <QJsonDocument>
#include <QScopeGuard>
#include <QSignalSpy>
#include <QStandardPaths>
#include <QTemporaryDir>
#include <QtTest>

class ToolTests : public QObject {
    Q_OBJECT
    static QJsonObject call(QString id, QJsonObject args) {
        return {{"type", "host_tool_call"},
                {"id", id},
                {"toolCallId", "model-" + id},
                {"toolName", "read_app_files"},
                {"arguments", args}};
    }
    static QJsonObject data(const QJsonObject &reply) {
        return QJsonDocument::fromJson(
                   reply["result"].toObject()["content"].toArray()[0].toObject()["text"].toString().toUtf8())
            .object();
    }
    static AgentTools request() {
        QJsonObject files{{"style.css", "one\ntwo\nthree"}, {"app.ui", "window"}, {"app.py", "python"}};
        return AgentTools("host-run", {{"revision", 7}}, {{"files", files}});
    }
  private slots:
    void creationFrameIsEditableAndOptOutPreservesTheSource() {
        QJsonObject files{{"app.py", "def create_window(builder): return builder.get_object('window')"},
                          {"app.ui", "<interface/>"},
                          {"style.css", "/* app style */"}};
        QJsonObject original{
            {"designSystem", "centaur-basic-v1"}, {"width", 600}, {"height", 842}, {"files", files}};
        auto framed = AgentTools::scaffoldCreation(original);
        QCOMPARE(framed["width"], original["width"]);
        QCOMPARE(framed["height"], original["height"]);
        QCOMPARE(framed["designSystem"].toString(), "centaur-window-v1");
        auto source = framed["files"].toObject();
        QCOMPARE(source["app.ui"], files["app.ui"]);
        QVERIFY(source["app.py"].toString().startsWith(files["app.py"].toString()));
        QVERIFY(source["app.py"].toString().contains("window.close()"));
        QVERIFY(source["style.css"].toString().endsWith(files["style.css"].toString()));
        QCOMPARE(AgentTools::scaffoldCreation(framed), framed);
        original["designSystem"] = "centaur-custom-v1";
        QCOMPARE(AgentTools::scaffoldCreation(original), original);
    }
    void ordinaryCreationReportsIncompatibleRuntimeWithoutAProviderCall() {
        QTemporaryDir tmp;
        QVERIFY(tmp.isValid());
        QFile fake(tmp.filePath("omp"));
        QVERIFY(fake.open(QIODevice::WriteOnly));
        fake.write("#!/bin/sh\nif [ \"$1\" = --version ]; then echo omp/18.12.6; else exit 1; fi\n");
        fake.close();
        QVERIFY(fake.setPermissions(QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner));
        QVERIFY(QDir(tmp.path()).mkpath(".centaur"));
        QProcessEnvironment original = QProcessEnvironment::systemEnvironment();
        const auto restore = qScopeGuard([&] {
            for (auto key : {"CENTAUR_AGENT", "CENTAUR_AGENT_TOOLS", "CENTAUR_LIVE_DRAFT_CANVAS",
                             "CENTAUR_AGENT_DRAFT_CHECKER"})
                if (original.contains(key))
                    qputenv(key, original.value(key).toUtf8());
                else
                    qunsetenv(key);
        });
        qputenv("CENTAUR_AGENT", fake.fileName().toUtf8());
        qunsetenv("CENTAUR_AGENT_TOOLS");
        qputenv("CENTAUR_AGENT_DRAFT_CHECKER", fake.fileName().toUtf8());
        qputenv("CENTAUR_LIVE_DRAFT_CANVAS", "1");
        Agent agent;
        agent.toolBaseCurrent = [](auto) { return true; };
        agent.admitToolPrompt = [](auto) { return true; };
        QStringList stages;
        connect(&agent, &Agent::creationStage, this,
                [&](const QString &, const char *stage, int) { stages.append(stage); });
        agent.ask(tmp.path(), {{"creationPending", true}, {"appFormat", "gtk4-v1"}}, {}, {}, "test-run");
        QVERIFY(stages.contains("direct_runtime_version"));
        QVERIFY(!stages.contains("controlled_selected"));
        agent.cancel();
    }
    void rpcGate_data() {
        QTest::addColumn<QString>("mode");
        for (const auto name : {"normal", "cancel", "second", "duplicate", "length", "incomplete",
                                "unrelated", "failed", "late", "after-end", "fragment", "filter-full", "filter-missing",
                                "filter-rejected", "filter-suppressed", "filter-id", "wire-malformed", "wire-budget",
                                "wire-frame", "wire-partial-call", "wire-full-snapshot"})
            QTest::newRow(name) << QString(name);
    }
    void rpcGate() {
        QFETCH(QString, mode);
        QTemporaryDir tmp;
        QVERIFY(tmp.isValid());
        const auto program = tmp.filePath("omp");
        QFile script(":/fixtures/tool-rpc.py"), target(program);
        QVERIFY(script.open(QFile::ReadOnly));
        script.readLine();
        const auto interpreter = QStandardPaths::findExecutable("python3");
        QVERIFY(!interpreter.isEmpty());
        QVERIFY(target.open(QFile::WriteOnly));
        target.write("#!" + interpreter.toUtf8() + '\n' + script.readAll());
        target.close();
        QVERIFY(QFile::setPermissions(program, QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner));
        qputenv("CENTAUR_AGENT", program.toUtf8());
        qputenv("CENTAUR_AGENT_TOOLS", "read-only");
        qputenv("CENTAUR_RPC_FIXTURE", mode.toUtf8());
        Agent agent(nullptr, 15000);
        bool current = true;
        agent.toolBaseCurrent = [&](const QString &key) { return current && key == "test-run"; };
        bool admitted = false;
        agent.admitToolPrompt = [&](const QString &key) { admitted = true; return agent.toolBaseCurrent(key); };
        bool read = false;
        connect(&agent, &Agent::progress, &agent, [&](const QJsonObject &event) {
            if (event["phase"] != "reading_style.css")
                return;
            read = true;
            if (mode == "second")
                current = false;
            if (mode == "cancel")
                QTimer::singleShot(0, &agent, &Agent::cancel);
        });
        QSignalSpy success(&agent, &Agent::resultReady), failed(&agent, &Agent::failureReady);
        const QJsonObject state{{"id", "owned"}, {"appFormat", "gtk4-v1"}, {"revision", 3}};
        const QJsonObject files{
            {"app.ui", "xml"}, {"app.py", "python"}, {"style.css", "original-private-marker"}};
        const auto source = QJsonDocument(QJsonObject{{"format", "gtk4-v1"}, {"files", files}}).toJson();
        agent.ask(tmp.path(), state, QString::fromUtf8(source), {}, "test-run");
        QTRY_VERIFY_WITH_TIMEOUT(!agent.busy(), 17000);
        QCOMPARE(admitted, !mode.startsWith("filter-"));
        QCOMPARE(read, !mode.startsWith("filter-") && !mode.startsWith("wire-"));
        const auto metrics = agent.diagnostics();
        const auto transport = metrics["rpcTransport"].toObject();
        if (mode == "normal") {
            QCOMPARE(transport["messageUpdates"].toString(), "delta");
            QCOMPARE(transport["toolArgumentDeltaBytes"].toInt(), 16);
            QCOMPARE(transport["unclassifiedBytes"].toInt(), 0);
            const auto updates = transport["messageUpdateSubtypes"].toObject();
            QCOMPARE(updates["toolcall_delta"].toObject()["count"].toInt(), 1);
            QCOMPARE(updates["other"].toObject()["count"].toInt(), 1);
            QVERIFY(!QJsonDocument(transport).toJson().contains("private-"));
        } else if (mode == "wire-budget") {
            QCOMPARE(metrics["code"].toString(), "tool_output_limit");
        } else if (mode == "wire-frame") {
            QCOMPARE(metrics["code"].toString(), "agent_output_limit");
        } else if (mode == "wire-partial-call") {
            QCOMPARE(metrics["code"].toString(), "tool_request_incomplete");
        } else if (mode.startsWith("filter-") || mode.startsWith("wire-")) {
            QCOMPARE(metrics["code"].toString(), "tool_protocol");
        }
        QCOMPARE(success.size(), mode == "normal" ? 1 : 0);
        QCOMPARE(failed.size(), mode == "normal" || mode == "cancel" ? 0 : 1);
        qunsetenv("CENTAUR_AGENT");
        qunsetenv("CENTAUR_AGENT_TOOLS");
        qunsetenv("CENTAUR_RPC_FIXTURE");
    }
    void singleTurnVisionAuthority_data() {
        QTest::addColumn<QString>("mode");
        for (const char *mode : {"ok", "other-model", "text-only", "revoked", "wrong-reply-model"})
            QTest::newRow(mode) << QString(mode);
    }
    void singleTurnVisionAuthority() {
        QFETCH(QString, mode);
        QTemporaryDir dir;
        const auto python = QStandardPaths::findExecutable("python3");
        QVERIFY(dir.isValid() && !python.isEmpty());
        const auto marker = dir.filePath("received");
        // The synthetic runtime records only whether the image reached its input.
        const auto script = QStringLiteral(R"PY(
import json, pathlib, sys
mode, marker = sys.argv[1:]
def emit(value):
    print(json.dumps(value), flush=True)
selection = json.loads(input())
assert selection == dict(type="set_event_filter", id="stream", events=None, messageUpdates="delta")
emit(dict(type="response", id="stream", command="set_event_filter", success=True, data=dict(events=None, messageUpdates="delta")))
state = json.loads(input())
assert state["type"] == "get_state"
emit(dict(type="response", id="model", command="get_state", success=True, data=dict(model=dict(
    provider="other" if mode == "other-model" else "test", id="notebook",
    input=["text"] if mode == "text-only" else ["text", "image"]))))
prompt = json.loads(input())
assert prompt["type"] == "prompt" and len(prompt["images"]) == 1
pathlib.Path(marker).touch()
emit(dict(type="message_end", message=dict(role="assistant", provider="other" if mode=="wrong-reply-model" else "test",
    model="notebook", stopReason="stop", content=[dict(type="text", text="Title inset is 4 px.")])))
emit(dict(type="agent_end"))
)PY");
        DraftInspection inspection(nullptr);
        bool done = false;
        QString note;
        inspection.review(
            python, {"-c", script, mode, marker}, "test/notebook", "Align the title", {}, {{"type", "image"}},
            [&] { return mode != "revoked"; },
            [&](QString result) {
                note = result;
                done = true;
            });
        QTRY_VERIFY_WITH_TIMEOUT(done, 4000);
        QCOMPARE(note, mode == "ok" ? QString("Title inset is 4 px.") : QString());
        QCOMPARE(QFileInfo::exists(marker), mode == "ok" || mode == "wrong-reply-model");
    }
    void onlyBoundSnapshotAndUniqueFrames() {
        auto session = request();
        const auto f = call("1", {{"file", "style.css"}, {"startLine", 2}, {"endLine", 2}});
        QVERIFY(session.dispatch(f, "host-run").isEmpty());
        session.prompted = true;
        QVERIFY(session.dispatch(f, "other-run").isEmpty());
        const auto result = data(session.dispatch(f, "host-run"));
        QCOMPARE(result["revision"].toInt(), 7);
        QCOMPARE(result["text"].toString(), "two");
        QCOMPARE(result["startLine"].toInt(), 2);
        QVERIFY(!result["truncated"].toBool());
        QVERIFY(session.dispatch(f, "host-run").isEmpty());
        auto replay = f;
        replay["id"] = "2";
        QVERIFY(session.dispatch(replay, "host-run").isEmpty());
        session.ended = true;
        QVERIFY(session.dispatch(call("3", {{"file", "app.ui"}}), "host-run").isEmpty());
    }
    void invalidArguments() {
        auto session = request();
        session.prompted = true;
        const QList<QJsonObject> invalid{{{"file", "README.md"}},
                                         {{"file", "style.css"}, {"project", "different"}},
                                         {{"file", "style.css"}, {"revision", 8}},
                                         {{"file", "app.py"}, {"startLine", 0}},
                                         {{"file", "app.py"}, {"endLine", 161}},
                                         {{"file", "style.css"}, {"startLine", 1.25}},
                                         {{"file", "style.css"}, {"startLine", "1"}}};
        int index = 0;
        for (const auto &args : invalid) {
            auto result = session.dispatch(call(QString::number(++index), args), "host-run");
            QVERIFY(result["isError"].toBool());
            QVERIFY(!data(result).contains("text"));
        }
        QVERIFY(session.dispatch(call("oversize", {{"file", QString(2049, 'x')}}), "host-run").isEmpty());
        auto malformed = call("malformed", {});
        malformed["arguments"] = QJsonArray{};
        QVERIFY(session.dispatch(malformed, "host-run").isEmpty());
    }
    void draftHasToMatchTheSuccessfulCheck() {
        const QJsonObject files{{"app.py", "python"}, {"app.ui", "<interface/>"}, {"style.css", "style"}};
        const QJsonObject bundle{{"format", "gtk4-v1"},
                                 {"files", files},
                                 {"width", 600},
                                 {"height", 842},
                                 {"designSystem", "centaur-basic-v1"}};
        AgentTools draft("run", {{"revision", 5}}, bundle, AgentPrompt::Contract::Draft);
        draft.prompted = true;
        int seq = 0;
        auto invoke = [&](QString name, QJsonObject args) {
            auto f = call(QString::number(++seq), args);
            f["toolName"] = name;
            return draft.dispatch(f, "run");
        };
        auto width = [](int version, int pixels) {
            return QJsonObject{
                {"draft", version}, {"edits", QJsonArray{}}, {"windowSize", QJsonObject{{"width", pixels}}}};
        };
        QJsonObject finish{{"draft", 1}, {"message", "Adjusted width"}, {"conflict", QJsonValue::Null}};
        QVERIFY(invoke("submit_change", finish)["isError"].toBool());
        QCOMPARE(data(invoke("edit_app", width(0, 612)))["draft"].toInt(), 1);
        QVERIFY(invoke("edit_app", width(0, 622))["isError"].toBool());
        QVERIFY(invoke("submit_change", finish)["isError"].toBool());
        QVERIFY(invoke("check_app", {{"draft", 1}}).isEmpty());
        QVERIFY(draft.checking());
        QVERIFY(invoke("edit_app", width(1, 620))["isError"].toBool());
        QVERIFY(draft.checked(22)["isError"].toBool());
        QVERIFY(invoke("submit_change", finish)["isError"].toBool());
        QVERIFY(invoke("check_app", {{"draft", 1}}).isEmpty());
        QVERIFY(data(draft.checked(0))["valid"].toBool());
        QCOMPARE(data(invoke("edit_app", width(1, 620)))["draft"].toInt(), 2);
        finish["draft"] = 2;
        QVERIFY(invoke("submit_change", finish)["isError"].toBool());
        QVERIFY(invoke("check_app", {{"draft", 2}}).isEmpty());
        QVERIFY(data(draft.checked(0))["valid"].toBool());
        auto invalidVote = finish;
        invalidVote.remove("conflict");
        QVERIFY(invoke("submit_change", invalidVote)["isError"].toBool());
        finish["conflict"] =
            QJsonObject{{"reason", "Different required widths"}, {"authors", QJsonArray{"Host", "Guest"}}};
        QCOMPARE(data(invoke("submit_change", finish))["status"].toString(), "prepared");
        QVERIFY(invoke("submit_change", finish).isEmpty());
        QVERIFY(invoke("edit_app", width(2, 660)).isEmpty());
        const QByteArray submitted = R"({"kind":"submitted"})";
        QVERIFY(draft.finish(submitted).isEmpty());
        draft.settled = true;
        QVERIFY(draft.finish(R"({"kind":"question","message":"other"})").isEmpty());
        const auto result = draft.finish(submitted);
        QCOMPARE(result["gtk"].toObject()["width"].toInt(), 620);
        QCOMPARE(result["gtk"].toObject()["files"].toObject(), files);
        QCOMPARE(result["conflict"], finish["conflict"]);
        QCOMPARE(bundle["width"].toInt(), 600);
    }
    void inspectionRequiresExactCheckedSnapshotAndLiveAuthority() {
        const QJsonObject state{{"revision", 3}, {"id", "project"}, {"logicalRequestId", "request"}};
        const QJsonObject bundle{
            {"format", "gtk4-v1"},
            {"width", 160},
            {"height", 180},
            {"designSystem", "test"},
            {"files", QJsonObject{{"app.py", "py"}, {"app.ui", "xml"}, {"style.css", "css"}}}};
        AgentTools noGrant("run", state, bundle, AgentPrompt::Contract::Iterative);
        QVERIFY(!noGrant.names().contains("see_app"));
        AgentTools tools("run", state, bundle, AgentPrompt::Contract::Iterative, true);
        QVERIFY(tools.names().contains("see_app"));
        tools.prompted = true;
        int calls = 0;
        auto invoke = [&](const QString &name, QJsonObject args) {
            auto frame = call(QString::number(++calls), args);
            frame["toolName"] = name;
            return tools.dispatch(frame, "run");
        };
        QVERIFY(invoke("see_app", {{"draft", 0}})["isError"].toBool());
        QVERIFY(invoke("check_app", {{"draft", 0}}).isEmpty());
        QVERIFY(!tools.checked(0)["isError"].toBool());
        QVERIFY(invoke("see_app", {{"draft", 0}, {"display", ":0"}})["isError"].toBool());
        QVERIFY(invoke("see_app", {{"draft", 0}}).isEmpty());
        QVERIFY(tools.capturing());
        QVERIFY(invoke("edit_app", {{"draft", 0}})["isError"].toBool());
        QImage image(160, 180, QImage::Format_RGB32);
        image.fill(Qt::blue);
        QBuffer encoded;
        encoded.open(QIODevice::WriteOnly);
        QVERIFY(image.save(&encoded, "PNG"));
        const auto digest = QCryptographicHash::hash(QJsonDocument(bundle).toJson(QJsonDocument::Compact),
                                                     QCryptographicHash::Sha256);
        QVERIFY(tools.captured(encoded.data(), "stale source")["isError"].toBool());
        QVERIFY(invoke("see_app", {{"draft", 0}}).isEmpty());
        const auto reply = tools.captured(encoded.data(), digest);
        const auto metadata = data(reply);
        QCOMPARE(metadata["request"], "request");
        QCOMPARE(metadata["revision"], 3);
        QCOMPARE(metadata["draft"], 0);
        QCOMPARE(metadata["sourceSha256"].toString().toLatin1(), digest.toHex());
        QCOMPARE(metadata["width"], 160);
        QCOMPARE(metadata["height"], 180);
        QCOMPARE(
            QByteArray::fromBase64(
                reply["result"].toObject()["content"].toArray()[1].toObject()["data"].toString().toLatin1()),
            encoded.data());
        QVERIFY(tools.captured(encoded.data(), digest).isEmpty());
        QVERIFY(invoke("see_app", {{"draft", 0}})["isError"].toBool());
        QVERIFY(invoke("edit_app",
                       {{"draft", 0}, {"edits", QJsonArray{}}, {"windowSize", QJsonObject{{"width", 300}}}})
                    .isEmpty());
        QVERIFY(invoke("see_app", {{"draft", 0}})["isError"].toBool());
        tools.checked(0);
        QVERIFY(invoke("see_app", {{"draft", 1}})["isError"].toBool());
    }
    void creationCanvasRequiresCheckedIdentityWithoutModelImagePermission() {
        const QJsonObject state{
            {"revision", 1}, {"id", "project"}, {"logicalRequestId", "request"}, {"creationPending", true}};
        AgentTools tools("run", state, {}, AgentPrompt::Contract::Iterative);
        QVERIFY(tools.names().contains("create_app"));
        QVERIFY(!tools.names().contains("see_app"));
        tools.prompted = true;
        int seq = 0;
        auto invoke = [&](const QString &name, QJsonObject args) {
            auto frame = call(QString::number(++seq), args);
            frame["toolName"] = name;
            return tools.dispatch(frame, "run");
        };
        const QJsonObject files{{"app.ui", "xml"}};
        const QJsonObject create{{"draft", 0}, {"width", 160}, {"height", 180}, {"files", files}};
        QVERIFY(invoke("create_app", create).isEmpty());
        QCOMPARE(tools.draft()["designSystem"].toString(), "centaur-window-v1");
        QVERIFY(tools.draft()["files"].toObject()["app.py"].toString().contains(
            "return builder.get_object('window')"));
        const auto digest = QCryptographicHash::hash(
            QJsonDocument(tools.draft()).toJson(QJsonDocument::Compact), QCryptographicHash::Sha256);
        QImage image(160, 180, QImage::Format_RGB32);
        image.fill(Qt::blue);
        QBuffer encoded;
        encoded.open(QIODevice::WriteOnly);
        QVERIFY(image.save(&encoded, "PNG"));
        QVERIFY(tools.canvasFrame(encoded.data(), digest).isEmpty());
        QVERIFY(tools.checked(24)["isError"].toBool());
        QVERIFY(tools.canvasFrame(encoded.data(), digest).isEmpty());
        QVERIFY(invoke("create_app", create)["isError"].toBool());
        QVERIFY(invoke("check_app", {{"draft", 1}}).isEmpty());
        QVERIFY(!tools.checked(0)["isError"].toBool());
        QVERIFY(tools.canvasFrame("invalid", digest).isEmpty());
        QVERIFY(tools.canvasFrame(encoded.data(), "obsolete").isEmpty());
        const auto frame = tools.canvasFrame(encoded.data(), digest);
        QCOMPARE(frame["request"].toString(), "request");
        QCOMPARE(frame["draft"].toInt(), 1);
        QVERIFY(frame.contains("png"));
        QCOMPARE(tools.metrics()["imageBytes"].toInt(), 0);
        QVERIFY(invoke("see_app", {{"draft", 1}})["isError"].toBool());
        QVERIFY(invoke("edit_app",
                       {{"draft", 1}, {"edits", QJsonArray{}}, {"windowSize", QJsonObject{{"width", 192}}}})
                    .isEmpty());
        QVERIFY(!tools.checked(0)["isError"].toBool());
        QVERIFY(tools.canvasFrame(encoded.data(), digest).isEmpty());
    }
    void hybridDirectSubmissionRequiresAnUntouchedDraft() {
        const QJsonObject bundle{
            {"format", "gtk4-v1"},
            {"width", 600},
            {"height", 842},
            {"designSystem", "test"},
            {"files", QJsonObject{{"app.ui", "u"}, {"app.py", "p"}, {"style.css", "s"}}}};
        AgentTools draft("r", {{"revision", 2}}, bundle, AgentPrompt::Contract::Hybrid);
        draft.prompted = true;
        draft.settled = true;
        const QJsonObject patch{{"kind", "patch"},
                                {"message", "Resize"},
                                {"baseSha256", QString(64, 'a')},
                                {"conflict", QJsonValue::Null},
                                {"edits", QJsonArray{}},
                                {"windowSize", QJsonObject{{"width", 612}}}};
        const auto direct = QJsonDocument(patch).toJson();
        QCOMPARE(draft.finish(direct), patch);
        draft.settled = false;
        QVERIFY(draft.finish(direct).isEmpty());
        auto f =
            call("1", {{"draft", 0}, {"edits", QJsonArray{}}, {"windowSize", QJsonObject{{"width", 612}}}});
        f["toolName"] = "edit_app";
        QVERIFY(draft.dispatch(f, "r").isEmpty());
        QVERIFY(draft.checking());
        QVERIFY(data(draft.checked(0))["valid"].toBool());
        auto check = call("2", {{"draft", 1}});
        check["toolName"] = "check_app";
        QVERIFY(data(draft.dispatch(check, "r"))["valid"].toBool());
        QCOMPARE(draft.metrics()["checks"].toInt(), 1);
        draft.settled = true;
        QVERIFY(draft.finish(direct).isEmpty());
    }

    void boundedResultsAndCalls() {
        const auto file = QString("ok\n").repeated(200);
        AgentTools session("id", {{"revision", 1}}, {{"files", QJsonObject{{"app.py", file}}}});
        session.prompted = true;
        for (int i = 0; i < 24; ++i) {
            const auto result = data(session.dispatch(call(QString::number(i), {{"file", "app.py"}}), "id"));
            QCOMPARE(result["endLine"].toInt(), 160);
            QVERIFY(result["truncated"].toBool());
        }
        QVERIFY(session.dispatch(call("limit", {{"file", "app.py"}}), "id").isEmpty());
    }
};
QTEST_GUILESS_MAIN(ToolTests)
#include "tst_agenttools.moc"
