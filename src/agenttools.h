#pragma once
#include "agentprompt.h"
#include "rpcstream.h"
#include <QJsonArray>
#include <QJsonObject>
#include <QSet>

// One snapshot and one pipe per Host request. No tool resolves a path on disk.
class AgentTools {
  public:
    AgentTools(QString run, const QJsonObject &state, const QJsonObject &bundle,
               AgentPrompt::Contract contract = AgentPrompt::Contract::ReadOnly, bool inspection = false);
    static QJsonObject scaffoldCreation(QJsonObject bundle);
    QJsonArray definitions() const;
    QJsonObject dispatch(const QJsonObject &frame, const QString &activeRun);
    QJsonObject canvasFrame(const QByteArray &png, const QByteArray &digest) const;
    int draftNumber() const { return m_version; }
    bool editable() const { return m_editable; }
    QJsonObject draft() const { return m_bundle; }
    bool checking() const { return !m_checkId.isEmpty(); }
    QJsonObject checked(int exitCode);
    bool inspectionAllowed() const { return m_inspection; }
    bool capturing() const { return !m_captureId.isEmpty(); }
    QJsonObject captured(const QByteArray &png, const QByteArray &sourceDigest);
    static constexpr int maxPngBytes = 192 * 1024;
    QJsonObject finish(const QByteArray &answer) const;
    QStringList names() const;
    QString registrationId() const { return m_run + "/register"; }
    QString promptId() const { return m_run + "/prompt"; }
    QJsonObject metrics() const;
    RpcStream::Totals transport;
    bool deltaUpdates = false;
    int streamedMessages = 0;
    bool lastAssistantStopped = false, negotiated = false;
    bool registered = false, prompted = false, admitted = false, ended = false, settled = false;
    bool displayingCanvas = false;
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
    QString m_checkId, m_captureId, m_project, m_request;
    bool m_inspection;
    bool m_creation;
    int m_captures = 0, m_imageBytes = 0, m_lastCaptured = -1;
    QSet<QString> m_frames, m_calls;
    int m_count = 0, m_bytes = 0, m_argumentBytes = 0;
};
