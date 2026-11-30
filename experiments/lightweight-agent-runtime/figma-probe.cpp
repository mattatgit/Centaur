// Exercise the production Agent's injectable private design socket against a disposable reader.
#include "agent.h"
#include <QBuffer>
#include <QCoreApplication>
#include <QDir>
#include <QElapsedTimer>
#include <QFile>
#include <QImage>
#include <QJsonArray>
#include <QJsonDocument>
#include <QLocalServer>
#include <QTemporaryDir>
#include <cstdio>

int main(int argc, char **argv) {
    QCoreApplication app(argc, argv);
    if (argc != 2) return 2;
    QFile input(QString::fromLocal8Bit(argv[1]));
    if (!input.open(QIODevice::ReadOnly)) return 2;
    const auto source = QString::fromUtf8(input.readAll());
    const auto original = QJsonDocument::fromJson(source.toUtf8()).object();
    QTemporaryDir project;
    if (!project.isValid() || !QDir(project.path()).mkdir(".centaur")) return 2;
    QLocalServer reader;
    if (!reader.listen(project.filePath("reader"))) return 2;
    const QString projectId = "da79d8a4-87b5-4077-a8c5-e80924774111";
    const QString url = "https://www.figma.com/design/Fixture/Inkpad?node-id=3-4";
    int requests = 0;
    QImage frame(64, 96, QImage::Format_RGB32);
    frame.fill(Qt::green);
    QBuffer png;
    png.open(QIODevice::WriteOnly);
    if (!frame.save(&png,"PNG")) return 2;
    QObject::connect(&reader, &QLocalServer::newConnection, [&] {
        auto *socket = reader.nextPendingConnection();
        QObject::connect(socket, &QLocalSocket::readyRead, socket, [&, socket] {
            if (!socket->canReadLine()) return;
            auto request = QJsonDocument::fromJson(socket->readLine()).object();
            if (request["project"] != projectId || request["urls"].toArray() != QJsonArray{url}) {
                socket->disconnectFromServer();
                return;
            }
            ++requests;
            QJsonObject node{{"name","Editor frame"},{"selectedNode","3:4"},{"width",608},
                             {"png",QString::fromLatin1(png.data().toBase64())}};
            socket->write(QJsonDocument(QJsonObject{{"results",QJsonArray{node}}}).toJson(QJsonDocument::Compact)+"\n");
            socket->flush();
        });
    });
    const QString text = "@centaur Set only the default window width to the width in the supplied Figma frame metadata. Preserve everything else.";
    const QJsonObject message{{"text",text},{"kind","human"},{"author","Tester"},{"participant","host"}};
    QJsonObject state{{"id",projectId},{"appFormat","gtk4-v1"},{"agentName","centaur"},
                      {"messages",QJsonArray{message}},{"activeRequest",message},
                      {"visualReferences",QJsonArray{QJsonObject{{"type","figma"},{"url",url}}}}};
    Agent agent(nullptr,90000,reader.fullServerName());
    agent.setModel("fixture/inkpad");
    QElapsedTimer clock;
    clock.start();
    auto finish = [&](bool correct) {
        const auto bytes=QJsonDocument(QJsonObject{{"readerRequests",requests},{"verified",correct},
            {"elapsedMs",double(clock.elapsed())},{"figmaReady",agent.diagnostics()["timingsMs"].toObject().contains("figmaReady")}}).toJson(QJsonDocument::Compact);
        puts(bytes.constData());
        app.exit(0);
    };
    QObject::connect(&agent,&Agent::completed,[&](QJsonObject reply) {
        QString error;
        auto expected = original;
        expected["width"]=608;
        finish(Agent::resolvePatch(reply,source,&error)["gtk"].toObject()==expected);
    });
    QObject::connect(&agent,&Agent::failed,[&](const QString &){finish(false);});
    QTimer::singleShot(0,[&]{agent.ask(project.path(),state,source);});
    return app.exec();
}
