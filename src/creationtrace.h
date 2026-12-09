#pragma once
#include <QDir>
#include <QElapsedTimer>
#include <QFile>
#include <QJsonDocument>
#include <QJsonObject>
#include <QUuid>
#include <QTemporaryFile>

// Single Host writer. GTK appends frame-clock witnesses to the same per-run
// journal using O_APPEND. Both clocks are CLOCK_MONOTONIC on Linux.
class CreationTrace {
  public:
    static QDir directory(const QString &root) { return QDir(root + "/diagnostics/creations"); }
    static bool probe(const QString &root) {
        auto dir = directory(root);
        if (!dir.mkpath(".") || dir.canonicalPath() != QFileInfo(root).canonicalFilePath() + "/diagnostics/creations")
            return false;
        if (!QFile::setPermissions(dir.path(), QFileDevice::ReadOwner | QFileDevice::WriteOwner | QFileDevice::ExeOwner))
            return false;
        QTemporaryFile sample(dir.filePath(".preflight-XXXXXX"));
        return sample.open() && sample.write("ok") == 2 && sample.flush() && sample.seek(0)
            && sample.readAll() == "ok" && sample.remove();
    }
    void begin(const QString &root, const QString &run) {
        m_path.clear();
        m_run.clear();
        if (QUuid(run).isNull())
            return;
        auto dir = directory(root);
        if (!dir.mkpath("."))
            return;
        QFile::setPermissions(dir.path(),
                              QFileDevice::ReadOwner | QFileDevice::WriteOwner | QFileDevice::ExeOwner);
        const auto files = dir.entryInfoList({"*.jsonl"}, QDir::Files, QDir::Time);
        for (int i = 15; i < files.size(); ++i)
            if (!QUuid(files[i].completeBaseName()).isNull())
                QFile::remove(files[i].absoluteFilePath());
        QFile file(dir.filePath(run + ".jsonl"));
        if (!file.open(QIODevice::WriteOnly | QIODevice::NewOnly,
                       QFileDevice::ReadOwner | QFileDevice::WriteOwner))
            return;
        m_path = file.fileName();
        m_run = run;
        record(run, "request_started");
    }
    bool tracks(const QString &run) const { return !run.isEmpty() && run == m_run; }
    void record(const QString &run, const char *stage, int draft = 0, const QJsonObject &transport = {}) const {
        if (m_path.isEmpty() || run != m_run)
            return;
        QFile file(m_path);
        if (!file.exists() || file.size() >= 16384 || !file.open(QIODevice::WriteOnly | QIODevice::Append))
            return;
        QElapsedTimer clock;
        clock.start();
        QJsonObject event{{"stage", stage}, {"ms", clock.msecsSinceReference()}, {"draft", draft}};
        if (!transport.isEmpty()) event["rpcTransport"] = transport;
        const auto line = QJsonDocument(event).toJson(QJsonDocument::Compact) + '\n';
        if (file.size() + line.size() <= 16384) file.write(line);
    }

  private:
    QString m_path, m_run;
};
