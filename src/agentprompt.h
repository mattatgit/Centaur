#pragma once

#include <QByteArray>
#include <QJsonObject>
#include <QString>

namespace AgentPrompt {
QJsonObject prepareContext(QJsonObject state);
inline bool canInlineBundle(const QString &source) { return source.toUtf8().size() <= 8192; }
enum class Contract { Direct, ReadOnly, Draft, Iterative, Hybrid };
QByteArray assemble(const QJsonObject &state, const QString &source, QString *error,
                    Contract contract = Contract::Direct, bool inspection = false);
QString readSection(const QString &resource, QString *error);
} // namespace AgentPrompt
