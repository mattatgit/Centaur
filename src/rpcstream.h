#pragma once
#include <QHash>
#include <QJsonObject>
#include <QSet>

// Keep all session events. Only the representation of in-progress messages changes.
namespace RpcStream {
inline QJsonObject request(const QString &id) {
    return {{"type", "set_event_filter"}, {"id", id}, {"events", QJsonValue::Null}, {"messageUpdates", "delta"}};
}
inline bool acknowledged(const QJsonObject &frame, const QString &id) {
    const auto data = frame["data"].toObject();
    return frame["type"] == "response" && frame["id"] == id && frame["command"] == "set_event_filter"
        && frame["success"] == true && data.value("events").isNull() && data["messageUpdates"] == "delta";
}

class Totals {
    struct Bin {
        qint64 count = 0, bytes = 0;
    };
    QHash<QString, Bin> events, updates;
    qint64 argumentBytes = 0, framedBytes = 0;
    static QJsonObject summary(const QHash<QString, Bin> &bins) {
        QJsonObject result;
        for (auto it = bins.cbegin(); it != bins.cend(); ++it)
            result[it.key()] = QJsonObject{{"count", it->count}, {"bytes", it->bytes}};
        return result;
    }

public:
    void add(const QJsonObject &frame, qint64 bytes) {
        // Never use unknown wire strings as metric keys or retain any wire contents.
        static const QSet<QString> kinds{"ready", "session", "response", "agent_start", "turn_start", "message_start",
            "message_update", "message_end", "turn_end", "agent_end", "agent_pause", "prompt_result", "session_settled",
            "host_tool_call", "tool_execution_start", "tool_execution_update", "tool_execution_end", "auto_retry_start",
            "auto_retry_end", "rpc_chunk", "rpc_frame_error", "available_commands_update"};
        static const QSet<QString> subtypes{"start", "done", "error", "text_start", "text_delta", "text_end",
            "thinking_start", "thinking_delta", "thinking_end", "toolcall_start", "toolcall_delta", "toolcall_end",
            "image_start", "image_end"};
        const auto kind = frame["type"].toString();
        auto &bin = events[kinds.contains(kind) ? kind : QStringLiteral("other")];
        ++bin.count;
        bin.bytes += bytes;
        framedBytes += bytes;
        if (kind == "message_update") {
            const auto update = frame["assistantMessageEvent"].toObject();
            const auto subtype = update["type"].toString();
            auto &detail = updates[subtypes.contains(subtype) ? subtype : QStringLiteral("other")];
            ++detail.count;
            detail.bytes += bytes;
            if (subtype == "toolcall_delta")
                argumentBytes += update["delta"].toString().toUtf8().size();
        }
    }

    QJsonObject report(bool delta, qint64 stdoutBytes) const {
        return {{"messageUpdates", delta ? "delta" : "unconfirmed"}, {"stdoutBytes", stdoutBytes},
                {"unclassifiedBytes", stdoutBytes - framedBytes}, {"events", summary(events)},
                {"messageUpdateSubtypes", summary(updates)}, {"toolArgumentDeltaBytes", argumentBytes}};
    }
};
}
