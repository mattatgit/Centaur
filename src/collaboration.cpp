#include <QSysInfo>
#include "collaboration.h"
#include "attachments.h"
#include "activitytiming.h"
#include <QCryptographicHash>
#include <QDateTime>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QHostAddress>
#include <QImageReader>
#include <QBuffer>
#include <QJsonDocument>
#include <QNetworkInterface>
#include <QProcess>
#include <QRandomGenerator>
#include <QSaveFile>
#include <QSslConfiguration>
#include <QSslKey>
#include <QUuid>
#include <QRegularExpression>
#include <QUrl>
#include <utility>

namespace {
constexpr int maxFrame = 8 * 1024 * 1024;
constexpr int maxAvatar = 300 * 1024;
qint64 now() { return QDateTime::currentMSecsSinceEpoch(); }
QString digest(const QByteArray &bytes) { return QString::fromLatin1(QCryptographicHash::hash(bytes, QCryptographicHash::Sha256).toHex()); }
QString avatarPath(const QString &root, const QString &hash) {
    return root + "/avatars/" + hash;
}
QByteArray avatarBytes(const QString &path) {
    QFile file(path);
    if (!file.open(QIODevice::ReadOnly) || file.size() > maxAvatar) return {};
    return file.read(maxAvatar + 1);
}
QString cacheAvatar(const QString &root, const QByteArray &bytes, const QString &expected = {}) {
    if (bytes.isEmpty() || bytes.size() > maxAvatar) return {};
    const auto hash = digest(bytes);
    if (!expected.isEmpty() && expected != hash) return {};
    QBuffer buffer;
    buffer.setData(bytes);
    buffer.open(QIODevice::ReadOnly);
    QImageReader reader(&buffer);
    const auto format = reader.format();
    if (format != "png" && format != "jpeg") return {};
    const auto size = reader.size();
    if (!size.isValid() || size.isEmpty() || size.width() > 256 || size.height() > 256 || reader.read().isNull()) return {};
    const auto folder = root + "/avatars";
    if (!QDir().mkpath(folder)) return {};
    QFile::setPermissions(folder, QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner);
    const auto target = avatarPath(root, hash);
    return (QFileInfo::exists(target) || Workspace::writeFile(target, bytes)) ? hash : QString();
}
QString historyIdentity(const QJsonObject &member) {
    const auto earlier = member["previousIds"].toArray();
    return member["profileId"].toString(earlier.isEmpty() ? member["id"].toString() : earlier.first().toString());
}
const QString hostColour = "#138EF5";
QString nextColour(const QJsonObject &members) {
    QSet<QString> used;
    for (const auto &value : members) used.insert(value.toObject()["color"].toString());
    const QStringList colours{"#FF6157", "#168A71", "#784AD2", "#B36413", "#B13D8F"};
    for (const auto &colour : colours) if (!used.contains(colour)) return colour;
    return colours.at(members.size() % colours.size());
}
QString secret() {
    QByteArray bytes(32, Qt::Uninitialized);
    for (int i = 0; i < bytes.size(); i += 4) { const auto n = QRandomGenerator::system()->generate(); memcpy(bytes.data() + i, &n, 4); }
    return QString::fromLatin1(bytes.toBase64(QByteArray::Base64UrlEncoding | QByteArray::OmitTrailingEquals));
}
QJsonObject readObject(const QString &path) {
    QFile file(path); return file.open(QIODevice::ReadOnly) ? QJsonDocument::fromJson(file.readAll()).object() : QJsonObject();
}
bool privateFile(const QString &path, const QJsonObject &value, QString *error = nullptr) {
    QSaveFile file(path);
    const auto bytes = QJsonDocument(value).toJson(QJsonDocument::Compact);
    if (file.open(QIODevice::WriteOnly) && file.setPermissions(QFile::ReadOwner | QFile::WriteOwner)
        && file.write(bytes) == bytes.size() && file.commit()) return true;
    if (error) *error = file.errorString();
    return false;
}
void write(QIODevice *socket, const QJsonObject &data) {
    const auto bytes = QJsonDocument(data).toJson(QJsonDocument::Compact) + '\n';
    // Bound memory when a slow client stops consuming snapshots.
    if (auto *tcp = qobject_cast<QAbstractSocket *>(socket)) {
        if (bytes.size() > maxFrame || tcp->bytesToWrite() > maxFrame) { tcp->abort(); return; }
    }
    socket->write(bytes);
}
}

void TlsServer::incomingConnection(qintptr descriptor) {
    auto *socket = new QSslSocket(this);
    socket->setReadBufferSize(maxFrame + 1);
    if (!socket->setSocketDescriptor(descriptor)) { socket->deleteLater(); return; }
    if (accepted) accepted(socket); else socket->deleteLater();
}

