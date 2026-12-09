#pragma once
#include <QCoreApplication>
#include <QDir>
#include <QFileInfo>
#include <QJsonObject>
#include <QLocalSocket>
#ifdef Q_OS_LINUX
#include <sys/socket.h>
#include <unistd.h>
#endif

namespace RuntimeIdentity {
inline QString image() {
    return QFileInfo(QCoreApplication::applicationFilePath()).canonicalFilePath();
}
inline QString expectedHost() {
    QDir bin(QFileInfo(image()).absoluteDir());
    // Nix's Qt wrapper execs this ELF. In an unwrapped development build the
    // public executable itself is the image.
    for (const auto *name : {".centaur-host-wrapped", "centaur-host"}) {
        const QFileInfo file(bin.filePath(name));
        if (file.isFile() && file.isExecutable()) return file.canonicalFilePath();
    }
    return {};
}
inline bool matchesPeer(const QLocalSocket &socket) {
#ifdef Q_OS_LINUX
    struct ucred peer{};
    socklen_t len = sizeof(peer);
    if (getsockopt(socket.socketDescriptor(), SOL_SOCKET, SO_PEERCRED, &peer, &len)
            || peer.uid != getuid() || peer.pid <= 0) return false;
    const QString actual = QFileInfo(QString("/proc/%1/exe").arg(peer.pid)).canonicalFilePath();
    return !actual.isEmpty() && actual == expectedHost();
#else
    Q_UNUSED(socket);
    return false;
#endif
}
inline QJsonObject host(const QString &root) {
    const auto checker = QFileInfo(qEnvironmentVariable("CENTAUR_AGENT_DRAFT_CHECKER"));
    const auto mode = qEnvironmentVariable("CENTAUR_AGENT_TOOLS");
    const bool known = mode.isEmpty() || mode=="draft" || mode=="iterative" || mode=="hybrid" || mode=="read-only";
    return {{"protocol",1},{"exe",image()},{"pid",QCoreApplication::applicationPid()},
            {"profile",QFileInfo(root).canonicalFilePath()},
            {"strict",qEnvironmentVariableIntValue("CENTAUR_REQUIRE_RUNTIME_MATCH")==1},
            {"liveCanvas",qEnvironmentVariableIntValue("CENTAUR_LIVE_DRAFT_CANVAS")==1},
            {"toolMode",known ? mode : QStringLiteral("unsupported")},
            {"checker",checker.canonicalFilePath()},
            {"checkerExecutable",checker.isAbsolute() && checker.isFile() && checker.isExecutable()}};
}
inline bool compatible(const QJsonObject &id, const QString &root) {
    const auto expected = host(root);
    return id["protocol"] == 1 && id["exe"].toString() == expectedHost()
        && id["strict"] == true && id["profile"] == expected["profile"] && id["liveCanvas"] == true
        && id["checkerExecutable"] == true && id["checker"] == expected["checker"]
        && id["toolMode"] == expected["toolMode"];
}
}
