#pragma once
#include "agentprompt.h"
#include <QJsonArray>
#include <QJsonObject>
#include <QSet>

// One snapshot and one pipe per Host request. No tool resolves a path on disk.
class AgentTools {
  public:
    AgentTools(QString run, const QJsonObject &state, const QJsonObject &bundle,
               AgentPrompt::Contract contract = AgentPrompt::Contract::ReadOnly);
    QJsonArray definitions() const;
    QJsonObject dispatch(const QJsonObject &frame, const QString &activeRun);
    bool editable() const { return m_editable; }
    QJsonObject draft() const { return m_bundle; }
    bool checking() const { return !m_checkId.isEmpty(); }
    QJsonObject checked(int exitCode);
    QJsonObject finish(const QByteArray &answer) const;
    QStringList names() const;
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
    QJsonObject edit(const QJsonObject &args);
    QJsonObject submit(const QJsonObject &args);
    QJsonObject response(const QString &id, const QJsonObject &data);
    bool m_editable, m_autoCheck, m_directPatch;
    QJsonObject m_bundle, m_submission;
    QJsonArray m_history;
    int m_version = 0, m_checked = -1, m_checks = 0, m_edits = 0;
    QString m_checkId;
    QSet<QString> m_frames, m_calls;
    int m_count = 0, m_bytes = 0, m_argumentBytes = 0;
};
