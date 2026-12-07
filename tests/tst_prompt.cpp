#include "agent.h"

#include <QCoreApplication>
#include <QCryptographicHash>
#include <QDir>
#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QSignalSpy>
#include <QTemporaryDir>
#include <QtTest>

static QByteArray readFile(const QString &path)
{
    QFile file(path);
    return file.open(QIODevice::ReadOnly) ? file.readAll() : QByteArray();
}

static QByteArray digest(const QByteArray &bytes)
{
    return QCryptographicHash::hash(bytes, QCryptographicHash::Sha256).toHex();
}

// Only this test executable understands these switches. No model or account is used.
static int replay(const QStringList &args)
{
    if (!args.contains("--no-tools") || !args.contains("--no-session"))
        return 2;
    const QString request = args.value(args.size() - 2);
    if (!request.startsWith('@') || !QFile::copy(request.mid(1), "received.txt"))
        return 3;
    const auto response = readFile("reply.json");
    const QJsonObject message{{"role", "assistant"}, {"content", QJsonArray{
        QJsonObject{{"type", "text"}, {"text", QString::fromUtf8(response)}}}}};
    puts(R"({"type":"message_update","assistantMessageEvent":{"type":"text_start"}})");
    puts(QJsonDocument(QJsonObject{{"type","agent_end"},{"messages",QJsonArray{message}}})
             .toJson(QJsonDocument::Compact).constData());
    return 0;
}

class PromptTests : public QObject
{
    Q_OBJECT
private slots:
    void transport_data()
    {
        QTest::addColumn<QJsonObject>("example");
        const auto cases = QJsonDocument::fromJson(readFile(":/fixtures/requests.json")).array();
        QVERIFY(cases.size() >= 12);
        for (const auto &item : cases) {
            const auto row = item.toObject();
            QTest::newRow(qPrintable(row["name"].toString())) << row;
        }
    }

    void transport()
    {
        QFETCH(QJsonObject, example);
        const QString name = example["name"].toString();
        const bool legacy = name.startsWith("legacy");
        const auto source = legacy ? QByteArray("import QtQuick\nRectangle { color: 'white' }\n")
                                   : readFile(":/fixtures/editor.json");
        QVERIFY(!source.isEmpty());
        auto state = example["state"].toObject();
        if (!legacy)
            state["appFormat"] = "gtk4-v1";
        state["requestAuthor"] = "River";
        auto reply = example["reply"].toObject();
        if (reply["kind"] == "patch")
            reply["baseSha256"] = QString::fromLatin1(digest(source));

        QTemporaryDir project;
        QVERIFY(project.isValid());
        QVERIFY(QDir(project.path()).mkdir(".centaur"));
        QFile answer(project.filePath("reply.json"));
        QVERIFY(answer.open(QIODevice::WriteOnly));
        QVERIFY(answer.write(QJsonDocument(reply).toJson(QJsonDocument::Compact)) > 0);
        answer.close();
        qputenv("CENTAUR_AGENT", QCoreApplication::applicationFilePath().toUtf8());
        Agent agent;
        QVERIFY(agent.available()); // Warm version discovery identically for each sample.
        QSignalSpy result(&agent, &Agent::completed);
        QElapsedTimer elapsed;
        elapsed.start();
        agent.ask(project.path(), state, QString::fromUtf8(source));
        const auto submissionUs = elapsed.nsecsElapsed() / 1000;
        QVERIFY(result.wait(5000));
        QCOMPARE(result.first().first().toJsonObject(), reply);
        if (reply["kind"] == "patch") {
            QString error;
            const auto applied = Agent::resolvePatch(reply, QString::fromUtf8(source), &error);
            QVERIFY2(!applied.isEmpty(), qPrintable(error));
            const auto edit = reply["edits"].toArray().first().toObject();
            auto expected = QJsonDocument::fromJson(source).object();
            auto files = expected["files"].toObject();
            const QString file = edit["file"].toString();
            files[file] = files[file].toString().replace(edit["find"].toString(), edit["replace"].toString());
            expected["files"] = files;
            QCOMPARE(applied["gtk"].toObject(), expected);
        }
        const auto checkedUs = elapsed.nsecsElapsed() / 1000;
        const auto prompt = readFile(project.filePath("received.txt"));
        QVERIFY(prompt.contains(source));
        QVERIFY(prompt.contains("PROJECT AND CONVERSATION:\n"));
        const auto hash = digest(prompt);
        const auto captures = qEnvironmentVariable("CENTAUR_SYNTHETIC_PROMPT_OUTPUT");
        if (!captures.isEmpty()) {
            QFile capture(QDir(captures).filePath(name + ".txt"));
            QVERIFY(capture.open(QIODevice::WriteOnly));
            QCOMPARE(capture.write(prompt), prompt.size());
            auto metrics = agent.diagnostics()["timingsMs"].toObject();
            metrics["submissionUs"] = submissionUs;
            metrics["checkedUs"] = checkedUs;
            metrics["case"] = name;
            metrics["bytes"] = prompt.size();
            metrics["sha256"] = QString::fromLatin1(hash);
            qInfo().noquote() << "SAMPLE" << QJsonDocument(metrics).toJson(QJsonDocument::Compact);
        }
        const auto gold = QJsonDocument::fromJson(readFile(":/fixtures/digests.json")).object();
        QCOMPARE(QString::fromLatin1(hash), gold[name].toString());
    }
};

int main(int argc, char **argv)
{
    QCoreApplication app(argc, argv);
    const auto args = app.arguments();
    if (args.contains("--version")) {
        puts("omp/19.3.0");
        return 0;
    }
    if (args.contains("-p"))
        return replay(args);
    PromptTests tests;
    return QTest::qExec(&tests, argc, argv);
}

#include "tst_prompt.moc"
