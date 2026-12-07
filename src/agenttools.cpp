#include "agenttools.h"
#include <QJsonDocument>
#include <QStringList>

namespace {
const QStringList allowed{"app.py", "app.ui", "style.css"};
constexpr int lineLimit = 160, resultLimit = 16384, totalLimit = 131072, callLimit = 24;
QJsonObject failure(const QString &reason) { return {{"error", reason}}; }
bool integer(const QJsonValue &value) {
    return value.isDouble() && value.toInteger(-1) > 0 && value.toInteger(-1) <= 1000000;
}
}

AgentTools::AgentTools(QString run, const QJsonObject &state, const QJsonObject &bundle)
    : m_run(std::move(run)), m_revision(state["revision"].toInt()), m_files(bundle["files"].toObject()) {}

QJsonArray AgentTools::definitions() const {
    const QJsonObject number{{"type","integer"},{"minimum",1},{"maximum",1000000}};
    const QJsonObject properties{{"file",QJsonObject{{"type","string"},{"enum",QJsonArray::fromStringList(allowed)}}},
                                 {"startLine",number},{"endLine",number}};
    const QJsonObject parameters{{"type","object"},{"properties",properties},{"required",QJsonArray{"file"}},
                                 {"additionalProperties",false}};
    return {QJsonObject{{"name","read_app_files"},{"label","Read application file"},{"loadMode","essential"},
                        {"description","Read one file from this request's GTK bundle. Optional inclusive line range, up to 160 lines."},
                        {"parameters",parameters}}};
}

QJsonObject AgentTools::read(const QJsonObject &args) const {
    const auto file = args["file"].toString();
    if (!allowed.contains(file) || !m_files[file].isString()) return failure("unknown_file");
    for (const auto &key : args.keys())
        if (key != "file" && key != "startLine" && key != "endLine") return failure("invalid_arguments");
    if ((args.contains("startLine") && !integer(args["startLine"])) ||
        (args.contains("endLine") && !integer(args["endLine"]))) return failure("invalid_range");
    const auto lines = m_files[file].toString().split('\n');
    const int first = args["startLine"].toInt(1), last = args["endLine"].toInt(first + lineLimit - 1);
    if (first > lines.size() || last < first || last - first >= lineLimit) return failure("invalid_range");
    QString contents;
    int bytes = 0, next = first;
    for (; next <= qMin(qsizetype(last), lines.size()); ++next) {
        const auto &line = lines.at(next - 1);
        const int length = line.toUtf8().size() + (next > first);
        if (bytes + length > resultLimit) break;
        if (next > first) contents += '\n';
        contents += line;
        bytes += length;
    }
    if (next == first) return failure("line_exceeds_byte_limit");
    return {{"file",file},{"revision",m_revision},{"startLine",first},{"endLine",next - 1},
            {"totalLines",lines.size()},{"truncated",next <= lines.size() && (!args.contains("endLine") || next <= last)},
            {"text",contents}};
}

QJsonObject AgentTools::dispatch(const QJsonObject &frame, const QString &activeRun) {
    caption.clear();
    const auto id = frame["id"].toString(), call = frame["toolCallId"].toString();
    if (activeRun != m_run || !prompted || ended || settled || frame["type"] != "host_tool_call" ||
        id.isEmpty() || id.size() > 256 || call.isEmpty() || call.size() > 256 ||
        m_frames.contains(id) || m_calls.contains(call) || ++m_count > callLimit) return {};
    m_frames.insert(id);
    m_calls.insert(call);
    const auto args = frame["arguments"];
    if (!args.isObject() || QJsonDocument(args.toObject()).toJson(QJsonDocument::Compact).size() > 2048) return {};
    const auto data = frame["toolName"] == "read_app_files" ? read(args.toObject()) : failure("unknown_tool");
    if (!data.contains("error")) caption = "reading_" + data["file"].toString();
    const auto payload = QJsonDocument(data).toJson(QJsonDocument::Compact);
    const QJsonArray content{QJsonObject{{"type","text"},{"text",QString::fromUtf8(payload)}}};
    QJsonObject reply{{"type","host_tool_result"},{"id",id},{"result",QJsonObject{{"content",content}}},
                      {"isError",data.contains("error")}};
    m_bytes += QJsonDocument(reply).toJson(QJsonDocument::Compact).size();
    return m_bytes <= totalLimit ? reply : QJsonObject{};
}

QJsonObject AgentTools::metrics() const { return {{"calls",m_count},{"resultBytes",m_bytes}}; }
