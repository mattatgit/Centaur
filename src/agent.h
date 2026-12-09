#pragma once
#include <QObject>
#include <QFileInfo>
#include <QHash>
#include <QProcess>
#include <QTimer>
#include <QJsonObject>
#include <QElapsedTimer>
#include <QLocalSocket>
#include <QTemporaryDir>
#include <memory>
#include <functional>
#include "agenttools.h"
#include "draftinspection.h"

// Only host-authored fields may leave the validation boundary.
struct EditIssue {
    QString category, stage, hint;
    int operation = 0; // 1-based edit within the response, or 0 for the envelope.
    bool correctable = false;
    QString file; // Only a validated name from the GTK bundle.
};

// The agent proposes source; only the project coordinator can apply it.
class Agent : public QObject {
    Q_OBJECT
public:
    explicit Agent(QObject *parent = nullptr, int deadlineMs = 180000, QString designSocket = "/run/centaur-figma.sock");
    ~Agent() override;
    bool available() const;
    QJsonObject runtime() const;
    void refreshRuntime() { m_versionCache.clear(); }
    QString executable() const;
    bool busy() const;
    void ask(const QString &projectPath, const QJsonObject &state, const QString &source,
             const QString &imagePath = {}, const QString &runId = {});
    void cancel();
    std::function<bool(const QString &)> toolBaseCurrent, admitToolPrompt;
    std::function<bool()> canvasVisible;
    void setModel(const QString &model) { m_selectedModel = model; }
    static QJsonObject parseReply(const QByteArray &text, QString *error, EditIssue *issue = nullptr, QJsonValue *conflict = nullptr);
    QJsonValue reportedConflict() const { return m_reportedConflict; }
    EditIssue validationIssue() const { return m_issue; }
    static QJsonObject resolvePatch(const QJsonObject &patch, const QString &source, QString *error, EditIssue *issue = nullptr);
    QJsonObject diagnostics() const;
signals:
    void idle();
    void completed(const QJsonObject &reply);
    void failed(const QString &message);
    void creationStage(const QString &run, const char *stage, int draft = 0);
    void localDraftFrame(const QJsonObject &frame);
    void modelReported(const QString &model);
    void progress(const QJsonObject &event);
    void resultReady(const QString &runId, const QJsonObject &reply);
    void failureReady(const QString &runId, const QString &message, const QJsonObject &details);
private:
    void prepareVisuals(const QString &project, QJsonObject state, const QString &source, const QString &canvas);
    void startPrepared(const QString &projectPath, const QJsonObject &state, const QString &source, const QStringList &images);
    void closeDesignSocket();
    QString m_designSocketPath;
    QLocalSocket *m_designSocket = nullptr;
    std::unique_ptr<QTemporaryDir> m_visualDir;
    bool readToolEvent(const QJsonObject &event);
    void startToolCheck(const QJsonObject &validatedReply = {});
    QByteArray m_lastCanvasDigest;
    void cancelToolCheck();
    void inspectFrame(QJsonObject frame);
    DraftInspection *m_inspection = nullptr;
    QString m_inspectionBrief;
    QProcess *m_checker = nullptr;
    QString m_checkerPath;
    void writeToolFrame(const QJsonObject &frame);
    std::unique_ptr<AgentTools> m_tools;
    void readOutput();
    void readLine(const QByteArray &line);
    void readMessage(const QJsonObject &message, bool complete);
    void observe(const QString &phase, bool force = false);
    void stopProcess();
    void failRun(const QString &code, const QString &message);
    EditIssue m_issue;
    QJsonValue m_reportedConflict;
    mutable QHash<QString,QString> m_versionCache;
    QString runtimeVersion(const QFileInfo &file) const;
    QProcess m_process;
    QTimer m_timeout, m_streamCaptionTimer;
    QString m_pendingStreamPhase;
    bool m_cancelled = false;
    QString m_promptFile;
    QByteArray m_pendingOutput;
    QByteArray m_textOutput;
    QByteArray m_replyOutput;
    QByteArray m_responsePrefix;
    QString m_reportedModel;
    QString m_selectedModel, m_requestedModel;
    bool m_structuredOutput = false;
    QElapsedTimer m_clock;
    QJsonObject m_timings; // Monotonic offsets within this OMP attempt, in milliseconds.
    QString m_runId, m_phase, m_lastActivePhase, m_failureCode, m_lastEvent, m_providerOutcome;
    qint64 m_lastEventMs = -1, m_lastProviderMs = -1, m_lastPublishedMs = -1000;
    qint64 m_stdoutBytes = 0, m_stderrBytes = 0, m_promptBytes = 0;
    qint64 m_responseTextBytes = 0;
    int m_eventCount = 0, m_deltaCount = 0, m_retryCount = 0;
    int m_textUpdates = 0, m_thinkingUpdates = 0, m_turnCount = 0, m_nativeToolStarts = 0;
    int m_deadlineMs, m_responseLimitMs;
    qint64 m_processGroup = 0;
    bool m_started = false, m_agentEnded = false, m_resolving = false, m_streamIsPatch = false;
};
