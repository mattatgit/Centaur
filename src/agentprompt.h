#pragma once

#include <QByteArray>
#include <QJsonObject>
#include <QString>

namespace AgentPrompt {
QJsonObject prepareContext(QJsonObject state);
QByteArray assemble(const QJsonObject &state, const QString &source, QString *error);
QString readSection(const QString &resource, QString *error);
} // namespace AgentPrompt
