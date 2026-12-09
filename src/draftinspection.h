#pragma once
#include <QJsonObject>
#include <QProcess>
#include <functional>

// One vision exchange. Its image is never part of the editing session's history.
class DraftInspection final : public QProcess {
  public:
    explicit DraftInspection(QObject *parent);
    void review(const QString &program, const QStringList &args, const QString &model, const QString &brief,
                QJsonObject receipt, QJsonObject image, std::function<bool()> authorised,
                std::function<void(QString)> complete);
    void stop();

  private:
    void consume();
    void send(const QJsonObject &frame);
    QJsonObject m_prompt;
    QString m_model, m_note;
    QByteArray m_buffer;
    qsizetype m_bytes = 0;
    bool m_deltaUpdates = false, m_sent = false, m_ended = false, m_stopped = false;
    std::function<bool()> m_authorised;
    std::function<void(QString)> m_complete;
};