CollaborationHost::CollaborationHost(const QString &root, QObject *parent) : QObject(parent), m_workspace(root), m_iroh(root) {
    m_shares = readObject(root + "/network/shares.json");
    m_revocations = m_shares.take("_revocations").toObject();
    m_avatar = cacheAvatar(root, avatarBytes(root + "/profile-avatar-wire"));
    for (const auto &id : m_shares.keys()) {
        auto share = m_shares.value(id).toObject();
        auto members = share["members"].toObject();
        for (const auto &key : members.keys()) {
            auto member = members.value(key).toObject();
            if (member.contains("color")) continue;
            member["color"] = nextColour(members);
            members[key] = member;
        }
        share["members"] = members;
        m_shares[id] = share;
    }
    m_server.accepted = [this](QSslSocket *socket) { accept(socket); };
    m_internetServer.accepted = m_server.accepted;
    connect(&m_iroh, &IrohBridge::prepared, this, [this] {
        const auto pending = std::exchange(m_invitations, {});
        for (const auto &request : pending) {
            QString error; const auto code = invite(request.id, request.owner, "iroh", &error);
            request.reply(code, error);
        }
        emit membershipChanged();
    });
    connect(&m_iroh, &IrohBridge::failed, this, [this](const QString &error) {
        const auto pending = std::exchange(m_invitations, {});
        for (const auto &request : pending) request.reply({}, error);
        emit membershipChanged();
    });
    connect(&m_iroh, &IrohBridge::unavailable, this, &CollaborationHost::membershipChanged);
    restoreListeners();
    m_watchdog.setInterval(5000);
    connect(&m_watchdog, &QTimer::timeout, this, [this] {
        const auto sockets = m_peers.keys();
        for (auto *socket : sockets) {
            const auto peer = m_peers.value(socket);
            if (now() - peer.lastSeen > (peer.member.isEmpty() ? 10000 : 30000)) socket->abort();
        }
    });
    m_watchdog.start();
}
CollaborationHost::~CollaborationHost() {
    for (auto *socket : m_peers.keys()) { disconnect(socket, nullptr, this, nullptr); socket->abort(); }
}
bool CollaborationHost::save(QString *error) {
    auto data = m_shares;
    if (!m_revocations.isEmpty()) data["_revocations"] = m_revocations;
    return privateFile(m_workspace.root() + "/network/shares.json", data, error);
}
void CollaborationHost::restoreListeners() {
    bool lan = false, internet = false;
    for (const auto *records : {&m_shares, &m_revocations}) {
        for (const auto &value : *records) {
            const auto record = value.toObject();
            lan |= record["lan"].toBool(!record.contains("iroh"));
            internet |= record["iroh"].toBool();
        }
    }
    QString error;
    if (lan) listen(&error); else m_server.close();
    if (internet) listenInternet(&error);
    else if (m_invitations.isEmpty()) { m_iroh.unlisten(); m_internetServer.close(); }
}
QString CollaborationHost::suggestedAddress() {
    for (const auto &interface : QNetworkInterface::allInterfaces()) {
        if (!(interface.flags() & QNetworkInterface::IsUp) || interface.flags() & QNetworkInterface::IsLoopBack) continue;
        for (const auto &entry : interface.addressEntries()) {
            const auto ip = entry.ip();
            if (ip.protocol() == QAbstractSocket::IPv4Protocol && !ip.isLoopback() && !ip.isLinkLocal()) return ip.toString();
        }
    }
    return {};
}
bool CollaborationHost::certificate(QString *error) {
    if (!QSslSocket::supportsSsl()) { if (error) *error = "TLS support is unavailable in this installation."; return false; }
    const auto folder = m_workspace.root() + "/network";
    if (!QDir().mkpath(folder)) return false;
    QFile::setPermissions(folder, QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner);
    const auto cert = folder + "/certificate.pem", key = folder + "/key.pem";
    if (QFileInfo::exists(cert) != QFileInfo::exists(key)) {
        if (error) *error = "The Host identity is incomplete. Restore the existing identity before sharing or deploying.";
        return false;
    }
    if (!QFileInfo::exists(cert)) {
        QProcess openssl;
        openssl.start("openssl", {"req", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256", "-days", "3650",
            "-subj", "/CN=Centaur local project host", "-keyout", key, "-out", cert});
        if (!openssl.waitForFinished(15000) || openssl.exitCode() != 0) {
            if (error) *error = "Could not create the host certificate. Check the OpenSSL installation.";
            return false;
        }
        QFile::setPermissions(key, QFile::ReadOwner | QFile::WriteOwner);
    }
    return true;
}
bool CollaborationHost::listen(QString *error) {
    if (m_server.isListening()) return true;
    if (!certificate(error)) return false;
    if (!m_server.listen(QHostAddress::AnyIPv4, quint16(qEnvironmentVariableIsSet("CENTAUR_PORT") ? qEnvironmentVariableIntValue("CENTAUR_PORT") : 43177))) {
        if (error) *error = "Could not start sharing on port 43177: " + m_server.errorString();
        return false;
    }
    return true;
}
bool CollaborationHost::listenInternet(QString *error) {
    if (!m_internetServer.isListening()) {
        if (!certificate(error)) return false;
        if (!m_internetServer.listen(QHostAddress::LocalHost, 0)) {
            if (error) *error = "Could not start the local project listener.";
            return false;
        }
        m_iroh.listen(m_internetServer.serverPort());
    }
    return true;
}
void CollaborationHost::inviteInternet(const QString &id, const QString &owner, std::function<void(QString, QString)> reply) {
    QString error;
    if (m_workspace.load(id).isEmpty()) { reply({}, "This project is unavailable."); return; }
    if (m_invitations.size() >= 8) { reply({}, "Wait for the current invitations to finish."); return; }
    if (!listenInternet(&error)) { reply({}, error); return; }
    const auto serial = ++m_invitationSerial;
    m_invitations.insert(serial, {id, owner, std::move(reply)});
    QTimer::singleShot(20000, this, [this, serial] {
        if (!m_invitations.contains(serial)) return;
        const auto request = m_invitations.take(serial);
        request.reply({}, "The networking helper is not ready. Check the installation and try again.");
    });
    m_iroh.refresh();
}
QString CollaborationHost::invite(const QString &id, const QString &owner, const QString &address, QString *error) {
    const bool internet = address == "iroh";
    const QHostAddress ip(address.trimmed());
    if (m_workspace.load(id).isEmpty() || (!internet && (ip.isNull() || ip == QHostAddress::AnyIPv4 || ip.protocol() != QAbstractSocket::IPv4Protocol))) {
        if (error) *error = "Choose this computer's reachable local IPv4 address.";
        return {};
    }
    if (internet ? !m_iroh.ready() : !listen(error)) return {};
    auto share = m_shares.value(id).toObject();
    if (!share.isEmpty() && !share.contains("iroh") && !share.contains("lan")) share["lan"] = true;
    if (!share.contains("owner")) share["owner"] = owner;
    share[internet ? "iroh" : "lan"] = true;
    auto invites = share["invites"].toObject();
    auto expired = share["expiredInvites"].toArray();
    for (const auto &hash : invites.keys()) {
        if (invites[hash].toDouble() >= now()) continue;
        invites.remove(hash); expired.append(hash);
    }
    while (expired.size() > 256) expired.removeFirst();
    share["expiredInvites"] = expired;
    const auto token = secret();
    invites[digest(token.toUtf8())] = double(now() + 20 * 60 * 1000);
    share["invites"] = invites;
    const auto previous = m_shares;
    m_shares[id] = share;
    if (!save(error)) { m_shares = previous; return {}; }
    QFile certificate(m_workspace.root() + "/network/certificate.pem");
    if (!certificate.open(QIODevice::ReadOnly)) { if (error) *error = "Could not read the host certificate."; return {}; }
    const QSslCertificate cert(certificate.readAll());
    QJsonObject invitation{{"version", 1}, {"host", address.trimmed()}, {"port", m_server.serverPort()},
        {"project", id}, {"pin", QString::fromLatin1(cert.digest(QCryptographicHash::Sha256).toHex())}, {"invite", token}};
    if (internet) {
        invitation.remove("host"); invitation.remove("port");
        invitation["version"] = 2; invitation["transport"] = "iroh";
        invitation["endpoint"] = m_iroh.address();
    }
    return (internet ? "centaur2:" : "centaur1:") + QString::fromLatin1(QJsonDocument(invitation).toJson(QJsonDocument::Compact).toBase64(QByteArray::Base64UrlEncoding | QByteArray::OmitTrailingEquals));
}
QJsonObject CollaborationHost::sharing(const QString &id) const {
    const auto share = m_shares[id].toObject();
    QJsonArray names;
    QJsonArray participants;
    if (!share.isEmpty()) participants.append(QJsonObject{{"id", "host"}, {"system", QSysInfo::currentCpuArchitecture()+"-"+QSysInfo::kernelType()}, {"name", share["owner"]}, {"displayName", share["displayOwner"].toString(share["owner"].toString())},
        {"color", hostColour}, {"avatar", m_avatar}});
    for (const auto &value : share["members"].toObject()) {
        auto member = value.toObject();
        names.append(member["name"]);
        member.remove("profileKey");
        member["profileId"] = historyIdentity(member);
        participants.append(member);
    }
    bool guestOnline = false;
    for (const auto &peer : m_peers) {
        if (!peer.member.isEmpty() && peer.project == id && share["members"].toObject().contains(peer.credential)) {
            guestOnline = true; break;
        }
    }
    return {{"enabled", !share.isEmpty()}, {"guestOnline", guestOnline},
        {"internetReady", m_iroh.ready()}, {"owner", share["owner"]}, {"members", names}, {"participants", participants},
        {"attachments",1}, {"annotationIds", 1}};
}
bool CollaborationHost::setOwnerDisplayName(const QString &name) {
    const auto before = m_shares;
    for (const auto &id : m_shares.keys()) {
        auto share = m_shares[id].toObject();
        share["displayOwner"] = name;
        m_shares[id] = share;
    }
    if (m_shares == before) return true;
    if (!save(nullptr)) { m_shares = before; return false; }
    emit membershipChanged();
    return true;
}
void CollaborationHost::refreshAvatar() {
    const auto hash = cacheAvatar(m_workspace.root(), avatarBytes(m_workspace.root() + "/profile-avatar-wire"));
    if (hash == m_avatar) return;
    m_avatar = hash;
    emit membershipChanged();
}
bool CollaborationHost::stopSharing(const QString &id, QString *error, bool projectRemoved) {
    const auto previousShares = m_shares, previousRevocations = m_revocations;
    const auto share = m_shares.take(id).toObject();
    const auto members = share["members"].toObject();
    const QString reason = projectRemoved ? "projectRemoved" : "sharingEnded";
    if (!members.isEmpty()) {
        auto record = m_revocations.value(id).toObject();
        auto credentials = record["credentials"].toObject();
        for (const auto &hash : members.keys()) credentials[hash] = reason;
        // A revoked credential can recover only the end notification, across
        // host restarts and subsequent shares of the same project.
        record["credentials"] = credentials;
        record["lan"] = record["lan"].toBool() || share["lan"].toBool(!share.contains("iroh"));
        record["iroh"] = record["iroh"].toBool() || share["iroh"].toBool();
        m_revocations[id] = record;
    }
    if (!save(error)) { m_shares = previousShares; m_revocations = previousRevocations; return false; }
    for (const auto serial : m_invitations.keys()) if (m_invitations[serial].id == id) {
        const auto pending = m_invitations.take(serial); pending.reply({}, "Sharing was stopped before the invitation was created.");
    }
    for (auto *socket : m_peers.keys()) if (m_peers.value(socket).project == id) removePeer(socket, reason);
    restoreListeners();
    return true;
}
bool CollaborationHost::leave(const QString &id, const QString &hash) {
    auto share = m_shares.value(id).toObject();
    auto members = share["members"].toObject();
    if (!members.contains(hash)) return false;
    const auto previous = m_shares;
    const auto member = members.value(hash).toObject();
    const auto profileKey = member["profileKey"].toString();
    if (!profileKey.isEmpty()) {
        auto formerProfiles = share["formerProfiles"].toObject();
        formerProfiles[profileKey] = member;
        share["formerProfiles"] = formerProfiles;
    }
    members.remove(hash);
    share["members"] = members;
    m_shares[id] = share;
    if (!save(nullptr)) { m_shares = previous; return false; }
    for (auto *socket : m_peers.keys()) {
        const auto peer = m_peers.value(socket);
        if (peer.project == id && peer.credential == hash) removePeer(socket, "left");
    }
    emit membershipChanged();
    return true;
}
void CollaborationHost::removePeer(QSslSocket *socket, const QString &reason) {
    auto &peer = m_peers[socket];
    peer.project.clear(); peer.member.clear(); peer.credential.clear();
    const QString message = reason == "sharingEnded" ? "The owner stopped sharing this project."
        : reason == "left" ? "This device left the project." : "The owner removed this project.";
    write(socket, {{"type", "removed"}, {"reason", reason}, {"message", message}});
    socket->disconnectFromHost();
}
void CollaborationHost::accept(QSslSocket *socket) {
    if (m_peers.size() >= 24) { socket->abort(); socket->deleteLater(); return; }
    Peer peer;
    peer.lastSeen = now();
    m_peers.insert(socket, peer);
    const auto folder = m_workspace.root() + "/network/";
    socket->setLocalCertificate(folder + "certificate.pem");
    socket->setPrivateKey(folder + "key.pem");
    socket->setProtocol(QSsl::TlsV1_2OrLater);
    socket->setPeerVerifyMode(QSslSocket::VerifyNone); // Members authenticate inside TLS, not with client certificates.
    connect(socket, &QSslSocket::readyRead, this, [this, socket] { read(socket); });
    connect(socket, &QSslSocket::disconnected, this, [this, socket] {
        const auto peer = m_peers.take(socket);
        socket->deleteLater();
        if (!peer.member.isEmpty()) emit membershipChanged();
    });
    connect(socket, &QSslSocket::errorOccurred, this, [socket] { socket->abort(); });
    socket->startServerEncryption();
}
void CollaborationHost::read(QSslSocket *socket) {
    if (!socket->isEncrypted() || !m_peers.contains(socket)) return;
    m_peers[socket].buffer += socket->readAll();
    while (m_peers.contains(socket) && m_peers[socket].buffer.contains('\n')) {
        auto &buffer = m_peers[socket].buffer;
        const auto index = buffer.indexOf('\n');
        if (index > maxFrame) { socket->abort(); return; }
        QJsonParseError error;
        const auto data = QJsonDocument::fromJson(buffer.left(index), &error);
        buffer.remove(0, index + 1);
        if (error.error != QJsonParseError::NoError || !data.isObject()) { socket->abort(); return; }
        receive(socket, data.object());
    }
    if (m_peers.contains(socket) && m_peers[socket].buffer.size() > maxFrame) socket->abort();
}
void CollaborationHost::receive(QSslSocket *socket, QJsonObject data) {
    auto peer = m_peers.value(socket);
    peer.lastSeen = now(); m_peers[socket] = peer;
    auto reject = [socket](const QString &message, const QString &code = "unavailable") { write(socket, {{"type", "rejected"}, {"message", message}, {"code",code}}); socket->disconnectFromHost(); };
    if (peer.member.isEmpty()) {
        if (data["type"] != "hello" || data["version"] != 1) { reject("This Centaur connection is incompatible.","version"); return; }
        const auto id = data["project"].toString();
        const auto token = data["memberToken"].toString();
        if (token.size() != 43) { reject("The participant credential is invalid."); return; }
        const auto hash = digest(token.toUtf8());
        const auto revocation = m_revocations.value(id).toObject()["credentials"].toObject().value(hash).toString();
        if (!revocation.isEmpty()) { removePeer(socket, revocation); return; }
        auto share = m_shares.value(id).toObject();
        const auto state = m_workspace.load(id);
        if (share.isEmpty() || state.isEmpty() || state["archived"].toBool()) { reject("This project is no longer shared."); return; }
        if (state["appFormat"] == "gtk4-v1" && !data["appFormats"].toArray().contains("gtk4-v1")) {
            reject("This project requires the GTK4 version of Centaur.","version"); return;
        }
        auto members = share["members"].toObject();
        auto member = members[hash].toObject();
        if (data["leave"].toBool()) {
            if (!member.isEmpty() && !leave(id, hash)) { socket->disconnectFromHost(); return; }
            removePeer(socket, "left"); return;
        }
        const bool joined = member.isEmpty();
        // This proof links display history only. Admission and command
        // sequencing still require a fresh invitation and membership token.
        const auto profileToken = data["profileToken"].toString();
        static const QRegularExpression profilePattern("^[A-Za-z0-9_-]{43}$");
        const auto profileKey = profilePattern.match(profileToken).hasMatch() ? digest(profileToken.toUtf8()) : QString();
        const auto displayName = data["displayName"].toString().trimmed().left(50);
        bool profileAvailable = !profileKey.isEmpty();
        for (const auto &value : members)
            if (value.toObject()["profileKey"] == profileKey) profileAvailable = false;
        if (joined) {
            auto invites = share["invites"].toObject();
            const auto invitationHash = digest(data["invite"].toString().toUtf8());
            if (share["usedInvites"].toArray().contains(invitationHash)) {
                reject("This invite code has already been used.","used"); return;
            }
            if (share["expiredInvites"].toArray().contains(invitationHash) ||
                (invites.contains(invitationHash) && invites[invitationHash].toDouble() < now())) {
                reject("This invite code has expired","expired"); return;
            }
            if (!invites.contains(invitationHash)) {
                reject("This invite code is invalid or no longer active.","invalid"); return;
            }
            auto name = data["name"].toString().trimmed().left(50);
            if (name.isEmpty()) { reject("Enter your name to join."); return; }
            auto formerProfiles = share["formerProfiles"].toObject();
            const auto former = profileAvailable ? formerProfiles.take(profileKey).toObject() : QJsonObject();
            QSet<QString> names{share["owner"].toString().toCaseFolded()};
            for (const auto &value : members) names.insert(value.toObject()["name"].toString().toCaseFolded());
            for (const auto &value : state["messages"].toArray()) if (value.toObject()["kind"] == "human") names.insert(value.toObject()["author"].toString().toCaseFolded());
            for (const auto &value : state["contributors"].toArray()) names.insert(value.toString().toCaseFolded());
            for (const auto &value : state["annotations"].toArray()) names.insert(value.toObject()["author"].toString().toCaseFolded());
            for (const auto &value : state["decisions"].toArray()) for (const auto &author : value.toObject()["authors"].toArray()) names.insert(author.toString().toCaseFolded());
            // The coordinator uses unique actor names for legacy agent requests.
            // The authenticated profile supplies the independent, editable label.
            if (!former.isEmpty()) name = former["name"].toString(name);
            const auto original = name;
            int suffix = 2;
            // Reuse an authenticated former name when it isn't in current use.
            bool keepName = name == former["name"].toString()
                && share["owner"].toString().toCaseFolded() != name.toCaseFolded();
            for (const auto &value : members)
                if (value.toObject()["name"].toString().toCaseFolded() == name.toCaseFolded()) keepName = false;
            if (!keepName)
                while (names.contains(name.toCaseFolded())) name = original.left(40) + " (" + QString::number(suffix++) + ")";
            member = {{"id", QUuid::createUuid().toString(QUuid::WithoutBraces)}, {"name", name}, {"displayName", displayName.isEmpty() ? data["name"].toString().trimmed().left(50) : displayName}, {"color", nextColour(members)}};
            if (!former.isEmpty()) {
                auto previousIds = former["previousIds"].toArray();
                previousIds.append(former["id"]);
                // The live conversation retains at most 250 messages.
                while (previousIds.size() > 250) previousIds.removeFirst();
                member["previousIds"] = previousIds;
                member["profileId"] = historyIdentity(former);
                member["avatar"] = former["avatar"];
                const auto color = former["color"].toString();
                bool available = !color.isEmpty() && color != hostColour;
                for (const auto &value : members)
                    if (value.toObject()["color"] == color) available = false;
                if (available) member["color"] = color;
            }
            if (profileAvailable) member["profileKey"] = profileKey;
            members[hash] = member; share["members"] = members;
            share["formerProfiles"] = formerProfiles;
            invites.remove(invitationHash); share["invites"] = invites;
            // Keep bounded fingerprints for feedback. Only active invites
            // above can admit a guest, and the original codes are never saved.
            auto used=share["usedInvites"].toArray(); used.append(invitationHash);
            while (used.size()>256) used.removeFirst();
            share["usedInvites"]=used;
            const auto previous = m_shares;
            m_shares[id] = share;
            QString error;
            if (!save(&error)) { m_shares = previous; reject("Could not save your membership. Ask the owner to check storage."); return; }
        } else {
            // Existing members can adopt a proof on an authenticated connection.
            const auto previous = m_shares;
            if (profileAvailable && member["profileKey"].toString().isEmpty() && !share["formerProfiles"].toObject().contains(profileKey))
                member["profileKey"] = profileKey;
            if (!displayName.isEmpty()) member["displayName"] = displayName;
            members[hash] = member;
            share["members"] = members;
            m_shares[id] = share;
            if (m_shares != previous) {
                if (!save(nullptr)) { m_shares = previous; reject("Could not save your profile. Please retry."); return; }
                emit membershipChanged();
            }
        }
        const auto architecture = data["system"].toString();
        if ((architecture == "aarch64-linux" || architecture == "x86_64-linux") && member["system"] != architecture) {
            member["system"] = architecture; members[hash] = member; share["members"] = members;
            m_shares[id] = share; save(nullptr);
        }
        peer.project = id; peer.member = member["id"].toString(); peer.name = member["name"].toString();
        peer.credential = hash; peer.avatars = data["avatars"] == 1; peer.attachments = data["attachments"] == 1; m_peers[socket] = peer;
        write(socket, {{"type", "welcome"}, {"version", 1}, {"memberId", peer.member}, {"name", peer.name}, {"profileNames", 1}, {"avatars", 1}});
        emit membershipChanged();
        sendSnapshot(socket);
        return;
    }
    if (data["type"] == "getRelease") {
        const auto hash = data["digest"].toString();
        const auto offer = m_workspace.load(peer.project)["releases"].toObject().value(hash).toObject();
        const auto members = m_shares[peer.project].toObject()["members"].toObject();
        if (!members.contains(peer.credential) || !offer["targets"].toArray().contains(peer.member)
            || !QRegularExpression("^[a-f0-9]{64}$").match(hash).hasMatch()) return;
        QFile file(m_workspace.projectPath(peer.project)+"/.centaur/releases/"+hash+".json");
        if (!file.open(QIODevice::ReadOnly) || file.size()>1024*1024) {
            write(socket, {{"type","error"},{"message","The release could not be transferred. Retry in Apps."}}); return;
        }
        write(socket, {{"type","release"},{"digest",hash},{"bytes",QString::fromLatin1(file.readAll().toBase64())}});
        return;
    }
    if (data["type"] == "getAttachment") {
        const auto hash=data["hash"].toString();
        if (!m_shares.value(peer.project).toObject()["members"].toObject().contains(peer.credential)) {
            socket->disconnectFromHost(); return;
        }
        const auto ref=Attachments::referencedImage(m_workspace.load(peer.project),hash);
        const auto bytes=ref.isEmpty() ? QByteArray() : Attachments::read(m_workspace.projectPath(peer.project),ref);
        write(socket,{{"type","attachment"},{"hash",hash.left(64)},{"bytes",QString::fromLatin1(bytes.toBase64())}});
        return;
    }
    if (data["type"] == "ping") { write(socket, {{"type", "pong"}}); return; }
    if (data["type"] == "profileName") {
        const auto name = data["displayName"].toString().trimmed().left(50);
        auto share = m_shares.value(peer.project).toObject();
        auto members = share["members"].toObject();
        auto member = members.value(peer.credential).toObject();
        if (name.isEmpty() || member.isEmpty() || member["displayName"] == name) return;
        const auto previous = m_shares;
        member["displayName"] = name;
        members[peer.credential] = member;
        share["members"] = members;
        m_shares[peer.project] = share;
        if (!save(nullptr)) { m_shares = previous; write(socket, {{"type","error"},{"message","Could not save the profile name. Please retry."}}); }
        else emit membershipChanged();
        return;
    }
    if (data["type"] == "profileAvatar" && peer.avatars) {
        const auto encoded = data["bytes"].toString();
        if (encoded.size() > maxAvatar * 4 / 3 + 4) return;
        const auto image = QByteArray::fromBase64(encoded.toLatin1(), QByteArray::AbortOnBase64DecodingErrors);
        const auto hash = cacheAvatar(m_workspace.root(), image);
        if (hash.isEmpty() && !encoded.isEmpty()) return;
        auto share = m_shares.value(peer.project).toObject();
        auto members = share["members"].toObject();
        auto member = members.value(peer.credential).toObject();
        if (member.isEmpty() || member["avatar"].toString() == hash) return;
        const auto previous = m_shares;
        member["avatar"] = hash;
        members[peer.credential] = member;
        share["members"] = members;
        m_shares[peer.project] = share;
        if (!save(nullptr)) m_shares = previous;
        else emit membershipChanged();
        return;
    }
    // Do not acknowledge work that the restarting coordinator cannot persist.
    // Disconnecting leaves the guest's authenticated outbox intact for retry.
    if (m_updating) { socket->disconnectFromHost(); return; }
    const auto sequence = qint64(data["sequence"].toDouble());
    auto state = m_workspace.load(peer.project);
    if (state.isEmpty()) { reject("This project is unavailable."); return; }
    const auto last = qint64(state["networkAcks"].toObject()[peer.member].toDouble());
    if (sequence <= 0 || sequence > last + 1) { reject("The connection needs to synchronise again."); return; }
    if (sequence <= last) { sendSnapshot(socket); write(socket, {{"type", "ack"}, {"sequence", double(sequence)}}); return; }
    const auto type = data["type"].toString();
    const QSet<QString> allowed{"message", "annotation", "undo", "accept", "rejectProposal", "cancel", "deploy", "stopDeploy", "deployOutcome"};
    if (!allowed.contains(type) || data["projectId"].toString() != peer.project) {
        write(socket, {{"type", "error"}, {"message", "Only the owner can manage this project or its invitations."}});
        acknowledge(socket, sequence); return;
    }
    if ((type == "annotation" || type == "undo" || type == "accept" || type == "rejectProposal") && data["baseRevision"] != state["revision"]) {
        const auto annotationId = data["annotation"].toObject()["id"].toString();
        write(socket, {{"type", annotationId.isEmpty() ? "error" : "annotationRejected"}, {"annotationId", annotationId},
            {"message", "The app changed before that action arrived. Please try it on the current app."}});
        acknowledge(socket, sequence); sendSnapshot(socket); return;
    }
    data["projectId"] = peer.project; data["author"] = peer.name; data["_memberId"] = peer.member;
    if (type=="message" && data.contains("attachments")) {
        const auto wire=data.take("attachmentData").toObject();
        if (!wire.isEmpty()) activityTiming("guestImagesReceived",data["clientId"].toString());
        QJsonArray clean; QString error;
        if (!Attachments::prepare(m_workspace.projectPath(peer.project),data.value("attachments"),clean,error,&wire)) {
            write(socket,{{"type","error"},{"message",error}});
            acknowledge(socket,sequence); return;
        }
        if (!wire.isEmpty()) activityTiming("guestImagesStored",data["clientId"].toString());
        data["attachments"]=clean;
    }
    data.remove("image");
    if (type == "message" && !data["imageData"].toString().isEmpty()) {
        const auto bytes = QByteArray::fromBase64(data["imageData"].toString().toLatin1());
        QBuffer buffer; buffer.setData(bytes); buffer.open(QIODevice::ReadOnly);
        QImageReader image(&buffer, "png"); const auto size = image.size();
        if (bytes.size() <= 2 * 1024 * 1024 && size.isValid() && size.width() <= 4096 && size.height() <= 4096) {
            const auto path = m_workspace.projectPath(peer.project) + "/.centaur/remote-" + QUuid::createUuid().toString(QUuid::WithoutBraces) + ".png";
            if (Workspace::writeFile(path, bytes)) data["image"] = path;
        }
    }
    data.remove("imageData");
    emit command(data, socket);
    acknowledge(socket, sequence);
}
void CollaborationHost::acknowledge(QSslSocket *socket, qint64 sequence) {
    const auto peer = m_peers.value(socket);
    auto state = m_workspace.load(peer.project);
    auto acks = state["networkAcks"].toObject();
    if (qint64(acks[peer.member].toDouble()) < sequence) {
        acks[peer.member] = double(sequence); state["networkAcks"] = acks;
        QString error;
        if (!m_workspace.save(peer.project, state, &error)) { socket->abort(); return; }
    }
    write(socket, {{"type", "ack"}, {"sequence", double(sequence)}});
}
void CollaborationHost::publish(const QJsonObject &snapshot) {
    m_snapshot = snapshot;
    for (auto *socket : m_peers.keys()) if (!m_peers.value(socket).member.isEmpty()) sendSnapshot(socket);
}
void CollaborationHost::sendSnapshot(QSslSocket *socket) {
    const auto peer = m_peers.value(socket);
    auto state = m_workspace.load(peer.project);
    if (state.isEmpty() || state["archived"].toBool()) {
        removePeer(socket, "projectRemoved"); return;
    }
    const auto source = m_workspace.source(peer.project);
    // Authenticated members receive display names for this project only.
    state["sharing"] = sharing(peer.project);
    auto releases = state["releases"].toObject();
    int nextVersion = 1;
    for (const auto &release : releases) nextVersion = qMax(nextVersion,release.toObject()["version"].toInt()+1);
    state["deployNextVersion"] = nextVersion;
    QJsonObject latest;
    for (const auto &hash : releases.keys()) {
        auto release=releases.value(hash).toObject();
        if (!release["targets"].toArray().contains(peer.member)) { releases.remove(hash); continue; }
        if (release["version"].toInt()>latest["version"].toInt()) latest=release;
        release.remove("iconPreview");
        releases[hash]=release;
    }
    if (!latest.isEmpty()) releases[latest["digest"].toString()]=latest;
    state["releases"] = releases;
    auto settings = state["deploySettings"].toObject();
    settings.remove("icon");
    state["deploySettings"] = settings;
    if (peer.avatars) {
        QSet<QString> sent;
        for (const auto &value : state["sharing"].toObject()["participants"].toArray()) {
            const auto hash = value.toObject()["avatar"].toString();
            if (hash.isEmpty() || sent.contains(hash)) continue;
            if (!peer.sentAvatars.contains(hash)) {
                const auto bytes = avatarBytes(avatarPath(m_workspace.root(), hash));
                if (bytes.isEmpty()) continue;
                write(socket, {{"type", "avatar"}, {"hash", hash}, {"bytes", QString::fromLatin1(bytes.toBase64())}});
            }
            sent.insert(hash);
        }
        if (!m_peers.contains(socket)) return;
        m_peers[socket].sentAvatars = sent;
    }
    state["queueCount"] = state["agentQueue"].toArray().size();
    state.remove("networkAcks"); state.remove("agentQueue"); state.remove("activeRequest");
    state.remove("importLocal");
    state.remove("directions");
    state.remove("agentActivity");
    for (const auto &value:m_snapshot["states"].toArray()) {
        const auto current=value.toObject();
        if (current["id"]!=peer.project) continue;
        if (current.contains("agentActivity")) state["agentActivity"]=current["agentActivity"];
        state["displayModel"]=current["displayModel"];
        break;
    }
    auto messages = state["messages"].toArray();
    if (!peer.attachments) {
        for (qsizetype i=0; i<messages.size(); ++i) {
            auto message=messages[i].toObject();
            const auto refs=message["attachments"].toArray();
            if (refs.isEmpty()) continue;
            auto text=message["text"].toString();
            if (!text.isEmpty()) text+="\n";
            message["text"]=text+"Shared visual references · update Centaur to view them.";
            messages[i]=message;
        }
    }
    const auto activeConflict = state["proposal"].toObject()["id"].toString();
    int size = QJsonDocument(messages).toJson(QJsonDocument::Compact).size();
    while (messages.size() > 1 && size > 2 * 1024 * 1024) {
        const auto first = messages.first().toObject();
        const auto index = !activeConflict.isEmpty() && first["conflictId"] == activeConflict ? 1 : 0;
        size -= QJsonDocument(messages.at(index).toObject()).toJson(QJsonDocument::Compact).size();
        messages.removeAt(index);
    }
    state["messages"] = messages;
    auto decisions = state["decisions"].toArray();
    while (decisions.size() > 20) decisions.removeFirst();
    for (int i = 0; i < decisions.size(); ++i) { auto decision = decisions[i].toObject(); decision["summary"] = decision["summary"].toString().left(2000); decisions[i] = decision; }
    state["decisions"] = decisions;
    auto proposal = state["proposal"].toObject(); proposal.remove("qml"); proposal.remove("gtk"); state["proposal"] = proposal;
    write(socket, {{"type", "project"}, {"version", 1}, {"state", state}, {"source", source},
        {"sourceHash", digest(source.toUtf8())}, {"busy", m_snapshot["busyProject"] == peer.project || !state["agentActivity"].toObject().isEmpty()}, {"agentAvailable", m_snapshot["agentAvailable"]}});
}

