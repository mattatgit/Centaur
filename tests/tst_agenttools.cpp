#include "agenttools.h"
#include <QJsonDocument>
#include <QtTest>

class ToolTests : public QObject {
    Q_OBJECT
    static QJsonObject call(QString id, QJsonObject args) {
        return {{"type","host_tool_call"},{"id",id},{"toolCallId","model-"+id},{"toolName","read_app_files"},{"arguments",args}};
    }
    static QJsonObject data(const QJsonObject &reply) {
        return QJsonDocument::fromJson(reply["result"].toObject()["content"].toArray()[0].toObject()["text"].toString().toUtf8()).object();
    }
    static AgentTools request() {
        QJsonObject files{{"style.css","one\ntwo\nthree"},{"app.ui","window"},{"app.py","python"}};
        return AgentTools("host-run",{{"revision",7}},{{"files",files}});
    }
private slots:
    void onlyBoundSnapshotAndUniqueFrames() {
        auto session=request();
        const auto f=call("1",{{"file","style.css"},{"startLine",2},{"endLine",2}});
        QVERIFY(session.dispatch(f,"host-run").isEmpty());
        session.prompted=true;
        QVERIFY(session.dispatch(f,"other-run").isEmpty());
        const auto result=data(session.dispatch(f,"host-run"));
        QCOMPARE(result["revision"].toInt(),7);
        QCOMPARE(result["text"].toString(),"two");
        QCOMPARE(result["startLine"].toInt(),2);
        QVERIFY(!result["truncated"].toBool());
        QVERIFY(session.dispatch(f,"host-run").isEmpty());
        auto replay=f; replay["id"]="2";
        QVERIFY(session.dispatch(replay,"host-run").isEmpty());
        session.ended=true;
        QVERIFY(session.dispatch(call("3",{{"file","app.ui"}}),"host-run").isEmpty());
    }
    void invalidArguments() {
        auto session=request(); session.prompted=true;
        const QList<QJsonObject> invalid{
            {{"file","README.md"}},{{"file","style.css"},{"project","different"}},{{"file","style.css"},{"revision",8}},
            {{"file","app.py"},{"startLine",0}},{{"file","app.py"},{"endLine",161}},
            {{"file","style.css"},{"startLine",1.25}},{{"file","style.css"},{"startLine","1"}}};
        int index=0;
        for (const auto &args:invalid) {
            auto result=session.dispatch(call(QString::number(++index),args),"host-run");
            QVERIFY(result["isError"].toBool());
            QVERIFY(!data(result).contains("text"));
        }
    }
    void boundedResultsAndCalls() {
        const auto file=QString("ok\n").repeated(200);
        AgentTools session("id",{{"revision",1}},{{"files",QJsonObject{{"app.py",file}}}});
        session.prompted=true;
        for (int i=0;i<24;++i) {
            const auto result=data(session.dispatch(call(QString::number(i),{{"file","app.py"}}),"id"));
            QCOMPARE(result["endLine"].toInt(),160);
            QVERIFY(result["truncated"].toBool());
        }
        QVERIFY(session.dispatch(call("limit",{{"file","app.py"}}),"id").isEmpty());
    }
};
QTEST_APPLESS_MAIN(ToolTests)
#include "tst_agenttools.moc"
