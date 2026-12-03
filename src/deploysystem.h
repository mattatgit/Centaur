#pragma once
#include <QString>
#include <QSysInfo>

namespace DeploySystem {
inline QString canonical(const QString &system) {
    if (system == "arm64-linux" || system == "aarch64-linux") return "aarch64-linux";
    if (system == "x86_64-linux") return system;
    return {};
}

inline QString local() {
    return canonical(QSysInfo::currentCpuArchitecture() + "-" + QSysInfo::kernelType());
}
}
