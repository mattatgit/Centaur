#include "agentprompt.h"
#include <QCryptographicHash>
#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QStringConverter>

QString AgentPrompt::readSection(const QString &resource, QString *error) {
    QFile file(resource);
    if (resource.startsWith(":/") && file.open(QIODevice::ReadOnly)) {
        QStringDecoder decoder(QStringDecoder::Utf8, QStringConverter::Flag::Stateless);
        QString text = decoder.decode(file.readAll());
        if (file.error() == QFileDevice::NoError && !decoder.hasError() && !text.contains(QChar::Null) && !text.trimmed().isEmpty())
            return text.trimmed();
    }
    *error = "Could not prepare the request. The packaged instructions are missing or invalid (" + resource.section('/', -1) + ").";
    return {};
}

QByteArray AgentPrompt::assemble(const QJsonObject &state, const QString &source, QString *error) {
    error->clear();
    const auto section = [error](const QString &name) {
        return readSection(":/centaur/prompts/" + name + ".md", error);
    };
    const bool gtk = state["appFormat"] == "gtk4-v1";
    QString text = section(gtk ? "gtk4-v1" : "qml-v1");
    text += "\n\nPROJECT AND CONVERSATION:\n";
    text += QString::fromUtf8(QJsonDocument(prepareContext(state)).toJson(QJsonDocument::Compact));
    text += gtk ? "\n\nCURRENT GTK4 BUNDLE:\n" : "\n\nCURRENT App.qml:\n";
    text += source + '\n';
    if (gtk && state["creationPending"].toBool()) {
        text += '\n' + section("tasks/create") + '\n';
    } else if (gtk && !QJsonDocument::fromJson(source.toUtf8()).object().isEmpty()) {
        auto edit = section("tasks/edit");
        const auto sha = QCryptographicHash::hash(source.toUtf8(), QCryptographicHash::Sha256).toHex();
        edit.replace("{{BASE_SHA256}}", QString::fromLatin1(sha));
        text += '\n' + edit + '\n';
    }
    if (state.contains("editCorrection"))
        text += '\n' + section("tasks/correction") + '\n';
    if (!state["import"].toObject().isEmpty())
        text += '\n' + section("tasks/import") + '\n';
    return error->isEmpty() ? text.toUtf8() : QByteArray{};
}

QJsonObject AgentPrompt::prepareContext(QJsonObject state) {
    // Existing previews are edited from their authoritative bundle, not from
    // the acquisition-time excerpts. Preserve inventory and current evidence;
    // do not mutate the stored project, source copy or conversation.
    if (state.value("appFormat")!="gtk4-v1" || !state.value("import").toObject()["previewReady"].toBool()) return state;
    for (const auto &key:{"sourceInspection","adaptationInspection"}) {
        auto inspection=state.value(key).toObject(); inspection.remove("files");
        inspection["excerptsOmitted"]=true; state[key]=inspection;
    }
    auto diagnostics=state.value("importDiagnostics").toObject(); QJsonArray recent;
    const auto request=state.value("logicalRequestId").toString();
    if (!request.isEmpty()) for (const auto &value:diagnostics["results"].toArray()) {
        if (value.toObject()["requestId"]==request) recent.append(value);
    }
    const auto currentResults=recent.size();
    while (recent.size()>1 && QJsonDocument(recent).toJson(QJsonDocument::Compact).size()>160000) recent.removeFirst();
    diagnostics["results"]=recent; diagnostics["historicalResultsOmitted"]=true;
    diagnostics["earlierCurrentResultsOmitted"]=currentResults-recent.size();
    state["importDiagnostics"]=diagnostics;
    auto messages=state["messages"].toArray();
    for (int i=0;i<messages.size();++i) { auto message=messages[i].toObject(); message.remove("agentDiagnostics"); messages[i]=message; }
    state["messages"]=messages;
    return state;
}

