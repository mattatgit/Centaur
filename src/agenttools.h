#pragma once
#include <QJsonArray>
#include <QJsonObject>
#include <QSet>

// One snapshot and one pipe per Host request. No tool resolves a path on disk.
class AgentTools {
public:
    AgentTools(QString run, const QJsonObject &state, const QJsonObject &bundle);
    QJsonArray definitions() const;
    QJsonObject dispatch(const QJsonObject &frame, const QString &activeRun);
    QString registrationId() const { return m_run + "/register"; }
    QString promptId() const { return m_run + "/prompt"; }
    QJsonObject metrics() const;
    int streamedMessages = 0;
    bool lastAssistantStopped = false, negotiated = false;
    bool registered = false, prompted = false, admitted = false, ended = false, settled = false;
    QString caption;
    QJsonObject prompt;

private:
    QJsonObject read(const QJsonObject &args) const;
    QString m_run;
    int m_revision;
    QJsonObject m_files;
    QSet<QString> m_frames, m_calls;
    int m_count = 0, m_bytes = 0;
};
