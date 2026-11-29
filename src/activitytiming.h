#pragma once
#include <QElapsedTimer>
#include <QFile>
#include <QJsonDocument>
#include <QJsonObject>
#include <QUuid>

// Opt-in measurements for a disposable test directory. Timestamps are comparable
// only on the same machine. Keep paths, prompts, payloads and identities out.
inline void activityTiming(const char *operation, const QString &correlation) {
    static const auto directory=qEnvironmentVariable("CENTAUR_ACTIVITY_TIMING_DIR");
    if (directory.isEmpty()) return;
    const QUuid id(correlation);
    if (id.isNull()) return;
    QElapsedTimer clock;
    clock.start();
    QFile file(directory+"/events.jsonl");
    if (file.open(QIODevice::WriteOnly|QIODevice::Append)) {
        const QJsonObject event{{"stage",operation},{"id",id.toString(QUuid::WithoutBraces)},
                                {"ms",clock.msecsSinceReference()}};
        file.write(QJsonDocument(event).toJson(QJsonDocument::Compact)+'\n');
    }
}