SharedProject::SharedProject(QString root, QJsonObject connection, QObject *parent) : QObject(parent), m_root(std::move(root)), m_connection(std::move(connection)) {
    QDir().mkpath(path());
    QFile::setPermissions(m_root + "/shared", QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner);
    QFile::setPermissions(path(), QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner);
    if (ended()) { m_terminal = true; m_removed = true; return; }
    m_editLock = std::make_unique<QLockFile>(path() + "/client.lock");
    if (m_editLock->tryLock(0)) m_outbox = m_connection["outbox"].toArray();
    // Only an existing membership may reopen its offline copy. A new
    // invitation has to receive its own project snapshot after admission.
    if (!m_connection.contains("invite") && !participantId().isEmpty())
        m_snapshot = readObject(path() + "/snapshot.json");
    m_ownMemberships = readObject(path() + "/profile-" + m_connection["pin"].toString() + ".json")["memberships"].toArray();
    if (!m_editLock->isLocked()) {
        m_cacheWatcher = std::make_unique<QFileSystemWatcher>();
        m_cacheWatcher->addPath(path());
        connect(m_cacheWatcher.get(), &QFileSystemWatcher::directoryChanged, this, &SharedProject::followSavedSnapshot);
    } else if (!m_snapshot.isEmpty()) {
        Workspace::writeFile(path() + "/" + Workspace::sourceName(m_snapshot["state"].toObject()), m_snapshot["source"].toString().toUtf8());
    }
    if (m_connection["transport"] == "iroh") {
        m_iroh = std::make_unique<IrohBridge>(m_root);
        connect(m_iroh.get(), &IrohBridge::tunnelReady, this, [this](quint16 port) {
            if (!m_tunnelling || m_terminal) return;
            m_tunnelling = false;
            m_socket.connectToHostEncrypted("127.0.0.1", port);
        });
        auto unavailable = [this] {
            m_tunnelling = false; m_socket.abort(); m_connected = false; m_inflight = false;
            if (!m_terminal) { status("Host unavailable · reconnecting through Iroh"); m_retry.start(m_delay); m_delay = qMin(15000, m_delay * 2); }
        };
        connect(m_iroh.get(), &IrohBridge::unavailable, this, unavailable);
        connect(m_iroh.get(), &IrohBridge::failed, this, [unavailable](const QString &) { unavailable(); });
    }
    m_retry.setSingleShot(true);
    connect(&m_retry, &QTimer::timeout, this, &SharedProject::connectHost);
    m_socket.setReadBufferSize(maxFrame + 1);
    m_socket.setProtocol(QSsl::TlsV1_2OrLater);
    // The invitation pins the host certificate. No credential is sent before
    // encrypted() verifies the exact SHA-256 pin; public CAs are not involved.
    m_socket.setPeerVerifyMode(QSslSocket::VerifyNone);
    connect(&m_socket, &QSslSocket::encrypted, this, [this] {
        const auto pin = QString::fromLatin1(m_socket.peerCertificate().digest(QCryptographicHash::Sha256).toHex());
        if (pin != m_connection["pin"].toString()) { m_terminal = true; status("Host identity changed · ask for a new invitation"); emit error(m_status); m_socket.abort(); if (m_iroh) m_iroh->disconnectTunnel(); return; }
        // Keep a project- and host-scoped proof across voluntary departures.
        // It cannot reconnect a revoked membership or redeem an invitation.
        const auto file = path() + "/profile-" + pin + ".json";
        auto profileToken = readObject(file)["token"].toString();
        if (profileToken.isEmpty() && m_editLock->isLocked()) {
            const auto candidate = secret();
            if (privateFile(file, {{"token", candidate}})) profileToken = candidate;
        }
        write(&m_socket, {{"type", "hello"}, {"system", QSysInfo::currentCpuArchitecture()+"-"+QSysInfo::kernelType()}, {"version", 1}, {"appFormats", qEnvironmentVariable("CENTAUR_GTK_CLIENT") == "1" ? QJsonArray{"qml", "gtk4-v1"} : QJsonArray{"qml"}}, {"project", id()}, {"memberToken", m_connection["memberToken"]}, {"invite", m_connection["invite"]}, {"name", author()}, {"displayName", m_editLock->isLocked() ? author() : QString()}, {"leave", leaving()}, {"avatars", 1}, {"attachments", 1}, {"profileToken", profileToken}});
    });
    connect(&m_socket, &QSslSocket::readyRead, this, &SharedProject::read);
    connect(&m_socket, &QSslSocket::disconnected, this, [this] {
        m_connected = false; m_inflight = false; m_heartbeat.stop();
        if (!m_terminal) { status("Host unavailable · reconnecting"); m_retry.start(m_delay); m_delay = qMin(15000, m_delay * 2); }
        else emit changed();
    });
    connect(&m_socket, &QSslSocket::errorOccurred, this, [this] {
        if (m_socket.state() == QAbstractSocket::UnconnectedState && !m_terminal) { m_connected = false; m_inflight = false; status("Host unavailable · reconnecting"); m_retry.start(m_delay); m_delay = qMin(15000, m_delay * 2); }
    });
    m_heartbeat.setInterval(5000);
    connect(&m_heartbeat, &QTimer::timeout, this, [this] {
        if (!m_editLock->isLocked() && m_editLock->tryLock(0)) {
            const auto saved = readObject(path() + "/connection.json");
            if (saved["memberToken"] != m_connection["memberToken"]) {
                m_terminal = true; m_removed = true; m_connected = false;
                status("This device left the project"); m_socket.abort(); return;
            }
            m_connection = saved; m_outbox = saved["outbox"].toArray(); m_inflight = false;
            // Start the new writer with a fresh host snapshot. Its former
            // view-only stream can still have older frames in flight.
            m_cacheWatcher.reset();
            m_socket.abort();
            return;
        }
        if (now() - m_lastReceived > 20000) m_socket.abort(); else write(&m_socket, {{"type", "ping"}});
    });
}
SharedProject::~SharedProject() { disconnect(&m_socket, nullptr, this, nullptr); m_socket.abort(); }
QJsonObject SharedProject::parseInvitation(const QString &code, QString *error) {
    const auto text = code.trimmed();
    const bool internet = text.startsWith("centaur2:");
    auto data = (text.startsWith("centaur1:") || internet) && text.size() < 4096 ? QJsonDocument::fromJson(QByteArray::fromBase64(text.mid(9).toLatin1(), QByteArray::Base64UrlEncoding)).object() : QJsonObject();
    if (!data.isEmpty() && data["version"].isDouble() && data["version"].toInt() != (internet ? 2 : 1)) {
        if (error) *error = "This invite code requires another version of Centaur.";
        return {};
    }
    const auto id = data["project"].toString();
    const auto pin = data["pin"].toString();
    const auto ip = QHostAddress(data["host"].toString());
    const QRegularExpression hex("^[0-9a-f]{64}$"), token("^[A-Za-z0-9_-]{43}$");
    const auto endpoint = data["endpoint"].toObject();
    bool validEndpoint = hex.match(endpoint["node"].toString()).hasMatch() && endpoint["addresses"].isArray() && endpoint["addresses"].toArray().size() <= 16;
    const auto relay = endpoint["relay"].toString(); const QUrl relayUrl(relay);
    validEndpoint &= relay.isEmpty() || (relay.size() <= 256 && relayUrl.isValid() && relayUrl.scheme() == "https" && !relayUrl.host().isEmpty() && relayUrl.userInfo().isEmpty() && !relayUrl.hasQuery() && !relayUrl.hasFragment());
    for (const auto &value : endpoint["addresses"].toArray()) {
        const QUrl url("tcp://" + value.toString()); const QHostAddress direct(url.host());
        validEndpoint &= value.isString() && value.toString().size() < 128 && !direct.isNull() && !direct.isMulticast() && direct != QHostAddress::AnyIPv4 && direct != QHostAddress::AnyIPv6 && url.port() > 0 && url.port() <= 65535 && url.path().isEmpty() && url.userInfo().isEmpty() && !url.hasQuery() && !url.hasFragment();
    }
    if (id.size() != 36 || QUuid(id).isNull() || !hex.match(pin).hasMatch() || !token.match(data["invite"].toString()).hasMatch()
        || (internet ? data["version"] != 2 || data["transport"] != "iroh" || !validEndpoint
                     : data["version"] != 1 || ip.isNull() || ip.protocol() != QAbstractSocket::IPv4Protocol || data["port"].toInt() < 1 || data["port"].toInt() > 65535)) {
        if (error) *error = "That invitation is not valid. Paste the complete code from the project owner.";
        return {};
    }
    // Never accept arbitrary fields or filesystem paths from an invitation.
    QJsonObject result{{"project", id}, {"pin", pin}, {"invite", data["invite"]}, {"memberToken", secret()}};
    if (internet) {
        result["transport"] = "iroh";
        result["endpoint"] = QJsonObject{{"node", endpoint["node"]}, {"relay", relay.isEmpty() ? QJsonValue(QJsonValue::Null) : QJsonValue(relay)}, {"addresses", endpoint["addresses"]}};
    } else { result["host"] = ip.toString(); result["port"] = data["port"]; }
    return result;
}
bool SharedProject::save(QString *error) {
    if (m_editLock && !m_editLock->isLocked()) return true; // Another window owns this device’s outgoing queue.
    if (!QDir().mkpath(path())) return false;
    QFile::setPermissions(m_root + "/shared", QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner);
    QFile::setPermissions(path(), QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner);
    m_connection["outbox"] = m_outbox;
    return privateFile(path() + "/connection.json", m_connection, error);
}
QJsonObject SharedProject::endNotice() const {
    return readObject(path() + "/connection.json")["ended"].toObject();
}
void SharedProject::release() {
    m_terminal = true; m_connected = false; m_retry.stop(); m_heartbeat.stop();
    m_cacheWatcher.reset();
    if (m_iroh) m_iroh->disconnectTunnel();
    disconnect(&m_socket, nullptr, this, nullptr); m_socket.abort(); m_editLock.reset();
}
void SharedProject::start() { if (!m_terminal) connectHost(); }
void SharedProject::status(const QString &text) { m_status = text; emit changed(); }
void SharedProject::connectHost() {
    if (m_terminal || m_tunnelling || m_socket.state() != QAbstractSocket::UnconnectedState) return;
    const auto saved = readObject(path() + "/connection.json");
    if (saved["memberToken"] != m_connection["memberToken"]) {
        finish(saved.contains("ended") ? "sharingEnded" : "left");
        return;
    }
    ++m_attachmentSerial; m_buffer.clear(); m_attachmentRequest={}; m_checkedAttachments.clear();
    m_connected = false; m_nameProtocol = false; m_avatarProtocol = false; m_advertisedAvatar.clear();
    status("Connecting to project host…");
    if (m_iroh) { m_tunnelling = true; m_iroh->tunnel(m_connection["endpoint"].toObject()); }
    else m_socket.connectToHostEncrypted(m_connection["host"].toString(), quint16(m_connection["port"].toInt()));
    const auto attempt = ++m_connectSerial;
    QTimer::singleShot(m_iroh ? 45000 : 10000, this, [this, attempt] { if (attempt == m_connectSerial && !m_connected && m_socket.state() != QAbstractSocket::UnconnectedState) m_socket.abort(); });
}
void SharedProject::read() {
    m_buffer += m_socket.readAll();
    while (m_buffer.contains('\n')) {
        const auto index = m_buffer.indexOf('\n');
        if (index > maxFrame) { m_socket.abort(); return; }
        QJsonParseError error;
        const auto doc = QJsonDocument::fromJson(m_buffer.left(index), &error); m_buffer.remove(0, index + 1);
        if (error.error != QJsonParseError::NoError || !doc.isObject()) { m_socket.abort(); return; }
        m_lastReceived = now(); receive(doc.object());
    }
    if (m_buffer.size() > maxFrame) m_socket.abort();
}
void SharedProject::followSavedSnapshot() {
    if (!m_cacheWatcher || !m_connected || m_terminal || leaving()) return;
    const auto saved = readObject(path() + "/snapshot.json");
    if (saved["state"].toObject()["id"] != id() || saved == m_snapshot) return;
    m_snapshot = saved;
    emit changed();
    fetchNextAttachment();
}
void SharedProject::receive(const QJsonObject &data) {
    const auto type = data["type"].toString();
    if (type == "welcome") {
        m_nameProtocol = data["profileNames"] == 1;
        if (!m_connection.contains("displayName")) m_connection["displayName"] = author();
        m_connection["name"] = data["name"]; m_connection["memberId"] = data["memberId"]; m_connection.remove("invite");
        if (!save()) { m_terminal = true; emit error("Could not save your project membership."); m_socket.abort(); return; }
        if (m_editLock->isLocked() && !Workspace::writeFile(path()+"/publisher.pem", m_socket.peerCertificate().toPem())) {
            emit error("Could not retain the project publisher identity."); m_socket.abort(); return;
        }
        // Only record IDs received from this project's certificate-pinned host.
        const auto file = path() + "/profile-" + m_connection["pin"].toString() + ".json";
        auto profile = readObject(file);
        m_ownMemberships = profile["memberships"].toArray();
        if (m_editLock->isLocked() && !QUuid(participantId()).isNull() && !m_ownMemberships.contains(participantId())) {
            m_ownMemberships.append(participantId());
            while (m_ownMemberships.size() > 250) m_ownMemberships.removeFirst();
            profile["memberships"] = m_ownMemberships;
            if (!privateFile(file, profile)) emit error("Could not save your profile history on this device.");
        }
        // Older hosts ignore the leave flag. They may still send a snapshot,
        // but this device has already opted out of the project.
        if (leaving()) { finish("left"); return; }
        m_avatarProtocol = data["avatars"] == 1;
        if (m_nameProtocol && m_editLock->isLocked()) write(&m_socket, {{"type","profileName"},{"displayName",author()}});
        refreshAvatar();
        emit changed();
    } else if (type == "release") {
        const auto hash = data["digest"].toString();
        const auto offer = state()["releases"].toObject().value(hash).toObject();
        if (!writable() || !offer["targets"].toArray().contains(participantId())
            || !QRegularExpression("^[a-f0-9]{64}$").match(hash).hasMatch()) return;
        const auto bytes = QByteArray::fromBase64(data["bytes"].toString().toLatin1(), QByteArray::AbortOnBase64DecodingErrors);
        const auto directory = path()+"/.centaur/releases";
        if (bytes.size()>1024*1024 || digest(bytes)!=hash || !QDir().mkpath(directory)
            || !Workspace::writeFile(directory+"/"+hash+".json",bytes)) {
            emit error("Could not verify or save the release. Retry in Apps."); return;
        }
        emit changed();
    } else if (type=="attachment") {
        if (m_terminal || leaving() || m_attachmentRequest.isEmpty() || data["hash"]!=m_attachmentRequest["hash"]) return;
        ++m_attachmentSerial;
        const auto ref=m_attachmentRequest;
        m_attachmentRequest={};
        const auto encoded=data["bytes"].toString();
        const bool ok=encoded.size()<=1400000 && Attachments::store(path(),ref,QByteArray::fromBase64(encoded.toLatin1(),QByteArray::AbortOnBase64DecodingErrors));
        m_checkedAttachments.insert(ref["hash"].toString());
        if (!ok) emit error("A shared image could not be transferred. Reconnect to retry.");
        emit changed();
        fetchNextAttachment();
    } else if (type == "avatar") {
        const auto encoded = data["bytes"].toString();
        const auto hash = data["hash"].toString();
        if (m_avatarProtocol && !m_terminal && !leaving() && hash.size() == 64 && encoded.size() <= maxAvatar * 4 / 3 + 4)
            cacheAvatar(m_root, QByteArray::fromBase64(encoded.toLatin1(), QByteArray::AbortOnBase64DecodingErrors), hash);
    } else if (type == "project") {
        if (m_terminal || leaving()) return;
        const auto state = data["state"].toObject(); const auto source = data["source"].toString();
        const auto imported=state["import"].toObject();
        const bool awaitingImport=!imported.isEmpty() && !imported["previewReady"].toBool();
        if (state["id"] != id() || source.size() > 256000 || (source.trimmed().isEmpty() && !awaitingImport) || digest(source.toUtf8()) != data["sourceHash"].toString()) { m_socket.abort(); return; }
        if (m_editLock->isLocked()) {
            // Publish the snapshot after its source. Other windows follow
            // this one cache, regardless of the order their streams arrive.
            if (!Workspace::writeFile(path() + "/" + Workspace::sourceName(state), source.toUtf8())
                || !privateFile(path() + "/snapshot.json", data)) {
                emit error("Could not save the shared app on this device."); m_socket.abort(); return;
            }
            m_snapshot = data;
        }
        m_connected = true; m_delay = 1000;
        if (m_cacheWatcher) followSavedSnapshot();
        // Check for the previous window releasing the writer lock even in a
        // project that publishes snapshots more often than the heartbeat.
        if (!m_heartbeat.isActive()) m_heartbeat.start();
        status(writable() ? "Connected · shared project" : "Open in another window · view only");
        flush();
        if (m_checkedAttachments.size()>2048) m_checkedAttachments.clear();
        fetchNextAttachment();
    } else if (type == "ack") {
        if (!m_outbox.isEmpty() && m_outbox.first().toObject()["sequence"] == data["sequence"]) {
            const auto done = m_outbox.takeAt(0).toObject();
            if (done["type"]=="message") activityTiming("hostAcknowledged",done["clientId"].toString());
            const auto project = state();
            if (project["sharing"].toObject()["annotationIds"].toInt() == 1 && done["type"] == "annotation") {
                const auto id = done["annotation"].toObject()["id"].toString();
                bool saved = false;
                for (const auto &item : project["annotations"].toArray())
                    if (item.toObject()["id"] == id) { saved = true; break; }
                if (!id.isEmpty() && !saved && done["baseRevision"] == project["revision"])
                    emit annotationRejected(id, "That drawing was not saved. Draw again on the current app.");
            }
            m_inflight = false;
            if (save()) flush();
        }
    } else if (type == "error") emit error(data["message"].toString());
    else if (type == "annotationRejected") {
        emit annotationRejected(data["annotationId"].toString(), data["message"].toString());
    }
    else if (type == "rejected" || type == "removed") {
        if (m_terminal) return;
        const auto reason = data["reason"].toString();
        if (leaving() || reason == "left") { finish("left"); return; }
        if (type == "removed" && (reason == "sharingEnded" || (reason.isEmpty() && data["message"] == "The owner stopped sharing this project."))) {
            finish("sharingEnded"); return;
        }
        m_terminal = true; m_connected = false; m_removed = type == "removed";
        const auto message = data["message"].toString();
        m_joinErrorCode = data["code"].toString();
        if (m_joinErrorCode.isEmpty()) {
            if (message.contains("has expired or has already been used")) m_joinErrorCode = "expired";
            else if (message.contains("incompatible") || message.contains("requires the GTK4 version")) m_joinErrorCode = "version";
            else m_joinErrorCode = "unavailable";
        }
        status(message); emit error(m_status);
        const auto file = path() + "/connection.json";
        if (readObject(file)["memberToken"] == m_connection["memberToken"]) QFile::remove(file);
        m_socket.disconnectFromHost(); if (m_iroh) m_iroh->disconnectTunnel();
    }
}
void SharedProject::fetchNextAttachment() {
    if (!m_attachmentRequest.isEmpty() || !connected() || leaving() || m_terminal) return;
    const auto project=state();
    if (project["sharing"].toObject()["attachments"]!=1) return;
    for (const auto &msg:project["messages"].toArray()) {
        for (const auto &v:msg.toObject()["attachments"].toArray()) {
            const auto ref=v.toObject();
            const auto hash=ref["hash"].toString();
            if (ref["type"]!="image" || m_checkedAttachments.contains(hash) || Attachments::imagePath(path(),ref).isEmpty()) continue;
            if (!Attachments::read(path(),ref).isEmpty()) { m_checkedAttachments.insert(hash); continue; }
            m_attachmentRequest=ref;
            requestAttachment(false);
            return;
        }
    }
}
void SharedProject::requestAttachment(bool retry) {
    const auto serial=++m_attachmentSerial;
    write(&m_socket,{{"type","getAttachment"},{"hash",m_attachmentRequest["hash"]}});
    QTimer::singleShot(20000,this,[this,serial,retry] {
        if (serial!=m_attachmentSerial || !connected() || m_terminal || leaving()) return;
        if (!retry) { requestAttachment(true); return; }
        m_checkedAttachments.insert(m_attachmentRequest["hash"].toString());
        m_attachmentRequest={};
        emit error("A shared image did not finish transferring. Reconnect to retry.");
        emit changed(); fetchNextAttachment();
    });
}
void SharedProject::setDisplayName(const QString &name) {
    if (m_terminal || leaving() || !m_editLock->isLocked()) return;
    m_connection["displayName"] = name;
    if (!save()) { emit error("Could not save your profile name on this device."); return; }
    if (m_nameProtocol && m_socket.isEncrypted()) write(&m_socket, {{"type","profileName"},{"displayName", name}});
}
void SharedProject::refreshAvatar() {
    if (!m_avatarProtocol || m_terminal || leaving() || !m_socket.isEncrypted()) return;
    const auto bytes = avatarBytes(m_root + "/profile-avatar-wire");
    const auto hash = digest(bytes);
    if (hash == m_advertisedAvatar) return;
    m_advertisedAvatar = hash;
    write(&m_socket, {{"type", "profileAvatar"}, {"bytes", QString::fromLatin1(bytes.toBase64())}});
}
bool SharedProject::leave() {
    if (!m_editLock || !m_editLock->isLocked()) { emit error("Leave the project from its editing window."); return false; }
    if (m_terminal || m_connection["memberId"].toString().isEmpty()) return false;
    m_connection["leaving"] = true;
    if (!save()) { m_connection.remove("leaving"); emit error("Could not save your decision to leave. Please try again."); return false; }
    // Reconnect with the leave flag so the host revokes membership before
    // sending any more project data, including after an offline departure.
    m_socket.abort();
    if (!m_retry.isActive()) m_retry.start(0);
    emit changed();
    return true;
}
void SharedProject::finish(const QString &reason) {
    m_connected = false; m_inflight = false; m_removed = true;
    m_heartbeat.stop();
    const auto file = path() + "/connection.json";
    const auto saved = readObject(file);
    if (reason == "sharingEnded" && !saved.isEmpty() && saved["memberToken"] == m_connection["memberToken"]) {
        if (!m_editLock->isLocked() && !m_editLock->tryLock(0)) {
            m_socket.abort();
            if (!m_retry.isActive()) m_retry.start(m_delay);
            return;
        }
        const auto snapshot = readObject(path() + "/snapshot.json");
        const auto token = saved["memberToken"].toString();
        const QString copyId = snapshot["source"].toString().trimmed().isEmpty() ? QString()
            : QUuid::createUuidV5(QUuid(id()), token).toString(QUuid::WithoutBraces);
        const QJsonObject ended{{"project", id()}, {"ended", QJsonObject{
            {"name", snapshot["state"].toObject()["name"]}, {"copyId", copyId}}}};
        if (!privateFile(file, ended)) {
            emit error("Could not save the end-of-sharing notice. Centaur will retry.");
            m_socket.abort(); return;
        }
        m_connection = ended;
    } else if (saved.contains("ended")) {
        m_connection = saved;
    } else if (saved["memberToken"] == m_connection["memberToken"] && !QFile::remove(file)) {
        emit error("Could not save your decision to leave. Centaur will retry.");
        m_socket.abort(); return;
    }
    m_outbox = {};
    m_terminal = true; m_retry.stop();
    m_socket.disconnectFromHost(); if (m_iroh) m_iroh->disconnectTunnel();
    status(reason == "left" ? "This device left the project." : "The owner stopped sharing this project.");
}
bool SharedProject::send(QJsonObject command) {
    if (!writable()) { emit error("Use the connected editing window to send. Your draft stays here."); return false; }
    if (command["type"] == "getRelease") {
        write(&m_socket, {{"type","getRelease"},{"digest",command["digest"]}}); return true;
    }
    if (m_outbox.size() >= 100) { emit error("Wait for your pending actions to synchronise."); return false; }
    if (command["type"] == "message" && !command["image"].toString().isEmpty()) {
        QFile image(command["image"].toString());
        if (image.open(QIODevice::ReadOnly) && image.size() <= 2 * 1024 * 1024) command["imageData"] = QString::fromLatin1(image.readAll().toBase64());
    }
    if (!command["attachments"].toArray().isEmpty()) {
        if (state()["sharing"].toObject()["attachments"]!=1) { emit error("The host must update Centaur to receive attachments."); return false; }
        QJsonArray clean; QJsonObject wire; QString reason;
        if (!Attachments::prepare(path(),command["attachments"],clean,reason,nullptr,&wire)) { emit error(reason); return false; }
        if (QJsonDocument(m_outbox).toJson(QJsonDocument::Compact).size()>8*1024*1024) {
            emit error("Wait for pending attachments to sync before sending more."); return false;
        }
        command["attachments"]=clean; command["attachmentData"]=wire;
    }
    command.remove("image"); command.remove("author");
    command["projectId"] = id();
    if (!command.contains("baseRevision")) command["baseRevision"] = state()["revision"];
    const auto sequence = qint64(m_connection["sequence"].toDouble()) + 1;
    command["sequence"] = double(sequence); m_connection["sequence"] = double(sequence);
    m_outbox.append(command);
    if (!save()) { m_outbox.removeLast(); m_connection["sequence"] = double(sequence - 1); emit error("Could not save your pending action. Please try again."); return false; }
    if (m_outbox.size() == 1) flush();
    return true;
}
void SharedProject::flush() {
    if (!writable() || m_inflight || m_outbox.isEmpty()) return;
    m_inflight=true;
    const auto command=m_outbox.first().toObject();
    if (command["type"]=="message") activityTiming("guestTransmit",command["clientId"].toString());
    write(&m_socket,command);
}
