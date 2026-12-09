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
        if (file.error() == QFileDevice::NoError && !decoder.hasError() && !text.contains(QChar::Null) &&
            !text.trimmed().isEmpty())
            return text.trimmed();
    }
    *error = "Could not prepare the request. The packaged instructions are missing or invalid (" +
             resource.section('/', -1) + ").";
    return {};
}

QByteArray AgentPrompt::assemble(const QJsonObject &state, const QString &source, QString *error,
                                 Contract contract, bool inspection) {
    error->clear();
    const auto section = [error](const QString &name) {
        return readSection(":/centaur/prompts/" + name + ".md", error);
    };
    const auto format = state.value("appFormat");
    // Legacy projects can persist an absent format as JSON null during a shared edit.
    const bool gtk = format == "gtk4-v1";
    const bool legacy = format.isUndefined() || format.isNull() || format == "" || format == "qml-v1";
    if (!gtk && !legacy) {
        *error = "Could not prepare the request. This application format is unsupported.";
        return {};
    }
    const auto imported = state.value("import").toObject();
    const bool pendingImport = !imported.isEmpty() && !imported["previewReady"].toBool();
    const bool correction = state.contains("editCorrection");
    QStringList sections{section("common"), section(gtk ? "gtk4-v1" : "qml-v1")};
    if (gtk)
        sections.append(section("design-guidance"));
    const auto sourceBytes = source.toUtf8();
    const bool controlled = contract != Contract::Direct;
    const bool inlineBundle =
        (contract == Contract::Hybrid || contract == Contract::Iterative) && canInlineBundle(source);
    if (controlled) {
        if (!gtk) {
            *error = "The controlled request requires a GTK4 application.";
            return {};
        }
        if (contract == Contract::ReadOnly) {
            sections.append(
                "Only read_app_files is available. Return a JSON question with kind and message.");
        } else {
            sections.append(section("tasks/controlled-tools"));
            if (state["creationPending"].toBool())
                sections.append(
                    "This project has no application source. Use create_app on draft 0 with the "
                    "real app.ui and logical dimensions. Include style.css for the intended visual "
                    "character. "
                    "Omit app.py if the native widgets already provide the first interaction; Centaur "
                    "supplies "
                    "a minimal create_window(builder) entry point you may edit. Establish the requested "
                    "application's first useful screen as soon as you can implement its core interaction. "
                    "For a writing app this can be a styled, editable writing area. When independent work "
                    "remains, call create_app before implementing secondary behaviour or polishing the "
                    "layout. "
                    "Continue that work with edit_app against the validated draft. Skip placeholder screens. "
                    "A complete small app can be submitted after its first successful check. Centaur adds "
                    "the "
                    "editable default frame and close control. Use windowTreatment custom when an "
                    "intentional alternative window treatment is needed.");
            if (inspection)
                sections.append(section("tasks/private-inspection"));
            if (contract == Contract::Hybrid || contract == Contract::Iterative)
                sections.append(
                    "edit_app automatically validates the resulting draft and returns valid or an error with "
                    "its draft number. Correct a rejected draft using its actual current contents.");
            else
                sections.append(
                    "After editing, use check_app to validate the exact draft before submitting.");
        }
    }
    if (!controlled && !correction)
        sections.append(section("tasks/discussion-and-history"));

    if (gtk && (!controlled || (contract == Contract::Hybrid && inlineBundle))) {
        if (correction || (!pendingImport && !state["creationPending"].toBool() &&
                           !QJsonDocument::fromJson(sourceBytes).object().isEmpty())) {
            auto edit = section("tasks/edit");
            const QString marker = "{{BASE_SHA256}}";
            if (edit.count(marker) != 1) {
                *error = "Could not prepare the request. The packaged edit instructions require one source "
                         "digest.";
                return {};
            }
            edit.replace(marker,
                         QString::fromLatin1(
                             QCryptographicHash::hash(sourceBytes, QCryptographicHash::Sha256).toHex()));
            if (inlineBundle)
                sections.append(
                    "For a precise edit to the supplied bundle, you may return a direct patch immediately. "
                    "Once you attempt a private edit you must use checked submission.");
            sections.append(edit);
        } else if (!pendingImport && state["creationPending"].toBool()) {
            sections.append(section("tasks/create"));
        }
    }
    if (!controlled && correction) {
        sections.append(section("tasks/correction"));
    } else if (!controlled && !imported.isEmpty()) {
        sections.append(section("tasks/import"));
    }
    if (!error->isEmpty())
        return {};

    // All resource selection and interpolation finish before any request data is appended.
    QByteArray bytes = sections.join("\n\n").toUtf8();
    bytes += "\n\nPROJECT AND CONVERSATION:\n";
    if (controlled) {
        QJsonObject context;
        for (const auto *key : {"name", "revision", "messages", "requestText", "requestAuthor",
                                "activeDirections", "requestComment", "decisions", "canvasAttached",
                                "visualReferences", "referenceNote", "annotations"})
            if (state.contains(key))
                context[key] = state[key];
        const auto bundle = QJsonDocument::fromJson(sourceBytes).object();
        for (const auto *key : {"format", "width", "height", "designSystem"})
            context[key] = bundle[key];
        bytes += QJsonDocument(context).toJson(QJsonDocument::Compact);
        if (!inlineBundle)
            return bytes;
    } else {
        bytes += QJsonDocument(prepareContext(state)).toJson(QJsonDocument::Compact);
    }
    bytes += gtk ? "\n\nCURRENT GTK4 BUNDLE:\n" : "\n\nCURRENT App.qml:\n";
    bytes += sourceBytes;
    bytes += '\n';
    return bytes;
}

QJsonObject AgentPrompt::prepareContext(QJsonObject state) {
    // Existing previews are edited from their authoritative bundle, not from
    // the acquisition-time excerpts. Preserve inventory and current evidence;
    // do not mutate the stored project, source copy or conversation.
    if (state.value("appFormat") != "gtk4-v1" || !state.value("import").toObject()["previewReady"].toBool())
        return state;
    for (const auto &key : {"sourceInspection", "adaptationInspection"}) {
        auto inspection = state.value(key).toObject();
        inspection.remove("files");
        inspection["excerptsOmitted"] = true;
        state[key] = inspection;
    }
    auto diagnostics = state.value("importDiagnostics").toObject();
    QJsonArray recent;
    const auto request = state.value("logicalRequestId").toString();
    if (!request.isEmpty())
        for (const auto &value : diagnostics["results"].toArray()) {
            if (value.toObject()["requestId"] == request)
                recent.append(value);
        }
    const auto currentResults = recent.size();
    while (recent.size() > 1 && QJsonDocument(recent).toJson(QJsonDocument::Compact).size() > 160000)
        recent.removeFirst();
    diagnostics["results"] = recent;
    diagnostics["historicalResultsOmitted"] = true;
    diagnostics["earlierCurrentResultsOmitted"] = currentResults - recent.size();
    state["importDiagnostics"] = diagnostics;
    auto messages = state["messages"].toArray();
    for (int i = 0; i < messages.size(); ++i) {
        auto message = messages[i].toObject();
        message.remove("agentDiagnostics");
        messages[i] = message;
    }
    state["messages"] = messages;
    return state;
}
